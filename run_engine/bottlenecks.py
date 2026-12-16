"""Conservative timing projections from retained local observations, never provider estimates."""
import math
from datetime import timedelta
from collections import Counter, defaultdict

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


def wait_overlap(plan, attempts, windows, complete, unknown_waits):
    """Classify observed post-dependency wait without attributing its cause.

    Categories are mutually exclusive per waiting attempt. Totals sum waiting
    time across attempts, so overlapping waits can exceed wall-clock time.
    Every retained claim and waiting window must be complete and consistent.
    """
    unknown = dict(coverage="partial", waits=len(windows), total_ms=None,
                   same_seat_only_ms=None, run_capacity_only_ms=None, both_ms=None,
                   neither_ms=None, basis="sum-per-attempt-post-dependency-waits",
                   causation="not-established")
    if not complete or unknown_waits or len(windows) != len(attempts):
        return unknown
    seats = {job["id"]: job["seat"] for job in plan["jobs"]}
    slots = plan["run_slots"]
    intervals = []
    for key, attempt in attempts.items():
        start = trace.at(attempt.get("claimed_at"))
        end = trace.at(attempt.get("ended_at"))
        job = attempt.get("job")
        if start is None or end is None or start > end or job not in seats:
            return unknown
        intervals.append((key, seats[job], start, end))
    if not intervals:
        return dict(unknown, coverage="not-started")
    # Apply all starts and ends at the same instant together. Half-open
    # intervals make touching claims and zero-length waits unambiguous.
    points = defaultdict(lambda: {"active": Counter(), "waiting": Counter()})
    for _, seat, start, end in intervals:
        points[start]["active"][seat] += 1
        points[end]["active"][seat] -= 1
    ids = set()
    for window in windows:
        key, job = window.get("attempt"), window.get("job")
        start, end = trace.at(window.get("start")), trace.at(window.get("end"))
        item = attempts.get(key)
        if (key in ids or not item or job not in seats or item.get("job") != job or
                start is None or end is None or start > end or end != trace.at(item.get("claimed_at"))):
            return unknown
        ids.add(key)
        points[start]["waiting"][seats[job]] += 1
        points[end]["waiting"][seats[job]] -= 1
    active, waiting = Counter(), Counter()
    active_total = waiting_total = same_waiting = 0
    totals = dict(same_seat_only_ms=0, run_capacity_only_ms=0, both_ms=0, neither_ms=0)
    previous = None
    for stamp in sorted(points):
        if previous is not None:
            micros = (stamp - previous) // timedelta(microseconds=1)
            if active_total == slots:
                totals["both_ms"] += micros * same_waiting
                totals["run_capacity_only_ms"] += micros * (waiting_total - same_waiting)
            else:
                totals["same_seat_only_ms"] += micros * same_waiting
                totals["neither_ms"] += micros * (waiting_total - same_waiting)
        changes = points[stamp]
        for seat in changes["active"].keys() | changes["waiting"].keys():
            same_waiting -= waiting[seat] if active[seat] else 0
            active_delta, waiting_delta = changes["active"][seat], changes["waiting"][seat]
            active[seat] += active_delta
            waiting[seat] += waiting_delta
            active_total += active_delta
            waiting_total += waiting_delta
            if active[seat] < 0 or active[seat] > 1 or waiting[seat] < 0:
                return unknown
            same_waiting += waiting[seat] if active[seat] else 0
        if active_total < 0 or active_total > slots or waiting_total < 0:
            return unknown
        previous = stamp
    if active_total or waiting_total or same_waiting:
        return unknown
    # Accumulate exact integer microseconds before converting. No duration is
    # rounded separately at a boundary. Preserve fractions of a millisecond.
    def milliseconds(micros):
        return micros // 1000 if micros % 1000 == 0 else micros / 1000
    return dict(unknown, **{**{key: milliseconds(value) for key, value in totals.items()},
                            "coverage": "complete", "total_ms": milliseconds(sum(totals.values()))})


def observed_path(graph, attempts, windows, admissions, complete):
    """Follow the last prerequisite to settle, including measured local waits."""
    unknown = dict(coverage="unknown", jobs=[], elapsed_ms=None, steps=[])
    by_job = {item["job"]: item for item in attempts.values()}
    ready = {window["job"]: window for window in windows}
    if (not complete or len(admissions) != 1 or not graph or set(by_job) != set(graph)
            or len(attempts) != len(graph) or set(ready) != set(graph) or len(windows) != len(graph)):
        return unknown
    for key, item in by_job.items():
        if (item.get("state") != "passed" or trace.elapsed(item["claimed_at"], item["ended_at"]) is None
                or ready[key]["end"] != item["claimed_at"] or ready[key]["attempt"] not in attempts
                or attempts[ready[key]["attempt"]] is not item):
            return unknown
    def end(key):
        return trace.at(by_job[key]["ended_at"])
    steps, seen = [], set()
    candidates = list(graph)
    latest = max(candidates, key=end)
    while candidates:
        key = max(candidates, key=end)
        if key in seen:
            return unknown
        seen.add(key)
        item = by_job[key]
        wait = ready[key]
        prior = graph[key]
        expected = by_job[max(prior, key=end)]["ended_at"] if prior else admissions[0]
        delay = trace.elapsed(expected, item["claimed_at"])
        if delay is None or trace.at(wait["start"]) != trace.at(expected):
            return unknown
        steps.append(dict(job=key, attempt=wait["attempt"], wait_ms=delay,
                          active_ms=trace.elapsed(item["claimed_at"], item["ended_at"]),
                          tied_with=sorted(k for k in candidates if k != key and end(k) == end(key))))
        candidates = prior
    steps.reverse()
    return dict(coverage="single-admission", jobs=[step["job"] for step in steps], steps=steps,
                elapsed_ms=trace.elapsed(admissions[0], by_job[latest]["ended_at"]))


def tool_overlap(plan, attempts, complete):
    """Simultaneous dispatch intervals do not establish an internal tool queue."""
    tools = {j["id"]: j["tool_sha256"] for j in plan["jobs"] if j.get("tool_sha256")}
    groups = defaultdict(dict)
    for key, item in attempts.items():
        if item["job"] in tools:
            groups[tools[item["job"]]][key] = dict(item, claimed_at=item["dispatched_at"])
    return [dict(tool_sha256=key, **occupancy(items, plan["run_slots"], complete))
            for key, items in sorted(groups.items())]


def tool_waits(plan, attempts, windows, complete):
    """Measure mandatory seat exclusion while the same tool is dispatched."""
    pins = {job["id"]: (job["seat"], job["tool_sha256"])
            for job in plan["jobs"] if job.get("tool_sha256")}
    unknown = dict(coverage="unknown", wait_ms=None, affected=None, internal_queue="unknown")
    if not pins or not complete:
        return unknown
    intervals = defaultdict(list)
    for key, item in attempts.items():
        if item["job"] not in pins:
            continue
        start, end = trace.at(item["dispatched_at"]), trace.at(item["ended_at"])
        claimed = trace.at(item["claimed_at"])
        if not start or not end or not claimed or not claimed <= start <= end:
            return unknown
        intervals[pins[item["job"]]].append((start, end, key))
    if not intervals:
        return unknown
    # Each seat is exclusive. Intersect dispatch intervals only with waits
    # on that same seat and version, never with all overlapping tool jobs.
    for entries in intervals.values():
        entries.sort()
        if any(a[1] > b[0] for a, b in zip(entries, entries[1:])):
            return unknown
    blocked = Counter()
    for window in windows:
        job = window["job"]
        if job not in pins:
            continue
        left, right = trace.at(window["start"]), trace.at(window["end"])
        for start, end, owner in intervals[pins[job]]:
            if start >= right:
                break
            duration = min(end, right) - max(start, left)
            if duration > timedelta(0) and owner != window["attempt"]:
                blocked[window["attempt"]] += duration // timedelta(microseconds=1)
    return dict(coverage="complete", wait_ms=sum(blocked.values()) / 1000, affected=len(blocked),
                basis="exclusive-seat-same-tool-dispatch", internal_queue="unknown")


def failure_links(plan, events, complete):
    """Only connect recorded hard-prerequisite blocks to earlier failures."""
    if not complete:
        return dict(coverage="partial", links=[], unresolved=None)
    specs = {job["id"]: job for job in plan["jobs"]}
    last, links, unresolved = {}, [], 0
    for event in events:
        kind, key = event["kind"], event["job"]
        if key not in specs:
            continue
        if kind in ("job-pending", "job-carried", "attempt-started", "attempt-deferred"):
            last.pop(key, None)
        if kind == "job-blocked" and event["details"].get("reason") == "A prerequisite did not pass":
            job = specs[key]
            hard = set(job["needs"]) - set(job.get("quorum", {}).get("members", []))
            causes = [last[dep] for dep in sorted(hard) if dep in last]
            if not causes or "adaptive_gate" in job or "observer_trigger" in job:
                unresolved += 1
            elif len(links) < 256:
                links.append(dict(job=key, event=event["id"], prerequisites=causes[:32]))
                unresolved += max(0, len(causes) - 32)
            else:
                unresolved += 1
        if kind.startswith(("job-", "attempt-")) and kind.split("-", 1)[1] in trace.JOB_TERMINAL:
            if kind.endswith("-passed"):
                last.pop(key, None)
            else:
                last[key] = dict(job=key, event=event["id"], attempt=event.get("attempt"), kind=kind)
    return dict(coverage="partial" if unresolved else "complete", links=links, unresolved=unresolved)


def project(plan, events, attempts, states, complete):
    graph = dependency_graph(plan, attempts)
    completed, controls, waits, peaks, windows = {}, {}, [], {}, []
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
                windows.append(dict(attempt=event.get("attempt"), job=job, start=anchor, end=at))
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
    waits_by_slot = wait_overlap(plan, attempts, windows, complete, unknown_waits)
    kinds = {job["id"]: job.get("kind") for job in plan["jobs"]}
    by_route = {}
    for route, local in (("local_tool", True), ("harness", False)):
        selected = [item for item in attempts.values() if kinds[item["job"]] is not None
                    and (kinds[item["job"]] == "tool") == local]
        intervals = [trace.elapsed(item["dispatched_at"], item["ended_at"]) for item in selected]
        by_route[route] = dict(attempts=len(selected), latency=series(intervals),
                               observed_ms=sum(value for value in intervals if value is not None)
                               if any(value is not None for value in intervals) else None)
    return dict(coverage="retained-complete" if complete else "partial-retained",
                occupancy=occupancy(attempts, plan["run_slots"], complete),
                wait_overlap=waits_by_slot, dispatch_by_route=by_route,
                failure_links=failure_links(plan, events, complete),
                observed_path=observed_path(graph, attempts, windows,
                    [event["at"] for event in events if event["kind"] == "run-started"], complete),
                tool_overlap=tool_overlap(plan, attempts, complete),
                dependency_work_path=work_path(plan, attempts, complete),
                ready_to_claim=dict(**distribution(waits, unknown_waits),
                    basis="latest-run-admission-and-observed-prerequisite-pass; includes-local-wait-not-provider-queue"),
                preparation=series(preparation), execution=series(execution),
                observed_active_peaks={scope: peaks.get(scope) for scope in ("run", "project", "workspace")},
                blocked_dependencies=blocked, provider_queue="unknown",
                tool_contention=tool_waits(plan, attempts, windows, waits_by_slot["coverage"] == "complete"))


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
