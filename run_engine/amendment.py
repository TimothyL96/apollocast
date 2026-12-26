"""Preview and approve one successor to an exact reviewed run."""

import json

from team_builder import plan_drafts
from team_builder.app import read_document
from team_builder.store import Conflict, database
from tool_catalog.checks import HASH, digest, validate
from . import contracts, delivery, edits, journal, planner, preparation, recovery, registration, review, scheduler


MAX_AMENDMENTS = 3


def old_findings(db, run, plan, historical):
    """Keep open issues and preserve the history of explicit dispositions."""
    handoff = historical["handoff"]
    dispositions = review.finding_dispositions(db, run, plan)
    resolved = handoff.get("amendment", {}).get("resolutions", {}).keys() - dispositions.keys()
    findings = {item["id"]: item for item in plan.get("amendment", {}).get("findings", [])
                if item["id"] not in resolved}
    for row in db.execute("SELECT id,document FROM events WHERE run=? ORDER BY cursor DESC", (run,)):
        event = json.loads(row["document"])
        if event["kind"] != "review-verdict":
            continue
        verdict = event["details"]
        if verdict["verdict"] == "approved":
            break
        finding = dict(kind="reviewer", run=run, handoff=verdict["handoff"], event=row["id"],
                       by=verdict["by"], note=verdict["note"], jobs=verdict["jobs"])
        key = digest(finding)
        findings[key] = dict(id=key, **finding)
    previous_issues = {item["note"] for item in findings.values() if item["kind"] == "verification"}
    subjects = verified_subjects(plan, handoff)
    for issue in handoff["issues"]:
        if issue in previous_issues or issue.endswith(": returned job needs a fresh verified successful attempt"):
            continue
        finding = dict(kind="verification", run=run, handoff=historical["handoff_id"], note=issue, jobs=[])
        if issue in subjects:
            finding["subject"] = subjects[issue]
        key = digest(finding)
        findings[key] = dict(id=key, **finding)
    return sorted(findings.values(), key=lambda item: (item["kind"], item["run"], item["id"])), dispositions


def verified_subjects(plan, handoff):
    """Recognize verifier issues with an exact subject that later evidence can resolve."""
    subjects = {}
    for job in plan["jobs"]:
        key = job["id"]
        observed = handoff["jobs"][key]
        subject = dict(kind="job", key=key, input_sha256=digest(job))
        if observed["state"] != "passed":
            subjects[f"{key}: job {observed['state']}"] = subject
        if not observed["attempt"]:
            subjects[f"{key}: missing attempt"] = subject
        receipt = (observed["observation"] or {}).get("receipt")
        if receipt and receipt["disposition"] == "fail":
            label = "/".join(receipt[field] for field in ("seat", "tool", "attempt"))
            subjects["failed " + label] = subject
    for criterion in handoff["criteria"]:
        if criterion["state"] in ("unverified", "failed"):
            key = criterion["id"]
            inputs = {field: value for field, value in criterion.items() if field != "state"}
            subjects[f"{key}: criterion {criterion['state']}"] = dict(kind="criterion", key=key,
                                                                       input_sha256=digest(inputs))
    return subjects


def verified_edit_scope(project, db, plan, row, job, output):
    """Verify the individual scope even when the combined tree could not be integrated."""
    origin, attempt = row["run"], row["id"]
    try:
        finished, = journal.matching_events(db, origin, attempt=attempt, kind="attempt-passed")
        patch, scope = output["patch"], output["scope"]
        if finished["job"] != job["id"] or finished["details"]["scope"] != scope["id"]:
            return False
        raw = edits.verify(project, scheduler.attempt_path(project, origin, attempt), plan, origin, job, attempt, patch)
        with delivery.repository(project, plan["commit"]) as root:
            return delivery.edit_scope(root, plan, origin, job, attempt, raw, patch) == scope
    except (OSError, ValueError, KeyError, TypeError):
        return False


def reference(project, db, previous, run, job, observation):
    if observation["observation"] is None:
        return None
    row, origin_plan, _ = journal.job_attempt(db, run, previous, job)
    output = json.loads(row["result"])
    evidence = journal.evidence_references(output)
    if (job["kind"] == "edit" and "scope" not in observation["observation"]
            and not verified_edit_scope(project, db, origin_plan, row, job, output)):
        evidence.pop("scope", None)
    return dict(run=row["run"], attempt=row["id"], evidence=evidence)


def input_changes(before, after):
    before, after = before or {}, after or {}
    return [dict(field=key, previous=before.get(key), proposed=after.get(key))
            for key in sorted(before.keys() | after.keys()) if before.get(key) != after.get(key)]


def job_inputs(job):
    if job is None:
        return None
    # Manifest objects carry repository paths and object IDs. Sources and artifacts are opened separately.
    fields = ("kind", "seat", "instruction", "seat_instructions", "needs", "paths", "write_paths", "new_paths",
              "inputs", "tool", "tool_sha256", "timeout_seconds", "permissions", "dependencies", "candidate",
              "check", "acceptance", "acceptance_profile", "acceptance_protocol", "acceptance_instructions",
              "context", "native_profile", "credential_route", "native_session", "direct", "observe_native_children",
              "unresolved_dependencies")
    details = {key: job[key] for key in fields if key in job}
    for field in ("input_file", "observed_file"):
        if job.get(field):
            details[field] = job[field]["path"]
    if "guidance" in job:
        from team_builder.shared_guidance import projection
        details["guidance"] = projection(job["guidance"])
    if "mcp" in job:
        details["mcp"] = job_inputs(job["mcp"])
    return details


def approval_inputs(plan):
    assignment = plan["assignment"]
    checkpoint = plan["review"]
    inputs = {key: plan[key] for key in ("satisfaction", "workspace_slots", "project_slots", "run_slots")}
    if "task_memory" in plan:
        inputs["saved memory"] = dict(owner=plan["task_memory"]["owner"], count=len(plan["task_memory"]["notes"]),
                                      digest=digest(plan["task_memory"]["notes"]))
    if "task_inputs" in plan:
        inputs["task steering"] = {"revision": plan["task_inputs"]["revision"],
                                   "inputs": [item["sha256"] for item in plan["task_inputs"]["messages"]]}
    inputs.update(assignment_title=assignment["title"], assignment_criteria=assignment["criteria"],
                  review_authors=checkpoint["authors"], review_reviewer=checkpoint["reviewer"],
                  review_candidates=[file["path"] for file in checkpoint["candidates"]])
    if assignment["team"].get("guidance"):
        inputs["team_guidance"] = assignment["team"]["guidance"]
    for seat in assignment["team"]["nodes"]:
        inputs["seat " + seat["id"]] = {key: seat[key] for key in
                                       ("role", "instructions", "scope", "note", "tools", "effective", "needs", "context",
                                        "effective_context", "effective_instructions", "guidance")
                                       if key in seat}
    return inputs


def impact(project, db, run, previous, following, historical):
    prior = {job["id"]: job for job in previous["jobs"]}
    revised = {job["id"]: job for job in following["jobs"]}
    observed = historical["handoff"]["jobs"]
    returned = historical["verdict"] or {}
    reasons = {}
    old_evidence = {}
    prior_owner = journal.approved_task_owner(db, run) if "task" in following else None
    for key, before in prior.items():
        old_evidence[key] = reference(project, db, previous, run, before, observed[key])
        after = revised.get(key)
        if after is None:
            reasons[key] = "Removed from the amended plan"
        elif after.get("candidate") or "acceptance" in after:
            reasons[key] = "Requires fresh evidence for the successor candidate"
        elif key in returned.get("jobs", []):
            reasons[key] = "Returned by the reviewer"
        elif not journal.same_execution_inputs(previous, following, before, after, prior_owner=prior_owner):
            reasons[key] = "Approved job, source revision, assignment or execution policy changed"
        elif (observed[key]["state"] != "passed" or not old_evidence[key] or
              (before["kind"] == "edit" and "scope" not in old_evidence[key]["evidence"])):
            reasons[key] = "No successful verified observation to carry"
    for key in revised.keys() - prior.keys():
        reasons[key] = "New job in the amended plan"
    invalidated = recovery.affected_by(following, reasons)
    jobs, carried = [], {}
    for key in sorted(prior.keys() | revised.keys()):
        evidence = old_evidence.get(key)
        before, after = prior.get(key), revised.get(key)
        if key not in invalidated:
            carried[key] = evidence
            disposition, reason = "carried", "Matching approved inputs and verified original evidence"
        else:
            disposition = "rebuild" if key in revised else "removed"
            reason = reasons.get(key, "A prerequisite needs fresh evidence")
        jobs.append(dict(job=key, disposition=disposition, reason=reason, previous=evidence,
                         previous_job=digest(before) if before else None, proposed_job=digest(after) if after else None,
                         input_changes=input_changes(job_inputs(before), job_inputs(after)),
                         previous_state=observed[key]["state"] if key in observed else None,
                         previous_attempt=observed[key]["attempt"] if key in observed else None))
    return jobs, carried


def criteria_impact(previous, following, carried):
    prior = {criterion["id"]: criterion for criterion in previous["review"]["criteria"]}
    revised = {criterion["id"]: criterion for criterion in following["review"]["criteria"]}
    return [dict(criterion=key, previous=prior.get(key), proposed=revised.get(key),
                 disposition="removed" if key not in revised else
                 "retained-observations" if revised[key] == prior.get(key)
                 and set(revised[key]["evidence"]) <= carried.keys() else "re-evaluate")
            for key in sorted(prior.keys() | revised.keys())]


def preview(project, db, project_db, workspace, run, handoff, spec):
    from . import scoped_memory, task_inbox, tasks

    row = journal.get_run(db, project, workspace, run)
    prior = json.loads(row["plan"])
    if journal.superseded_by(db, run):
        raise Conflict("This run already has an approved successor.")
    if not review.closed_for_review(db, run, row):
        raise ValueError("Close the run before amending the review checkpoint")
    depth = prior.get("amendment", {}).get("depth", 0) + 1
    if depth > MAX_AMENDMENTS:
        raise ValueError(f"This candidate reached its limit of {MAX_AMENDMENTS} amendments")
    report = review.build_handoff(project, db, project_db, run, row)
    if report["handoff_id"] != handoff:
        raise Conflict("The review handoff changed. Inspect it before previewing an amendment.")
    # A correction can invalidate release without changing the original check receipts.
    historical = (review.build_handoff(project, db, project_db, run, row, historical=True)
                  if report["handoff"]["issues"] else report)
    assignment = prior["assignment"]["id"]
    draft = plan_drafts.stored_draft(project_db, assignment) if spec is None else None
    if spec is None:
        if draft is None:
            raise ValueError("Save the revised plan draft in Crew Portrait or supply an execution specification")
        spec = draft["spec"]
    draft_revision = draft["revision"] if draft else None
    target_task = prior.get("task", {}).get("id")
    link = tasks.linked(db, run)
    if link is not None:
        task = tasks.read(db, link["project"], link["task"])
        if task["active_run"] != run or tasks.ownership(task) != json.loads(link["pin"]):
            raise Conflict("The reviewed run no longer has its original task owner. Preview a fresh task plan.")
        if task_inbox.revisions(db, task)["steering_revision"] or scoped_memory.has_session(db, task):
            target_task = task["id"]
    proposed = planner.make_plan(project, assignment, spec, workspace=workspace, allow_unready=True,
                                 task=target_task)
    from . import memory
    memory.require_amendment(prior, proposed)
    bounded = "work_contract" in prior or "work_contract" in proposed
    if bounded:
        spent = contracts.amended_claims(db, run, prior, proposed)
    if any("merge" in job for plan in (prior, proposed) for job in plan["jobs"]):
        raise ValueError("Deterministic merge deliveries need a fresh independent plan, not a carried amendment")
    preparation.require_current(project_db, proposed, draft_revision)
    if "review" not in proposed or bool(prior["review"].get("delivery")) != bool(proposed["review"].get("delivery")):
        raise ValueError("Keep the same type of independent review checkpoint in the amended plan")
    if journal.base_plan(prior) == proposed:
        raise ValueError("The approved inputs are unchanged. Use Retry to repeat the same work.")
    jobs, carried = impact(project, db, run, prior, proposed, historical)
    finds, dispositions = old_findings(db, run, prior, historical)
    amendment = dict(parent=run, handoff=handoff, historical_handoff=historical["handoff_id"],
                     parent_revision=journal.revision(db, run), depth=depth, carried=carried, findings=finds)
    if dispositions:
        amendment["dispositions"] = dispositions
    successor_plan = dict(proposed, amendment=amendment)
    if bounded:
        amendment["prior_claims"] = spent
        contracts.require(successor_plan)
        needed = [job["id"] for job in proposed["jobs"] if job["id"] not in carried]
        problem = contracts.admission_problem(successor_plan, {}, needed)
        if problem:
            raise ValueError(problem)
        window = contracts.claim_window(db, run, prior)
        if window and not window["open"]:
            raise ValueError("The original claim deadline has passed")
    combined = historical["handoff"].get("delivery")
    result = dict(id=run, successor=digest(successor_plan), depth=depth, limit=MAX_AMENDMENTS,
                  handoff=handoff, parent_revision=amendment["parent_revision"], draft_revision=draft_revision,
                  plan=digest(proposed), previous_commit=prior["commit"], commit=proposed["commit"],
                  previous_assignment_revision=prior["assignment"]["revision"],
                  assignment_revision=proposed["assignment"]["revision"], jobs=jobs,
                  approval_changes=input_changes(approval_inputs(prior), approval_inputs(proposed)),
                  criteria=criteria_impact(prior, proposed, carried), findings=finds, dispositions=dispositions,
                  previous_candidate=combined["id"] if combined else None,
                  previous_candidate_scope=combined["scope"]["id"] if combined else None,
                  previous_verdict=historical["verdict"]["verdict"] if historical["verdict"] else None)
    if bounded:
        result["reservation"] = contracts.reservation(successor_plan, {})
    return dict(digest=digest(result), **result), successor_plan


def contract_lineage(db, run, plan):
    """Return oldest-first approval IDs, after reconciling every cumulative claim."""
    if "work_contract" not in plan or "amendment" not in plan:
        return [run]
    contracts.verify_ancestry(db, run, plan)
    chain = [run]
    while "amendment" in plan:
        parent = plan["amendment"]["parent"]
        if parent in chain or len(chain) > MAX_AMENDMENTS:
            raise ValueError("Invalid approval lineage")
        row = db.execute("SELECT plan FROM execution WHERE project=? AND id=?", (plan["project"], parent)).fetchone()
        plan = json.loads(row[0])
        chain.append(parent)
    return chain[::-1]


def stored_preview(db, parent, successor):
    row = db.execute("SELECT preview FROM amendments WHERE parent=? AND successor=?",
                     (parent, successor)).fetchone()
    if row is None:
        raise ValueError("Missing amendment preview")
    try:
        record = json.loads(row[0])
        if (isinstance(record, dict) and record.get("id") == parent and record.get("successor") == successor
                and record.get("digest") == digest({k: v for k, v in record.items() if k != "digest"})
                and journal.encoded(record) == row[0]):
            return record
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError("Stored amendment preview changed")


def verify_approval(db, run, plan):
    """Bind the frozen successor to both sides of the atomic approval transaction."""
    change = plan["amendment"]
    parent = change["parent"]
    saved = stored_preview(db, parent, run)
    if (saved.get("plan") != digest(journal.base_plan(plan)) or saved.get("handoff") != change["handoff"] or
            saved.get("parent_revision") != change["parent_revision"] or saved.get("depth") != change["depth"] or
            saved.get("reservation") != contracts.reservation(plan, {})):
        raise ValueError("Stored amendment does not match the approved plan")
    link = dict(handoff=change["handoff"], digest=saved["digest"])
    # The approval and any carried evidence are written before the parent
    # is superseded. No child claims or controls can interleave with them.
    previous = None
    approved = superseded = False
    missing = dict(change["carried"])
    for row in db.execute("SELECT id,run,document FROM events WHERE run IN (?,?) ORDER BY cursor", (parent, run)):
        event = json.loads(row["document"])
        kind = event["kind"]
        if not isinstance(event["details"], dict):
            raise ValueError("Invalid cumulative amendment event details")
        if (kind in ("plan-approved", "run-superseded", "amendment-approved") and
                (event["job"] is not None or event["attempt"] is not None)):
            raise ValueError("Amendment approval must be a run event")
        if row["run"] == parent:
            if previous is None and change["depth"] == 1:
                assignment = plan["assignment"]
                if (kind != "plan-approved" or event["details"] != dict(assignment=assignment["id"],
                                                                        assignment_revision=assignment["revision"])):
                    raise ValueError("Cumulative amendment root approval changed")
            if kind == "run-superseded":
                if not approved or superseded or missing or event["details"] != dict(link, successor=run):
                    raise ValueError("Cumulative amendment supersession changed")
                superseded = True
            elif (approved and not superseded) or (previous is not None and kind in ("plan-approved", "amendment-approved")):
                raise ValueError("Cumulative amendment parent approval order changed")
            elif not superseded and kind not in journal.NON_REVISION_EVENTS:
                previous = row["id"]
            continue
        if kind == "amendment-approved":
            if approved or previous != change["parent_revision"] or event["details"] != dict(link, parent=parent):
                raise ValueError("Cumulative amendment approval changed")
            approved = True
        elif kind == "job-carried":
            origin = missing.pop(event["job"], None)
            if (not approved or superseded or not origin or event["details"].get("origin") != origin or
                    event["attempt"] != origin["attempt"]):
                raise ValueError("Cumulative amendment carry evidence changed")
        elif not superseded or kind == "plan-approved":
            raise ValueError("Cumulative amendment approval order changed")
    if not superseded:
        raise ValueError("Missing cumulative amendment approval evidence")


def perform(project, run, *, handoff, spec=None, approval=None):
    validate(HASH, run, "run ID")
    validate(HASH, handoff, "handoff digest")
    workspace = journal.location(project)
    if approval is None:
        with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
            db.execute("BEGIN")
            project_db.execute("BEGIN")
            result, plan = preview(project, db, project_db, workspace, run, handoff, spec)
            if "task_memory" in plan:
                from . import task_memory
                result["task_memory"] = plan["task_memory"]
                result["memory_notes"] = task_memory.preview(plan)
            return result

    validate(HASH, approval, "amendment digest")
    with journal.connection(workspace) as read_db, database(project, read_only=True) as project_db:
        read_db.execute("BEGIN")
        project_db.execute("BEGIN")
        if not journal.superseded_by(read_db, run):
            result, candidate = preview(project, read_db, project_db, workspace, run, handoff, spec)
            if result["digest"] != approval:
                raise Conflict("The amendment changed. Review and approve the current preview.")
        else:
            candidate = None
    if candidate is not None:
        preparation.require_native_compatibility(candidate, project=project)
    with journal.transaction(workspace) as db, database(project, read_only=True) as project_db:
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        existing = journal.superseded_by(db, run)
        if existing:
            previous = stored_preview(db, run, existing)
            if previous["digest"] == approval and previous.get("handoff") == handoff:
                child = journal.get_run(db, project, workspace, existing)
                contracts.verify_group_limits(db, existing, json.loads(child["plan"]))
                return dict(previous, applied=True)
            raise Conflict("This run already has an approved successor.")
        if journal.dispatch_intent(db, run, row["state"], journal.revision(db, run)):
            raise Conflict(journal.PENDING_DISPATCH)
        _, _, admissions = registration.inspect(db, workspace, run)
        if any(admission.run == run for admission in admissions):
            raise Conflict("The predecessor still owns an execution admission. Refresh its status.")
        result, plan = preview(project, db, project_db, workspace, run, handoff, spec)
        if result["digest"] != approval or candidate != plan:
            raise Conflict("The amendment changed. Review and approve the current preview.")
        successor = result["successor"]
        preparation.require_approval(project_db, plan, successor, project=project)
        schema = journal.execution_schema(db)
        db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.amendments ("
                   "parent TEXT PRIMARY KEY REFERENCES execution(id), "
                   "successor TEXT UNIQUE NOT NULL REFERENCES execution(id), preview TEXT NOT NULL)")
        db.execute("INSERT INTO execution(id,project,plan,state,owner) VALUES (?,?,?,'approved',NULL)",
                   (successor, plan["project"], journal.encoded(plan)))
        from . import tasks

        if tasks.linked(db, run) is None:
            tasks.bind_approval(db, json.loads(row["plan"]), run)
        tasks.bind_approval(db, plan, successor, predecessor=run)
        db.execute("INSERT INTO amendments VALUES (?,?,?)", (run, successor, journal.encoded(result)))
        journal.event(db, successor, "amendment-approved", parent=run, handoff=handoff, digest=approval)
        carried = plan["amendment"]["carried"]
        for job in plan["jobs"]:
            key = job["id"]
            origin = carried.get(key)
            reason = "Verified evidence carried from its original attempt" if origin else None
            db.execute("INSERT INTO jobs(run,id,state,reason) VALUES (?,?,?,?)",
                       (successor, key, "passed" if origin else "pending", reason))
            if origin:
                journal.event(db, successor, "job-carried", job=key, attempt=origin["attempt"],
                              origin=origin, reason=reason)
        journal.event(db, run, "run-superseded", successor=successor, digest=approval, handoff=handoff)
        if "work_contract" in plan:
            verify_approval(db, successor, plan)
        preparation.require_head(project, plan)
        db.commit()
        return dict(result, applied=True)


def configure(parser, _command):
    parser.add_argument("id", help="run whose reviewed candidate will be amended")
    parser.add_argument("--handoff", required=True, metavar="DIGEST", help="exact predecessor review handoff")
    parser.add_argument("--file", help="revised execution specification JSON file or - for stdin (default: saved draft)")
    parser.add_argument("--apply", metavar="DIGEST", help="approve exactly this preview and create its successor")


def execute(args, project):
    spec = read_document(args.file) if args.file is not None else None
    if args.file is not None and not isinstance(spec, dict):
        raise ValueError("An amended execution specification must be an object")
    print(json.dumps(perform(project, args.id, handoff=args.handoff, spec=spec, approval=args.apply), indent=2))
    return 0
