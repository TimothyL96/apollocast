"""Ordered, preapproved observation and action stages. No new dispatch authority."""

import json

from tool_catalog.checks import KEY, digest, validate as validate_field
from . import journal


def validate(policy, jobs):
    if not isinstance(policy, dict) or set(policy) - {"first_success", "milestones", "stop_on_repeat", "rearm_below", "cooldown_stages", "stop_on_increase"} != {"jobs", "max_activations"}:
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
    if type(policy.get("first_success", False)) is not bool:
        raise ValueError("Select a boolean first-success policy")
    if policy.get("first_success"):
        gates = [jobs[key].get("adaptive_gate", {}) for key in keys]
        if (any("source" not in gate for gate in gates) or len({gate["source"] for gate in gates}) != 1
                or len({jobs[key]["seat"] for key in keys}) != len(keys)
                or "milestones" in policy):
            raise ValueError("Fallback requires distinct report seats with a shared origin and no milestone chain")
    if "milestones" in policy:
        markers = policy["milestones"]
        if (not isinstance(markers, list) or not 1 <= len(markers) <= 32 or
                any("adaptive_gate" not in jobs[key] for key in keys)):
            raise ValueError("Choose one to 32 milestones for adaptive report stages only")
        for marker in markers:
            validate_field(KEY, marker, "progress milestone")
        if len(set(markers)) != len(markers):
            raise ValueError("Choose distinct progress milestones")
    if type(policy.get("stop_on_repeat", False)) is not bool:
        raise ValueError("Choose whether to stop on identical report bytes")
    cooldown = policy.get("cooldown_stages", 0)
    if type(cooldown) is not int or not 0 <= cooldown < len(keys):
        raise ValueError("Cooldown must leave room for the first stage")
    if type(policy.get("stop_on_increase", False)) is not bool:
        raise ValueError("Choose whether to stop on rising resource usage")
    if "rearm_below" in policy or policy.get("stop_on_increase"):
        reset = policy.get("rearm_below")
        thresholds = [jobs[key].get("adaptive_gate", jobs[key].get("observer_trigger")) for key in keys]
        if any(not isinstance(rule, dict) or not isinstance(rule.get("resource_gate"), dict)
               or type(rule["resource_gate"].get("minimum")) is not int for rule in thresholds):
            raise ValueError("Resource controls require a numeric minimum at each stage")
        gates = [rule["resource_gate"] for rule in thresholds]
        if any(gate != gates[0] for gate in gates):
            raise ValueError("Use the same resource condition at every stage")
        if "rearm_below" in policy and (type(reset) is not int or not 1 <= reset < gates[0]["minimum"]):
            raise ValueError("Reset must be below the resource minimum")
        sizes = set()
        for key, rule in zip(keys, thresholds):
            observer = "observer_trigger" in jobs[key]
            subjects = jobs[key].get("observe_jobs") if observer else rule.get("watch", [])
            if not isinstance(subjects, list):
                raise ValueError("Each stage requires a list of watched tasks")
            sizes.add(len(subjects) + (0 if observer else 1))
        if "window" not in gates[0] and len(sizes) > 1:
            raise ValueError("Resource conditions require comparable window sizes")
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


def reported_progress(raw, markers):
    """Project only approved indices. A report cannot certify a criterion."""
    from .structured_reports import strict_object
    try:
        document = strict_object(raw)
    except ValueError:
        return None
    values = document.get("milestones")
    if (set(document) - {"milestones", "report"} or not isinstance(document.get("report", ""), str)
            or not isinstance(values, list) or len(values) > len(markers)
            or any(not isinstance(value, str) or value not in markers for value in values)
            or len(set(values)) != len(values)):
        return None
    return [i for i, marker in enumerate(markers) if marker in values]


def progress_stop(prior, markers):
    last = set()
    for item in prior:
        if item["state"] == "skipped":
            continue
        if item.get("progress") is None:
            return "unknown-progress"
        current = set(item["progress"])
        if last - current:
            return "reported-regression"
        if current == last:
            return "no-new-milestone"
        if len(current) == len(markers):
            return "all-milestones-reported"
        last = current
    return "eligible"


def apply(policy, prior, proof):
    used = sum(item["attempt"] is not None for item in prior)
    reason = "eligible"
    fallback = policy.get("first_success")
    allowed = ("passed", "skipped", "failed") if fallback else ("passed", "skipped")
    if fallback and any(item["state"] == "passed" for item in prior):
        reason = "settled-by-peer"
    elif any(item["state"] not in allowed for item in prior):
        reason = "prior-failure"
    elif used >= policy["max_activations"]:
        reason = "activation-limit"
    elif policy.get("stop_on_repeat"):
        reports = [item["report"] for item in prior if "report" in item]
        if len(set(reports)) != len(reports):
            reason = "repeated-report"
    if reason == "eligible" and policy.get("milestones"):
        reason = progress_stop(prior, policy["milestones"])
    if reason == "eligible" and policy.get("stop_on_increase"):
        values = [item["value"] for item in prior]
        resource = proof["resource"]
        values.append(resource["value"] if resource["coverage"] == "complete" else None)
        if any(a is not None and b is not None and b > a for a, b in zip(values, values[1:])):
            reason = "resource-increase"
    cooldown = policy.get("cooldown_stages", 0)
    if reason == "eligible" and cooldown and any(item["attempt"] for item in prior[-cooldown:]):
        reason = "cooldown"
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
        if (policy.get("stop_on_repeat") or policy.get("milestones") or policy.get("first_success")) and state == "passed":
            from . import review
            result = db.execute("SELECT result FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
            candidate = json.loads(result[0])["candidate"]
            if project is None or end["details"].get("candidate") != candidate["sha256"]:
                raise ValueError("Cannot verify prior stage report")
            raw = review.candidate_report_bytes(project, run, attempt, candidate)
            if "milestones" in policy:
                record["progress"] = reported_progress(raw, policy["milestones"])
            record["report"] = candidate["sha256"]
        if "rearm_below" in policy or policy.get("stop_on_increase"):
            resource = expected["resource"]
            record["value"] = resource["value"] if resource["coverage"] == "complete" else None
        prior.append(record)
    return apply(policy, prior, proof)
