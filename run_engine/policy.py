"""Bounded, preapproved retry rules over the ordinary run control path.

No second scheduler, implicit native session continuation or generated code.
Preview is read-only. Rule decisions require explicit advance unless the
exact plan opted into automatic settled-leaf retries at approval.
"""
import json
from datetime import datetime, timezone

from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import contracts, journal, recovery, review, scheduler

VERSION = 1
MAX_RULES = 16


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid " + label)
    return value


def freeze(plan, requested):
    if not isinstance(requested, dict) or set(requested) - {"mode", "jobs", "max_retries", "cooldown_seconds", "repeat_failure_limit", "cycle_window"}:
        raise ValueError("Unsupported retry policy fields")
    if "work_contract" not in plan or "amendment" in plan or "delegation" in plan:
        raise ValueError("Retry policy requires an ordinary cumulative work contract")
    mode = requested.get("mode", "propose")
    if mode not in ("propose", "rule", "automatic"):
        raise ValueError("Retry policy must be propose, rule or automatic")
    jobs = requested.get("jobs")
    if (not isinstance(jobs, list) or not 1 <= len(jobs) <= MAX_RULES or
            any(not isinstance(key, str) for key in jobs) or len(set(jobs)) != len(jobs)):
        raise ValueError("Select unique ordered retry policy jobs")
    prerequisites = {dep for item in plan["jobs"] for dep in item["needs"]}
    eligible = {item["id"] for item in plan["jobs"] if item["kind"] in ("tool", "harness") and
                item["id"] not in prerequisites and not item.get("candidate") and "acceptance" not in item and
                "mcp" not in item and "observe_jobs" not in item and "adaptive_gate" not in item}
    if not set(jobs) <= eligible:
        raise ValueError("Retry rules support only ordinary report/check leaves, not edits, protected candidate or native-tool work")
    # Preserve historical rule/propose contracts, but a new automatically
    # dispatched retry may not replay a correlated wait or external action.
    if mode == "automatic" and any(item["id"] in jobs and any(key in item for key in
            ("quorum", "request_gate", "managed_reply", "fresh_action", "restart_context")) for item in plan["jobs"]):
        raise ValueError("Automatic retry requires an ordinary leaf without a correlated wait or external action")
    max_retries = integer(requested.get("max_retries", 1), 1, MAX_RULES, "retry step limit")
    cooldown = integer(requested.get("cooldown_seconds", 0), 0, 3600, "retry cooldown")
    repeated = integer(requested.get("repeat_failure_limit", 2), 1, 3, "repeated failure limit")
    cycle = {}
    if "cycle_window" in requested:
        cycle = dict(cycle_window=integer(requested["cycle_window"], 2, 8, "oscillation window"))
    return dict(version=VERSION, mode=mode, jobs=list(jobs), max_retries=max_retries, **cycle,
                cooldown_seconds=cooldown, repeat_failure_limit=repeated,
                work_contract_sha256=digest(plan["work_contract"]), trigger="settled-failed-leaf",
                action="retry", dispatch="automatic-settled-existing-control" if mode == "automatic" else "explicit-advance-existing-control")


def require(plan):
    if "retry_policy" not in plan:
        return
    actual = plan["retry_policy"]
    if not isinstance(actual, dict):
        raise ValueError("Invalid frozen retry policy")
    expected = freeze(plan, {key: actual.get(key) for key in
        ("mode", "jobs", "max_retries", "cooldown_seconds", "repeat_failure_limit", "cycle_window") if key in actual})
    if actual != expected:
        raise ValueError("Frozen retry policy changed")


def failed_fingerprint(db, run, attempt):
    # Compare observable reasons/results, not attempt IDs or elapsed times.
    result = json.loads(attempt["result"] or "{}")
    # Reasons can include the unique process/scratch path. This is a bounded
    # observable repeat detector, not a proof of semantic progress.
    receipt = result.get("receipt") or {}
    events = list(journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-failed"))
    reason = events[0]["details"].get("reason") if len(events) == 1 else None
    return digest(dict(state=attempt["state"], reason=result.get("reason") or reason,
                       disposition=receipt.get("disposition"), outputs=receipt.get("outputs")))


def failure_cycle(fingerprints, window):
    """Return the period of a repeated contiguous failure cycle, or None.

    Most-recent-first sequences are sufficient. Ignore period one: the
    existing repeated-failure guard owns that threshold. No semantic progress
    is inferred from differing fingerprints.
    """
    for period in range(2, min(window, len(fingerprints) // 2) + 1):
        first = fingerprints[:period]
        if len(set(first)) > 1 and first == fingerprints[period:2 * period]:
            return period
    return None


def inspect(project, run):
    workspace = journal.location(project)
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        contracts.require(plan)
        require(plan)
        rule = plan.get("retry_policy")
        revision = journal.revision(db, run)
        result = dict(run=run, revision=revision, state=row["state"], policy=rule,
                      action=None, digest=None, authority="operator-only")
        if rule is None:
            return dict(result, reason="No approved retry policy")
        if rule["mode"] == "automatic":
            result["authority"] = "approved-automatic-settled-leaf-retry"
        if journal.superseded_by(db, run) or review.recorded_verdict(db, run):
            return dict(result, reason="Run is superseded or already has a human verdict")
        if row["state"] != "failed" or row["owner"] is not None or journal.dispatch_intent(db, run, row["state"], revision):
            return dict(result, reason="Wait for a settled failed run without a pending launch")
        try:
            scheduler.current_inputs(project, plan, project_db, workspace_db=db)
        except (ValueError, OSError) as error:
            return dict(result, reason=str(error))
        # Count even accepted but not yet admitted retries: no refund for an
        # uncertain launch and no extra quota when the operator retries manually.
        accepted = [json.loads(item[0]) for item in db.execute(
            "SELECT response FROM controls WHERE run=? AND action='retry'", (run,))]
        used = sum(item["outcome"] == "accepted" for item in accepted)
        result["used_steps"] = used
        result["resources"] = contracts.reservation(plan, contracts.counts(db, run))
        if used >= rule["max_retries"]:
            return dict(result, reason="Retry policy step limit reached")
        if "cycle_window" in rule:
            # Each leaf has at most three attempts. A useful cycle detector
            # must consider the whole controller, not an unreachable four-
            # attempt oscillation on one leaf. Reset on a successful policy
            # job; only completed failure observations count.
            fingerprints = []
            terminal = [event for event in journal.matching_events(db, run) if event["job"] in rule["jobs"] and
                        event["kind"] in ("attempt-failed", "attempt-passed", "attempt-cancelled", "attempt-interrupted", "attempt-blocked")]
            for event in reversed(terminal[-2 * rule["cycle_window"]:]):
                if event["kind"] != "attempt-failed":
                    break
                attempt = db.execute("SELECT id,state,result FROM attempts WHERE run=? AND id=? AND job=?",
                                     (run, event["attempt"], event["job"])).fetchone()
                if attempt is None or attempt["state"] != "failed":
                    return dict(result, reason="Missing exact oscillation evidence")
                fingerprints.append(digest(dict(job=event["job"], failure=failed_fingerprint(db, run, attempt))))
            period = failure_cycle(fingerprints, rule["cycle_window"])
            if period is not None:
                return dict(result, reason="Observed failure oscillation circuit breaker",
                            oscillation=dict(period=period, fingerprints=fingerprints[:2 * period]))
        states = {item["id"]: item["state"] for item in db.execute("SELECT id,state FROM jobs WHERE run=?", (run,))}
        blocked = []
        for key in rule["jobs"]:
            if states.get(key) != "failed":
                continue
            attempts = db.execute("SELECT id,state,result FROM attempts WHERE run=? AND job=? ORDER BY rowid DESC", (run, key)).fetchall()
            if not attempts or attempts[0]["state"] != "failed":
                blocked.append(dict(job=key, reason="No settled failed attempt"))
                continue
            events = list(journal.matching_events(db, run, attempt=attempts[0]["id"], kind="attempt-failed"))
            if len(events) != 1:
                blocked.append(dict(job=key, reason="Missing exact terminal failure event"))
                continue
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(events[0]["at"])).total_seconds()
            if elapsed < rule["cooldown_seconds"]:
                blocked.append(dict(job=key, reason="Retry cooldown has not elapsed"))
                continue
            fingerprint = failed_fingerprint(db, run, attempts[0])
            repeated = 0
            for attempt in attempts:
                if attempt["state"] != "failed" or failed_fingerprint(db, run, attempt) != fingerprint:
                    break
                repeated += 1
            if repeated >= rule["repeat_failure_limit"]:
                blocked.append(dict(job=key, reason="Repeated failure circuit breaker"))
                continue
            outcome, reason, details = recovery.retry_plan(db, run, plan, key, project=project)
            if outcome != "accepted" or details.get("requeued") != [key] or details.get("retry_jobs") != [key]:
                blocked.append(dict(job=key, reason=reason or "Retry would affect work outside the selected leaf"))
                continue
            action = dict(action="retry", job=key, attempt=attempts[0]["id"], trigger_event=events[0]["id"],
                          repeated_failures=repeated, policy_sha256=digest(rule), run=run, revision=revision,
                          used_steps=used, resources=result["resources"])
            return dict(result, action=action, digest=digest(action), blocked=blocked,
                        reason="Approved retry rule eligible" if rule["mode"] in ("rule", "automatic") else "Manual retry proposal only")
        return dict(result, blocked=blocked, reason="No eligible failed leaf; retain current evidence")


def admission(project, run, approval):
    validate(HASH, approval, "retry policy proposal digest")
    view = inspect(project, run)
    if view["digest"] != approval or view["action"] is None:
        raise ValueError("Retry policy proposal changed or is no longer eligible")
    if view["policy"]["mode"] not in ("rule", "automatic"):
        raise ValueError("Propose-only policy does not authorize a rule step; use the ordinary manual control")
    return view["action"]


def advance(project, run, approval):
    action = admission(project, run, approval)
    # Exact run revision is checked again under the ordinary journal reservation.
    return recovery.control(project, run, "retry", revision=action["revision"], job=action["job"],
                            policy_proposal=approval)


def automatic_step(project, run, settlement):
    """Called only after this scheduler has settled its own execution.

    No polling through a cooldown, no new plan, no unapproved retry. A
    concurrent operator change invalidates the exact revision rather than
    causing an automatic re-proposal.
    """
    view = inspect(project, run)
    if (view["revision"] != settlement or not view["policy"] or
            view["policy"]["mode"] != "automatic" or view["action"] is None):
        return None
    action = view["action"]
    return recovery.control(project, run, "retry", revision=action["revision"], job=action["job"],
                            policy_proposal=view["digest"], automatic_policy=action, dispatch=False)["control"]


def drive(project, run, approval):
    """Foreground opt-in rule controller, bounded by the pinned rule and journal.

    Never wait out a cooldown, poll a model or automatically start a new run.
    An external change between steps is handled by exact admission, not retried.
    """
    action = admission(project, run, approval)
    initial = inspect(project, run)
    if initial["digest"] != approval:
        raise ValueError("Retry policy proposal changed")
    maximum = initial["policy"]["max_retries"] - action["used_steps"]
    steps = []
    current = initial
    stop = "Approved retry steps exhausted"
    for _ in range(maximum):
        try:
            result = advance(project, run, current["digest"])
        except ValueError as error:
            stop = str(error)
            break
        control = result["control"]
        steps.append(dict(proposal=current["digest"], job=current["action"]["job"],
                          outcome=control["outcome"], event=control.get("event"), state=result["state"]))
        if control["outcome"] != "accepted":
            stop = control.get("reason") or "Retry refused"
            break
        current = inspect(project, run)
        if current["action"] is None:
            stop = current["reason"]
            break
    return dict(run=run, steps=steps, stop=stop, current=inspect(project, run),
                authority="explicit-foreground-preapproved-retry-only")
