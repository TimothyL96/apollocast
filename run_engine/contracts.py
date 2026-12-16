"""Optional deterministic G07 work contract over the existing frozen plan.

A reservation is a journal attempt, not an inference request or a token estimate.
Legacy plans retain their exact serialized form and existing limits.
"""

from collections import Counter
from datetime import datetime, timezone
import json

from tool_catalog.checks import digest
from .limits import MAX_JOBS
from . import graph, quorum

VERSION = 1
MAX_ACTIVATIONS = MAX_JOBS * 3
MAX_MANAGED_CHILDREN = 32


def parse_cutoff(value):
    if isinstance(value, str) and len(value) == 20:
        try:
            parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if parsed.isoformat().replace("+00:00", "Z") == value:
                return parsed
        except ValueError:
            pass
    raise ValueError("Use a UTC claim deadline such as 2030-01-31T16:00:00Z")


def claim_deadline(db, run, plan):
    """Intersect all ancestor deadlines. No child can extend an approved window."""
    deadlines = []
    if plan.get("delegation", {}).get("origin") is not None:
        managed_root(db, run, plan, deadlines=deadlines)
    if "claim_before" in plan.get("work_contract", {}):
        deadlines.append(plan["work_contract"]["claim_before"])
    if deadlines:
        return min(map(parse_cutoff, deadlines))


def claim_window(db, run, plan):
    cutoff = claim_deadline(db, run, plan)
    if cutoff:
        now = datetime.now(timezone.utc)
        return dict(before=cutoff.isoformat().replace("+00:00", "Z"), checked_at=now.isoformat(),
                    open=now < cutoff)


def claim_timestamp(window):
    # Journal times have millisecond precision. Never sample a second clock
    # between the deadline check and the attempt-started record.
    return datetime.fromisoformat(window["checked_at"]).isoformat(timespec="milliseconds")


def verify_window(cutoff, event):
    proof = event["details"].get("claim_window")
    if cutoff is None and proof is None:
        return
    if (cutoff is None or not isinstance(proof, dict) or set(proof) != {"before", "checked_at", "open"} or
            proof.get("open") is not True or
            proof.get("before") != cutoff.isoformat().replace("+00:00", "Z") or
            not isinstance(proof.get("checked_at"), str)):
        raise ValueError("Claim deadline evidence changed")
    checked = datetime.fromisoformat(proof["checked_at"])
    if (checked.tzinfo != timezone.utc or checked.isoformat() != proof["checked_at"] or
            checked >= cutoff or event.get("at") != claim_timestamp(proof)):
        raise ValueError("Claim time outside approved window")


def freeze(plan, requested):
    if not isinstance(requested, dict) or set(requested) - {"claim_before", "max_native_parallel", "max_native_activations", "max_activations", "max_attempts_per_job", "participation", "verification_reserve", "max_depth", "required_jobs", "group_limits", "managed_child_limit", "managed_child_max_depth", "managed_child_max_parallel"}:
        raise ValueError("Unsupported work contract field or hard limit")
    participation = requested.get("participation", "exact")
    if participation not in ("exact", "minimum", "adaptive"):
        raise ValueError("Unknown participation contract")
    if plan["satisfaction"]:
        raise ValueError("Bounded participation is incompatible with conditional satisfaction skipping")
    jobs = plan["jobs"]
    keys = {j["id"] for j in jobs}
    if len(keys) != len(jobs):
        raise ValueError("Duplicate task identity")
    required = keys
    extra = {}
    if "claim_before" in requested:
        parse_cutoff(requested["claim_before"])
        extra["claim_before"] = requested["claim_before"]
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
        # Optional ordinary report leaves and reserved conditional stages may
        # never satisfy hard dependencies, checks, edits or review evidence.
        conditional = {j["id"] for j in jobs if "observer_trigger" in j or "adaptive_gate" in j}
        protected = {j["id"] for j in jobs if j.get("kind") != "harness" or "acceptance" in j or "mcp" in j}
        protected.update(dep for j in jobs for dep in j.get("needs", [])
                         if dep not in j.get("quorum", {}).get("members", []) and
                         not (j["id"] in conditional and dep in conditional))
        review = plan.get("review", {})
        protected.update(review.get("authors", []))
        protected.update(dep for item in review.get("criteria", []) for dep in item.get("evidence", []))
        if optional & protected:
            raise ValueError("Optional participation is restricted to non-required ordinary report leaves")
        extra.update(eligible_jobs=sorted(keys), optional_jobs=sorted(optional),
                     admission_policy="static-frozen-leaves-no-dynamic-actions")
    from . import controller
    controller.require(plan)
    if "series" in plan:
        extra["series_sha256"] = digest(plan["series"])
    quorum_members = quorum.validate_plan(plan, required)
    if "exchange" in plan:
        from . import exchange
        exchange.require(plan)
        extra["exchange_sha256"] = digest(plan["exchange"])
    if quorum_members:
        extra["quorum_members"] = sorted(quorum_members)
        extra["admission_policy"] = "frozen-optional-quorum-and-leaves"
    triggered = {j["id"] for j in jobs if "observer_trigger" in j}
    actions = {j["id"] for j in jobs if "adaptive_gate" in j}
    reserved = required | triggered | actions
    if triggered:
        if triggered & required or triggered & quorum_members or any(
                not set(j["observe_jobs"]) <= reserved for j in jobs if j["id"] in triggered):
            raise ValueError("Conditional observers require reserved optional jobs and required or reserved conditional subjects")
        extra["conditional_observers"] = sorted(triggered)
    if actions:
        if actions & (required | quorum_members | triggered) or any(
                not set(graph.adaptive_waits(j["adaptive_gate"])) <= reserved for j in jobs if j["id"] in actions):
            raise ValueError("Conditional adaptive actions need reserved optional stages and required or reserved conditional sources")
        extra["conditional_actions"] = sorted(actions)
    if any((j["id"] in triggered | actions and set(j["needs"]) & (triggered | actions)) or
           any(key in j.get("adaptive_gate", {}) for key in ("watch", "veto_events", "council")) for j in jobs):
        extra["admission_policy"] = "frozen-conditional-stages"
    triggered |= actions
    cap = requested.get("max_attempts_per_job", 3)
    children = requested.get("managed_child_limit", 0)
    if "managed_child_limit" in requested:
        if (type(children) is not int or not 0 <= children <= MAX_MANAGED_CHILDREN or
                "architecture" not in plan["assignment"]["team"] or "review" not in plan or
                "delivery" in plan or "delegation" in plan):
            raise ValueError("Managed child allowance requires a reviewed ordinary graph root and a limit of zero to 32")
        extra["managed_child_limit"] = children
        if "managed_child_max_depth" in requested:
            depth = requested["managed_child_max_depth"]
            if type(depth) is not int or not 1 <= depth <= 4:
                raise ValueError("Managed child depth must be one to four")
            extra["managed_child_max_depth"] = depth
        if "managed_child_max_parallel" in requested:
            parallel = requested["managed_child_max_parallel"]
            if type(parallel) is not int or not 1 <= parallel <= min(children, plan["project_slots"], plan["workspace_slots"]):
                raise ValueError("Invalid managed descendant parallel limit")
            extra["managed_child_max_parallel"] = parallel
    elif "managed_child_max_depth" in requested or "managed_child_max_parallel" in requested:
        raise ValueError("Managed child limits need an explicit allowance")
    total = requested.get("max_activations", len(jobs) * cap + children if type(cap) is int else 0)
    if type(cap) is not int or not 1 <= cap <= 3:
        raise ValueError("Per-job activation limit must be one to three")
    graph.require_role_limits(plan, cap)
    if (quorum_members or triggered) and cap != 1:
        raise ValueError("Optional quorum and conditional observers require one claim per frozen job")
    initial = len(required) + len(quorum_members) + len(triggered)
    if type(total) is not int or not initial + children <= total <= min(MAX_ACTIVATIONS, len(jobs) * cap + children):
        raise ValueError("Activation limit must reserve at least one claim for every required job, quorum member and conditional observer")
    if "verification_reserve" in requested:
        reserve = requested["verification_reserve"]
        eligible = {j["id"] for j in jobs if j.get("kind") == "tool" or "acceptance" in j}
        if (not isinstance(reserve, dict) or not set(reserve) <= eligible or
                any(type(n) is not int or not 1 <= n <= cap for n in reserve.values()) or
                initial + children + sum(n - 1 for n in reserve.values()) > total):
            raise ValueError("Invalid protected verification reserve or insufficient total claims")
        extra["verification_reserve"] = dict(sorted(reserve.items()))
    if "max_native_parallel" in requested or "max_native_activations" in requested:
        # Count reserved work, including source-blind checks and uncertain
        # exits. A local deterministic reconstruction never calls a harness.
        native = {j["id"] for j in jobs if j["kind"] in ("harness", "edit") and "merge" not in j}
        if not native or children or "delegation" in plan:
            raise ValueError("Native limits require native jobs without managed descendants or delegation")
        mandatory = len(native & (required | triggered | quorum_members))
        mandatory += sum(n - 1 for key, n in extra.get("verification_reserve", {}).items() if key in native)
        for name, lower, upper in (
                ("max_native_parallel", 1, min(plan["run_slots"], len(native))),
                ("max_native_activations", max(1, mandatory), min(total, len(native) * cap))):
            if name in requested:
                if type(requested[name]) is not int or not lower <= requested[name] <= upper:
                    raise ValueError(f"Native limit {name} must be between {lower} and {upper} including reserves")
                extra[name] = requested[name]
        extra["native_jobs"] = sorted(native)
    if "max_depth" in requested:
        limit = requested["max_depth"]
        if type(limit) is not int or not 1 <= limit <= MAX_JOBS:
            raise ValueError("Invalid dependency depth limit")
        dependencies = {j["id"]: j.get("needs", []) for j in jobs}
        depths = {}
        pending = set(dependencies)
        while pending:
            ready = [key for key in pending if all(dep in depths for dep in dependencies[key])]
            if not ready:
                raise ValueError("Cannot enforce depth on an unresolved or cyclic dependency graph")
            for key in ready:
                depths[key] = 1 + max((depths[dep] for dep in dependencies[key]), default=0)
                pending.remove(key)
        if max(depths.values(), default=0) > limit:
            raise ValueError("Work contract dependency depth limit exceeded")
        extra["max_depth"] = limit
    assignment = plan["assignment"]
    team = assignment["team"]
    if "group_limits" in requested:
        limits = requested["group_limits"]
        if not isinstance(limits, dict) or not limits or "architecture" not in team:
            raise ValueError("Group limits need explicitly selected graph groups")
        architecture = graph.validate(team["architecture"], {seat["id"]: seat for seat in team["nodes"]})
        groups = {item["id"]: item for item in architecture["groups"]}
        if not set(limits) <= groups.keys():
            raise ValueError("Unknown resource group")
        memberships = graph.group_seats(groups)
        frozen = {}
        for key, raw in sorted(limits.items()):
            if not isinstance(raw, dict) or not raw or set(raw) - {"max_activations", "max_parallel"}:
                raise ValueError("Unsupported group limit fields")
            members = sorted(j["id"] for j in jobs if j["seat"] in memberships[key])
            if not members:
                raise ValueError("Resource group must contain approved jobs")
            mandatory = len(set(members) & (required | quorum_members | triggered))
            mandatory += sum(n - 1 for job, n in extra.get("verification_reserve", {}).items() if job in members)
            if "max_activations" in raw and (type(raw["max_activations"]) is not int or
                    not max(1, mandatory) <= raw["max_activations"] <= min(total - children, len(members) * cap)):
                raise ValueError("Group activation limit cannot cover its protected claims or exceeds its envelope")
            if "max_parallel" in raw and (type(raw["max_parallel"]) is not int or
                    not 1 <= raw["max_parallel"] <= min(plan["run_slots"], len(members))):
                raise ValueError("Invalid group parallel limit")
            frozen[key] = dict(raw, jobs=members)
        extra["group_limits"] = frozen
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
        graph.require_role_limits(plan, None)
        if "exchange" in plan or "series" in plan or any("quorum" in job or "request_gate" in job or "max_requests" in job or "observer_trigger" in job or "adaptive_gate" in job for job in plan["jobs"]):
            raise ValueError("Optional quorum requires a cumulative work contract")
        return
    actual = plan["work_contract"]
    if not isinstance(actual, dict):
        raise ValueError("Invalid bounded work contract")
    if "amendment" in plan:
        change = plan["amendment"]
        prior = change.get("prior_claims")
        if (not isinstance(prior, dict) or not set(prior) <= {job["id"] for job in plan["jobs"]} or
                any(type(value) is not int or value < 1 for value in prior.values()) or
                not set(change.get("carried", {})) <= set(prior)):
            raise ValueError("Invalid cumulative amendment claims")
    requested = {key: actual[key] for key in (
        "claim_before", "max_native_parallel", "max_native_activations", "max_activations", "max_attempts_per_job", "participation", "verification_reserve", "max_depth", "managed_child_limit", "managed_child_max_depth", "managed_child_max_parallel")
        if key in actual}
    if "group_limits" in actual:
        if (not isinstance(actual["group_limits"], dict) or
                any(not isinstance(item, dict) for item in actual["group_limits"].values())):
            raise ValueError("Invalid frozen group limits")
        requested["group_limits"] = {key: {k: v for k, v in item.items() if k != "jobs"}
                                     for key, item in actual["group_limits"].items()}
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


def bound_identities(plan, run):
    """Join each logical task to its frozen role and team without exposing instructions."""
    from team_builder import configurations, model

    contract = plan.get("work_contract")
    jobs = plan["jobs"]
    result = {job["id"]: identity(plan, run, job) for job in jobs}
    if len(result) != len(jobs):
        raise ValueError("Duplicate task identity")
    if contract is None:
        return result
    roster = model.profile_template(plan["assignment"]["team"])["nodes"]
    roles = {node["id"]: (node["role"], configurations.role_version(node)) for node in roster}
    contract_id = digest(contract)
    for job in jobs:
        item = result[job["id"]]
        if not roles and item["seat"] == "local-check" and job["kind"] == "tool":
            role, template = None, None
        elif item["seat"] in roles:
            role, template = roles[item["seat"]]
        else:
            raise ValueError("Unknown seat identity")
        item.update(kind=job["kind"], role=role, role_sha256=template,
                    team_sha256=contract["configuration_sha256"],
                    profile=plan.get("configuration_lineage", {}).get("profile"),
                    contract_sha256=contract_id)
    return result


def counts(db, run):
    # Count every reserved activation, including deferred/uncertain claims. This
    # intentionally does not refund a reservation that may have dispatched work.
    return Counter({row[0]: row[1] for row in db.execute(
        "SELECT job,count(*) FROM attempts WHERE run=? GROUP BY job", (run,))})


def amended_claims(db, run, previous, successor):
    """Pin spent claims to the same protected work, including earlier amendments."""
    from . import journal
    contract = previous.get("work_contract")
    if (not contract or not successor.get("work_contract") or contract["participation"] != "exact" or
            "managed_child_limit" in contract or "delegation" in previous or "retry_policy" in previous):
        raise ValueError("Cumulative amendment requires an exact, non-delegated work contract")

    def protected(plan):
        base = journal.base_plan(plan)
        base["work_contract"] = {k: v for k, v in plan["work_contract"].items() if k != "job_manifest_sha256"}
        base["jobs"] = [{k: v for k, v in job.items() if k != "instruction" or "acceptance" in job}
                        for job in plan["jobs"]]
        return digest(base)

    if protected(previous) != protected(successor):
        raise ValueError("Cumulative amendment must preserve the approved scope, evaluator, tasks and limits")
    verify_group_limits(db, run, previous)
    used = counts(db, run)
    used.update(previous.get("amendment", {}).get("prior_claims", {}))
    return dict(used)


def verify_ancestry(db, run, plan):
    from . import journal
    from .amendment import MAX_AMENDMENTS, verify_approval
    change = plan["amendment"]
    parent = change["parent"]
    row = db.execute("SELECT plan FROM execution WHERE id=? AND project=?", (parent, plan["project"])).fetchone()
    if not row or journal.superseded_by(db, parent) != run:
        raise ValueError("Cumulative amendment parent missing")
    prior = json.loads(row["plan"])
    depth = change["depth"]
    if (digest(prior) != parent or type(depth) is not int or not 1 <= depth <= MAX_AMENDMENTS or
            depth != prior.get("amendment", {}).get("depth", 0) + 1 or
            amended_claims(db, parent, prior, plan) != change["prior_claims"]):
        raise ValueError("Cumulative amendment claims changed")
    verify_approval(db, run, plan)


def resource_groups(contract):
    yield from contract.get("group_limits", {}).items()
    if "native_jobs" in contract:
        # The slash is not a legal group ID. Keep this limit separate from
        # organization membership while reusing its reservation and replay.
        limits = {key.replace("native_", ""): contract[key]
                  for key in ("max_native_parallel", "max_native_activations") if key in contract}
        yield "runtime/native", dict(jobs=contract["native_jobs"], **limits)


def reservation(plan, used):
    contract = plan.get("work_contract")
    if contract is None:
        return None
    change = plan.get("amendment", {})
    earlier = change.get("prior_claims", {})
    unstarted = {key for key in contract["required_jobs"] if not used.get(key) and key not in change.get("carried", {})}
    used = Counter(used) + Counter(earlier)
    remaining = contract["max_activations"] - sum(used.values())
    reserve = len(unstarted)
    quorum_reserve = sum(used.get(key, 0) == 0 for key in contract.get("quorum_members", []))
    observer_reserve = sum(used.get(key, 0) == 0 for key in contract.get("conditional_observers", []))
    action_reserve = sum(used.get(key, 0) == 0 for key in contract.get("conditional_actions", []))
    verification = sum(max(0, n - (used.get(key, 0) + int(key in unstarted)))
                       for key, n in contract.get("verification_reserve", {}).items())
    children = contract.get("managed_child_limit", 0)
    groups = {}
    for key, group in resource_groups(contract):
        members = set(group["jobs"])
        claimed = sum(used.get(job, 0) for job in members)
        required = members & (set(contract["required_jobs"]) | set(contract.get("quorum_members", [])) | set(contract.get("conditional_observers", [])) | set(contract.get("conditional_actions", [])))
        protected = sum(job in unstarted or not used.get(job) for job in required)
        protected += sum(max(0, n - (used.get(job, 0) + int(job in unstarted))) for job, n in
                         contract.get("verification_reserve", {}).items() if job in members)
        groups[key] = dict(claimed=claimed, protected=protected, **group)
        if "max_activations" in group:
            groups[key]["remaining"] = group["max_activations"] - claimed
            groups[key]["discretionary"] = max(0, group["max_activations"] - claimed - protected)
    return dict(claimed=sum(used.values()), remaining=remaining,
                **({"prior_claims": sum(earlier.values())} if "prior_claims" in change else {}),
                protected_unstarted=reserve + quorum_reserve + observer_reserve + action_reserve,
                **({"protected_actions": action_reserve} if "conditional_actions" in contract else {}),
                **({"protected_observers": observer_reserve} if "conditional_observers" in contract else {}),
                **({"protected_managed_children": children} if "managed_child_limit" in contract else {}),
                **({"groups": groups} if groups else {}),
                **({"protected_quorum": quorum_reserve} if "quorum_members" in contract else {}),
                **({"protected_verification": verification} if "verification_reserve" in contract else {}),
                discretionary=max(0, remaining - reserve - quorum_reserve - observer_reserve - action_reserve - verification - children),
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
        if proposed[key] + plan.get("amendment", {}).get("prior_claims", {}).get(key, 0) > contract["max_attempts_per_job"]:
            return "Work contract per-job activation limit reached"
    for policy in plan.get("assignment", {}).get("team", {}).get("architecture", {}).get("observers", []):
        if "controls" in policy:
            # Keep one activation for every unstarted observer job on this seat.
            charges = sum(max(1, proposed[job["id"]]) for job in plan["jobs"]
                          if job["seat"] == policy["seat"] and "observe_jobs" in job)
            if charges > policy["controls"]["max_activations"]:
                return "Observer activation limit or protected reserve reached"
    remaining = reservation(plan, proposed)
    if remaining["remaining"] < remaining["protected_unstarted"] + remaining.get("protected_verification", 0) + remaining.get("protected_managed_children", 0):
        return "Work contract activation limit or protected reserve reached"
    for key, group in remaining.get("groups", {}).items():
        if "remaining" in group and group["remaining"] < group["protected"]:
            return "Resource group " + key + " activation limit or protected reserve reached"
    return None


def group_parallel_wait(plan, states, job):
    """An uncertain exit remains occupied at every configured ancestor."""
    for key, group in resource_groups(plan.get("work_contract", {})):
        if job in group["jobs"] and "max_parallel" in group:
            if sum(states.get(member) in ("running", "lease-unconfirmed") for member in group["jobs"]) >= group["max_parallel"]:
                return key
    return None


def conflicting_sessions(db, run, *, required=None):
    """Identify later uses of a reported run-scoped session and ambiguous openings.

    Missing references cannot establish independence. Keep provider identifiers
    out of this check and never join sessions across independently approved runs.
    """
    from . import diagnostics, journal
    opened, references, conflicts = set(), set(), set()
    missing = dict(required or {})
    active = set()
    for event in journal.matching_events(db, run):
        key = event["attempt"]
        if key in missing and event["job"] == missing[key]:
            if event["kind"] == "attempt-dispatched":
                active.add(key)
            elif event["kind"].startswith("attempt-") and event["kind"] != "attempt-progress":
                active.discard(key)
        if event["kind"] != "attempt-progress":
            continue
        progress = diagnostics.safe_progress(event["details"])
        if not progress or progress["stage"] != "session-opened":
            continue
        key, reference = event["attempt"], progress.get("session_ref")
        if key in opened or reference in references or ("session_ref" in event["details"] and not reference):
            conflicts.add(key)
        opened.add(key)
        if reference:
            references.add(reference)
            if key in active and event["job"] == missing.get(key):
                missing.pop(key, None)
    return conflicts.union(missing)


def verify_group_limits(db, run, plan):
    """Replay every bounded claim, not only plans with nested group limits.

    Unconfirmed exit retains ownership until reconciliation. Reconcile terminal
    state as well as attempt identity; the mutable attempt table alone cannot
    establish historical compliance with protected reserves.
    """
    if "work_contract" not in plan:
        return
    require(plan)
    if "amendment" in plan:
        verify_ancestry(db, run, plan)
    cutoff = claim_deadline(db, run, plan)
    active, started, settled, used = {}, {}, {}, Counter()
    owners = {job["id"]: job["seat"] for job in plan["jobs"]}
    terminal = {"attempt-passed", "attempt-failed", "attempt-blocked", "attempt-cancelled",
                "attempt-interrupted", "attempt-deferred"}
    uncertain = set()
    for row in db.execute("SELECT id,document FROM events WHERE run=? ORDER BY cursor", (run,)):
        event = json.loads(row["document"])
        if event["run"] != run or event["id"] != row["id"]:
            raise ValueError("Resource group journal identity changed")
        key, attempt, kind = event["job"], event["attempt"], event["kind"]
        if kind == "attempt-started":
            verify_window(cutoff, event)
            if (not attempt or attempt in started or key not in owners or key in active.values() or
                    event["details"].get("seat") != owners[key] or
                    owners[key] in {owners[member] for member in active.values()} or
                    admission_problem(plan, used, [key]) or
                    group_parallel_wait(plan, {job: "running" for job in active.values()}, key) or
                    len(active) >= plan["run_slots"]):
                raise ValueError("Resource group claim exceeds approved limits or duplicates ownership")
            active[attempt] = started[attempt] = key
            used[key] += 1
        elif kind == "attempt-lease-unconfirmed":
            if attempt not in active or active[attempt] != key or attempt in uncertain:
                raise ValueError("Resource group uncertain exit has no matching active claim")
            uncertain.add(attempt)
        elif kind in terminal:
            if (attempt not in active or active[attempt] != key or
                    attempt in uncertain and kind not in ("attempt-interrupted", "attempt-cancelled")):
                raise ValueError("Resource group terminal event has no matching claim")
            del active[attempt]
            settled[attempt] = kind[len("attempt-"):]
    strict = graph.session_jobs(plan)
    required = {key: job for key, job in started.items() if job in strict}
    if "architecture" in plan["assignment"]["team"] and any(
            settled.get(key) == "passed" for key in conflicting_sessions(db, run, required=required)):
        raise ValueError("Missing, reused or ambiguous native session evidence cannot provide an independent result")
    actual = {row["id"]: row for row in db.execute("SELECT id,job,state FROM attempts WHERE run=?", (run,))}
    if set(actual) != set(started) or any(started[key] != row["job"] or
            row["state"] != (settled[key] if key in settled else
                             "lease-unconfirmed" if key in uncertain else "running") for key, row in actual.items()):
        raise ValueError("Resource group claims or occupancy do not match the journal")
    occupied = {row["id"]: row["state"] for row in db.execute(
        "SELECT id,state FROM jobs WHERE run=? AND state IN ('running','lease-unconfirmed')", (run,))}
    if occupied != {job: actual[attempt]["state"] for attempt, job in active.items()}:
        raise ValueError("Resource group job occupancy does not match the active claims")


def require_completion(db, run, plan):
    """Only settled passing attempts or validated carried passes can satisfy required work."""
    from . import journal
    verify_group_limits(db, run, plan)
    required = set(plan["work_contract"]["required_jobs"])
    passed = {row["id"] for row in db.execute("SELECT id FROM jobs WHERE run=? AND state='passed'", (run,))}
    if not required <= passed:
        raise ValueError("Required participation was not completed")
    for job in plan["jobs"]:
        if job["id"] in required:
            attempt, _, _ = journal.job_attempt(db, run, plan, job)
            if attempt is None or attempt["state"] != "passed":
                raise ValueError("Missing required passing attempt")


def managed_children(db, run, plan):
    """Count immutable child approvals, not just started or passing attempts.

    All descendant approvals share the root's frozen allowance and depth.
    Each child still needs its own exact grant, review and human approval.
    Reservations are permanent, including unstarted children. Legacy roots
    retain direct independently approved child behavior, not recursive grants.
    """
    from . import journal
    limit = plan.get("work_contract", {}).get("managed_child_limit")
    if limit is None:
        return None
    verify_group_limits(db, run, plan)
    children, by_parent = [], {}
    for row in db.execute("SELECT id,plan FROM execution WHERE project=?", (plan["project"],)):
        child = json.loads(row["plan"])
        if digest(child) != row["id"]:
            raise ValueError("Cannot verify managed child allowance against altered approved plan")
        proposal = child.get("delegation", {})
        if "origin" in proposal:
            by_parent.setdefault(proposal["origin"]["run"], []).append((row["id"], child, proposal))
    pending, seen = [(run, 0)], {run}
    max_depth = plan["work_contract"].get("managed_child_max_depth", 1)
    while pending:
        parent, depth = pending.pop()
        for child_run, child, proposal in by_parent.get(parent, []):
            if child_run in seen or depth >= max_depth:
                raise ValueError("Managed child lineage cycle or depth exceeded")
            seen.add(child_run)
            child_contract = child.get("work_contract", {})
            require(child)
            if (child_contract.get("max_activations") != 1 or child_contract.get("max_attempts_per_job") != 1 or
                    "managed_child_limit" in child_contract or not journal.exists_table(db, "delegation_admissions")):
                raise ValueError("Managed child allowance needs exact single-claim child approval")
            mapping = db.execute("SELECT run FROM delegation_admissions WHERE proposal=?", (proposal["id"],)).fetchone()
            approvals = list(journal.matching_events(db, child_run, kind="plan-approved"))
            if (mapping is None or mapping[0] != child_run or len(approvals) != 1 or
                    approvals[0]["details"].get("delegation") != proposal or child["commit"] != plan["commit"] or
                    child["assignment"]["id"] != plan["assignment"]["id"] or
                    child["assignment"]["revision"] != plan["assignment"]["revision"]):
                raise ValueError("Managed child approval provenance changed")
            verify_group_limits(db, child_run, child)
            claimed = sum(counts(db, child_run).values())
            if claimed > 1:
                raise ValueError("Managed child exceeded its approved claim allowance")
            children.append(dict(run=child_run, parent=parent, depth=depth+1, proposal=proposal["id"], claimed=claimed))
            if len(children) > limit:
                raise ValueError("Managed child allowance exceeded")
            pending.append((child_run, depth+1))
    if len(children) > limit:
        raise ValueError("Managed child allowance exceeded")
    result = dict(limit=limit, reserved=len(children), remaining=limit-len(children),
                  claimed=sum(item["claimed"] for item in children), children=sorted(children, key=lambda item: item["run"]))
    cap = plan["work_contract"].get("managed_child_max_parallel")
    if cap is not None:
        members = {item["run"] for item in children}
        active, claims = {}, {}
        if members:
            placeholders = ",".join("?" for _ in members)
            rows = db.execute("SELECT run,document FROM events WHERE run IN (" + placeholders + ") ORDER BY cursor", tuple(sorted(members)))
            for row in rows:
                event = json.loads(row["document"])
                attempt, kind, owner = event["attempt"], event["kind"], row["run"]
                if event["run"] != owner:
                    raise ValueError("Managed descendant event owner changed")
                if kind == "attempt-started":
                    expected = dict(root=run, max_parallel=cap, active=len(active)+1)
                    if (not attempt or attempt in claims or owner in active.values() or len(active) >= cap or
                            event["details"].get("managed_capacity") != expected):
                        raise ValueError("Managed descendant parallel limit or claim evidence changed")
                    active[attempt] = claims[attempt] = owner
                elif kind in {"attempt-passed", "attempt-failed", "attempt-blocked", "attempt-cancelled", "attempt-interrupted", "attempt-deferred"}:
                    if active.get(attempt) != owner:
                        raise ValueError("Managed descendant exit has no matching claim")
                    del active[attempt]
            actual = {row["id"]: row for row in db.execute("SELECT id,run,state FROM attempts WHERE run IN (" + placeholders + ")", tuple(sorted(members)))}
            if set(actual) != set(claims) or any(claims[key] != row["run"] or
                    (row["state"] in ("running", "lease-unconfirmed")) != (key in active) for key, row in actual.items()):
                raise ValueError("Managed descendant occupancy does not match the journal")
        result.update(max_parallel=cap, active=len(active))
    return result


def managed_root(db, run, plan, *, deadlines=None):
    """Resolve only same-project, digest-bound managed ancestors; no grant inheritance."""
    seen, depth = {run}, 0
    project, commit, assignment = plan["project"], plan["commit"], plan["assignment"]
    while "delegation" in plan:
        origin = plan["delegation"].get("origin")
        if origin is None or depth >= 4 or origin["run"] in seen:
            raise ValueError("Managed descendant must have a bounded reviewed source lineage")
        run = origin["run"]
        seen.add(run)
        row = db.execute("SELECT id,plan FROM execution WHERE id=? AND project=?", (run, project)).fetchone()
        if row is None:
            raise ValueError("Managed child source approval missing")
        plan = json.loads(row["plan"])
        if (digest(plan) != run or plan["commit"] != commit or
                plan["assignment"]["id"] != assignment["id"] or plan["assignment"]["revision"] != assignment["revision"]):
            raise ValueError("Managed child source approval changed")
        if deadlines is not None and "claim_before" in plan.get("work_contract", {}):
            deadlines.append(plan["work_contract"]["claim_before"])
        depth += 1
    return run, plan, depth


def require_child_allowance(db, plan, run):
    """Check under the same journal transaction as child approval/dispatch."""
    if plan.get("delegation", {}).get("origin") is None:
        return
    root, parent, depth = managed_root(db, run, plan)
    usage = managed_children(db, root, parent)
    if usage is None:
        if depth != 1 or plan["delegation"].get("fanout_template_sha256") is not None:
            raise ValueError("Recursive managed children and fan-out require an explicit root allowance")
        return
    if depth > parent["work_contract"].get("managed_child_max_depth", 1):
        raise ValueError("Approved managed child depth exhausted")
    if not any(item["run"] == run for item in usage["children"]) and not usage["remaining"]:
        raise ValueError("Approved managed child allowance exhausted")


def child_capacity(db, plan, run):
    """Return exact root occupancy proof for a managed claim, or None for legacy."""
    if plan.get("delegation", {}).get("origin") is None:
        return None
    root, parent, _ = managed_root(db, run, plan)
    usage = managed_children(db, root, parent)
    if usage is None:
        if plan["delegation"].get("fanout_template_sha256") is not None or root != plan["delegation"]["origin"]["run"]:
            raise ValueError("Recursive managed children and fan-out require an explicit root allowance")
        return None
    if not any(item["run"] == run for item in usage["children"]):
        raise ValueError("Managed descendant has no approved reservation")
    if "max_parallel" not in usage:
        return None
    return dict(root=root, max_parallel=usage["max_parallel"], active=usage["active"]+1)
