"""Headless paired, no-paid local-check trials over already approved plans.

The ordinary scheduler remains the only executor. This deliberately limited
fixture route does not launch any native harness or user-supplied check code.
"""

import json
import platform
import sys

from team_builder.app import read_document
from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, foundation, journal, planner, review, scheduler, source, trace

VERSION = 1
EXTENDED_VERSION = 2
HARNESS_VERSION = 3
MAX_PAIRS = 8


def project_path(root, relative):
    source.safe_path(relative)
    path = root / relative
    if path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("Trials need distinct existing non-redirected project directories")
    return path


def pin(path, run, evaluator_id, *, current=True, extended=False):
    """Pin a previously approved built-in local evaluator; no execution.

    Retained research manifests may inspect the exact approved plan after the
    working assignment changes. New execution must revalidate current inputs.
    """
    validate(HASH, run, "trial run ID")
    validate(KEY, evaluator_id, "evaluator job ID")
    identity = path.stat()
    workspace = journal.location(path)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, path, workspace, run)
        plan = json.loads(row["plan"])
        scheduler.require_trial_plan(plan, strict=extended)
        evaluator = next((job for job in plan["jobs"] if job["id"] == evaluator_id), None)
        if evaluator is None:
            raise ValueError("The approved evaluator is missing")
        approvals = list(journal.matching_events(db, run, kind="plan-approved"))
        if len(approvals) != 1:
            raise ValueError("The trial plan approval is missing or ambiguous")
        approval = approvals[0]["id"]
    with database(path, read_only=True) as db:
        if current:
            if source.head(path) != plan["commit"]:
                raise ValueError("The trial source revision changed")
            scheduler.current_inputs(path, plan, db)
        if extended:
            from team_builder import configurations
            configurations.require_lineage(db, plan)
    evaluator_pin = dict(tool=evaluator["tool"], tool_sha256=evaluator["tool_sha256"],
                         input_sha256=evaluator["input_sha256"], input_file=evaluator["input_file"],
                         observed_file=evaluator.get("observed_file"))
    result = dict(run=run, evaluator=evaluator_id, evaluator_pin=evaluator_pin, revision=plan["commit"],
                  initial_approval=approval, work_contract=plan["work_contract"],
                  project_identity=[identity.st_dev, identity.st_ino], route="local-catalog", native_usage="not-applicable")
    if extended:
        result.update(configuration_lineage=plan.get("configuration_lineage"),
                      runtime=dict(run_slots=plan["run_slots"], project_slots=plan["project_slots"],
                                   workspace_slots=plan["workspace_slots"]),
                      job_spec_sha256=digest(plan["jobs"]))
    return result


def harness_pin(path, run):
    """Bind the exact authorized fixture and recipient. Exclude raw prompts and source bytes."""
    from . import tasks
    workspace = journal.location(path)
    if workspace != path:
        raise ValueError("Harness comparisons require an isolated fixture workspace per cell")
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        plan = json.loads(journal.get_run(db,path,workspace,run)["plan"])
        if digest(plan) != run:
            raise ValueError("The retained trial plan no longer matches its approval")
        task = tasks.run_view(db,run)
        if not task:
            raise ValueError("This evidence predates task and owner pins")
        actor = task["approval"]
        seats = db.execute("SELECT seat,agent,role_version FROM run_agents WHERE run=? ORDER BY seat",(run,))
        roles = [tuple(row) for row in seats]
        if not roles or actor["agent_id"] not in {r[1] for r in roles}:
            raise ValueError("The fixture owner binding is missing")
        task_inputs = plan.get("task_inputs",{})
        return dict(task=digest(actor),owner=actor["agent_id"],generation=actor["generation"],
                    assignment=digest(plan["assignment"]),roles=digest(roles),
                    instruction_sha256=digest([j["instruction"] for j in plan["jobs"]]),
                    tools=digest([[j["tool"],j["tool_sha256"],j["input_sha256"]] for j in plan["jobs"]]),
                    permissions=digest([j["permissions"] for j in plan["jobs"]]),
                    protected_evaluator="pinned-built-in-only",
                    steering_revision=task_inputs.get("revision",0),queue_revision=0,timing="before-initial-start",
                    messages=digest(task_inputs),context=digest(plan.get("task_context")),cache="no-inference",
                    transitions=["initial-start","settle"],seed_support="deterministic-no-model",
                    usage="local-only",limits=digest(plan["work_contract"]))


def fresh_harness(db, run):
    from . import tasks, task_inbox
    link = tasks.linked(db,run)
    if not link:
        raise ValueError("Trial requires a pinned task")
    row = tasks.read(db,link["project"],link["task"])
    if (row["state"]!="active" or row["generation"] != 1 or row["active_run"]!=run or
            db.execute("SELECT count(*) FROM task_runs WHERE project=? AND task=?",
                       (row["project"],row["id"])).fetchone()[0]!=1 or
            task_inbox.revisions(db,row)["queue_revision"] or
            tasks.dispatch_problem(db,run)):
        raise ValueError("The initial fixture owner, context or message queue changed")


def freeze(root, spec):
    planner.known_fields(spec, ("version", "pairs", "max_activations"), (), "trial specification")
    if type(spec["version"]) is not int or spec["version"] not in (VERSION, EXTENDED_VERSION, HARNESS_VERSION):
        raise ValueError("Unsupported trial version")
    extended = spec["version"] >= EXTENDED_VERSION
    pairs = spec["pairs"]
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_PAIRS:
        raise ValueError("Provide one to eight paired fixtures")
    seen_projects, seen_runs, repeats = set(), set(), set()
    seen_paths = []
    rows = []
    for pair in pairs:
        planner.known_fields(pair, ("repeat", "baseline", "treatment"), (), "paired trial")
        repeat = pair["repeat"]
        validate(KEY, repeat, "repeat identity")
        if repeat in repeats:
            raise ValueError("Repeat identities must be unique")
        repeats.add(repeat)
        current = []
        for variant in ("baseline", "treatment"):
            item = pair[variant]
            planner.known_fields(item, ("project", "run", "evaluator"), (), "trial variant")
            path = project_path(root, item["project"])
            identity = path.stat()
            project_identity = (identity.st_dev, identity.st_ino)
            validate(HASH, item["run"], "trial run ID")
            validate(KEY, item["evaluator"], "evaluator job ID")
            if (project_identity in seen_projects or item["run"] in seen_runs or
                    any(path in other.parents or other in path.parents for other in seen_paths)):
                raise ValueError("A repeat requires a distinct project and approved run, not a retry")
            seen_projects.add(project_identity)
            seen_paths.append(path)
            seen_runs.add(item["run"])
            entry = dict(repeat=repeat, variant=variant, project=item["project"],
                         **pin(path, item["run"], item["evaluator"], extended=extended))
            if spec["version"] == HARNESS_VERSION:
                entry["harness"] = harness_pin(path, item["run"])
                entry["cell"] = digest([repeat,variant,entry["run"],entry["harness"]])
            current.append(entry)
        if (current[0]["revision"] != current[1]["revision"] or
                current[0]["evaluator_pin"] != current[1]["evaluator_pin"] or
                current[0]["work_contract"]["goal_sha256"] != current[1]["work_contract"]["goal_sha256"]):
            raise ValueError("Paired fixtures must pin the same source, goal and evaluator")
        rows.extend(current)
    claimed = sum(row["work_contract"]["max_activations"] for row in rows)
    maximum = spec["max_activations"]
    if type(maximum) is not int or not claimed <= maximum <= MAX_PAIRS * 2 * contracts.MAX_ACTIVATIONS:
        raise ValueError("Trial activation budget does not cover the approved plans")
    environment = dict(system=platform.system(), python=list(sys.version_info[:3]))
    if spec["version"] == HARNESS_VERSION:
        import sqlite3
        from pathlib import Path
        environment.update(sqlite=sqlite3.sqlite_version, engine=digest({
            module.name: digest(module.read_bytes().hex())
            for module in sorted(Path(__file__).parent.glob("*.py"))
        }))
    if extended:
        environment.update(machine=platform.machine(), python_implementation=sys.implementation.name,
                           git=source.git(root, "--version").decode("utf-8").strip())
    return dict(version=spec["version"], analysis_unit="paired-fixture-repeat", data="user-selected-local-no-paid-fixture",
                environment=environment,
                max_activations=maximum, reserved_activations=claimed, variants=rows,
                applicable_mechanism_criteria=["journal-claim-bound", "verified-local-evaluator", "retained-journal-coverage",
                                               "required-job-claims", *(["other-required-jobs-settled"] if extended else [])],
                native_qualification="not-applicable", comparison="descriptive-fixture-only",
                **({"execution_policy": "built-in-local-checks-only; sequential-pairs; no-native-or-retry",
                    "seed": None, "repeat_policy": "distinct-project-and-approved-run"} if extended else {}))


def observation(path, item, *, extended=False):
    evidence = foundation.read(path, item["run"])
    task, receipt_ref, issue = "unknown", None, None
    workspace = journal.location(path)
    with journal.connection(workspace) as db, database(path, read_only=True) as project_db:
        db.execute("BEGIN")
        row = journal.get_run(db, path, workspace, item["run"])
        plan = json.loads(row["plan"])
        job = next(job for job in plan["jobs"] if job["id"] == item["evaluator"])
        attempt, _, _ = journal.job_attempt(db, item["run"], plan, job)
        if attempt and attempt["state"] in ("passed", "failed"):
            try:
                result = json.loads(attempt["result"])
                evaluator_state = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (item["run"], job["id"])).fetchone()[0]
                if evaluator_state != attempt["state"]:
                    raise ValueError("Evaluator state changed")
                _, observed, issue = review.tool_observation(path, project_db, plan, item["run"], job,
                                                              attempt["id"], result.get("receipt"), [], {})
                if issue is None:
                    receipt = observed["receipt"]
                    if (receipt["disposition"] == "pass") != (attempt["state"] == "passed"):
                        raise ValueError("Evaluator disposition changed")
                    foundation.verify_origin(db, item["run"], job, dict(result, attempt=attempt["id"]),
                                             state=attempt["state"])
                    task, receipt_ref = receipt["disposition"], receipt["id"]
            except (OSError, ValueError, KeyError, TypeError, UnicodeError):
                issue = "invalid evaluator provenance"
        # Decode the same journal snapshot, using the existing event contract;
        # never export an arbitrary value injected into a trial tag.
        starts, settlement = [], None
        records, complete = trace.trace_window(db, item["run"], evidence["through"])
        jobs = {j["id"] for j in plan["jobs"]}
        for raw in records:
            event = trace.decode(raw, item["run"], jobs)
            if event is None:
                complete = False
                continue
            if event["kind"] == "run-started":
                starts.append(event)
            if event["id"] == evidence["revision"]:
                settlement = event
        initial_dispatch = None
        if (complete and len(starts) == 1 and settlement and settlement["kind"] == "run-" + evidence["state"] and
                evidence["state"] in ("completed", "failed", "blocked", "satisfied", "cancelled", "paused", "interrupted")):
            try:
                tag = starts[0]["details"].get("trial_dispatch")
                validate(HASH, tag, "trial dispatch")
                initial_dispatch = dict(start=starts[0]["id"], trial=tag)
            except ValueError:
                pass
        required_states = dict(db.execute("SELECT id,state FROM jobs WHERE run=?", (item["run"],))) if extended else {}
        if evidence["through"] != (db.execute("SELECT max(cursor) FROM events WHERE run=?", (item["run"],)).fetchone()[0] or 0):
            raise ValueError("The trial journal changed during inspection")
    reserve = evidence["reservation"]
    contract = item["work_contract"]
    cap_ok = (evidence.get("claim_replay") == "pass" and reserve["remaining"] >= 0 and reserve["remaining"] >= reserve["protected_unstarted"] + reserve.get("protected_verification", 0) +
              reserve.get("protected_managed_children", 0) and
              all(value <= contract["max_attempts_per_job"] for value in reserve["by_job"].values()))
    terminal = evidence["state"] in ("completed", "failed")
    criteria = {"journal-claim-bound": "pass" if cap_ok else "fail",
                "verified-local-evaluator": "fail" if issue else "pass" if receipt_ref else "unknown",
                "retained-journal-coverage": "pass" if evidence["coverage"] == "complete" else "unknown",
                "required-job-claims": "pass" if all(reserve["by_job"].get(key, 0) for key in contract["required_jobs"]) else "unknown"}
    if extended:
        criteria["other-required-jobs-settled"] = ("pass" if all(required_states.get(key) == "passed" for key in contract["required_jobs"] if key != item["evaluator"]) else "unknown")
    mechanism = ("fail" if "fail" in criteria.values() else "pass" if terminal and evidence["outstanding"] == 0
                 and all(value == "pass" for value in criteria.values()) else "unknown")
    result = dict(repeat=item["repeat"], variant=item["variant"], run=item["run"], state=evidence["state"],
                task_outcome=task, mechanism_outcome=mechanism, mechanism_criteria=criteria,
                evaluator_receipt=receipt_ref, checkpoint=evidence["checkpoint"], issue=issue,
                claimed=evidence["claimed"], outstanding=evidence["outstanding"], usage=evidence["usage"],
                admission_time=evidence["admission_time"], resource_observation=evidence["resource_observation"],
                initial_dispatch=initial_dispatch, run_revision=evidence["revision"])
    if extended:
        # A failed criterion identifies a violated invariant. Never infer the
        # originating fault from the last event or a successful task receipt.
        failed = sorted(key for key, state in criteria.items() if state == "fail")
        unresolved = sorted(key for key, state in criteria.items() if state == "unknown")
        result["mechanism_evidence"] = dict(
            failed=failed, unknown=unresolved, cause="none" if mechanism == "pass" else "unknown",
            checkpoint=evidence["checkpoint"], through=evidence["through"],
            settlement=settlement["id"] if complete and settlement and
            settlement["kind"] == "run-" + evidence["state"] else None)
        attempts = evidence["attempts"]
        complete = evidence["coverage"] == "complete" and terminal and evidence["outstanding"] == 0
        durations = [attempt["elapsed_ms"] for attempt in attempts]
        result.update(coverage=evidence["coverage"], through=evidence["through"],
                      participation=evidence["participation"],
                      reservation=reserve, claim_duration_ms=sum(durations) if complete and
                      all(value is not None for value in durations) else None,
                      claim_duration_basis="sum-of-claim-durations-not-wall-time",
                      attempt_refs=[dict(id=a["id"], state=a["state"], last_event=a["last_event"]) for a in attempts],
                      failure_class=("evaluator-invalid" if issue else "task-failed" if task == "fail" else
                                     "mechanism-failed" if mechanism == "fail" else
                                     "incomplete-or-unknown" if task == "unknown" or mechanism == "unknown" else "none"))
    return result


def dispatch_key(manifest, ordinal, run):
    return digest(dict(manifest=manifest, ordinal=ordinal, run=run))


def dispatch_status(manifest, ordinal, row, receipt, requested):
    if not requested or not receipt:
        return "not-dispatched-by-experiment"
    if receipt["status"] != "scheduler-returned":
        return receipt["status"]
    if not all(field in receipt for field in ("trial", "start", "settlement")):
        return "legacy-unbound-dispatch"
    if (receipt["trial"] != dispatch_key(manifest, ordinal, row["run"]) or
            row["initial_dispatch"] != dict(start=receipt["start"], trial=receipt["trial"]) or
            row["run_revision"] != receipt["settlement"]):
        return "dispatch-evidence-changed"
    return "verified-initial-dispatch"


def inspect(root, spec, *, approval=None, record=False, expected=None):
    manifest = freeze(root, spec)
    key = digest(manifest)
    if expected is not None:
        validate(HASH, expected, "retained trial manifest")
        if not record or approval is not None or expected != key:
            raise ValueError("The retained trial manifest changed or record mode was not selected")
    launches = []
    if approval is not None:
        validate(HASH, approval, "trial manifest approval")
        if approval != key:
            raise ValueError("The trial manifest changed; preview before executing")
        # All variants must be fresh before any dispatch. Later claims are still
        # validated by the ordinary scheduler against their initial approval.
        for item in manifest["variants"]:
            path = project_path(root, item["project"])
            with journal.connection(journal.location(path)) as db:
                db.execute("BEGIN")
                row = journal.get_run(db, path, journal.location(path), item["run"])
                scheduler.fresh_trial(db, item["run"], row, item["initial_approval"])
                if "harness" in item:
                    fresh_harness(db,item["run"])
        for ordinal, item in enumerate(manifest["variants"]):
            path = project_path(root, item["project"])
            current = path.stat()
            if [current.st_dev, current.st_ino] != item["project_identity"]:
                raise ValueError("Trial project identity changed before dispatch")
            # Retain every result; a failed/cancelled task is not silently removed.
            try:
                binding = scheduler.execute_initial_trial(path, item["run"], expected=item["initial_approval"],
                                                          trial=dispatch_key(key, ordinal, item["run"]),
                                                          **({"harness_trial": True} if "harness" in item else {}))
                launches.append(dict(run=item["run"], status="scheduler-returned", **binding))
            except (ValueError, OSError):
                # The ordinary journal remains canonical; the record below will
                # identify unstarted/interrupted runs rather than fabricate a result.
                launches.append(dict(run=item["run"], status="dispatch-refused-or-failed"))
                break
            if foundation.read(path, item["run"])["state"] == "cancelled":
                break
    result = dict(id=key, manifest=manifest, execution_requested=approval is not None, launches=launches)
    if approval is not None or record:
        rows = [observation(project_path(root, item["project"]), item, extended=manifest["version"] >= EXTENDED_VERSION)
                for item in manifest["variants"]]
        if manifest["version"] == HARNESS_VERSION:
            for item,row in zip(manifest["variants"], rows):
                row.update(cell=item["cell"], observation="replay" if approval is None else "fresh",
                           isolation="dedicated-workspace", provider_cache="not-applicable")
        result.update(rows=rows, count=len(rows),
                      task_pass=sum(row["task_outcome"] == "pass" for row in rows),
                      mechanism_pass=sum(row["mechanism_outcome"] == "pass" for row in rows),
                      interpretation="No model comparison or native qualification; replay does not run work",
                      manifest_revalidated=expected is not None)
        if approval is not None:
            by_run = {receipt["run"]: receipt for receipt in launches}
            attributed = [row for ordinal, row in enumerate(rows) if dispatch_status(
                key, ordinal, row, by_run.get(row["run"]), True) == "verified-initial-dispatch"]
            result.update(attributed_count=len(attributed),
                          attributed_task_pass=sum(row["task_outcome"] == "pass" for row in attributed),
                          attributed_mechanism_pass=sum(row["mechanism_outcome"] == "pass" for row in attributed))
    return result


def configure(parser, _command):
    parser.add_argument("--file", required=True, help="versioned paired local-check trial JSON or -")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--approve", help="execute fresh approved local plans for this exact manifest digest")
    action.add_argument("--record", action="store_true", help="read the retained comparison without execution")
    parser.add_argument("--expect-manifest", help="require this exact retained trial manifest in record mode")


def execute(args, project):
    result = inspect(project, read_document(args.file, limit=64 * 1024), approval=args.approve, record=args.record, expected=args.expect_manifest)
    print(json.dumps(result, indent=2))
    return 0
