"""Ordered, preapproved observation and action stages. No new dispatch authority."""

import json

from tool_catalog.checks import digest
from . import journal


def validate(policy, jobs):
    if not isinstance(policy, dict) or set(policy) - {"stop_on_repeat", "rearm_below"} != {"jobs", "max_activations"}:
        raise ValueError("A controller series requires ordered jobs and an activation limit")
    keys, limit = policy["jobs"], policy["max_activations"]
    if (not isinstance(keys, list) or not 2 <= len(keys) <= 8 or
            any(not isinstance(key, str) or key not in jobs for key in keys) or
            len(set(keys)) != len(keys) or type(limit) is not int or not 1 <= limit <= len(keys)):
        raise ValueError("Select two to eight distinct stages and a limit within that count")
    for key in keys:
        job = jobs[key]
        if ("observer_trigger" in job) == ("adaptive_gate" in job):
            raise ValueError("Every series stage must be a conditional observer or adaptive report")
    if type(policy.get("stop_on_repeat", False)) is not bool:
        raise ValueError("Choose whether to stop on identical report bytes")
    if "rearm_below" in policy:
        reset = policy["rearm_below"]
        thresholds = [jobs[key].get("adaptive_gate", jobs[key].get("observer_trigger")) for key in keys]
        gates = [rule.get("resource_gate", {}) for rule in thresholds]
        if (type(reset) is not int or not 1 <= reset < gates[0].get("minimum", 0) or
                any(gate != gates[0] for gate in gates)):
            raise ValueError("Reset requires identical resource gates and a value below their minimum")
        sizes = {len(jobs[key]["observe_jobs"]) if "observer_trigger" in jobs[key]
                 else 1 + len(rule.get("watch", [])) for key, rule in zip(keys, thresholds)}
        if "window" not in gates[0] and len(sizes) > 1:
            raise ValueError("Reset requires comparable resource window sizes")
    return keys


def bind(policy, jobs):
    keys = validate(policy, jobs)
    for previous, current in zip(keys, keys[1:]):
        job = jobs[current]
        job["series_after"] = previous
        if previous not in job["needs"]:
            job["needs"].append(previous)
    return dict(policy, jobs=list(keys))


def require(plan):
    jobs = {job["id"]: job for job in plan["jobs"]}
    keys = validate(plan["series"], jobs) if "series" in plan else []
    expected = dict(zip(keys[1:], keys))
    actual = {key: job["series_after"] for key, job in jobs.items() if "series_after" in job}
    if actual != expected or any(previous not in jobs[key]["needs"] for key, previous in expected.items()):
        raise ValueError("Controller series ordering changed")


def apply(policy, prior, proof):
    used = sum(item["attempt"] is not None for item in prior)
    reason = "eligible"
    if any(item["state"] not in ("passed", "skipped") for item in prior):
        reason = "prior-failure"
    elif used >= policy["max_activations"]:
        reason = "activation-limit"
    elif policy.get("stop_on_repeat"):
        reports = [item["report"] for item in prior if "report" in item]
        if len(set(reports)) != len(reports):
            reason = "repeated-report"
    if "rearm_below" in policy and reason == "eligible":
        armed = True
        for item in prior:
            if item["attempt"] is not None:
                armed = False
            elif item["value"] is not None and item["value"] < policy["rearm_below"]:
                armed = True
        if not armed:
            reason = "awaiting-reset"
    proof["series"] = dict(position=len(prior) + 1, prior=list(prior), used=used,
                           limit=policy["max_activations"], reason=reason)
    proof["selected"] = proof["selected"] and reason == "eligible"
    return proof


def evaluate(db, run, plan, job, proof, before, project):
    """Replay every earlier decision at its original boundary, without forwarding its report."""
    from . import collective
    policy = plan.get("series")
    if not policy or job["id"] not in policy["jobs"]:
        return proof
    require(plan)
    keys = policy["jobs"][:policy["jobs"].index(job["id"])]
    if not keys:
        return apply(policy, [], proof)
    specs = {item["id"]: item for item in plan["jobs"]}
    starts, terminal = {}, {}
    for event in journal.matching_events(db, run):
        if event["id"] == before:
            break
        key, kind = event["job"], event["kind"]
        if key not in keys:
            continue
        if kind in ("attempt-started", "job-skipped"):
            if key in starts or key != keys[len(terminal)]:
                raise ValueError("Out-of-order controller decision")
            starts[key] = event
        if kind in collective.OBSERVED_TERMINAL:
            if key in terminal or key not in starts or starts[key]["attempt"] != event["attempt"]:
                raise ValueError("Controller stage has no unique matching claim")
            terminal[key] = event
    if list(terminal) != keys:
        raise ValueError("Missing prior controller settlement")
    prior = []
    for key in keys:
        start, end = starts[key], terminal[key]
        spec = specs[key]
        attempt = start["attempt"]
        state = collective.OBSERVED_TERMINAL[end["kind"]]
        expected = collective.stage_decision(db, run, spec, before=start["id"], project=project, plan=plan)
        apply(policy, prior, expected)
        actual = start["details"].get(collective.conditional_field(spec))
        attempts = list(db.execute("SELECT id,state FROM attempts WHERE run=? AND job=?", (run, key)))
        observed = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        if (not observed or observed[0] != state or expected["selected"] != bool(attempt) or
                [tuple(row) for row in attempts] != ([(attempt, state)] if attempt else []) or
                digest(actual) != digest(expected)):
            raise ValueError("Prior controller decision changed")
        record = dict(job=key, attempt=attempt, state=state)
        if policy.get("stop_on_repeat") and state == "passed":
            from . import review
            result = db.execute("SELECT result FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
            candidate = json.loads(result[0])["candidate"]
            if project is None or end["details"].get("candidate") != candidate["sha256"]:
                raise ValueError("Cannot verify prior stage report")
            review.candidate_report_bytes(project, run, attempt, candidate)
            record["report"] = candidate["sha256"]
        if "rearm_below" in policy:
            resource = expected["resource"]
            record["value"] = resource["value"] if resource["coverage"] == "complete" else None
        prior.append(record)
    return apply(policy, prior, proof)
