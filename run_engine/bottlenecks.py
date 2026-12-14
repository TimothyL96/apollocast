"""Conservative timing projections from retained local observations, never provider estimates."""
import math
from collections import defaultdict

from . import trace


def distribution(values, unknown):
    values = sorted(values)
    def percentile(q):
        return values[math.ceil(q * len(values)) - 1] if values else None
    return dict(known=len(values), unknown=unknown, p50_ms=percentile(.5), p95_ms=percentile(.95),
                max_ms=values[-1] if values else None)


def dependency_graph(plan, attempts):
    # Unselected optional reports are not prerequisites of a claimed reader.
    # An unclaimed barrier has unknown selection; retain its possible edges.
    selected = {item["job"]: {r["job"] for r in item["quorum"]["selected"]}
                for item in attempts.values() if "quorum" in item}
    return {job["id"]: [key for key in job["needs"]
            if job["id"] not in selected or key not in job.get("quorum", {}).get("members", [])
            or key in selected[job["id"]]] for job in plan["jobs"]}


def work_path(plan, attempts, complete):
    # A weighted static dependency path, not an inferred provider schedule.
    # Only known elapsed claim-to-terminal intervals contribute to the weight.
    weights = defaultdict(int)
    known, incomplete = set(), set()
    for item in attempts.values():
        elapsed = trace.elapsed(item["claimed_at"], item["ended_at"])
        if elapsed is None:
            incomplete.add(item["job"])
        else:
            weights[item["job"]] += elapsed
            known.add(item["job"])
    graph = dependency_graph(plan, attempts)
    pending = set(graph)
    paths = {}
    while pending:
        ready = sorted(key for key in pending if all(dep in paths for dep in graph[key]))
        if not ready:
            return dict(coverage="unknown-graph", jobs=[], observed_weight_ms=None, unknown_jobs=sorted(pending))
        for key in ready:
            prior = max((paths[dep] for dep in graph[key]), default=(0, ()))
            paths[key] = (prior[0] + weights[key], (*prior[1], key))
            pending.remove(key)
    unknown = sorted((set(graph) - known) | incomplete)
    weight, path = max(paths.values(), default=(0, ()))
    return dict(coverage="complete-static-weights" if complete and not unknown else "partial-observed-weights",
                jobs=list(path) if known else [], observed_weight_ms=weight if known else None,
                unknown_jobs=unknown, method="sum-of-observed-claim-durations-on-dependency-path",
                actual_wall_clock_critical_path="not-established")


def occupancy(attempts, slots, complete):
    """Count elapsed time once per interval, including overlapping claims.

    Missing settlement, clock regressions or impossible overlap invalidate
    the aggregate. A saturated run need not have any work waiting.
    """
    points = defaultdict(int)
    unknown = 0
    for attempt in attempts.values():
        start, end = trace.at(attempt["claimed_at"]), trace.at(attempt["ended_at"])
        if start is None or end is None or start > end:
            unknown += 1
            continue
        points[start] += 1
        points[end] -= 1
    totals = defaultdict(int)
    active = 0
    previous = None
    for stamp in sorted(points):
        if previous is not None:
            totals[active] += round((stamp - previous).total_seconds() * 1000)
        active += points[stamp]
        previous = stamp
    valid = complete and not unknown and points and max(totals, default=0) <= slots
    return dict(coverage="complete" if valid else "partial" if attempts or not complete else "not-started",
                unknown_intervals=unknown, basis="journal-claim-to-settlement",
                busy_ms=sum(ms for n, ms in totals.items() if n) if valid else None,
                overlap_ms=sum(ms for n, ms in totals.items() if n > 1) if valid else None,
                at_capacity_ms=totals.get(slots, 0) if valid else None)


def project(plan, events, attempts, states, complete):
    graph = dependency_graph(plan, attempts)
    completed, controls, waits, peaks = {}, {}, [], {}
    unknown_waits = 0
    admitted = None
    for event in events:
        kind, job, details, at = (event[k] for k in ("kind", "job", "details", "at"))
        if kind == "control-accepted" and details.get("action") == "retry":
            controls[event["id"]] = details.get("requeued", [])
        elif kind == "run-started":
            admitted = at
            for key in controls.get(details.get("intent"), []):
                completed.pop(key, None)
        elif kind in ("job-passed", "attempt-passed", "job-carried"):
            completed[job] = at
        elif kind in ("job-pending", "job-failed", "job-blocked", "job-cancelled", "job-interrupted",
                      "attempt-failed", "attempt-blocked", "attempt-cancelled", "attempt-interrupted", "attempt-deferred"):
            completed.pop(job, None)
        elif kind == "attempt-started":
            needs = graph[job]
            if admitted is not None and all(key in completed for key in needs):
                times = [admitted, *(completed[key] for key in needs)]
                anchor = max(times, key=trace.at)
                elapsed = trace.elapsed(anchor, at)
            else:
                elapsed = None
            if elapsed is None:
                unknown_waits += 1
            else:
                waits.append(elapsed)
            active = details.get("active")
            if isinstance(active, dict):
                for scope in ("run", "project", "workspace"):
                    count = active.get(scope)
                    if type(count) is int and 1 <= count <= plan[scope + "_slots"]:
                        peaks[scope] = max(peaks.get(scope, 0), count)
    execution = [trace.elapsed(item["dispatched_at"], item["ended_at"]) for item in attempts.values()]
    preparation = [trace.elapsed(item["claimed_at"], item["dispatched_at"]) for item in attempts.values()]
    blocked = [dict(job=key, nonpassing_prerequisites=[dep for dep in graph[key] if states.get(dep) != "passed"])
               for key in graph if states.get(key) == "blocked"]
    def series(items):
        known = [value for value in items if value is not None]
        return distribution(known, len(items) - len(known))
    return dict(coverage="retained-complete" if complete else "partial-retained",
                occupancy=occupancy(attempts, plan["run_slots"], complete),
                dependency_work_path=work_path(plan, attempts, complete),
                ready_to_claim=dict(**distribution(waits, unknown_waits),
                    basis="latest-run-admission-and-observed-prerequisite-pass; includes-local-wait-not-provider-queue"),
                preparation=series(preparation), execution=series(execution),
                observed_active_peaks={scope: peaks.get(scope) for scope in ("run", "project", "workspace")},
                blocked_dependencies=blocked, provider_queue="unknown", tool_contention="unknown")


def admission_time(events, complete, state):
    """Observed scheduler admission intervals, never CPU or provider time.

    An interrupted admission without verified exit makes the aggregate unknown.
    A cancelled-before-start run has zero admissions, not a timed execution.
    """
    began = None
    known, unknown = [], 0
    uncertain = False
    starts = 0
    for event in events:
        kind = event["kind"]
        if kind == "run-started":
            if began is not None:
                unknown += 1
            began = event["at"]
            starts += 1
        elif kind == "run-interrupted":
            if began is not None:
                unknown += 1
                began = None
            uncertain = True
        elif kind in ("run-completed", "run-failed", "run-blocked", "run-paused", "run-cancelled", "run-satisfied"):
            if began is not None:
                duration = trace.elapsed(began, event["at"])
                if duration is None:
                    unknown += 1
                else:
                    known.append(duration)
                began = None
            elif kind not in ("run-paused", "run-cancelled"):
                uncertain = True
    if began is not None:
        unknown += 1
    verified = complete and not uncertain and not unknown and state not in ("running", "pausing", "cancelling", "interrupted")
    return dict(observed_admissions=starts, settled_intervals=len(known), unknown_intervals=unknown,
                observed_settled_ms=sum(known) if known else None,
                total_ms=sum(known) if verified and starts else None,
                coverage="complete" if verified and starts else "not-started" if verified else "partial",
                basis="sum-of-local-scheduler-admission-intervals; excludes-time-between-admissions")
