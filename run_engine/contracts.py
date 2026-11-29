"""Optional deterministic G07 work contract over the existing frozen plan.

A reservation is a journal attempt, not an inference request or a token estimate.
Legacy plans retain their exact serialized form and existing limits.
"""

from collections import Counter

from tool_catalog.checks import digest
from .limits import MAX_JOBS

VERSION = 1
MAX_ACTIVATIONS = MAX_JOBS * 3


def freeze(plan, requested):
    if not isinstance(requested, dict) or set(requested) - {"max_activations", "max_attempts_per_job", "participation"}:
        raise ValueError("Unsupported work contract field or hard limit")
    if requested.get("participation", "exact") != "exact":
        raise ValueError("Only exact static job participation is supported")
    if plan["satisfaction"]:
        raise ValueError("Exact participation is incompatible with conditional satisfaction skipping")
    jobs = plan["jobs"]
    cap = requested.get("max_attempts_per_job", 3)
    total = requested.get("max_activations", len(jobs) * cap if type(cap) is int else 0)
    if type(cap) is not int or not 1 <= cap <= 3:
        raise ValueError("Per-job activation limit must be one to three")
    if type(total) is not int or not len(jobs) <= total <= min(MAX_ACTIVATIONS, len(jobs) * cap):
        raise ValueError("Activation limit must reserve at least one claim for every required job")
    assignment = plan["assignment"]
    team = assignment["team"]
    return dict(version=VERSION, participation="exact", max_activations=total, max_attempts_per_job=cap,
                required_jobs=sorted(j["id"] for j in jobs), required_seats=sorted({j["seat"] for j in jobs}),
                assignment_revision=assignment["revision"], source_revision=plan["commit"],
                goal_sha256=digest({k: assignment[k] for k in ("title", "criteria")}),
                configuration_sha256=digest(team),
                evaluator_sha256=digest(plan.get("review")),
                job_manifest_sha256=digest(jobs),
                enforcement="journal-claims", usage_limit="unsupported")


def require(plan):
    if "work_contract" not in plan:
        return
    actual = plan["work_contract"]
    if not isinstance(actual, dict) or "amendment" in plan:
        raise ValueError("Cumulative bounded contracts do not yet support amendment")
    expected = freeze(plan, {key: actual.get(key) for key in (
        "max_activations", "max_attempts_per_job", "participation")})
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
    return dict(claimed=sum(used.values()), remaining=remaining, protected_unstarted=reserve,
                discretionary=max(0, remaining - reserve),
                by_job={key: used.get(key, 0) for key in contract["required_jobs"]},
                max_activations=contract["max_activations"], unit="journal-claims")


def admission_problem(plan, used, requested):
    """Check a set of future claims while preserving all unstarted required jobs."""
    contract = plan.get("work_contract")
    if contract is None:
        return None
    proposed = Counter(used)
    for key in requested:
        if key not in contract["required_jobs"]:
            return "Job is outside the approved work contract"
        proposed[key] += 1
        if proposed[key] > contract["max_attempts_per_job"]:
            return "Work contract per-job activation limit reached"
    remaining = reservation(plan, proposed)
    if remaining["remaining"] < remaining["protected_unstarted"]:
        return "Work contract activation limit or protected reserve reached"
    return None
