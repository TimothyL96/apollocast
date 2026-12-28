"""Explain the frozen plan before approval. This module never alters the plan or grants."""

from collections import defaultdict, deque
import sqlite3
import unicodedata

from . import contracts, resource_history, tasks, usage_limits


def stages(jobs):
    """Longest prerequisite chain in a DAG and parallel opportunities by ready layer."""
    children = defaultdict(list)
    remaining = {}
    level = {}
    for item in jobs:
        needs = set(item["needs"])
        remaining[item["id"]] = len(needs)
        for dependency in needs:
            children[dependency].append(item["id"])
    ready = deque(k for k, v in remaining.items() if v == 0)
    while ready:
        parent = ready.popleft()
        depth = level.setdefault(parent, 1)
        for child in children[parent]:
            level[child] = max(level.get(child, 1), depth + 1)
            remaining[child] -= 1
            if not remaining[child]:
                ready.append(child)
    if any(remaining.values()):
        raise ValueError("Cannot estimate an incomplete or cyclic work graph")
    return level


def scoped_limits(project, buckets, outputs):
    if not buckets:
        return [], []
    try:
        account = usage_limits.status(project)
    except (OSError, ValueError, sqlite3.Error):
        return [], ["Account usage unavailable. Recheck limits before Start."]
    windows, warnings = [], []
    for route in sorted({route for route, model, protected in buckets}):
        hold = account["holds"].get(route)
        if hold:
            warnings.append(route + " held for " + hold["reason"])
    for rule, view in zip(account["policy"]["rules"], account["windows"]):
        if rule.get("project", account["project"]) != account["project"]:
            continue
        charges = [
            dict(protected=protected, starts=count, output=outputs.get((route, model, protected), 0))
            for (route, model, protected), count in buckets.items()
            if route in rule["routes"] and rule.get("model", model) == model
        ]
        if not charges:
            continue
        needed = sum(i["starts"] for i in charges)
        ordinary = sum(i["starts"] for i in charges if not i["protected"])
        risk = needed > view["remaining"] or ordinary > view["ordinary"] or view["active"] >= rule["parallel"]
        token_risk = []
        if "input_tokens" in rule:
            token_risk.append("Input tokens cannot be bounded from the request byte limit. Dispatch will be held.")
        if "output_tokens" in rule:
            required = [i["output"] for i in charges]
            if view.get("output_tokens") is None or any(cap is None for cap in required):
                token_risk.append("Output token capacity is unknown. Recheck the shared limit before Start.")
            elif sum(required) + view["output_tokens"] > rule["output_tokens"]:
                token_risk.append("The planned output token caps exceed this window’s remaining allowance.")
        warnings.extend(token_risk)
        windows.append(
            dict(
                name=rule.get("name", "Shared capacity"),
                available=view["remaining"],
                ordinary=view["ordinary"],
                first_attempt_cap=needed,
                alert=view["alert"],
                resets_at=view["resets_at"],
                risk=risk or bool(token_risk),
            )
        )
        if risk:
            warnings.append("Current launch capacity may run out before this plan finishes.")
    return windows, list(dict.fromkeys(warnings))


def describe(project, plan, readiness):
    jobs = plan["jobs"]
    members = {s["id"]: s for s in plan["assignment"]["team"]["nodes"]}
    owner = tasks.primary_seat(plan)
    unresolved = any(job.get("unresolved_dependencies") for job in jobs)
    levels = {} if unresolved else stages(jobs)
    layers, writers, readers, buckets = (defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(int))
    helpers, checks, blocked = [], [], []
    approval_blocked = checks_pending = False
    cohorts = defaultdict(list)
    outputs = {}
    direct_cap = native_count = total_bytes = 0
    for job in jobs:
        key, seat = job["id"], job["seat"]
        report = readiness.get(key, {})
        if report.get("approval_blocked"):
            approval_blocked = True
        if report.get("status") == "checks-required" and not report.get("approval_blocked"):
            checks_pending = True
        elif not report.get("ready"):
            blocked.append(key)
        if "merge" in job:
            continue
        if job["kind"] == "tool" or "acceptance" in job:
            checks.append(key)
            if job["kind"] == "tool":
                continue
        else:
            if key in levels:
                layers[levels[key]].add(seat)
        effective = members.get(seat, {}).get("effective", {})
        requested = job.get("direct", {}).get("requested", {})
        harness = effective.get("harness")
        direct = job.get("direct")
        cap = direct["limits"]["max_calls"] if direct else 1
        if direct:
            provider = requested.get("provider")
            route = "direct/" + provider if provider else None
            direct_cap += cap
        else:
            route = "native/" + (harness or "unknown")
            native_count += 1
        if route:
            model = requested.get("model") or effective.get("model") or ""
            bucket = (route, model, "acceptance" in job)
            buckets[bucket] += cap
            if direct:
                tokens = direct["limits"].get("max_output_tokens")
                prior = outputs.get(bucket, 0)
                outputs[bucket] = prior + cap * tokens if tokens is not None and prior is not None else None
            purpose = "verification" if "acceptance" in job else "primary" if owner == seat else "helper"
            cohorts[(resource_history.feature(members.get(seat), job, purpose), route, model)].append(key)
        for path in job.get("write_paths", []) + job.get("new_paths", []):
            writers[unicodedata.normalize("NFC", path).casefold()].add(key)
        for file in job.get("files", []):
            readers[file["path"]].add(key)
            total_bytes += file["bytes"]
        if seat != owner and "acceptance" not in job:
            helpers.append(
                dict(
                    job=key,
                    seat=seat,
                    kind=job["kind"],
                    route=route or "Direct API · provider required",
                    starts=cap,
                    read_files=len(job.get("files", [])),
                    prerequisites=job["needs"],
                )
            )
    overlaps = [sorted(v) for v in writers.values() if len(v) > 1]
    slots = min(plan[k] for k in ("run_slots", "project_slots", "workspace_slots"))
    parallel = min(max([len(v) for v in layers.values()] or [0]), slots)
    windows, warnings = scoped_limits(project, buckets, outputs)
    if unresolved:
        mode, reason = "incomplete", "Resolve missing prerequisites to estimate concurrency."
    elif not (direct_cap or native_count):
        mode, reason = "checks-only", "The selected checks can run without a model."
    elif not helpers:
        mode, reason = "single", "A single owner covers the planned work. Preserve independent checks."
    elif any("quorum" in job for job in jobs):
        mode, reason = "selective", "This plan joins responses by quorum. Inspect disagreements before accepting work."
    elif overlaps:
        mode, reason = "selective", "Writes overlap. Name one integration owner and verify the combined change."
    elif parallel > 1:
        mode, reason = (
            "parallel",
            "Different seats can work at the same dependency depth with disjoint planned writes.",
        )
    else:
        mode, reason = (
            "selective",
            "Dependencies or available slots limit parallel work. Keep each helper’s scope narrow.",
        )
    if approval_blocked:
        warnings.append("Resolve job readiness before approving this plan.")
    if helpers and warnings:
        warnings.append("Consider deferring optional helpers. Keep all mandatory checks.")
    if checks_pending:
        warnings.append("Task readiness lists the checks due at approval or Start.")
    reserve = contracts.reservation(plan, {})
    return dict(
        mode=mode,
        reason=reason,
        owner=owner,
        helpers=helpers,
        checks=checks,
        dependency_depth=max(levels.values(), default=None),
        parallel_opportunity=parallel,
        overlapping_writes=overlaps,
        shared_read_paths=sum(len(ids) > 1 for ids in readers.values()),
        source_bytes=total_bytes,
        first_attempt_direct_call_cap=direct_cap,
        first_attempt_native_launches=native_count,
        provider_remaining=None,
        spend=None,
        protected=reserve,
        windows=windows,
        observations=resource_history.lookup(project, cohorts),
        warnings=warnings,
        blocked=blocked,
        basis="First attempts only. Retries and internal calls by installed agents are additional.",
        authority="advice only",
    )
