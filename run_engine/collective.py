"""Operator-only collective projections and evidence-directed candidate comparison.

No observer output grants authority, dispatches a model, or bypasses review.
The same project journal and verified candidate reconstruction remain authoritative.
"""
import hashlib
import json

from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from tool_catalog.registry import stored
from . import graph, journal, review, trace


ADVICE = {"attempt-failed": "inspect-failed-attempt", "attempt-interrupted": "reconcile-ownership",
          "attempt-lease-unconfirmed": "reconcile-ownership", "job-blocked": "inspect-blocker"}
FINAL = {"completed", "satisfied", "failed", "blocked", "cancelled"}


def inspect(project, run, *, observer=None, after=0, through=None, limit=50):
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
    team = plan["assignment"]["team"]
    graph.require_plan(plan)
    if observer is None:
        if after or through is not None or limit != 50:
            raise ValueError("Select an observer to page observed events")
        return dict(run=run, graph=graph.projection(team), authority="operator-only")
    policies = {item["seat"]: item for item in graph.observers(team)}
    if not isinstance(observer, str) or observer not in policies:
        raise ValueError("No configured metadata observer with that ID")
    policy = policies[observer]
    trace.number(limit, "limit", 1, trace.PAGE_LIMIT)
    view = trace.read(project, run, after=after, through=through, limit=min(limit, policy["limit"]))
    visible = []
    owners = {item["id"]: item["seat"] for item in plan["jobs"]}
    ready = policy["cadence"] == "live" or view["summary"]["state"] in FINAL
    if ready:
        for event in view["events"]:
            subject = owners.get(event["job"])
            if subject not in policy["subjects"] or event["kind"] not in policy["events"]:
                continue
            item = {key: event[key] for key in ("cursor", "id", "at", "kind", "job", "attempt", "state")}
            item["subject"] = subject
            if policy["mode"] == "advisory" and event["kind"] in ADVICE:
                item["advice"] = dict(action=ADVICE[event["kind"]], authority="operator-proposal-only")
            visible.append(item)
    return dict(run=run, observer=policy, through=view["through"], cursor=view["cursor"],
                next_after=view["next_after"] if ready else None,
                status="observed-metadata" if ready else "waiting-for-final-state",
                coverage=view["summary"]["coverage"], observations=visible, authority="operator-only",
                native_exposure="not-performed")


def retry_proposal(project, run, observer):
    """Bind one observed failure to the already approved retry policy.

    The observer never authorizes the retry. The operator must select the exact
    proposal, and ordinary revision/capacity admission still governs execution.
    """
    from . import policy
    selected = policy.inspect(project, run)
    action = selected["action"]
    if action is None or selected["policy"]["mode"] != "rule":
        raise ValueError("No eligible preapproved retry rule for observer intervention")
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        graph.require_plan(plan)
        configured = next((p for p in graph.observers(plan["assignment"]["team"]) if p["seat"] == observer), None)
        job = next((j for j in plan["jobs"] if j["id"] == action["job"]), None)
        if (not configured or configured["mode"] != "advisory" or not job or job["seat"] not in configured["subjects"] or
                "attempt-failed" not in configured["events"] or journal.revision(db, run) != action["revision"] or
                (configured["cadence"] == "final" and row["state"] not in FINAL)):
            raise ValueError("Observer has no eligible scoped failure observation at this revision")
        events = list(journal.matching_events(db, run, attempt=action["attempt"], kind="attempt-failed"))
        if len(events) != 1 or events[0]["id"] != action["trigger_event"] or events[0]["job"] != job["id"]:
            raise ValueError("Observer failure evidence changed")
    doc = dict(version=1, run=run, observer=observer, observation=action["trigger_event"], subject=job["seat"],
               subscription=digest(configured), policy_proposal=selected["digest"], action=action,
               authority="operator-confirmation-required-no-observer-grant")
    return dict(id=digest(doc), **doc)


def retry_admission(project, run, observer, approval):
    validate(HASH, approval, "observer retry proposal digest")
    proposed = retry_proposal(project, run, observer)
    if proposed["id"] != approval:
        raise ValueError("Observer intervention proposal changed")
    return proposed


def retry_observed(project, run, observer, approval):
    from . import recovery
    proposed = retry_admission(project, run, observer, approval)
    action = proposed["action"]
    return recovery.control(project, run, "retry", revision=action["revision"], job=action["job"],
                            policy_proposal=proposed["policy_proposal"], observer_proposal=proposed)


OBSERVED_TERMINAL = {"attempt-" + state: state for state in ("passed", "failed", "blocked", "cancelled", "interrupted")}
OBSERVED_TERMINAL.update({"job-" + state: state for state in ("blocked", "skipped", "cancelled", "interrupted")})


def conditional_field(job):
    return "observer_trigger" if "observer_trigger" in job else "adaptive_gate" if "adaptive_gate" in job else None


def conditional_spec(job):
    if "observer_trigger" in job:
        return job["observer_trigger"], job["observe_jobs"]
    raw = job["adaptive_gate"]
    trigger = dict(events=raw["events"], minimum=raw.get("minimum", 1))
    if "veto_events" in raw:
        trigger["veto_events"] = raw["veto_events"]
    return trigger, graph.adaptive_waits(raw)


def advice_target(plan, observer):
    """One exact approved proposal, without its task text or source files."""
    targets = [job for job in plan["jobs"] if observer["id"] in
               job.get("adaptive_gate", {}).get("council", {}).get("advisors", [])]
    if not targets:
        return None
    if len(targets) != 1:
        raise ValueError("Advisor may address only one approved action")
    target, = targets
    return dict(action=target["id"], proposal=digest(target), kind=target["adaptive_gate"]["kind"])


def council_decision(project, db, run, plan, job, terminal):
    """Read exact recorded observer advice, not private subject report text.

    All advisors settle first. An invalid/unavailable response or any explicit
    opposition holds the action. Abstention is not support. Distinct seats
    and attempts do not establish statistical independence or factual truth.
    """
    from . import context, scheduler, structured_reports
    gate = job["adaptive_gate"]
    council = gate["council"]
    if project is None or plan is None:
        raise ValueError("Council evidence requires the approved project and plan")
    jobs = {item["id"]: item for item in plan["jobs"]}
    votes = []
    for key in council["advisors"]:
        origin = terminal[key]
        record = dict(origin, seat=jobs[key]["seat"], recommendation="unavailable")
        if origin["state"] == "passed":
            row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=? AND state='passed'",
                             (run, origin["attempt"], key)).fetchone()
            result = json.loads(row["result"])
            candidate = result["candidate"]
            events = list(journal.matching_events(db, run, attempt=origin["attempt"], kind="attempt-passed"))
            if len(events) != 1 or events[0]["id"] != origin["event"] or events[0]["details"].get("candidate") != candidate["sha256"]:
                raise ValueError("Advisory report lifecycle changed")
            raw = review.candidate_report_bytes(project, run, origin["attempt"], candidate)
            observation = observation_snapshot(db, run, plan, jobs[key], origin["attempt"])
            dispatch = list(journal.matching_events(db, run, attempt=origin["attempt"], kind="attempt-dispatched"))
            expected = dict(sha256=digest(observation), events=len(observation["events"]),
                            total=observation["total"], jobs=observation["jobs"])
            if len(dispatch) != 1 or dispatch[0]["details"].get("observer_metadata") != expected:
                raise ValueError("Advisory observation exposure changed")
            # The council must bind the complete approved advisory prompt, not
            # merely a report containing the expected proposal identifier.
            advisor = jobs[key]
            seat = next(item for item in plan["assignment"]["team"]["nodes"] if item["id"] == advisor["seat"])
            context.require_manifest(seat, advisor)
            prompt = scheduler.instruction(project, plan, advisor, seat, [], observation=observation)
            proof = context.proof(run, advisor, origin["attempt"], hashlib.sha256(prompt.encode("utf-8")).hexdigest())
            if (dispatch[0]["details"].get("context_proof") != proof or result.get("context_proof") != proof or
                    events[0]["details"].get("context_proof") != proof["id"]):
                raise ValueError("Advisory prompt exposure changed")
            record["report_sha256"] = candidate["sha256"]
            record["proposal"] = advice_target(plan, jobs[key])["proposal"]
            try:
                value = structured_reports.strict_object(raw)
                if (set(value) != {"version", "kind", "action", "proposal", "recommendation"} or
                        type(value["version"]) is not int or value["version"] != 1 or
                        value["kind"] != "adaptive-advice" or value["action"] != job["id"] or
                        value["proposal"] != record["proposal"] or
                        value["recommendation"] not in ("support", "oppose", "abstain")):
                    raise ValueError("Advisory response does not bind the approved action")
                record["recommendation"] = value["recommendation"]
            except (ValueError, TypeError, KeyError):
                record["recommendation"] = "invalid"
        votes.append(record)
    support = sum(item["recommendation"] == "support" for item in votes)
    opposing = sum(item["recommendation"] == "oppose" for item in votes)
    unavailable = sum(item["recommendation"] in ("invalid", "unavailable") for item in votes)
    if unavailable:
        reason = "missing-or-invalid-advice"
    elif opposing:
        reason = "opposing-advice"
    elif support < council["minimum_support"]:
        reason = "insufficient-support"
    else:
        reason = "support-threshold-reached"
    return dict(votes=votes, support=support, opposing=opposing, unavailable=unavailable,
                minimum_support=council["minimum_support"], selected=reason == "support-threshold-reached",
                reason=reason, authority="preapproved-action-only; advice-not-independent-verification")


def observer_decision(db, run, job, *, before=None, project=None, plan=None):
    """Pin a metadata-only decision over distinct settled, immutable subjects.

    No report text, provider status or new permissions are inferred. The frozen
    one-claim contract prevents retries from changing the selected observations.
    """
    trigger, subjects = conditional_spec(job)
    selected = set(subjects)
    terminal, starts = {}, {}
    boundary = before is None
    for event in journal.matching_events(db, run):
        if event["id"] == before:
            boundary = True
            break
        key, kind, attempt = event["job"], event["kind"], event["attempt"]
        if key not in selected:
            continue
        if kind == "attempt-started":
            if key in starts or not attempt:
                raise ValueError("Observer subject has duplicate or invalid claims")
            starts[key] = attempt
            terminal.pop(key, None)
        elif kind in ("job-pending", "attempt-deferred", "attempt-lease-unconfirmed"):
            terminal.pop(key, None)
        elif kind in OBSERVED_TERMINAL:
            if key in terminal or (kind.startswith("attempt-") and starts.get(key) != attempt):
                raise ValueError("Observer subject terminal evidence changed")
            terminal[key] = dict(job=key, event=event["id"], kind=kind, attempt=attempt,
                                 state=OBSERVED_TERMINAL[kind])
    if not boundary or set(terminal) != selected:
        raise ValueError("Observer subjects have not all settled at the decision boundary")
    for key, record in terminal.items():
        row = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        if row is None or row["state"] != record["state"]:
            raise ValueError("Observer subject state changed")
        if record["attempt"] is not None:
            row = db.execute("SELECT job,state FROM attempts WHERE run=? AND id=?", (run, record["attempt"])).fetchone()
            if row is None or row["job"] != key or row["state"] != record["state"]:
                raise ValueError("Observer subject attempt changed")
    gate = job.get("adaptive_gate")
    origins = graph.adaptive_sources(gate) if gate else subjects
    matched = [key for key in origins if terminal[key]["kind"] in trigger["events"]]
    selected = len(matched) >= trigger["minimum"] and (not gate or gate["source"] in matched)
    proof = dict(trigger=trigger, sources=[terminal[key] for key in origins], matched=matched, selected=selected)
    if "veto_events" in trigger:
        vetoed = [key for key in origins if terminal[key]["kind"] in trigger["veto_events"]]
        proof.update(vetoed=vetoed, selected=selected and not vetoed)
    if gate and "council" in gate:
        council = council_decision(project, db, run, plan, job, terminal)
        proof.update(council=council, selected=proof["selected"] and council["selected"])
    return proof


def observer_proof(db, run, job, attempt=None, *, project=None, plan=None):
    events = [e for e in journal.matching_events(db, run, kind="attempt-started" if attempt else "job-skipped")
              if e["job"] == job["id"] and e["attempt"] == attempt]
    if len(events) != 1:
        raise ValueError("Missing or duplicate conditional observer decision")
    proof = observer_decision(db, run, job, before=events[0]["id"], project=project, plan=plan)
    if proof["selected"] != bool(attempt) or events[0]["details"].get(conditional_field(job)) != proof:
        raise ValueError("Conditional observer decision changed")
    return proof


def adaptive_snapshot(db, run, plan, job, attempt, *, project=None):
    graph.require_adaptive_gate(plan["assignment"]["team"], plan["jobs"], job)
    proof = observer_proof(db, run, job, attempt, project=project, plan=plan)
    result = dict(kind=job["adaptive_gate"]["kind"], origin=proof["sources"][0],
                  scope="approved-metadata-only-no-origin-report", authority="frozen-optional-action")
    if "watch" in job["adaptive_gate"]:
        result.update(watched=proof["sources"][1:], matched=proof["matched"], minimum=proof["trigger"]["minimum"])
    # Do not forward private advice or its individual votes to the worker.
    if "council" in proof:
        result["council"] = dict(support=proof["council"]["support"], minimum_support=proof["council"]["minimum_support"],
                                 authority="advice-threshold-only")
    return result


def observation_snapshot(db, run, plan, job, attempt=None):
    """Materialize only the selected passing attempts' bounded lifecycle metadata."""
    expected = graph.observer_inputs(plan["assignment"]["team"], plan["jobs"], job)
    if expected is None or expected != job.get("observer_input"):
        raise ValueError("Observer input changed")
    owners = {item["id"]: item["seat"] for item in plan["jobs"]}
    if "observer_trigger" in job:
        if attempt is None:
            raise ValueError("Conditional observer needs an exact claim")
        proof = observer_proof(db, run, job, attempt)
        sources = {item["job"]: item for item in proof["sources"]}
        visible, count = [], 0
        for event in journal.matching_events(db, run):
            if event["kind"] == "attempt-started" and event["attempt"] == attempt:
                break
            key = event["job"]
            if key not in sources or event["kind"] not in expected["events"]:
                continue
            source = sources[key]
            if (source["attempt"] is not None and event["attempt"] == source["attempt"]) or event["id"] == source["event"]:
                count += 1
                if len(visible) < expected["limit"]:
                    visible.append(dict(id=event["id"], at=event["at"], kind=event["kind"], job=key,
                                        attempt=event["attempt"], subject=owners[key]))
        return dict(run=run, jobs=expected["jobs"], events=visible, total=count, truncated=count > len(visible),
                    coverage="selected-settled-subject-metadata-only", authority=expected["authority"],
                    trigger={key: proof[key] for key in ("trigger", "matched", "selected")})
    attempts = {}
    for key in expected["jobs"]:
        state = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        attempt = db.execute("SELECT id,state FROM attempts WHERE run=? AND job=? ORDER BY rowid DESC LIMIT 1", (run, key)).fetchone()
        if state is None or state["state"] != "passed" or attempt is None or attempt["state"] != "passed":
            raise ValueError("Observed prerequisite must have a current local passing attempt")
        events = list(journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-passed"))
        if len(events) != 1 or events[0]["job"] != key:
            raise ValueError("Observed prerequisite lifecycle evidence changed")
        attempts[key] = attempt["id"]
    visible = []
    count = 0
    for event in journal.matching_events(db, run):
        key = event["job"]
        if key not in attempts or event["attempt"] != attempts[key] or event["kind"] not in expected["events"]:
            continue
        count += 1
        if len(visible) < expected["limit"]:
            visible.append(dict(id=event["id"], at=event["at"], kind=event["kind"], job=key,
                                attempt=event["attempt"], subject=owners[key]))
    return dict(run=run, jobs=expected["jobs"], events=visible, total=count, truncated=count > len(visible),
                coverage="selected-current-passing-attempt-metadata-only", authority=expected["authority"])


def check_identity(job):
    return digest({k: job[k] for k in ("tool", "tool_sha256", "input_sha256", "check")})


def evaluator_contract(plan):
    """Comparable only for the same protected deterministic candidate checks.

    Include check source/tool identity and exact requested criteria, not provider
    or author identity. Additional report judgments never substitute for checks.
    """
    if not plan.get("delivery") or not plan.get("review", {}).get("delivery"):
        raise ValueError("Comparison requires approved combined-candidate review plans")
    jobs = {job["id"]: job for job in plan["jobs"]}
    criteria = []
    for criterion in plan["review"]["criteria"]:
        checks = []
        for key in criterion["evidence"]:
            job = jobs[key]
            if job.get("candidate") and job.get("tool_sha256") and job.get("check"):
                checks.append(check_identity(job))
        if not checks:
            raise ValueError("Every comparison criterion needs a pinned candidate evaluator")
        criteria.append(dict(id=criterion["id"], requested=criterion["requested"], checks=sorted(set(checks))))
    return dict(base=plan["commit"], goal={key: plan["assignment"][key] for key in ("title", "criteria")},
                criteria=sorted(criteria, key=lambda item: item["id"]))


def evaluator(plan):
    return digest(evaluator_contract(plan))


def protected_observations(project_db, run, plan, report, *, fresh_only=False):
    """Read only current, independently reconstructed, completed check receipts.

    Failed checks may block downstream review jobs; those missing jobs do not
    erase a verified counterexample. Unavailable processes and stale inputs
    are not experimental counterexamples. Do not expose tool output text.
    """
    handoff = report["handoff"]
    candidate = handoff.get("delivery")
    if (candidate is None or report.get("superseded_by") or
            handoff["state"] not in ("completed", "failed", "blocked", "satisfied") or
            any(issue in handoff["issues"] for issue in ("stale project HEAD", "stale assignment revision",
                                                        "The current project inputs could not be verified"))):
        return
    protected = {key for criterion in plan["review"]["criteria"] for key in criterion["evidence"]}
    for job in plan["jobs"]:
        key = job["id"]
        if key not in protected or not (job.get("candidate") and job.get("tool_sha256") and job.get("check")):
            continue
        item = handoff["jobs"][key]
        if fresh_only and item.get("origin") is not None:
            continue
        observation = item.get("observation") or {}
        receipt = observation.get("receipt")
        if (receipt is None or observation.get("delivery") != candidate["id"] or
                any(issue.startswith(key + ":") and issue not in (key + ": job failed", key + ": criterion failed") for issue in handoff["issues"])):
            continue
        pinned = stored(project_db, "tool_receipts", receipt["id"])
        if not pinned or digest(pinned) != receipt["id"] or pinned.get("target") != candidate["target"]:
            continue
        outputs = pinned["outputs"]
        if outputs["state"] != "exit" or type(outputs["exit_status"]) is not int:
            continue
        # Retained/carry-forward evidence is deduplicated by receipt identity,
        # not given extra weight for every run in which it appears.
        yield (candidate["target"], check_identity(job)), dict(run=run, job=key,
                attempt=item["attempt"], receipt=receipt["id"], disposition=pinned["disposition"])


def protected_conflicts(observations):
    result = []
    for (tree, check), records in sorted(observations.items()):
        if {record["disposition"] for record in records.values()} == {"pass", "fail"}:
            result.append(dict(tree=tree, check=check, observations=[records[key] for key in sorted(records)]))
    return result


def compare(project, runs, *, include_checks=False):
    """Inspect independent run candidates; never apply, merge or approve a result."""
    if not isinstance(runs, list) or not 2 <= len(runs) <= 8:
        raise ValueError("Compare two to eight distinct approved runs")
    for run in runs:
        validate(HASH, run, "candidate run")
    if len(set(runs)) != len(runs):
        raise ValueError("Candidate runs must be distinct")
    workspace = journal.location(project)
    records, expected, observations = [], None, {}
    required_checks, fresh_observations = set(), {}
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        for run in runs:
            row = journal.get_run(db, project, workspace, run)
            plan = json.loads(row["plan"])
            identity = evaluator(plan)
            if expected is not None and identity != expected:
                raise ValueError("Candidates do not have the same protected evaluation contract")
            expected = identity
            if include_checks:
                protected = {key for criterion in plan["review"]["criteria"] for key in criterion["evidence"]}
                required_checks.update(check_identity(job) for job in plan["jobs"] if job["id"] in protected and
                                       job.get("candidate") and job.get("tool_sha256") and job.get("check"))
            report = review.build_handoff(project, db, project_db, run, row)
            handoff = report["handoff"]
            criteria = {item["id"]: item["state"] for item in handoff["criteria"]}
            candidate = handoff.get("delivery")
            eligible = (candidate is not None and not handoff["issues"] and not report.get("superseded_by") and
                        handoff["state"] in ("completed", "satisfied") and all(state == "passed" for state in criteria.values()) and
                        (not report["verdict"] or report["verdict"]["verdict"] == "approved"))
            for slot, receipt in protected_observations(project_db, run, plan, report):
                observations.setdefault(slot, {}).setdefault(receipt["receipt"], receipt)
            if include_checks:
                for slot, receipt in protected_observations(project_db, run, plan, report, fresh_only=True):
                    fresh_observations.setdefault(slot, {}).setdefault(receipt["receipt"], receipt)
            records.append(dict(run=run, handoff=report["handoff_id"],
                                candidate=({k: candidate[k] for k in ("id", "base", "target", "sha256")} if candidate else None),
                                criteria=criteria, issues=handoff["issues"], eligible=eligible,
                                superseded=bool(report.get("superseded_by")),
                                human_verdict=report["verdict"]["verdict"] if report["verdict"] else None))
    conflicts = protected_conflicts(observations)
    disputed = {item["tree"] for item in conflicts}
    for item in records:
        if item["candidate"] and item["candidate"]["target"] in disputed:
            item["eligible"] = False
            item["issues"] = sorted(set(item["issues"] + ["Conflicting verified protected check results for this tree in the selected pool"]))
    eligible = [item for item in records if item["eligible"]]
    distinct = {item["candidate"]["target"] for item in eligible}
    # No scoring of confidence or count of duplicate copies. Abstain on distinct
    # passing trees; any final delivery still needs its normal human approval.
    recommendation = ("none-eligible" if not eligible else "one-eligible-tree" if len(distinct) == 1 else
                      "abstain-multiple-eligible-trees")
    result = dict(evaluator=expected, candidates=records, eligible_runs=[item["run"] for item in eligible],
                  distinct_eligible_trees=len(distinct), recommendation=recommendation,
                  authority="inspection-only-human-review-required")
    if conflicts:
        result["protected_conflicts"] = conflicts
    if include_checks:
        result["evaluation_contract"] = evaluator_contract(plan)
        result["required_checks"] = sorted(required_checks)
        result["verified_checks"] = [dict(tree=tree, check=check, observations=[records[key] for key in sorted(records)])
                                     for (tree, check), records in sorted(fresh_observations.items())]
    return result
