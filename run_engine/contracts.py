"""Optional deterministic G07 work contract over the existing frozen plan.

A reservation is a journal attempt, not an inference request or a token estimate.
Legacy plans retain their exact serialized form and existing limits.
"""

from collections import Counter

from tool_catalog.checks import digest
from .limits import MAX_JOBS
from . import quorum

VERSION = 1
MAX_ACTIVATIONS = MAX_JOBS * 3


def freeze(plan, requested):
    if not isinstance(requested, dict) or set(requested) - {"max_activations", "max_attempts_per_job", "participation", "verification_reserve", "max_depth", "required_jobs"}:
        raise ValueError("Unsupported work contract field or hard limit")
    participation = requested.get("participation", "exact")
    if participation not in ("exact", "minimum", "adaptive"):
        raise ValueError("Unknown participation contract")
    if plan["satisfaction"]:
        raise ValueError("Bounded participation is incompatible with conditional satisfaction skipping")
    jobs = plan["jobs"]
    keys = {j["id"] for j in jobs}
    required = keys
    extra = {}
    if participation == "exact":
        if "required_jobs" in requested:
            raise ValueError("Exact participation requires every frozen job")
    else:
        selected = requested.get("required_jobs")
        if (not isinstance(selected, list) or not selected or any(not isinstance(key, str) for key in selected)
                or len(set(selected)) != len(selected) or not set(selected) <= keys):
            raise ValueError("Select explicit required jobs for minimum or adaptive participation")
        required = set(selected)
        optional = keys - required
        # Optional jobs are static report leaves. They cannot be mandatory
        # verification, edit, native-tool work, prerequisites or review evidence.
        protected = {j["id"] for j in jobs if j.get("kind") != "harness" or "acceptance" in j or "mcp" in j}
        protected.update(dep for j in jobs for dep in j.get("needs", [])
                         if dep not in j.get("quorum", {}).get("members", []))
        review = plan.get("review", {})
        protected.update(review.get("authors", []))
        protected.update(dep for item in review.get("criteria", []) for dep in item.get("evidence", []))
        if optional & protected:
            raise ValueError("Optional participation is restricted to non-required ordinary report leaves")
        extra.update(eligible_jobs=sorted(keys), optional_jobs=sorted(optional),
                     admission_policy="static-frozen-leaves-no-dynamic-actions")
    quorum_members = quorum.validate_plan(plan, required)
    if quorum_members:
        extra["quorum_members"] = sorted(quorum_members)
        extra["admission_policy"] = "frozen-optional-quorum-and-leaves"
    cap = requested.get("max_attempts_per_job", 3)
    total = requested.get("max_activations", len(jobs) * cap if type(cap) is int else 0)
    if type(cap) is not int or not 1 <= cap <= 3:
        raise ValueError("Per-job activation limit must be one to three")
    if quorum_members and cap != 1:
        raise ValueError("Optional quorum currently requires one claim per frozen job")
    initial = len(required) + len(quorum_members)
    if type(total) is not int or not initial <= total <= min(MAX_ACTIVATIONS, len(jobs) * cap):
        raise ValueError("Activation limit must reserve at least one claim for every required job and quorum member")
    if "verification_reserve" in requested:
        reserve = requested["verification_reserve"]
        eligible = {j["id"] for j in jobs if j.get("kind") == "tool" or "acceptance" in j}
        if (not isinstance(reserve, dict) or not set(reserve) <= eligible or
                any(type(n) is not int or not 1 <= n <= cap for n in reserve.values()) or
                initial + sum(n - 1 for n in reserve.values()) > total):
            raise ValueError("Invalid protected verification reserve or insufficient total claims")
        extra["verification_reserve"] = dict(sorted(reserve.items()))
    if "max_depth" in requested:
        limit = requested["max_depth"]
        if type(limit) is not int or not 1 <= limit <= MAX_JOBS:
            raise ValueError("Invalid dependency depth limit")
        graph = {j["id"]: j.get("needs", []) for j in jobs}
        depths = {}
        pending = set(graph)
        while pending:
            ready = [key for key in pending if all(dep in depths for dep in graph[key])]
            if not ready:
                raise ValueError("Cannot enforce depth on an unresolved or cyclic dependency graph")
            for key in ready:
                depths[key] = 1 + max((depths[dep] for dep in graph[key]), default=0)
                pending.remove(key)
        if max(depths.values(), default=0) > limit:
            raise ValueError("Work contract dependency depth limit exceeded")
        extra["max_depth"] = limit
    assignment = plan["assignment"]
    team = assignment["team"]
    return dict(version=VERSION, participation=participation, max_activations=total, max_attempts_per_job=cap,
                required_jobs=sorted(required), required_seats=sorted({j["seat"] for j in jobs if j["id"] in required}),
                assignment_revision=assignment["revision"], source_revision=plan["commit"],
                goal_sha256=digest({k: assignment[k] for k in ("title", "criteria")}),
                configuration_sha256=digest(team),
                evaluator_sha256=digest(plan.get("review")),
                job_manifest_sha256=digest(jobs),
                enforcement="journal-claims", usage_limit="unsupported", **extra)


def require(plan):
    if "work_contract" not in plan:
        if any("quorum" in job or "request_gate" in job for job in plan["jobs"]):
            raise ValueError("Optional quorum requires a cumulative work contract")
        return
    actual = plan["work_contract"]
    if not isinstance(actual, dict) or "amendment" in plan:
        raise ValueError("Cumulative bounded contracts do not yet support amendment")
    requested = {key: actual[key] for key in (
        "max_activations", "max_attempts_per_job", "participation", "verification_reserve", "max_depth")
        if key in actual}
    if actual.get("participation") != "exact":
        requested["required_jobs"] = actual.get("required_jobs")
    expected = freeze(plan, requested)
    if actual != expected:
        raise ValueError("Frozen work contract changed")


def identity(plan, run, job):
    # Run-bound seat and task keys do not change on retry or cold reactivation.
    return dict(agent=digest(dict(run=run, seat=job["seat"])),
                task=digest(dict(run=run, job=job["id"])),
                seat=job["seat"], job=job["id"], run=run,
                manifest_sha256=digest(job))


def counts(db, run):
    # Count every reserved activation, including deferred/uncertain claims. This
    # intentionally does not refund a reservation that may have dispatched work.
    return Counter({row[0]: row[1] for row in db.execute(
        "SELECT job,count(*) FROM attempts WHERE run=? GROUP BY job", (run,))})


def reservation(plan, used):
    contract = plan.get("work_contract")
    if contract is None:
        return None
    remaining = contract["max_activations"] - sum(used.values())
    reserve = sum(used.get(key, 0) == 0 for key in contract["required_jobs"])
    quorum_reserve = sum(used.get(key, 0) == 0 for key in contract.get("quorum_members", []))
    verification = sum(max(0, n - max(1, used.get(key, 0)))
                       for key, n in contract.get("verification_reserve", {}).items())
    return dict(claimed=sum(used.values()), remaining=remaining, protected_unstarted=reserve + quorum_reserve,
                **({"protected_quorum": quorum_reserve} if "quorum_members" in contract else {}),
                **({"protected_verification": verification} if "verification_reserve" in contract else {}),
                discretionary=max(0, remaining - reserve - quorum_reserve - verification),
                by_job={key: used.get(key, 0) for key in contract.get("eligible_jobs", contract["required_jobs"])},
                max_activations=contract["max_activations"], unit="journal-claims")


def admission_problem(plan, used, requested):
    """Check a set of future claims while preserving all unstarted required jobs."""
    contract = plan.get("work_contract")
    if contract is None:
        return None
    proposed = Counter(used)
    for key in requested:
        if key not in contract.get("eligible_jobs", contract["required_jobs"]):
            return "Job is outside the approved work contract"
        proposed[key] += 1
        if proposed[key] > contract["max_attempts_per_job"]:
            return "Work contract per-job activation limit reached"
    remaining = reservation(plan, proposed)
    if remaining["remaining"] < remaining["protected_unstarted"] + remaining.get("protected_verification", 0):
        return "Work contract activation limit or protected reserve reached"
    return None
