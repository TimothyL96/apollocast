"""Authenticated Team Builder read model and controls for the local run engine."""

import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from orchestrate import HARNESSES, SELECTIONS, entries_for, exists_as, marker
from run_engine import delivery, diagnostics, edits, integration, journal, native_mcp, planner, preparation, recovery, registration
from run_engine import acceptance, amendment, context, contracts, graph, review, scheduler, quorum, tasks, trace
from run_engine.limits import planning_limits
from tool_catalog.checks import HASH, KEY, digest, validate

from . import mcp_inventory, native_catalog, plan_drafts, run_launch, shared_guidance
from .run_evidence import display, preview
from .store import Conflict, Missing, database


ACTIONS = {"navigation", "navigation-inspect", "action-proposal", "integrations", "integration-preflight", "integration-inventory", "integration-version", "integration-capabilities", "integration-runtime", "integration-credential", "projects", "setup", "setup-apply", "list", "plan", "approve", "prepare-job", "status", "trace", "trace-otlp", "trace-retain", "trace-pages", "trace-load", "trace-remove", "progress-receipt", "preservation-status", "preservation-verify", "control", "review", "verdict",
           "collective", "candidate-compare", "candidate-ballot-input", "managed-inbox", "managed-collect", "managed-child", "managed-cancel", "delegation-queue", "delegation-registration", "delegation-proposal", "delegation-revoke", "delegation-evidence-list", "delegation-evidence-release", "fresh-action", "candidate-decision", "candidate-decision-load", "candidate-history", "candidate-checkpoint", "candidate-fork-preview", "candidate-merge", "policy-preview", "policy-apply", "observer-retry", "foundation", "context-map", "memory", "report-retirement", "memory-save", "memory-load", "memory-remove", "memory-redact", "memory-search", "memory-list", "evidence", "export-handoff", "export-patch", "amendment-preview", "amendment-apply",
           "observer-cancel-slot", *mcp_inventory.REQUESTS, *native_catalog.REQUESTS, *shared_guidance.REQUESTS}
MAX_CURSOR = (1 << 63) - 1
SETTING_FIELDS = ("harness", "provider", "model", "reasoning")


def number(args, key, default, low, high):
    value = args.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{key} must be an integer from {low} to {high}")
    return value


def window(args, key="after", initial_cursor=0, max_size=100):
    return number(args, key, initial_cursor, 0, MAX_CURSOR), number(args, "limit", 100, 1, max_size)


def project_assignments(project, args):
    before, limit = window(args, "before", MAX_CURSOR)
    with database(project, read_only=True) as db:
        rows = db.execute("SELECT rowid,id,revision,draft FROM tickets WHERE rowid<? ORDER BY rowid DESC LIMIT ?",
                          (before, limit + 1)).fetchall() if journal.exists_table(db, "tickets") else []
    return dict(project=dict(name=display(project.name), path=str(project)), planning_limits=planning_limits(), assignments=[
        dict(id=row[1], revision=row[2], title=display(json.loads(row[3])["title"])) for row in rows[:limit]],
        next_before=rows[limit - 1][0] if len(rows) > limit else None)


def project_setup(project, args, apply):
    selected = args.get("selections", [])
    if (not isinstance(selected, list) or len(selected) > len(SELECTIONS) or
            any(item not in SELECTIONS for item in selected) or len(set(selected)) != len(selected)):
        raise ValueError("Choose valid, unique setup selections")
    selected = [item for item in SELECTIONS if item in selected]
    changes = [dict(path=path.as_posix(), kind=kind, present=exists_as(project, path, kind))
               for path, kind in entries_for(selected).items()] if selected else []
    approval = digest(dict(project=str(project), selected=selected, changes=changes)) if selected else None
    if apply:
        validate(HASH, args["digest"], "setup digest")
        if not selected or args["digest"] != approval:
            raise Conflict("The project setup changed. Preview the selected entries again.")
        cli = Path(__file__).resolve().parents[1] / "orchestrate.py"
        flags = [argument for item in selected for argument in ("--select", item)]
        try:
            result = subprocess.run([sys.executable, "-I", "-B", str(cli), "prepare", "--project", str(project),
                                     *flags, "--apply"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        except subprocess.TimeoutExpired as error:
            raise ValueError("Project setup did not return in time. Inspect the prepared entries.") from error
        if result.returncode:
            raise ValueError("Could not apply project setup. Inspect the prepared entries.")
        return project_setup(project, {"selections": selected}, False)
    inventory = integration.inventory()
    installations = {row["harness"]: row for row in inventory["harnesses"]}
    return dict(project=project.name, git=dict(discovered=shutil.which("git") is not None),
                process_containment=inventory["host"],
                harnesses={name: dict(configured=exists_as(project, marker(name), "empty file"),
                                      discovered=installations[name]["installation"]["detected"],
                                      discovery=installations[name]["installation"]["status"],
                                      route_state=installations[name]["state"],
                                      route_reason=installations[name]["reason"],
                                      readiness="unverified") for name in HARNESSES},
                selections=selected, changes=changes, digest=approval)


def run_row(db, project, workspace, run):
    validate(HASH, run, "run ID")
    if not journal.exists_table(db, "execution") or not db.execute(
            "SELECT 1 FROM execution WHERE id=? AND project=?", (run, journal.project_key(project, workspace))
    ).fetchone():
        raise Missing("No approved run with that ID in this project")
    return journal.get_run(db, project, workspace, run)


def run_list(project, args):
    before, limit = window(args, "before", MAX_CURSOR)
    assignment = args.get("assignment")
    if assignment is not None:
        validate(KEY, assignment, "assignment ID")
    bound = journal.binding(project)
    if bound is None:
        return dict(runs=[], next_before=None)
    with journal.connection(bound[0]) as db:
        rows = db.execute("SELECT e.*,min(v.cursor) AS first_cursor FROM execution e JOIN events v ON e.id=v.run "
                          "WHERE e.project=? GROUP BY e.id HAVING first_cursor<? ORDER BY first_cursor DESC",
                          (journal.project_key(project, bound[0]), before)) if journal.exists_table(db, "execution") else ()
        runs = []
        for row in rows:
            plan = json.loads(row["plan"])
            ticket = plan["assignment"]
            if assignment is None or assignment == ticket["id"]:
                runs.append(dict(id=row["id"], state=row["state"], assignment=ticket["id"],
                                 assignment_revision=ticket["revision"], title=display(ticket["title"]),
                                 commit=plan["commit"], review="review" in plan, cursor=row["first_cursor"]))
                if len(runs) > limit:
                    break
        # Only aggregate the visible, project-authorized page. Missing rows
        # remain unknown rather than implying that all tasks passed.
        page = {item["id"]: item for item in runs[:limit]}
        if page and journal.exists_table(db, "jobs"):
            marks = ",".join("?" for _ in page)
            for run_id, state, count in db.execute(
                    "SELECT run,state,count(*) FROM jobs WHERE run IN (" + marks + ") GROUP BY run,state", tuple(page)):
                page[run_id].setdefault("task_counts", {})[state] = count
    return dict(runs=runs[:limit], next_before=runs[limit - 1]["cursor"] if len(runs) > limit else None)


PLAN_OPTIONS = ("spec", "draft_revision", "workspace", "workspace_slots", "project_slots", "task", "occurrence")


def resolved_plan(project, args):
    workspace = args.get("workspace")
    if workspace is not None:
        if not isinstance(workspace, str) or Path(workspace) not in (project, *project.parents):
            raise ValueError("Choose this project or a containing local workspace")
        workspace = Path(workspace)
    required_revision = number(args, "revision", None, 1, MAX_CURSOR)
    draft_revision = None
    if "spec" in args:
        if "draft_revision" in args:
            raise ValueError("Choose a saved plan draft or an execution specification")
        spec = args["spec"]
    else:
        expected_draft = number(args, "draft_revision", None, 1, MAX_CURSOR) if "draft_revision" in args else None
        saved = plan_drafts.spec_for_plan(project, args["assignment"], expected_draft)
        spec, draft_revision = saved["spec"], saved["revision"]
        if saved["assignment_revision"] != required_revision:
            raise Conflict("The assignment changed. Reload it before continuing.")
    plan = planner.make_plan(project, args["assignment"], spec, workspace=workspace,
                             workspace_slots=args.get("workspace_slots"), project_slots=args.get("project_slots"),
                             allow_unready=True, task=args.get("task"), occurrence=args.get("occurrence"))
    if plan["assignment"]["revision"] != required_revision:
        raise Conflict("The assignment changed. Reload it before previewing or approving the run.")
    return plan, draft_revision


def plan_inputs(project, args, approving):
    plan, draft_revision = resolved_plan(project, args)
    key = digest(plan)
    if approving:
        validate(HASH, args["digest"], "plan digest")
        if args["digest"] != key:
            raise Conflict("Plan inputs changed. Preview the plan before approving this revision.")
        journal.save_approval(project, plan, key, draft_revision=draft_revision)
        return read_status(project, key)
    readiness = {key: readiness_text({k: v for k, v in info.items() if k != "executable"})
                 for key, info in planner.readiness(plan, project).items()}
    preview = dict(plan_view(plan, full_text=True), review_checkpoint=review_checkpoint(plan))
    if "task_memory" in plan:
        from run_engine import task_memory
        preview["memory_notes"] = task_memory.preview(plan)
    if "task_context" in plan:
        from run_engine import task_context
        with journal.connection(journal.location(project)) as db:
            db.execute("BEGIN")
            row = tasks.read(db, plan["project"], plan["task"]["id"])
            if task_context.problem(db, row, plan):
                raise Conflict("Review the changed task context")
            preview["selected_notes"] = task_context.material(db, row, plan["task_context"])["notes"]
    from run_engine import advice
    return dict(id=key, approved=False, draft_revision=draft_revision,
                plan=preview, advice=advice.describe(project, plan, readiness),
                readiness=readiness)


def readiness_text(value):
    if isinstance(value, dict):
        return {key: readiness_scope(item) if key == "scope" else readiness_text(item) for key, item in value.items()}
    if isinstance(value, list):
        return [readiness_text(item) for item in value]
    return display(value) if isinstance(value, str) else value


def readiness_scope(scope):
    # These lists contain the validated, typed project-relative paths in the
    # frozen input. Free-text redaction would corrupt an exact grant preview.
    return {key: item if key in ("files", "write_paths", "new_paths", "allowed_paths", "acceptance") else
            readiness_scope(item) if key == "mcp" else readiness_text(item)
            for key, item in scope.items()}


def prepare_job(project, args):
    validate(HASH, args["plan_id"], "displayed plan digest")
    if ("digest" in args) != ("selection" in args):
        raise ValueError("Apply a grant with both the preview digest and its selection")
    if "digest" in args:
        validate(HASH, args["digest"], "grant preview digest")
    plan, draft_revision = resolved_plan(project, args)
    if args["plan_id"] != digest(plan):
        raise Conflict("Plan inputs changed. Preview the current plan before preparing a grant.")
    result = preparation.prepare(project, plan, args["job"], approval=args.get("digest"),
                                 selection=args.get("selection"), draft_revision=draft_revision)
    return readiness_text(result)


def settings(raw):
    if not isinstance(raw, dict):
        return None
    result = {key: display(raw.get(key)) for key in SETTING_FIELDS}
    if isinstance(raw.get("skill"), str) and re.fullmatch("apollo-[0-9a-f]{16}", raw["skill"]):
        result["skill"] = raw["skill"]
    return result


def review_checkpoint(plan):
    checkpoint = plan.get("review")
    if checkpoint is None:
        return None
    jobs = {job["id"]: job for job in plan["jobs"]}
    cited = dict.fromkeys(key for criterion in checkpoint["criteria"] for key in criterion["evidence"])
    criteria = []
    for criterion in checkpoint["criteria"]:
        requested = preview(criterion["requested"], limit=None)
        criteria.append(dict(id=criterion["id"], evidence=criterion["evidence"], requested=requested["text"],
                             requested_redacted=requested["redacted"], requested_truncated=requested["truncated"]))
    candidates = []
    for entry in checkpoint["candidates"]:
        path = display(entry["path"])
        candidates.append(dict(path=path, path_redacted=path != entry["path"], blob=entry["blob"],
                               sha256=entry["sha256"], bytes=entry["bytes"]))
    return dict(reviewer=checkpoint["reviewer"], criteria=criteria, candidates=candidates,
                authors=[dict(job=key, seat=jobs[key]["seat"]) for key in checkpoint["authors"]],
                observations={key: {field: jobs[key][field] for field in
                                     ("seat", "kind", "tool", "tool_sha256", "input_sha256", "candidate",
                                      "acceptance", "acceptance_profile", "acceptance_protocol")
                                     if field in jobs[key]} for key in cited},
                **({"delivery": True} if checkpoint.get("delivery") else {}))


def plan_view(plan, *, full_text=False):
    assignment = plan["assignment"]
    team = assignment["team"]
    def instruction_text(value):
        return preview(value, limit=None)["text"] if full_text else display(value)

    seats = [dict(id=seat["id"], role=seat["role"], parent=seat["parent"], name=display(seat["display_name"]),
                  scope=instruction_text(seat["scope"]), needs=seat["needs"], tools=seat["tools"],
                  instructions=instruction_text(seat["instructions"]), note=instruction_text(seat["note"]),
                  settings=settings(seat["effective"]),
                  **({"context": seat["context"]} if "context" in seat else {}),
                  **({"custom_role": dict(label=display(seat["custom_role"]["label"]), behaviors=seat["custom_role"]["behaviors"],
                                           **({"binding": seat["custom_role"]["binding"]} if "binding" in seat["custom_role"] else {}))} if "custom_role" in seat else {}),
                  settings_source={key: next((label for values, label in (
                      (seat["settings"], "Seat"), (team["role_defaults"].get(seat["role"], {}), "Role"),
                      (team["defaults"], "Team")) if key in values), None) for key in SETTING_FIELDS})
             for seat in team["nodes"]]
    jobs = []
    for job in plan["jobs"]:
        item = {key: job[key] for key in ("id", "seat", "kind", "needs", "permissions")}
        item["instruction"] = instruction_text(job["instruction"])
        if "seat_instructions" in job:
            item["seat_instructions"] = instruction_text(job["seat_instructions"])
        if "acceptance" in job:
            item["acceptance_instructions"] = acceptance.instructions(job)
        for field in ("tool", "tool_sha256", "input_sha256", "input_file", "observed_file", "files", "paths",
                      "write_paths", "write_files", "new_paths", "timeout_seconds", "candidate", "check",
                      "acceptance", "acceptance_profile", "acceptance_protocol", "context", "native_profile", "credential_route", "direct", "graph_routes", "observer_input", "observer_trigger", "adaptive_gate", "merge", "fresh_action", "quorum", "request_gate", "request_payload", "max_requests"):
            if field in job:
                item[field] = job[field]
        if "native_session" in job:
            session = job["native_session"]
            item["native_session"] = {key: (dict(value, text=instruction_text(value["text"])) if key == "steer" else value)
                                      for key, value in session.items()}
        if job.get("observe_native_children"):
            item["observe_native_children"] = True
        if "managed_reply" in job:
            item["managed_reply"] = {key: value for key, value in job["managed_reply"].items() if full_text or key != "selection"}
        if "navigation" in job:
            item["navigation"] = job["navigation"]
        if full_text and "retrieval_query" in job:
            item["retrieval_query"] = instruction_text(job["retrieval_query"])
        if "native_skill" in job:
            item["native_skill"] = {k: v for k, v in job["native_skill"].items() if full_text or k != "content"}
        if "guidance" in job:
            item["guidance"] = shared_guidance.projection(job["guidance"])
            if full_text:
                for projected, frozen in zip(item["guidance"]["resources"], job["guidance"]["resources"]):
                    for file, actual in zip(projected["files"], frozen["files"]):
                        # The local operator explicitly selected these sources; preview
                        # the exact text before sending it to a native account.
                        file["text"] = actual["text"]
        if "mcp" in job:
            item["mcp"] = {key: job["mcp"][key] for key in ("tool", "input_sha256", "observed_file")}
        jobs.append(item)
    delegation_view = plan.get("delegation")
    if delegation_view and "question" in delegation_view and not full_text:
        delegation_view = dict(delegation_view, question={key: value for key, value in delegation_view["question"].items() if key != "text"})
    task_inputs = plan.get("task_inputs")
    if task_inputs is not None:
        task_inputs = dict(task_inputs, messages=[
            {**{key: value for key, value in item.items() if key != "text"},
             **({"text": instruction_text(item["text"])} if full_text else {})}
            for item in task_inputs["messages"]])
    task_recipients = {}
    if full_text and "task" in plan:
        owner = plan["task"]["agent"]
        task_recipients["task_recipients"] = [job["id"] for job in plan["jobs"] if tasks.receives_owner_context(job, owner)]
    return dict(commit=plan["commit"], project=plan["project"], workspace=plan["workspace"],
                limits={kind: plan[kind + "_slots"] for kind in ("run", "project", "workspace")},
                assignment=dict(id=assignment["id"], revision=assignment["revision"], title=display(assignment["title"]),
                                criteria=instruction_text(assignment["criteria"]), seats=seats),
                satisfaction=plan["satisfaction"], jobs=jobs, review="review" in plan,
                reviewer=plan.get("review", {}).get("reviewer"),
                **task_recipients,
                **{name: plan[name] for name in ("preservation", "exchange", "series", "task", "task_context", "task_memory", "occurrence") if name in plan},
                **({"task_decisions": [dict(id=entry["id"], version=entry["version"], commit=entry["commit"],
                                            **({key: instruction_text(entry[key]) for key in ("summary", "rationale")}
                                               if full_text else {}))
                                        for entry in plan["task_decisions"]]} if "task_decisions" in plan else {}),
                **({"work_contract": plan["work_contract"]} if "work_contract" in plan else {}),
                **({"retry_policy": plan["retry_policy"]} if "retry_policy" in plan else {}),
                **({"task_inputs": task_inputs} if task_inputs is not None else {}),
                **({"delegation": delegation_view} if delegation_view is not None else {}),
                **({"collective": graph.projection(team)} if "architecture" in team else {}))


def controls(state):
    return {
        "approved": ["start", "pause", "cancel"], "running": ["pause", "cancel", "recover"],
        "pausing": ["cancel", "recover"], "paused": ["resume", "retry", "cancel"],
        "cancelling": ["recover"], "interrupted": ["recover"], "failed": ["retry"],
        "blocked": ["retry"], "completed": ["retry"], "satisfied": ["retry"],
    }.get(state, [])


def inputs(details):
    return [{key: item[key] for key in ("job", "attempt", "candidate", "receipt", "patch", "mcp") if key in item}
            for item in details.get("inputs", [])]


def proof_view(proof):
    return {key: proof[key] for key in ("id", "input_manifest_sha256", "prompt_sha256")}


def session_options(details):
    options = details.get("acp_options")
    if not isinstance(options, dict):
        return {}
    return {"acp_options": {name: "matched" if options.get(name) == "matched" else "unknown"
                            for name in ("model", "thought_level")}}


def clean_event(event, proofs):
    details = event["details"]
    if event["kind"] == "native-child-observed":
        collector = diagnostics.NativeChildren
        safe = (isinstance(details.get("child_ref"), str) and re.fullmatch(r"[0-9a-f]{64}", details["child_ref"]) and
                details.get("operation") in collector.OPERATIONS and details.get("status") in collector.STATES)
        return {**event, "details": {key: details[key] for key in ("child_ref", "operation", "status", "coverage")}
                if safe and details.get("coverage") == "reported-only" else {}}
    if event["kind"] == "direct-stream":
        fields = {key: details[key] for key in ("call", "stage", "sequence", "provisional") if key in details}
        if details.get("stage") == "text" and isinstance(details.get("text"), str):
            fields["text"] = preview(details["text"], limit=512)["text"]
        return {**event, "details": fields}
    if event["kind"] == "attempt-progress":
        progress = diagnostics.safe_progress(details) or {}
        progress["advice"] = diagnostics.REASONS.get(progress.pop("reason", None))
        return {**event, "details": progress}
    visible = {key: details[key] for key in ("assignment", "assignment_revision", "seat", "active", "receipt",
                                             "candidate", "patch", "mcp", "action", "expected", "attempts", "requeued", "limit",
                                             "job", "affected_job", "handoff", "verdict", "jobs", "evidence_revision",
                                             "parent", "successor", "digest", "origin", "pending_admission", "policy_proposal", "merge", "observer_proposal", "automatic_policy")
               if key in details}
    if event["kind"] == "dependency-handoff":
        visible["inputs"] = inputs(details)
    proof = proofs.get(event.get("attempt"))
    if proof and event["kind"] == "attempt-dispatched":
        visible["context_proof"] = proof
    elif proof and event["kind"].startswith("attempt-") and details.get("context_proof") == proof["id"]:
        visible["context_proof"] = proof["id"]
    for key in ("reason", "harness", "version", "permission_profile", "protocol", "by", "note"):
        if key in details:
            visible[key] = display(details[key])
    for key in ("requested", "confirmed"):
        if key in details:
            visible[key] = settings(details[key])
    return {**event, "details": {**visible, **session_options(details)}}


def decode(row):
    return dict(json.loads(row["document"]), cursor=row["cursor"])


def attempt_proof(item, job, dispatch, finish, result, duplicates):
    if "context" not in job or duplicates.intersection(("attempt-dispatched", "attempt-" + item["state"])):
        return None
    identity = dict(run=item["run"], job=job["id"], attempt=item["id"])
    try:
        details = dispatch["details"]
        proof = details["context_proof"]
        expected = context.proof(item["run"], job, item["id"], proof["prompt_sha256"])
        if details.get("seat") != job["seat"] or any(dispatch.get(k) != v for k, v in identity.items()):
            return None
        if proof != expected:
            return None
        if item["state"] != "running" and (result.get("context_proof") != expected
                or any(finish.get(k) != v for k, v in identity.items())
                or finish["details"].get("context_proof") != expected["id"]):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return proof_view(expected)


def attempt_view(item, events, captured_at, job):
    result = json.loads(item["result"]) if item["result"] else {}
    origin = events.get("attempt-started", {})
    dispatch = events.get("attempt-dispatched", {})
    finish = events.get("attempt-" + item["state"], {}) if item["state"] != "running" else {}
    evidence = []
    for kind, field in (("receipt", "id"), ("candidate", "sha256"), ("patch", "id")):
        if kind in result and result[kind].get(field) == finish.get("details", {}).get(kind):
            evidence.append(dict(kind=kind, sha256=result[kind][field], event=finish["id"],
                                 bytes=result[kind].get("bytes"), disposition=result[kind].get("disposition")))
    execution = {**dispatch.get("details", {}), **result}
    handoff = events.get("dependency-handoff", {})
    proof = attempt_proof(item, job, dispatch, finish, result, events.get("duplicate_kinds", set()))
    nav = None
    if proof and "navigation" in job:
        from run_engine import navigation
        expected = navigation.receipt(job)
        delivery = result.get("navigation", {})
        if (dispatch["details"].get("navigation") == expected and isinstance(delivery, dict)
                and finish.get("details", {}).get("navigation") == digest(delivery)):
            nav = dict(expected, observed=delivery.get("observed") is True)
    return dict(id=item["id"], state=item["state"], started_at=origin.get("at"), dispatched_at=dispatch.get("at"),
                ended_at=finish.get("at"),
                started_event=origin.get("id"), dispatched_event=dispatch.get("id"), ended_event=finish.get("id"),
                reason=display(finish.get("details", {}).get("reason")),
                harness=display(execution.get("harness")), version=display(execution.get("version")),
                requested=settings(execution.get("requested")), confirmed=settings(execution.get("confirmed")),
                evidence=evidence, inputs=inputs(handoff.get("details", {})),
                **({"native_session": result["native_session"]} if "native_session" in result and item["state"] == "passed" else {}),
                **session_options(finish.get("details", {})),
                **({"navigation": nav} if nav else {}),
                **({"context_proof": proof} if proof else {}),
                **journal.attempt_metrics(item["state"], events, result, captured_at))


def capacity(db, run, plan):
    counts = db.execute("SELECT count(*),count(CASE WHEN e.project=? THEN 1 END),"
                        "count(CASE WHEN e.id=? THEN 1 END) FROM attempts a JOIN execution e ON a.run=e.id "
                        "WHERE a.state IN (?,?)", (plan["project"], run, *scheduler.ACTIVE)).fetchone()
    return {scope: dict(active=active, limit=plan[scope + "_slots"])
            for scope, active in zip(("workspace", "project", "run"), counts)}


def queues(jobs, plan, state, slots, launch_pending):
    specs = {job["id"]: job for job in plan["jobs"]}
    gates = [key for key in plan["satisfaction"] if jobs[key]["state"] in ("pending", "running")]
    unreconciled = [key for key, job in jobs.items() if job["state"] == "lease-unconfirmed"]
    occupied = {}
    for key, job in jobs.items():
        if job["state"] in scheduler.ACTIVE:
            occupied.setdefault(specs[key]["seat"], []).append(key)
    full_scopes = [scope for scope, slot in slots.items() if slot["active"] >= slot["limit"]]
    states = {key: job["state"] for key, job in jobs.items()}
    for key, item in jobs.items():
        if item["state"] != "pending":
            item["queue"] = None
            continue
        spec = specs[key]
        members = spec.get("quorum", {}).get("members", [])
        inputs = [job for job in spec["needs"] if job not in members and (states[job] not in trace.JOB_TERMINAL if "observer_trigger" in spec or "adaptive_gate" in spec else states[job] != "passed")]
        if members and sum(states[key] == "passed" for key in members) < spec["quorum"]["minimum"]:
            inputs.extend(key for key in members if states[key] in ("pending", "running"))
        seat = occupied.get(spec["seat"])
        if state != "running":
            reason = {"approved": "launch" if launch_pending else "approval-to-start"}.get(state, state)
            waiting = []
        elif unreconciled:
            reason, waiting = "recovery", unreconciled
        elif gates and key not in plan["satisfaction"]:
            reason, waiting = "satisfaction", gates
        elif inputs:
            reason, waiting = "dependencies", inputs
        elif seat:
            reason, waiting = "seat", seat
        elif quorum.parallel_wait(plan, states, key):
            reason, waiting = "quorum-capacity", quorum.parallel_wait(plan, states, key)
        elif contracts.group_parallel_wait(plan, states, key):
            reason, waiting = "subtree-capacity", [contracts.group_parallel_wait(plan, states, key)]
        elif full_scopes:
            reason, waiting = "capacity", full_scopes
        else:
            reason, waiting = "dispatch", []
        item["queue"] = dict(reason=reason, waiting_for=waiting)


def status_snapshot(db, project, workspace, run, after, limit):
    row = run_row(db, project, workspace, run)
    plan, state = json.loads(row["plan"]), row["state"]
    captured_at = journal.timestamp()
    activity, started, ended = journal.timing_events(db, run, state)
    jobs = {r["id"]: dict(state=r["state"], reason=display(r["reason"]), attempts=[]) for r in
            db.execute("SELECT id,state,reason FROM jobs WHERE run=? ORDER BY rowid", (run,))}
    specs = {item["id"]: item for item in plan["jobs"]}
    proofs = {}
    for item in db.execute("SELECT * FROM attempts WHERE run=? ORDER BY rowid", (run,)):
        attempt = attempt_view(item, activity.get(item["id"], {}), captured_at, specs[item["job"]])
        jobs[item["job"]]["attempts"].append(attempt)
        if "context_proof" in attempt:
            proofs[item["id"]] = attempt["context_proof"]
    lineage = plan.get("amendment", {})
    for key, origin in lineage.get("carried", {}).items():
        if jobs[key]["state"] == "passed" and not jobs[key]["attempts"]:
            jobs[key]["origin"] = origin
    successor = journal.superseded_by(db, run)
    revision = journal.revision(db, run)
    launch_pending = successor is None and journal.dispatch_intent(db, run, state, revision) is not None
    slots = capacity(db, run, plan)
    queues(jobs, plan, state, slots, launch_pending)
    if successor is None and not launch_pending:
        for key in quorum.owners(plan):
            spec = specs[key]
            if jobs[key]["state"] in scheduler.ACTIVE and len(jobs[key]["attempts"]) == 1:
                attempt = jobs[key]["attempts"][0]["id"]
                try:
                    pin = quorum.cancellation_request(db, run, key, attempt)
                    if pin:
                        jobs[key]["cancellation_pending"] = True
                    elif state == "running" and row["owner"] is not None:
                        quorum.cancel_active(project, db, run, plan, key)
                        jobs[key]["cancellable_slot"] = True
                except (ValueError, KeyError, TypeError, OSError):
                    pass
            if state not in ("approved", "paused", "running"):
                continue
            if jobs[key]["state"] == "pending" and not jobs[key]["attempts"] and (
                    "request_gate" not in spec or jobs[spec["request_gate"]]["state"] == "passed"):
                if "request_gate" in spec:
                    try:
                        if not quorum.request_decision(project, db, run, plan, spec)["selected"]:
                            continue
                    except (ValueError, KeyError, TypeError, OSError):
                        continue
                jobs[key]["withdrawable"] = True  # admission still revalidates the exact revision and claim
    events = []
    for item in db.execute("SELECT cursor,document FROM events WHERE run=? AND cursor>? ORDER BY cursor LIMIT ?",
                           (run, after, limit + 1)):
        event = decode(item)
        visible = clean_event(event, proofs)
        # Unlike the general metadata allowlist, these nested pins must be
        # reconstructed before display; never forward raw request payloads.
        if event["kind"] == "job-cancelled" and "quorum_withdrawal" in event["details"]:
            try:
                visible["details"]["quorum_withdrawal"] = quorum.withdrawal_proof(project, db, run, plan,
                                                                          specs[event["job"]], event)
            except (ValueError, KeyError, TypeError, OSError):
                pass
        if "slot_cancellation" in event["details"]:
            try:
                proof = (quorum.cancellation_proof if event["kind"] == "control-accepted"
                         else quorum.cancelled_attempt_proof)
                visible["details"]["slot_cancellation"] = proof(project, db, run, plan, specs[event["job"]], event)
            except (ValueError, KeyError, TypeError, OSError):
                pass
        spec = specs.get(event.get("job"), {})
        if event["kind"] in ("attempt-started", "job-skipped") and (
                "observer_trigger" in spec or "adaptive_gate" in spec):
            from run_engine import collective
            try:
                field = collective.conditional_field(spec)
                visible["details"][field] = collective.observer_proof(
                    db, run, spec, event["attempt"], project=project, plan=plan)
            except (ValueError, KeyError, TypeError, OSError):
                pass
        if event["kind"] == "attempt-passed" and spec and quorum.typed_reply(plan, spec):
            try:
                visible["details"]["typed_reply"] = quorum.response_proof(
                    project, db, run, plan, spec, event["attempt"])
            except (ValueError, KeyError, TypeError, OSError):
                pass
        events.append(visible)
    from run_engine import decisions
    task = tasks.run_view(db, run)
    task_problem = tasks.dispatch_problem(db, run, plan)
    available = [action for action in controls(state) if not task_problem or action not in recovery.DISPATCH]
    return dict(id=run, state=state, reason=display(row["reason"]) if "reason" in row.keys() else None,
                launch_pending=launch_pending,
                captured_at=captured_at, started_at=started, ended_at=ended,
                elapsed_ms=journal.elapsed(started, captured_at if state in ("running", "pausing", "cancelling") else ended),
                revision=revision, controls=[] if successor else available, plan=plan_view(plan), jobs=jobs,
                task=task, task_blocker=task_problem,
                decisions=decisions.project(db, run, plan, state, revision, jobs, task, task_problem,
                                            launch_pending, successor),
                parent=lineage.get("parent"), superseded_by=successor, capacity=slots,
                events=events[:limit], cursor=events[min(len(events), limit) - 1]["cursor"] if events else after,
                has_more=len(events) > limit)


def read_status(project, run, after=0, limit=100):
    workspace = journal.location(project)
    try:
        with journal.connection(workspace) as db:
            db.execute("BEGIN")
            result = status_snapshot(db, project, workspace, run, after, limit)
    except sqlite3.OperationalError as error:
        if "readonly" not in str(error):
            raise
        with journal.transaction(workspace) as db:
            result = status_snapshot(db, project, workspace, run, after, limit)
    try:
        result["recovery_blocker"] = display(registration.issue(workspace, run))
    except (OSError, ValueError, sqlite3.Error):
        result["recovery_blocker"] = "The account admission registry could not be read"
    return result


def apply_control(project, args, *, policy_proposal=None, observer_proposal=None):
    run, action = args["id"], args["action"]
    result = recovery.control(project, run, action, revision=args["revision"], job=args.get("job"), dispatch=False,
                              allow_attempt_progress=args.get("allow_attempt_progress", False),
                              **({"policy_proposal": policy_proposal} if policy_proposal is not None else {}),
                              **({"observer_proposal": observer_proposal} if observer_proposal is not None else {}))
    accepted = result["control"]
    if (action in recovery.DISPATCH and accepted["outcome"] == "accepted" and result["launch_pending"] and
            result["revision"] == accepted["event"]):
        run_launch.launch(project, run, accepted["event"])
    result = read_status(project, run)
    return dict(result, control=dict(accepted, reason=display(accepted.get("reason"))))


def receipt_fields(receipt):
    return {key: receipt[key] for key in ("id", "assignment", "plan_revision", "seat", "attempt", "revision",
                                          "tool", "input_sha256", "disposition")}


def review_view(report):
    handoff = report["handoff"]
    if "delivery" in handoff and handoff["delivery"]:
        candidate = handoff["delivery"]
        handoff["delivery"] = {key: candidate[key] for key in ("id", "base", "target", "commit", "sha256", "bytes")}
        # The combined patch has validated, project-relative paths. Keep them exact for the local export.
        handoff["delivery"]["paths"] = candidate["scope"]["outputs"]["changed"]
    handoff["assignment"]["criteria"] = display(handoff["assignment"]["criteria"])
    for criterion in handoff["criteria"]:
        criterion["requested"] = display(criterion["requested"])
    for job in handoff["jobs"].values():
        observation = job["observation"]
        if observation:
            receipt = observation.get("receipt")
            if observation.get("mcp"):
                job["observation"] = dict(receipt=receipt_fields(receipt), mcp=observation["mcp"],
                                          report={key: observation["report"][key] for key in ("sha256", "bytes")})
            elif receipt:
                job["observation"] = dict(receipt=receipt_fields(receipt))
            elif "patch" in observation:
                job["observation"] = dict(patch={key: observation["patch"][key] for key in ("id", "sha256", "bytes")})
            else:
                job["observation"] = dict(report={key: observation["report"][key] for key in ("sha256", "bytes")})
                if observation.get("acceptance_proof"):
                    job["observation"]["acceptance_proof"] = observation["acceptance_proof"]["id"]
            if observation.get("context_proof"):
                job["observation"]["context_proof"] = proof_view(observation["context_proof"])
            if observation.get("merge"):
                job["observation"]["merge"] = observation["merge"]
    handoff["issues"] = [display(issue) for issue in handoff["issues"]]
    if "amendment" in handoff:
        handoff["amendment"]["findings"] = findings_view(handoff["amendment"]["findings"])
        if "dispositions" in handoff["amendment"]:
            handoff["amendment"]["dispositions"] = dispositions_view(handoff["amendment"]["dispositions"])
    if report["verdict"]:
        for key in ("by", "note"):
            report["verdict"][key] = display(report["verdict"][key])
        if "dispositions" in report["verdict"]:
            report["verdict"]["dispositions"] = {key: display(value)
                                                  for key, value in report["verdict"]["dispositions"].items()}
    return report


def findings_view(findings):
    return [dict(item, note=preview(item["note"], limit=None)["text"], **(
        {"by": display(item["by"])} if "by" in item else {})) for item in findings]


def dispositions_view(dispositions):
    return {key: dict(value, by=display(value["by"]), note=display(value["note"]))
            for key, value in dispositions.items()}


def approval_changes_view(changes):
    def value_details(value):
        if value is None:
            return None
        content = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
        return preview(content, limit=4096)

    return [dict(item, previous=value_details(item["previous"]), proposed=value_details(item["proposed"]))
            for item in changes]


def amendment_view(result):
    for item in result["criteria"]:
        for side in ("previous", "proposed"):
            if item[side]:
                item[side]["requested"] = preview(item[side]["requested"], limit=None)["text"]
    for job in result["jobs"]:
        job["input_changes"] = approval_changes_view(job["input_changes"])
    return dict(result, findings=findings_view(result["findings"]),
                approval_changes=approval_changes_view(result["approval_changes"]),
                dispositions=dispositions_view(result["dispositions"]))


def evidence(project, args, *, raw_patch=False):
    run, kind, key = args["id"], args["kind"], args["sha256"]
    validate(HASH, key, "evidence digest")
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = run_row(db, project, workspace, run)
        plan = json.loads(row["plan"])
        if kind == "combined":
            if "attempt" in args or "path" in args:
                raise ValueError("Choose an exact combined candidate digest")
            if not review.closed_for_review(db, run, row):
                raise ValueError("Close the run before inspecting the combined candidate")
            with delivery.resolve(project, db, run, plan) as (candidate, patch, _):
                delivery.verify_seal(db, run, candidate)
                if key != candidate["id"]:
                    raise ValueError("The combined candidate digest changed")
                return dict(id=run, kind=kind, sha256=key, base=candidate["base"], target=candidate["target"],
                            patch_sha256=candidate["sha256"], bytes=len(patch), preview=preview(patch.decode("utf-8")))
        if kind == "committed":
            if "attempt" in args or not isinstance(args.get("path"), str):
                raise ValueError("Choose a committed review candidate by path and digest")
            entry = next((file for file in plan.get("review", {}).get("candidates", [])
                          if (file["path"], file["sha256"]) == (args["path"], key)), None)
            if entry is None:
                raise Missing("No approved committed candidate matches this reference")
            raw = review.candidate_bytes(project, entry)
            return dict(id=run, kind=kind, sha256=key, commit=plan["commit"], path=entry["path"], bytes=len(raw),
                        preview=preview(raw.decode("utf-8")))
        job_kind = {"candidate": "harness", "receipt": "tool", "patch": "edit"}
        if not isinstance(kind, str) or kind not in job_kind or "path" in args:
            raise ValueError("Choose a candidate report, tool receipt or patch receipt by attempt and digest")
        attempt = args.get("attempt")
        validate(KEY, attempt, "attempt ID")
        item = db.execute("SELECT * FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
        if item is None:
            origin = next((ref["run"] for ref in plan.get("amendment", {}).get("carried", {}).values()
                           if ref["attempt"] == attempt and ref["evidence"].get(kind) == key), None)
            if origin:
                run = origin
                row = run_row(db, project, workspace, run)
                plan = json.loads(row["plan"])
                item = db.execute("SELECT * FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
        if item is None or not item["result"]:
            raise Missing("No completed attempt matches this reference")
        observed = json.loads(item["result"]).get(kind)
        records, _, _ = journal.timing_events(db, run, row["state"])
        lifecycle = records.get(attempt, {})
        started = lifecycle.get("attempt-started", {})
        finished = lifecycle.get("attempt-" + item["state"], {})
        job = next(job for job in plan["jobs"] if job["id"] == item["job"])
        native_receipt = kind == "receipt" and "mcp" in job
        if (not isinstance(observed, dict) or observed.get("sha256" if kind == "candidate" else "id") != key or
                (job["kind"] != job_kind[kind] and not native_receipt) or
                (kind == "patch" and item["state"] != "passed") or
                started.get("job") != item["job"] or started["details"].get("seat") != job["seat"] or
                finished.get("job") != item["job"] or finished["details"].get(kind) != key):
            raise Missing("No recorded evidence matches this exact attempt and digest")
        binding = dict(id=run, job=job["id"], attempt=attempt, kind=kind, sha256=key, event=finished["id"])
        if kind == "candidate":
            raw = review.candidate_report_bytes(project, run, attempt, observed)
            return dict(binding, bytes=len(raw), preview=preview(raw.decode("utf-8")))
        if kind == "patch":
            root = scheduler.attempt_path(project, run, attempt)
            raw = edits.verify(project, root, plan, run, job, attempt, observed)
            if raw_patch:
                return raw
            return dict(binding, commit=observed["base"], owner=observed["owner"], bytes=len(raw),
                        patch_sha256=observed["sha256"], preview=preview(raw.decode("utf-8")))
        with database(project, read_only=True) as project_db:
            if native_receipt:
                recorded = json.loads(item["result"])
                if (finished["details"].get("mcp") != digest(recorded.get("mcp")) or
                        finished["details"].get("candidate") != recorded.get("candidate", {}).get("sha256")):
                    raise ValueError("The recorded native MCP evidence could not be verified")
                _, observation, issue = review.native_observation(project, project_db, plan, run, job, attempt,
                                                                  recorded, [], {})
            else:
                combined = None
                if job.get("candidate"):
                    result = json.loads(item["result"])
                    if (item["state"] not in ("passed", "failed") or
                            (item["state"] == "passed") != (observed.get("disposition") == "pass")):
                        raise ValueError("Candidate check evidence has no completed observation")
                    scheduler.verify_candidate_receipt_events(
                        db, run, dict(job=job["id"], attempt=attempt, receipt=observed,
                                      delivery=result.get("delivery")), state=item["state"])
                    with delivery.resolve(project, db, run, plan) as (combined, _, _):
                        if review.closed_for_review(db, run, row):
                            delivery.verify_seal(db, run, combined)
                    if finished["details"].get("delivery") != combined["id"]:
                        raise ValueError("The check observation references a different candidate")
                _, observation, issue = review.tool_observation(project, project_db, plan, run, job, attempt,
                                                                observed, [], {}, combined=combined)
        if issue or observation is None:
            raise ValueError("The recorded tool evidence could not be verified")
        output = observation["receipt"]
        if native_receipt:
            binding["mcp"] = native_mcp.public_evidence(observation["mcp"])
        return dict(binding, receipt=receipt_fields(output),
                    preview=preview(json.dumps(output["outputs"], ensure_ascii=False, indent=2)))


def perform(project, action, args, *, expected_identity=None):
    if project.resolve(strict=True) != project:
        raise ValueError("The selected project path now points to a different directory")
    if action in shared_guidance.REQUESTS:
        return shared_guidance.perform(project, action, args, expected_identity=expected_identity)
    if action in native_catalog.REQUESTS:
        return native_catalog.perform(project, action, args, expected_identity=expected_identity)
    if action in mcp_inventory.REQUESTS:
        return mcp_inventory.perform(project, action, args, expected_identity=expected_identity)
    shapes = {
        "integration-inventory": (("stamp", "approved"), ()),
        "integration-preflight": (("harness", "stamp", "approved"), ()),
        "navigation": ((), ()),
        "navigation-inspect": (("commit", "revision", "paths", "request", "approved"), ("project_scope",)),
        "integrations": ((), ()), "integration-version": (("harness", "stamp", "approved"), ()),
        "integration-capabilities": (("harness", "stamp", "approved"), ()),
        "integration-runtime": (("settings",), ("job_kind", "include_declarations")),
        "integration-credential": (("harness", "approved"), ()),
        "projects": ((), ("before", "limit")), "list": ((), ("assignment", "before", "limit")),
        "setup": ((), ("selections",)), "setup-apply": (("selections", "digest"), ()),
        "plan": (("assignment", "revision"), PLAN_OPTIONS),
        "approve": (("assignment", "revision", "digest"), PLAN_OPTIONS),
        "prepare-job": (("assignment", "revision", "job", "plan_id"), (*PLAN_OPTIONS, "digest", "selection")),
        "status": (("id",), ("after", "limit")), "control": (("id", "action", "revision"), ("job", "allow_attempt_progress")),
        "collective": (("id",), ("observer", "after", "through", "limit")),
        "candidate-compare": (("id", "alternatives"), ()),
        "candidate-ballot-input": (("id", "alternatives"), ("reverse",)),
        "delegation-registration": (("grant", "actor", "harness"), ()),
        "delegation-queue": ((), ("before", "limit")),
        "delegation-proposal": (("proposal",), ("approval",)),
        "delegation-revoke": (("grant",), ("approval",)),
        "delegation-evidence-list": (("proposal",), ()),
        "delegation-evidence-release": (("query",), ("approval",)),
        "managed-inbox": (("id",), ()),
        "managed-collect": (("id", "grant"), ("approval",)),
        "managed-cancel": (("id",), ("approval",)),
        "managed-child": (("id", "grant"), ("approval",)),
        "action-proposal": (("id", "kind", "options"), ()),
        "fresh-action": (("id", "options"), ()),
        "candidate-decision": (("id", "alternatives", "policy"), ("parent", "approval")),
        "candidate-decision-load": (("id", "decision"), ()),
        "candidate-history": (("id",), ()),
        "candidate-checkpoint": (("id", "action"), ("parent", "approval")),
        "candidate-fork-preview": (("id", "checkpoint"), ()),
        "candidate-merge": (("id", "checkpoints"), ("recheck", "rollback_from", "recovery_decision")),
        "policy-preview": (("id",), ()), "policy-apply": (("id", "digest"), ()),
        "observer-retry": (("id", "observer"), ("approval",)),
        "observer-cancel-slot": (("id", "observer", "job"), ("approval",)),
        "foundation": (("id",), ()), "context-map": (("id", "job"), ("query", "checkpoint", "candidate_checkpoint")),
        "memory": (("id", "job"), ("query", "checkpoint")),
        "report-retirement": (("id", "job"), ("approval",)),
        "memory-save": (("id", "job", "approval", "claims"), ("query",)),
        "memory-load": (("id", "job", "view_id"), ()),
        "memory-search": (("id", "job", "view_id", "query"), ("include_related",)),
        "memory-redact": (("id", "job", "approval", "artifact"), ()),
        "memory-remove": (("id", "job", "view_id"), ()),
        "memory-list": (("id", "job"), ("after", "limit")),
        "preservation-status": (("id", "job"), ()),
        "preservation-verify": (("id", "job", "checkpoint"), ()),
        "progress-receipt": (("id",), ("checkpoint",)),
        "trace-retain": (("id", "through"), ("after", "limit")),
        "trace-pages": (("id",), ()),
        "trace-load": (("id", "page"), ()),
        "trace-remove": (("id", "page"), ()),
        "trace-otlp": (("id",), ("after", "through", "limit")),
        "trace": (("id",), ("after", "through", "limit", "timezone", "utc_offset_minutes")),
        "review": (("id",), ()), "verdict": (("id", "handoff", "verdict", "by", "note"), ("jobs", "dispositions")),
        "amendment-preview": (("id", "handoff"), ("spec",)),
        "amendment-apply": (("id", "handoff", "digest"), ("spec",)),
        "export-handoff": (("id", "handoff"), ()), "export-patch": (("id", "handoff"), ()),
        "evidence": (("id", "kind", "sha256"), ("attempt", "path")),
    }
    required, optional = shapes[action]
    planner.known_fields(args, required, optional, "run request")
    if action in ("navigation", "navigation-inspect"):
        from run_engine import navigation
        return navigation.inventory(project) if action == "navigation" else navigation.inspect_ide(project, args)
    if action == "integrations":
        return integration.overview()
    if action == "integration-inventory":
        from run_engine import native_inventory
        return native_inventory.inspect(project, args["stamp"], args["approved"])
    if action == "integration-preflight":
        return integration.preflight(project, args["harness"], args["stamp"], args["approved"],
                                     expected_identity=expected_identity)
    if action == "integration-version":
        return integration.version_check(args["harness"], args["stamp"], args["approved"])
    if action == "integration-capabilities":
        return integration.capability_check(args["harness"], args["stamp"], args["approved"])
    if action == "integration-runtime":
        include = args.get("include_declarations", False)
        if type(include) is not bool:
            raise ValueError("Choose whether to include previously inspected model declarations.")
        result = integration.runtime_preview(args["settings"], args.get("job_kind", "harness"))
        if include and result["harness"] != "direct":
            result["model_declarations"] = native_catalog.model_candidates(project, result["harness"], expected_identity=expected_identity)
        return result
    if action == "integration-credential":
        return integration.credential_check(project, args["harness"], args["approved"], expected_identity=expected_identity)
    if action == "projects":
        return project_assignments(project, args)
    if action in ("setup", "setup-apply"):
        return project_setup(project, args, action == "setup-apply")
    if action == "list":
        return run_list(project, args)
    if action in ("plan", "approve"):
        return plan_inputs(project, args, action == "approve")
    if action == "prepare-job":
        return prepare_job(project, args)
    if action.startswith("delegation-"):
        from run_engine import delegation, evidence_exchange
        if expected_identity is not None and tuple(delegation.root_identity(project)["identity"]) != tuple(expected_identity):
            raise Conflict("The selected project identity changed")
        if action == "delegation-registration":
            from run_engine import delegation_mcp
            return delegation_mcp.registration_preview(project, **args)
        if action == "delegation-queue":
            return delegation.operator_queue(project, **args)
        if action == "delegation-proposal":
            result = delegation.preview(project, args["proposal"], approval=args.get("approval"))
            plan = result["plan"]
            result["plan"] = dict(plan_view(plan, full_text=True), review_checkpoint=review_checkpoint(plan))
            result["readiness"] = {key: readiness_text({k: v for k, v in info.items() if k != "executable"})
                                   for key, info in result["readiness"].items()}
            return result
        if action == "delegation-revoke":
            return delegation.revoke(project, args["grant"], approval=args.get("approval"),
                                     preview_only=args.get("approval") is None)
        if action == "delegation-evidence-list":
            return evidence_exchange.list_requests(project, args["proposal"])
        return evidence_exchange.preview(project, args["query"], approval=args.get("approval"))
    validate(HASH, args["id"], "run ID")
    if action == "managed-cancel":
        return recovery.managed_cancel(project, args["id"], approval=args.get("approval"))
    if action in ("managed-inbox", "managed-collect", "managed-child"):
        from run_engine import managed_requests
        if action == "managed-inbox":
            return managed_requests.inbox(project, args["id"])
        result = managed_requests.operator(project, args["id"], args["grant"], child=action == "managed-child", approval=args.get("approval"))
        if action == "managed-child":
            result["plan"] = plan_view(result["plan"], full_text=True)
            result["readiness"] = readiness_text(result["readiness"])
        elif "child" in result:
            child = result["child"]
            child["plan"] = plan_view(child["plan"], full_text=True)
            if "readiness" in child:
                child["readiness"] = readiness_text(child["readiness"])
        return result
    if action == "action-proposal":
        from run_engine import actions
        return actions.prepare(project, args["id"], args["kind"], args["options"])
    if action == "fresh-action":
        from run_engine import fresh_actions
        return fresh_actions.propose(project, args["id"], args["options"])
    if action == "collective":
        from run_engine import collective
        return collective.inspect(project, args["id"], observer=args.get("observer"), after=args.get("after", 0),
                                  through=args.get("through"), limit=args.get("limit", 50))
    if action in ("candidate-compare", "candidate-ballot-input"):
        from run_engine import ballots, collective
        if not isinstance(args["alternatives"], list):
            raise ValueError("Candidate alternatives must be a list")
        pool = [args["id"], *args["alternatives"]]
        if action == "candidate-ballot-input":
            reverse = args.get("reverse", False)
            if type(reverse) is not bool:
                raise ValueError("Choose normal or reversed candidate order")
            return ballots.prepare(project, pool, reverse=reverse)
        return collective.compare(project, pool)
    if action in ("candidate-history", "candidate-checkpoint", "candidate-fork-preview", "candidate-merge"):
        from run_engine import candidate_lifecycle as lifecycle
        if action == "candidate-history":
            return lifecycle.history(project, args["id"])
        if action == "candidate-fork-preview":
            return lifecycle.fork_preview(project, args["id"], args["checkpoint"])
        if action == "candidate-merge":
            pool = args["checkpoints"]
            rollback = args.get("rollback_from")
            if (rollback != args["id"] if rollback is not None else
                    not isinstance(pool, list) or not pool or not isinstance(pool[0], dict) or pool[0].get("run") != args["id"]):
                raise ValueError("The selected run must be the recovery origin or first checkpoint")
            return lifecycle.merge_preview(project, pool, recheck=args.get("recheck", False), rollback_from=rollback,
                                           recovery_decision=args.get("recovery_decision"))
        if "approval" in args:
            return lifecycle.save(project, args["id"], args["action"], parent=args.get("parent"), approval=args["approval"])
        return lifecycle.preview(project, args["id"], args["action"], parent=args.get("parent"))
    if action in ("candidate-decision", "candidate-decision-load"):
        from run_engine import selection
        if action == "candidate-decision-load":
            return selection.load(project, args["id"], args["decision"])
        if not isinstance(args["alternatives"], list):
            raise ValueError("Candidate alternatives must be a list")
        pool = [args["id"], *args["alternatives"]]
        if "approval" in args:
            return selection.save(project, pool, args["policy"], approval=args["approval"], parent=args.get("parent"))
        return selection.preview(project, pool, args["policy"], parent=args.get("parent"))
    if action == "observer-cancel-slot":
        from run_engine import collective
        proposed = collective.cancel_proposal(project, args["id"], args["observer"], args["job"])
        if "approval" not in args:
            return proposed
        if args["approval"] != proposed["id"]:
            raise ValueError("Observer cancellation proposal changed")
        return apply_control(project, dict(id=args["id"], action="cancel-slot", job=args["job"],
                                           revision=proposed["action"]["revision"]), observer_proposal=proposed)
    if action == "observer-retry":
        from run_engine import collective
        if "approval" not in args:
            return collective.retry_proposal(project, args["id"], args["observer"])
        proposed = collective.retry_admission(project, args["id"], args["observer"], args["approval"])
        request = proposed["action"]
        return apply_control(project, dict(id=args["id"], action="retry", job=request["job"], revision=request["revision"]),
                             policy_proposal=proposed["policy_proposal"], observer_proposal=proposed)
    if action in ("policy-preview", "policy-apply"):
        from run_engine import policy
        if action == "policy-preview":
            return policy.inspect(project, args["id"])
        admitted = policy.admission(project, args["id"], args["digest"])
        return apply_control(project, dict(id=args["id"], action="retry", job=admitted["job"], revision=admitted["revision"]),
                             policy_proposal=args["digest"])
    if action == "status":
        return read_status(project, args["id"], *window(args, max_size=500))
    if action == "report-retirement":
        from run_engine import report_archive
        return report_archive.retire(project, args["id"], args["job"], approval=args.get("approval"))
    if action in ("memory", "memory-save", "memory-load", "memory-remove", "memory-redact", "memory-search", "memory-list"):
        from run_engine import memory
        if action == "memory":
            return memory.inspect(project, args["id"], args["job"], query=args.get("query"), checkpoint=args.get("checkpoint"))
        if action == "memory-list":
            return memory.catalog(project, args["id"], args["job"], after=args.get("after"), limit=args.get("limit", 20))
        if action == "memory-save":
            return memory.save(project, args["id"], args["job"], approval=args["approval"], claims=args["claims"], query=args.get("query"))
        if action == "memory-search":
            return memory.search(project, args["id"], args["job"], args["view_id"], args["query"],
                                 include_related=args.get("include_related", False))
        if action == "memory-redact":
            return memory.redact(project, args["id"], args["job"], approval=args["approval"], artifact=args["artifact"])
        if action == "memory-load":
            return memory.load(project, args["id"], args["job"], args["view_id"])
        return memory.remove(project, args["id"], args["job"], args["view_id"])
    if action in ("foundation", "context-map"):
        from run_engine import foundation

        if "candidate_checkpoint" in args:
            from run_engine import repository_map
            if "checkpoint" in args:
                raise ValueError("Choose one candidate or committed-source checkpoint")
            return repository_map.reviewed_candidate(project, args["id"], args["job"], args["candidate_checkpoint"],
                                                     query=args.get("query"))
        return foundation.read(project, args["id"]) if action == "foundation" else foundation.scoped(
            project, args["id"], args["job"], query=args.get("query"), checkpoint=args.get("checkpoint"))
    if action == "preservation-status":
        from run_engine import memory
        return memory.preservation_status(project, args["id"], args["job"])
    if action == "preservation-verify":
        from run_engine import memory
        return memory.verify_preservation(project, args["id"], args["job"], args["checkpoint"])
    if action == "progress-receipt":
        return review.progress_receipt(project, args["id"], expected=args.get("checkpoint"))
    if action in ("trace-retain", "trace-pages", "trace-load", "trace-remove"):
        from run_engine import trace_archive
        if action == "trace-retain":
            return trace_archive.retain(project, args["id"], args["through"], after=args.get("after", 0),
                                        limit=args.get("limit", 50))
        if action == "trace-load" and args["page"] is None:
            raise ValueError("Choose one retained trace page")
        return trace_archive.access(project, args["id"], args.get("page"), remove=action == "trace-remove")
    if action == "trace-otlp":
        from run_engine import trace
        return trace.otlp(project, args["id"], after=args.get("after", 0), through=args.get("through"),
                          limit=args.get("limit", 50))
    if action == "trace":
        from run_engine import trace

        return trace.read(project, args["id"], after=args.get("after", 0), through=args.get("through"),
                          limit=args.get("limit", 50), timezone_name=args.get("timezone", "UTC"),
                          utc_offset_minutes=args.get("utc_offset_minutes"))
    if action == "control":
        return apply_control(project, args)
    if action == "review":
        return review_view(review.inspect(project, args["id"]))
    if action in ("amendment-preview", "amendment-apply"):
        return amendment_view(amendment.perform(project, args["id"], handoff=args["handoff"],
                                                spec=args.get("spec"), approval=args.get("digest")))
    if action == "verdict":
        jobs = planner.keys(args.get("jobs", []), "returned job ID")
        return review_view(review.decide(project, args["id"], handoff=args["handoff"], verdict=args["verdict"],
                                         by=args["by"], note=args["note"], jobs=jobs,
                                         dispositions=args.get("dispositions")))
    if action == "export-handoff":
        artifact = review.inspect(project, args["id"], export_handoff=args["handoff"])
        return dict(summary=artifact.decode("utf-8"))
    if action == "export-patch":
        artifact = review.inspect(project, args["id"], export_patch=args["handoff"])
        return dict(patch=artifact.decode("utf-8"))
    return evidence(project, args)
