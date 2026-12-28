"""Revision-bound run controls and conservative recovery of interrupted admissions."""

import json
import re
from collections import Counter
from contextlib import ExitStack

from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import claude, contracts, diagnostics, direct, journal, process, quorum, registration, scheduler, tasks, usage_limits


ACTIONS = ("start", "pause", "resume", "cancel", "retry", "recover", "withdraw", "cancel-slot")
DISPATCH = journal.DISPATCH_STATES
REVISION = re.compile(r"e-[a-f0-9]{32}")


def inactive(db, run, row, admission):
    return (admission is None and row["owner"] is None and not db.execute(
        "SELECT 1 FROM attempts WHERE run=? AND state IN (?,?)", (run, *scheduler.ACTIVE)).fetchone())


def change_state(db, run, state, *, reason=None, release_owner=False):
    db.execute("UPDATE execution SET state=?,reason=? WHERE id=?", (state, reason, run))
    if release_owner:
        db.execute("UPDATE execution SET owner=NULL WHERE id=?", (run,))


def cancel_pending(db, run):
    for row in db.execute("SELECT id FROM jobs WHERE run=? AND state='pending'", (run,)).fetchall():
        journal.set_job(db, run, row["id"], "cancelled", "Cancelled before dispatch")


def proven_stopped(attempt, dispatches):
    evidence = attempt["evidence"]
    # A durable dispatch cannot be reconciled as a never-dispatched claim.
    # Legacy events without the new pin still require real lifecycle evidence.
    if dispatches:
        if (len(dispatches) != 1 or dispatches[0]["job"] != attempt["job"] or
                not process.valid_attempt_evidence(attempt["id"], evidence)):
            return False
        details = dispatches[0]["details"]
        if "lifecycle" in details and details["lifecycle"] != process.evidence_pin(attempt["id"], evidence):
            return False
        if evidence == direct.LIFECYCLE and (details.get("harness") != "direct" or "lifecycle" not in details):
            return False
    elif process.valid_attempt_evidence(attempt["id"], evidence):
        return False  # lifecycle and dispatch are written in the same transaction
    if evidence in (None, "process-free"):
        return True
    return process.attempt_stopped(attempt["id"], evidence)


def direct_calls_settled(db, project, run, job, attempt):
    """Verify the provider boundary independently of the interrupted local result."""
    receipts, pending = {}, None
    try:
        for event in journal.matching_events(db, run, attempt=attempt):
            kind = event["kind"]
            if kind not in ("direct-call-intent", "direct-call-settled"):
                continue
            if event["job"] != job["id"] or event["run"] != run:
                return False
            details = event["details"]
            call = details["call"]
            if kind == "direct-call-intent":
                index = details["index"]
                validate(HASH, details["request_sha256"], "direct request digest")
                if (pending is not None or type(index) is not int or index != len(receipts) or
                        call != digest([attempt, direct.PROFILE, index]) or details["route"] != direct.ROUTE):
                    return False
                pending = call
            else:
                usage = details["usage"]
                if (pending is None or call != pending or details["uncertain"] is not False or
                        usage != diagnostics.safe_usage(usage)):
                    return False
                receipts[call] = journal.encoded(usage)
                pending = None
        return bool(receipts and pending is None and
                    usage_limits.direct_receipts_match(db, project, run, job, attempt, receipts))
    except (ValueError, TypeError, KeyError):
        return False


def reconcile(db, project, run, row, admission):
    state = row["state"]
    if admission is None or admission.owner is None or row["owner"] != admission.owner:
        if state in ("running", "pausing", "cancelling", "interrupted") or admission is not None:
            return "unknown", "The journal and registry lack matching scheduler ownership", {}
        return "rejected", "This run has no interrupted admission", {}
    owner = process.owner_state(admission.pid, admission.identity)
    if owner == "alive":
        return "rejected", "The recorded scheduler is still alive", {}
    if owner != "stopped":
        return "unknown", "The recorded scheduler's identity or exit could not be verified", {}

    attempts = db.execute("SELECT id,job,evidence FROM attempts WHERE run=? AND state IN (?,?) ORDER BY rowid",
                          (run, *scheduler.ACTIVE)).fetchall()
    plan = json.loads(row["plan"])
    try:
        contracts.verify_group_limits(db, run, plan)
        contracts.require_child_allowance(db, plan, run)
        contracts.managed_children(db, run, plan)
        cancellations = {item["id"]: quorum.cancellation_request(db, run, item["job"], item["id"], reconcile=True)
                         for item in attempts}
    except (ValueError, KeyError, TypeError):
        return "unknown", "Approved claim and occupancy history could not be reconciled", {}
    try:
        dispatches = {attempt["id"]: [] for attempt in attempts}
        for event in journal.matching_events(db, run, kind="attempt-dispatched"):
            if event["attempt"] in dispatches:
                dispatches[event["attempt"]].append(event)
        unknown = [attempt["id"] for attempt in attempts if not proven_stopped(attempt, dispatches[attempt["id"]])]
    except (ValueError, TypeError, KeyError):
        unknown = [attempt["id"] for attempt in attempts]
    if unknown:
        reason = "Recorded process lifecycle could not be reconciled for the listed attempts"
        change_state(db, run, "cancelling" if state == "cancelling" else "interrupted", reason=reason)
        registration.save_checkpoint(db, admission)
        return "unknown", reason, {"attempts": unknown}

    cancelled = state == "cancelling"
    claude_seats = {seat["id"] for seat in plan["assignment"]["team"]["nodes"]
                    if seat["effective"].get("harness") == "claude"}
    jobs = {job["id"]: job for job in plan["jobs"]}
    for attempt in attempts:
        job = jobs[attempt["job"]]
        if job["seat"] in claude_seats and job["kind"] == "harness":
            try:
                claude.discard_scratch(claude.scratch_root(project), attempt["id"])
            except (OSError, ValueError):
                journal.event(db, run, "attempt-scratch-retained", job=attempt["job"], attempt=attempt["id"],
                              reason="The Claude Code scratch directory could not be removed")
        slot = cancellations[attempt["id"]]
        outcome = "cancelled" if cancelled or slot else "interrupted"
        reason = "Scheduler exited before publishing a verified result"
        db.execute("UPDATE attempts SET state=?,result=? WHERE id=?",
                   (outcome, journal.encoded({"reason": reason}), attempt["id"]))
        uncertain = True
        if attempt["evidence"] == direct.LIFECYCLE:
            uncertain = not direct_calls_settled(db, project, run, job, attempt["id"])
            if uncertain:
                usage_limits.abandon_direct(db, attempt["id"])
        else:
            usage_limits.finish_native(db, run, attempt["id"], outcome, {})
        tasks.settle_action(db, run, attempt["id"], uncertain=uncertain)
        journal.set_job(db, run, attempt["job"], outcome, reason)
        journal.event(db, run, "attempt-" + outcome, job=attempt["job"], attempt=attempt["id"], reason=reason,
                      **({"slot_cancellation": slot["event"]} if slot else {}))
    if cancelled:
        cancel_pending(db, run)
    next_state = "cancelled" if cancelled else "paused"
    reason = "Scheduler exit and recorded attempt lifecycle reconciled"
    change_state(db, run, next_state, reason=reason, release_owner=True)
    from . import task_inbox

    task_inbox.close_turn(db, run, admission.owner, next_state)
    registration.release(db, admission)
    journal.event(db, run, "run-" + next_state, reason=reason)
    return "accepted", reason, {"attempts": [attempt["id"] for attempt in attempts]}


def returned_jobs(db, run):
    from .review import recorded_verdict

    verdict = recorded_verdict(db, run)
    return set(verdict["jobs"]) if verdict and verdict["verdict"] == "changes-requested" else set()


def affected_by(plan, roots):
    affected = set(roots)
    while True:
        descendants = {item["id"] for item in plan["jobs"] if affected.intersection(item["needs"])}
        if descendants <= affected:
            return affected
        affected.update(descendants)


def retry_counts(db, run):
    counts = Counter()
    admitted = {event.get("details", {}).get("intent")
                for event in journal.matching_events(db, run, kind="run-started")}
    for previous in db.execute("SELECT job,response FROM controls WHERE run=? AND action='retry'", (run,)):
        response = json.loads(previous["response"])
        if response["outcome"] == "accepted" and (not response.get("pending_admission") or response["event"] in admitted):
            counts.update(response.get("retry_jobs", [previous["job"]]))
    return counts


def retry_plan(db, run, plan, job, *, project=None):
    jobs = {item["id"]: item["state"] for item in db.execute("SELECT id,state FROM jobs WHERE run=?", (run,))}
    retryable = ("failed", "blocked", "interrupted")
    returned = returned_jobs(db, run)
    if jobs.get(job) not in retryable and not (job in returned and jobs.get(job) == "passed"):
        return "rejected", "Select a failed, blocked, interrupted or explicitly returned job", {}
    roots = returned | {job}
    for key in sorted(returned):
        if jobs.get(key) not in (*retryable, "passed"):
            return "rejected", "A returned job cannot be retried from its current state", {"affected_job": key}
    affected = affected_by(plan, roots)
    # A timed-out logical request is irrevocably closed for this approval.
    # A retry of an unclaimed slot must not reopen the same expired window.
    if any(event["job"] in affected and ("quorum_timeout" in event["details"] or "quorum_closed" in event["details"])
           for event in journal.matching_events(db, run, kind="job-blocked")):
        return "rejected", "Expired quorum requires a fresh approved plan", {}
    if any(event["job"] in affected and "quorum_withdrawal" in event["details"]
           for event in journal.matching_events(db, run, kind="job-cancelled")):
        return "rejected", "Withdrawn optional slot requires a fresh approved plan", {}
    if roots.intersection(plan["satisfaction"]):
        affected.update(key for key, value in jobs.items() if value == "skipped")
    for key in sorted(affected):
        if journal.chargeable_attempts(db, run, key) >= journal.MAX_ATTEMPTS:
            return "rejected", "Attempt limit reached", {"affected_job": key, "limit": journal.MAX_ATTEMPTS}
    if "work_contract" in plan:
        contracts.verify_group_limits(db, run, plan)
        window = contracts.claim_window(db, run, plan)
        if window and not window["open"]:
            return "rejected", "Claim deadline reached at " + window["before"], {}
        problem = contracts.admission_problem(plan, contracts.counts(db, run), affected)
        if problem:
            return "rejected", problem, {}
    counts = retry_counts(db, run)
    for key in sorted(roots):
        if counts[key] >= journal.MAX_ATTEMPTS - 1:
            return "rejected", "Retry limit reached", {"affected_job": key, "limit": journal.MAX_ATTEMPTS - 1}
    details = {"retry_jobs": sorted(roots), "requeued": sorted(affected)}
    from . import continuation
    selected = next(item for item in plan["jobs"] if item["id"] == job)
    if continuation.enabled(selected):
        if roots != {job}:
            return "rejected", "Structured restart requires one retry root", {}
        try:
            details["structured_restart"] = continuation.capture(project, db, run, plan, selected,
                revision=journal.revision(db, run), requeued=affected)
        except (ValueError, OSError, KeyError) as error:
            return "rejected", str(error), {}
    return "accepted", None, details


def apply(db, project, run, row, admission, action, job, *, project_db):
    state = row["state"]
    if action == "recover":
        return reconcile(db, project, run, row, admission)
    if action == "cancel-slot":
        if state != "running" or admission is None or admission.owner is None or row["owner"] != admission.owner:
            return "rejected", "Cancel an optional slot only under an owned running admission", {}
        try:
            pin = quorum.cancel_active(project, db, run, json.loads(row["plan"]), job)
        except (ValueError, OSError, KeyError, TypeError) as error:
            return "rejected", str(error), {}
        # The worker observes the durable control and uses its existing native
        # process cleanup path. Do not change attempt state or free capacity.
        return "accepted", None, {"slot_cancellation": pin}
    if action == "withdraw":
        if state not in ("approved", "paused", "running"):
            return "rejected", "Withdraw requires an approved, paused or running plan", {}
        if (journal.dispatch_intent(db, run, state, journal.revision(db, run)) or
                (state == "running" and (admission is None or admission.owner is None or row["owner"] != admission.owner)) or
                (state != "running" and not inactive(db, run, row, admission))):
            return "rejected", "Wait for launch or reconcile ownership before withdrawing", {}
        try:
            proof = quorum.withdraw_pending(project, db, run, json.loads(row["plan"]), job)
        except (ValueError, OSError, KeyError) as error:
            return "rejected", str(error), {}
        if admission is not None:
            registration.save_checkpoint(db, admission)
        return "accepted", None, {"withdrawal": proof}
    if state in ("running", "pausing") and action in ("pause", "cancel"):
        if admission is None or admission.owner is None or row["owner"] != admission.owner:
            return "unknown", "Reconcile the scheduler's ownership before changing this run", {}
        if action == "pause" and state == "pausing":
            return "rejected", "A pause is already pending", {}
        next_state = "pausing" if action == "pause" else "cancelling"
        change_state(db, run, next_state)
        registration.save_checkpoint(db, admission)
        return "accepted", None, {}
    if not inactive(db, run, row, admission):
        return "rejected", "The run must settle or be reconciled before this control can apply", {}
    if action == "pause" and state == "approved":
        change_state(db, run, "paused", reason="Paused before dispatch")
    elif action == "cancel" and state in ("approved", "paused"):
        change_state(db, run, "cancelled", reason="Cancelled before dispatch")
        cancel_pending(db, run)
        journal.event(db, run, "run-cancelled", reason="Cancelled before dispatch")
    elif state in DISPATCH.get(action, ()):
        plan = json.loads(row["plan"])
        try:
            scheduler.current_inputs(project, plan, project_db, workspace_db=db)
        except (ValueError, OSError) as error:
            return "rejected", str(error), {}
        if action == "retry":
            return retry_plan(db, run, plan, job, project=project)
    else:
        return "rejected", "This control cannot apply to a " + state + " run", {}
    return "accepted", None, {}


def only_attempt_progress_since(db, run, expected):
    anchor = db.execute("SELECT cursor FROM events WHERE run=? AND id=?", (run, expected)).fetchone()
    if anchor is None:
        return False
    progress = {"attempt-started", "attempt-dispatched", "attempt-progress", "attempt-passed", "attempt-failed", "attempt-blocked",
                "job-passed", "job-failed", "job-blocked", "dependency-handoff", "control-stale", "control-rejected",
                "direct-call-intent", "direct-call-settled", "direct-stream", "direct-tool-intent", "direct-tool",
                "native-child-observed"}
    later = db.execute("SELECT document FROM events WHERE run=? AND cursor>?", (run, anchor[0]))
    return all(json.loads(row[0])["kind"] in progress for row in later)


def _managed_selection(db, project, workspace, root):
    row = journal.get_run(db, project, workspace, root)
    plan = json.loads(row["plan"])
    if not plan.get("work_contract", {}).get("managed_child_limit") or journal.superseded_by(db, root):
        raise ValueError("Choose a current root with an approved managed child allowance")
    usage = contracts.managed_children(db, root, plan)
    targets, retained = [], []
    for item in usage["children"]:
        run = item["run"]
        child = journal.get_run(db, project, workspace, run)
        record = dict(run=run, parent=item["parent"], depth=item["depth"],
                      state=child["state"], revision=journal.revision(db, run))
        if not REVISION.fullmatch(record["revision"] or "") or journal.superseded_by(db, run):
            raise ValueError("Managed descendant revision cannot be verified")
        group = targets if child["state"] in ("approved", "paused", "running", "pausing") else retained
        group.append(record)
    selection = dict(root=root, revision=journal.revision(db, root), targets=targets, retained=retained)
    return dict(id=digest(selection), **selection)


def _managed_receipt(db, root, approval, document):
    """Reconstruct the original exact receipts, even if workers have since exited."""
    selection = json.loads(document)
    if (not isinstance(selection, dict) or selection.get("root") != root or digest(selection) != approval or not selection.get("targets")):
        raise ValueError("Managed cancellation selection changed")
    controls = []
    for item in selection["targets"]:
        run = item["run"]
        stored = db.execute("SELECT response FROM controls WHERE run=? AND action='cancel' AND expected=? AND job=''",
                            (run, item["revision"])).fetchone()
        receipt = json.loads(stored[0]) if stored else {}
        if not isinstance(receipt, dict) or not REVISION.fullmatch(receipt.get("event") or ""):
            raise ValueError("Managed cancellation receipt changed")
        event = db.execute("SELECT document FROM events WHERE run=? AND id=?", (run, receipt["event"])).fetchone()
        record = json.loads(event[0]) if event else {}
        pin = dict(root=root, approval=approval)
        if (not isinstance(record, dict) or
                receipt != dict(action="cancel", outcome="accepted", reason=None, event=record.get("id"), managed_cancel=pin)
                or record.get("kind") != "control-accepted" or record.get("run") != run or
                record.get("details") != dict(action="cancel", expected=item["revision"], reason=None, managed_cancel=pin)):
            raise ValueError("Managed cancellation receipt changed")
        state = "cancelling" if item["state"] in ("running", "pausing") else "cancelled"
        controls.append(dict(run=run, event=receipt["event"], state=state))
    return dict(id=approval, **selection, applied=True, controls=controls)


def managed_cancel(project, root, *, approval=None):
    """Cancel exactly the reviewed descendant set. No root state change or budget refund."""
    validate(HASH, root, "managed root")
    workspace = journal.location(project)
    if approval is None:
        with journal.connection(workspace) as db:
            db.execute("BEGIN")
            return dict(_managed_selection(db, project, workspace, root), applied=False, controls=[])
    validate(HASH, approval, "managed cancellation preview")
    with journal.transaction(workspace) as db:
        _, _, admissions = registration.inspect(db, workspace, root)
        registration.require_tracked(admissions)
        journal.get_run(db, project, workspace, root)
        journal.initialize_recovery(db)
        previous = db.execute("SELECT response FROM controls WHERE run=? AND action='managed-cancel' "
                              "AND expected=? AND job=''", (root, approval)).fetchone()
        if previous:
            return _managed_receipt(db, root, approval, previous[0])
        selection = _managed_selection(db, project, workspace, root)
        if selection.pop("id") != approval or not selection["targets"]:
            raise ValueError("Managed cancellation preview changed or has no eligible descendants")
        active = {item.run: item for item in admissions}
        for item in selection["targets"]:
            run, expected = item["run"], item["revision"]
            row = journal.get_run(db, project, workspace, run)
            outcome, reason, _ = apply(db, project, run, row, active.get(run), "cancel", None, project_db=None)
            if outcome != "accepted":
                raise ValueError("Managed cancellation could not verify every descendant admission")
            details = dict(action="cancel", reason=reason, managed_cancel=dict(root=root, approval=approval))
            event = journal.event(db, run, "control-accepted", expected=expected, **details)
            response = dict(event=event, outcome=outcome, **details)
            db.execute("INSERT INTO controls VALUES (?, 'cancel', ?, '', ?)", (run, expected, journal.encoded(response)))
        # Keep the root's reviewed evidence and revision unchanged. Each child
        # records an ordinary cancellation event linked to the frozen selection.
        document = journal.encoded(selection)
        db.execute("INSERT INTO controls VALUES (?, 'managed-cancel', ?, '', ?)", (root, approval, document))
        return _managed_receipt(db, root, approval, document)


def record_control(project, workspace, run, action, expected, job, *, allow_attempt_progress=False, policy_proposal=None,
                   observer_proposal=None, automatic_policy=None):
    with journal.transaction(workspace) as db, ExitStack() as locks:
        _, _, admissions = registration.inspect(db, workspace)
        row = journal.get_run(db, project, workspace, run)
        admission = next((item for item in admissions if item.run == run), None)
        if journal.superseded_by(db, run):
            raise ValueError("This run has been superseded. Open its successor.")
        journal.initialize_recovery(db)
        # Keep exact-revision and same-admission requests independently idempotent.
        replay_key = "active/" + expected if allow_attempt_progress else expected
        args = (run, action, replay_key, job or "")
        previous = db.execute("SELECT response FROM controls WHERE run=? AND action=? AND expected=? AND job=?",
                              args).fetchone()
        if previous is not None:
            response = json.loads(previous["response"])
            if policy_proposal is not None and response.get("policy_proposal") != policy_proposal:
                raise ValueError("An existing control cannot be relabeled as this policy proposal")
            if observer_proposal is not None and response.get("observer_proposal") != observer_proposal:
                raise ValueError("An existing control cannot be relabeled as this observer proposal")
            if automatic_policy is not None and response.get("automatic_policy") != automatic_policy:
                raise ValueError("An existing control cannot be relabeled as automatic policy")
            return response
        current = journal.revision(db, run)
        project_db = None
        stale = current != expected
        if allow_attempt_progress:
            stale = row["state"] != "running" or (stale and not only_attempt_progress_since(db, run, expected))
        task_problem = tasks.dispatch_problem(db, run, json.loads(row["plan"])) if action in DISPATCH else None
        if stale:
            outcome, reason, details = "rejected", "Stale run revision. Refresh run status and try again.", {}
        elif task_problem:
            outcome, reason, details = "rejected", task_problem, {}
        elif action in DISPATCH and journal.dispatch_intent(db, run, row["state"], current):
            outcome, reason, details = "rejected", journal.PENDING_DISPATCH, {}
        elif action in DISPATCH and any(item.checkpoint is None for item in admissions):
            outcome, reason, details = "rejected", registration.UNTRACKED_ADMISSION, {}
        else:
            if row["state"] in DISPATCH.get(action, ()) and inactive(db, run, row, admission):
                project_db = locks.enter_context(database(project))
                project_db.execute("BEGIN IMMEDIATE")
            outcome, reason, details = apply(db, project, run, row, admission, action, job, project_db=project_db)
            if policy_proposal is not None and outcome == "accepted":
                if details.get("requeued") != [job] or details.get("retry_jobs") != [job]:
                    outcome, reason, details = "rejected", "Policy retry exceeds the approved leaf", {}
                else:
                    details["policy_proposal"] = policy_proposal
                    if observer_proposal is not None:
                        details["observer_proposal"] = observer_proposal
                    if automatic_policy is not None:
                        details["automatic_policy"] = automatic_policy
            if outcome == "accepted" and action == "cancel-slot" and observer_proposal is not None:
                from . import collective
                plan = json.loads(row["plan"])
                selected = next(item for item in plan["jobs"] if item["id"] == job)
                verified = collective.slot_proposal(plan, run, observer_proposal.get("observer"), selected,
                    details["slot_cancellation"]["attempt"], expected, list(journal.matching_events(db, run)))
                if observer_proposal != verified:
                    raise ValueError("Observer cancellation does not match this exact active slot")
                details["observer_proposal"] = verified
            if outcome == "accepted" and action in DISPATCH:
                details["pending_admission"] = True
        if stale:
            kind = "control-stale"
        elif action == "recover" and outcome == "rejected" and admission is not None:
            kind = "control-blocked"
        else:
            kind = "control-" + outcome
        event = journal.event(db, run, kind, job=job, action=action, expected=expected, reason=reason, **details)
        response = dict(action=action, outcome=outcome, reason=reason, event=event, **details)
        db.execute("INSERT INTO controls VALUES (?,?,?,?,?)", (*args, journal.encoded(response)))
        if project_db is not None:
            db.commit()
    return response


def control(project, run, action, *, revision, job=None, dispatch=True, allow_attempt_progress=False, policy_proposal=None,
            observer_proposal=None, automatic_policy=None):
    """Apply an observed control revision once. Resume and retry dispatch their queued work."""
    if action not in ACTIONS or (action in ("retry", "withdraw", "cancel-slot")) != (job is not None):
        raise ValueError("Select a supported run control and specify a job only for retry, withdraw or cancel-slot")
    if type(allow_attempt_progress) is not bool or (allow_attempt_progress and action not in ("pause", "cancel")):
        raise ValueError("Only pause or cancel may allow intervening attempt progress")
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError("Supply the run revision from current status")
    validate(HASH, run, "run ID")
    if job is not None:
        validate(KEY, job, "job ID")
    if policy_proposal is not None:
        validate(HASH, policy_proposal, "policy proposal digest")
        if action != "retry" or allow_attempt_progress:
            raise ValueError("A policy proposal supports only an exact retry")
    if observer_proposal is not None and action == "cancel-slot":
        if not isinstance(observer_proposal, dict) or not isinstance(observer_proposal.get("action"), dict):
            raise ValueError("Expected an exact observer cancellation proposal")
    elif observer_proposal is not None:
        from . import collective
        if not isinstance(observer_proposal, dict) or policy_proposal is None:
            raise ValueError("Observer intervention requires the existing retry policy")
        verified = collective.retry_admission(project, run, observer_proposal.get("observer"), observer_proposal.get("id"))
        if (verified != observer_proposal or verified["policy_proposal"] != policy_proposal or
                verified["action"]["job"] != job or verified["action"]["revision"] != revision):
            raise ValueError("Observer intervention does not match this exact retry")
    if automatic_policy is not None:
        from . import policy
        view = policy.inspect(project, run)
        if (dispatch or observer_proposal is not None or not view["policy"] or
                view["policy"]["mode"] != "automatic" or view["digest"] != policy_proposal or
                view["action"] is None or view["action"] != automatic_policy or
                view["action"]["job"] != job or view["revision"] != revision):
            raise ValueError("Automatic retry does not match the approved current rule")
    workspace = journal.location(project)
    try:
        response = record_control(project, workspace, run, action, revision, job,
                                  allow_attempt_progress=allow_attempt_progress,
                                  **({"policy_proposal": policy_proposal} if policy_proposal is not None else {}),
                                  **({"observer_proposal": observer_proposal} if observer_proposal is not None else {}),
                                  **({"automatic_policy": automatic_policy} if automatic_policy is not None else {}))
    except ValueError as error:
        if str(error) == registration.JOURNAL_MISMATCH:
            registration.record_issue(workspace, run, str(error))
        raise
    if dispatch and action in DISPATCH and response["outcome"] == "accepted":
        result = scheduler.execute(project, run, expected=response["event"])
    else:
        result = journal.status(project, run)
    return dict(result, control=response)
