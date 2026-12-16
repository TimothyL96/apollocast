"""Opt-in collective topology. Relationships are constraints, never grants.

Legacy assignments keep their existing tree and implicit prerequisite semantics.
Graph assignments distinguish organization, membership and directional channels.
"""
import re

from .limits import MAX_JOBS, MAX_SEATS

VERSION = 1
KINDS = ("share", "request", "reply", "delegate", "observe")
BEHAVIORS = ("report", "edit", "check", "observe")
BINDINGS = {"investigate": "report", "implement": "edit", "verify": "check", "observe": "observe",
            "consolidate": "report", "adjudicate": "report", "delegate": "report", "preserve-context": "report",
            "seek-information": "report", "answer-request": "report"}
ROLE_INPUTS = ("source", "targeted_retrieval", "dependency_outputs", "observer_metadata", "acceptance_observations")
MAX_EDGES = 2000
MAX_GROUP_DEPTH = 16
OBSERVABLE = ("attempt-started", "attempt-dispatched", "attempt-passed", "attempt-failed",
              "attempt-cancelled", "attempt-interrupted", "attempt-lease-unconfirmed",
              "attempt-deferred", "job-blocked", "job-skipped")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", value):
        raise ValueError("Invalid graph identifier")
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Invalid graph fields")


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ValueError("Invalid graph label")
    return value.strip()


def sequence(value, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError("Graph collection exceeds its bound")
    return value


def role(value):
    fields(value, ("label", "behaviors"), ("binding", "required_input", "check_tool", "max_jobs", "max_attempts_per_job"))
    selected = sequence(value["behaviors"], len(BEHAVIORS))
    if any(not isinstance(item, str) or item not in BEHAVIORS for item in selected) or len(set(selected)) != len(selected):
        raise ValueError("Unknown or duplicate role behavior")
    if not selected:
        raise ValueError("Select at least one role behavior")
    result = dict(label=label(value["label"]), behaviors=[item for item in BEHAVIORS if item in selected])
    if "binding" in value:
        binding = value["binding"]
        if not isinstance(binding, str) or BINDINGS.get(binding) not in selected:
            raise ValueError("Choose a supported role binding with its required job behavior")
        result["binding"] = binding
    if "required_input" in value:
        required = value["required_input"]
        if required not in ROLE_INPUTS or result["behaviors"] == ["check"]:
            raise ValueError("Choose a supported role input for a model task")
        result["required_input"] = required
    if "check_tool" in value:
        from tool_catalog.checks import REF, validate as validate_tool
        validate_tool(REF, value["check_tool"], "requested check tool")
        if selected != ["check"]:
            raise ValueError("A pinned check tool requires the check behavior alone")
        result["check_tool"] = value["check_tool"]
    for key, maximum in (("max_jobs", MAX_JOBS), ("max_attempts_per_job", 3)):
        if key in value:
            if type(value[key]) is not int or not 1 <= value[key] <= maximum:
                raise ValueError("Invalid custom role task or attempt limit")
            result[key] = value[key]
    return result


def session_jobs(plan):
    team = plan.get("assignment", {}).get("team", {})
    groups = {item["id"]: item for item in team.get("architecture", {}).get("groups", [])}
    strict = {key for key, item in groups.items() if item.get("require_session_ref")}
    if not strict:
        return set()
    members = group_seats(groups)
    seats = set().union(*(members[key] for key in strict))
    return {item["id"] for item in plan["jobs"] if item["seat"] in seats and item["kind"] == "harness"}


def require_role_limits(plan, attempt_cap):
    """Check all expanded jobs per seat. A reusable role cannot increase a plan limit."""
    from collections import Counter
    seats = plan.get("assignment", {}).get("team", {}).get("nodes", [])
    roles = {seat["id"]: seat["custom_role"] for seat in seats if "custom_role" in seat}
    strict = session_jobs(plan)
    if strict:
        owners = {seat["id"]: seat for seat in seats}
        if attempt_cap is None or plan.get("amendment"):
            raise ValueError("Required session evidence needs an original cumulative work contract")
        for job in plan["jobs"]:
            if job["id"] in strict and (owners[job["seat"]].get("effective", {}).get("harness") != "codex" or
                                        "mcp" in job or "acceptance" in job):
                raise ValueError("Required session evidence supports ordinary Codex reports only")
    if not roles:
        return
    counts = Counter()
    for job in plan["jobs"]:
        key = job["seat"]
        custom = roles.get(key)
        if not custom:
            continue
        counts[key] += 1
        if counts[key] > custom.get("max_jobs", MAX_JOBS):
            raise ValueError("Expanded plan exceeds the custom role task limit")
        if "max_attempts_per_job" in custom and (attempt_cap is None or attempt_cap > custom["max_attempts_per_job"]):
            raise ValueError("Set a cumulative contract within the custom role attempt limit")
        if "check_tool" in custom and (job["kind"] != "tool" or job.get("tool") != custom["check_tool"]):
            raise ValueError("Job does not use the requested role check tool")
        required = custom.get("required_input")
        if required and required not in job.get("context", {}).get("effective", []):
            raise ValueError("Job lacks the required role input: " + required)
        if required == "dependency_outputs" and job.get("quorum"):
            quorum = job["quorum"]
            disclosed = set(job.get("disclose", []))
            members = set(quorum["members"])
            if (not disclosed - members and not disclosed.intersection(quorum.get("required_available", []))
                    and len(members - disclosed) >= quorum["minimum"]):
                raise ValueError("Quorum may omit the required role input")


def validate(raw, seats):
    fields(raw, ("version", "groups", "edges"), ("observers",))
    if type(raw["version"]) is not int or raw["version"] != VERSION:
        raise ValueError("Unsupported graph version")
    groups, members = {}, set()
    for item in sequence(raw["groups"], MAX_SEATS):
        fields(item, ("id", "label", "parent", "members"), ("max_members", "max_jobs", "require_session_ref"))
        key = identifier(item["id"])
        if key in groups or key in seats:
            raise ValueError("Duplicate graph endpoint")
        parent = None if item["parent"] is None else identifier(item["parent"])
        direct = [identifier(s) for s in sequence(item["members"], MAX_SEATS)]
        if len(set(direct)) != len(direct) or not set(direct) <= seats.keys() or members.intersection(direct):
            raise ValueError("Group membership must reference unique seats with one direct group")
        members.update(direct)
        groups[key] = dict(id=key, label=label(item["label"]), parent=parent, members=direct)
        if "require_session_ref" in item:
            if item["require_session_ref"] is not True:
                raise ValueError("Session evidence must be explicitly required or omitted")
            groups[key]["require_session_ref"] = True
        for field, bound in (("max_members", MAX_SEATS), ("max_jobs", MAX_JOBS)):
            if field in item:
                if type(item[field]) is not int or not 1 <= item[field] <= bound:
                    raise ValueError("Group limit must be a positive integer within the team limit")
                groups[key][field] = item[field]
    for key in groups:
        seen = {key}
        parent = groups[key]["parent"]
        while parent is not None:
            if parent in seen or parent not in groups or len(seen) >= MAX_GROUP_DEPTH:
                raise ValueError("Invalid group parent, cycle or depth")
            seen.add(parent)
            parent = groups[parent]["parent"]
    expanded = group_seats(groups)
    for key, item in groups.items():
        if len(expanded[key]) > item.get("max_members", MAX_SEATS):
            raise ValueError(f"Group {key} exceeds its nested member limit")
    edges, ids, channels = [], set(), set()
    for item in sequence(raw["edges"], MAX_EDGES):
        fields(item, ("id", "kind", "source", "target", "pass_on"), ("report_fields",))
        key, origin, target = (identifier(item[name]) for name in ("id", "source", "target"))
        kind, policy = item["kind"], item["pass_on"]
        if key in ids or kind not in KINDS or policy not in ("none", "full-authorized", "targeted", "assignment-only", "minimal", "custom"):
            raise ValueError("Invalid or duplicate graph edge")
        if policy in ("assignment-only", "minimal", "custom") and kind != "share":
            raise ValueError("Filtered handoffs require ordinary share channels")
        if ("report_fields" in item) != (policy == "custom"):
            raise ValueError("Only custom sharing requires named report fields")
        if policy == "custom":
            names = [identifier(name) for name in sequence(item["report_fields"], 16)]
            if not names or len(set(names)) != len(names):
                raise ValueError("Select one to sixteen distinct report fields")
        if kind == "observe" and policy != "none":
            raise ValueError("Only metadata observation is supported")
        def resolve(endpoint):
            if endpoint in seats:
                return {endpoint}
            if endpoint in expanded and expanded[endpoint]:
                return expanded[endpoint]
            raise ValueError("Unknown or empty graph endpoint")
        origins, targets = resolve(origin), resolve(target)
        if origins.intersection(targets):
            raise ValueError("Graph channel cannot include its own endpoint")
        if len(origins) * len(targets) + len(channels) > MAX_EDGES:
            raise ValueError("Expanded graph channels exceed their bound")
        for a in origins:
            for b in targets:
                channel = (kind, a, b)
                if channel in channels:
                    raise ValueError("Ambiguous overlapping graph channels")
                channels.add(channel)
                if kind == "observe" and "observe" not in seats[b].get("custom_role", {}).get("behaviors", []):
                    raise ValueError("Observation target requires an explicit observe behavior")
        ids.add(key)
        edges.append(dict(id=key, kind=kind, source=origin, target=target, pass_on=policy))
        if policy == "custom":
            edges[-1]["report_fields"] = names
    # Reply-only is a separate permission, never an independent initiating channel.
    if any(kind == "reply" and ("request", b, a) not in channels and ("delegate", b, a) not in channels
           for kind, a, b in channels):
        raise ValueError("Reply channel needs a reverse request or delegation channel")
    result = dict(version=VERSION, groups=list(groups.values()), edges=edges)
    if "observers" in raw:
        observers = []
        eligible = {target for kind, _, target in channels if kind == "observe"}
        incoming = {}
        for edge in edges:
            if edge["kind"] == "observe":
                for target in expanded.get(edge["target"], {edge["target"]}):
                    incoming.setdefault(target, set()).add(edge["id"])
        seen = set()
        for item in sequence(raw["observers"], MAX_SEATS):
            fields(item, ("seat", "mode", "cadence", "events", "limit"), ("edge_ids", "decisions", "controls"))
            seat = identifier(item["seat"])
            events = sequence(item["events"], len(OBSERVABLE))
            if (seat not in eligible or seat in seen or item["mode"] not in ("passive", "advisory") or
                    item["cadence"] not in ("live", "final") or type(item["limit"]) is not int or
                    not 1 <= item["limit"] <= 100 or not events or
                    any(not isinstance(event, str) or event not in OBSERVABLE for event in events) or
                    len(set(events)) != len(events)):
                raise ValueError("Invalid observer subscription or unsupported authority")
            seen.add(seat)
            observers.append(dict(seat=seat, mode=item["mode"], cadence=item["cadence"],
                                  events=[event for event in OBSERVABLE if event in events], limit=item["limit"]))
            if "controls" in item:
                controls = item["controls"]
                fields(controls, ("audience", "actions", "max_activations", "max_interventions"))
                actions = sequence(controls["actions"], 3)
                audience = controls["audience"]
                activations, interventions = controls["max_activations"], controls["max_interventions"]
                if (audience not in ("operator", "isolated-observer") or
                        any(action not in ("vote", "retry", "cancel-slot") for action in actions) or
                        len(set(actions)) != len(actions) or (actions and item["mode"] != "advisory") or
                        type(activations) is not int or not 0 <= activations <= 32 or
                        type(interventions) is not int or not 0 <= interventions <= 8 or
                        (audience == "isolated-observer") != (activations > 0) or
                        (item["cadence"] == "final" and (activations or "cancel-slot" in actions)) or
                        ("vote" in actions and not activations) or
                        ("retry" in actions and "attempt-failed" not in events) or
                        ("cancel-slot" in actions and "attempt-started" not in events) or
                        bool({"retry", "cancel-slot"}.intersection(actions)) != bool(interventions)):
                    raise ValueError("Observer actions must match the audience, advisory mode, events and limits")
                observers[-1]["controls"] = dict(controls, actions=list(actions))
            if "edge_ids" in item:
                selected = sequence(item["edge_ids"], MAX_EDGES)
                if (not selected or any(not isinstance(key, str) or key not in incoming[seat] for key in selected)
                        or len(selected) != len(set(selected))):
                    raise ValueError("Select distinct incoming observation channels")
                observers[-1]["edge_ids"] = list(selected)
            if "decisions" in item:
                if item["decisions"] is not True or not {"attempt-started", "job-skipped"}.intersection(events):
                    raise ValueError("Decision metadata requires start or skip events")
                observers[-1]["decisions"] = True
        result["observers"] = observers
    return result


def group_seats(groups):
    """Expand validated parent links once, including all descendant memberships."""
    expanded = {key: set(item["members"]) for key, item in groups.items()}
    for item in groups.values():
        parent = item["parent"]
        while parent is not None:
            expanded[parent].update(item["members"])
            parent = groups[parent]["parent"]
    return expanded


def channels(team, jobs=None):
    seats = {item["id"]: item for item in team["nodes"]}
    architecture = validate(team["architecture"], seats)
    groups = {item["id"]: item for item in architecture["groups"]}
    expanded = group_seats(groups)
    if jobs is not None:
        for key, item in groups.items():
            if "max_jobs" in item and sum(job["seat"] in expanded[key] for job in jobs) > item["max_jobs"]:
                raise ValueError(f"Group {key} exceeds its nested job limit")
    return {(edge["kind"], a, b): edge for edge in architecture["edges"]
            for a in expanded.get(edge["source"], {edge["source"]})
            for b in expanded.get(edge["target"], {edge["target"]})}


def observers(team):
    """Explicit metadata subscriptions, independent from reporting or role names."""
    if "architecture" not in team:
        return []
    routes = channels(team)
    configured = {item["seat"]: item for item in team["architecture"].get("observers", [])}
    result = {}
    for (kind, subject, observer), edge in routes.items():
        selected = configured.get(observer, {}).get("edge_ids")
        if kind == "observe" and (selected is None or edge["id"] in selected):
            result.setdefault(observer, []).append(subject)
    return [dict(configured.get(key, dict(seat=key, mode="passive", cadence="live",
                                         events=list(OBSERVABLE), limit=50)),
                 subjects=sorted(subjects), authority="metadata-only-operator-view")
            for key, subjects in sorted(result.items())]


def observer_actions(policy):
    # Preserve existing approved advisory profiles. Cancellation always needs
    # a new explicit subscription and exact operator confirmation.
    if policy["mode"] != "advisory":
        return []
    if "controls" in policy:
        return policy["controls"]["actions"]
    return (["retry"] if "attempt-failed" in policy["events"] else []) + (
        ["vote"] if policy["cadence"] == "live" else [])


def require_behavior(seat, job):
    custom = seat.get("custom_role")
    behavior = "observe" if "observe_jobs" in job else {"tool": "check", "harness": "report", "edit": "edit"}[job["kind"]]
    if (behavior == "observe" and custom is None) or (custom is not None and behavior not in custom["behaviors"]):
        raise ValueError("Job kind is excluded by the custom role behavior")
    binding = (custom or {}).get("binding")
    if binding is None:
        return
    # A binding narrows approved inputs and job kinds. It never issues a grant.
    disclosures = job.get("disclose", [])
    ordinary = behavior == "report" and "acceptance" not in job and "mcp" not in job
    valid = BINDINGS.get(binding) == behavior
    if binding == "investigate":
        valid = valid and ordinary and not disclosures and not any(
            key in job for key in ("request_gate", "max_requests", "managed_reply", "restart_context", "fresh_action"))
    elif binding in ("consolidate", "preserve-context"):
        minimum = 2 if binding == "consolidate" else 1
        # A continuation can start with only the selected quorum. Count the
        # fewest disclosed inputs possible even if every undisclosed slot wins.
        quorum = job.get("quorum", {})
        optional = set(quorum.get("members", []))
        inputs = set(disclosures)
        available = max(len(inputs.intersection(quorum.get("required_available", []))),
                        quorum.get("minimum", 0) - len(optional - inputs))
        valid = (valid and ordinary and len(inputs - optional) + available >= minimum
                 and "max_requests" not in job and "request_payload" not in job)
    elif binding == "adjudicate":
        valid = valid and bool(job.get("acceptance"))
    elif binding == "seek-information":
        opening = "max_requests" in job and not disclosures and "quorum" not in job
        barrier = job.get("quorum", {})
        continuation = (barrier.get("reply_format") == "status-v1" and bool(disclosures)
                        and set(disclosures) == set(barrier.get("members", [])))
        valid = valid and ordinary and "request_gate" not in job and (opening or continuation)
    elif binding == "answer-request":
        valid = (valid and ordinary and "max_requests" not in job and job.get("request_payload") == "addressed"
                 and "request_gate" in job and disclosures == [job["request_gate"]])
    elif binding == "delegate":
        valid = valid and ordinary and "max_requests" in job
    if not valid:
        raise ValueError(f"Job does not satisfy the {binding} role binding")


TRIGGER_EVENTS = ("attempt-passed", "attempt-failed", "attempt-cancelled", "attempt-interrupted", "job-blocked", "job-skipped")


def normalize_resource_gate(value):
    """Optional observed-pressure threshold, not a provider quota or time cap."""
    fields(value, ("metric", "minimum"), ("maximum", "window", "minimum_drop"))
    if (value["metric"] not in ("dispatch_elapsed_ms", "reported_input_tokens", "reported_output_tokens", "prompt_bytes") or
            type(value["minimum"]) is not int or not 1 <= value["minimum"] <= 1_000_000_000):
        raise ValueError("Invalid observed resource threshold")
    if "maximum" in value and (type(value["maximum"]) is not int or
                               not value["minimum"] <= value["maximum"] <= 1_000_000_000):
        raise ValueError("Maximum observed pressure must cover the minimum")
    if "window" in value and (type(value["window"]) is not int or not 1 <= value["window"] <= 32):
        raise ValueError("Select one to 32 recent settlements")
    if "minimum_drop" in value and ("window" not in value or type(value["minimum_drop"]) is not int or
                                    not 1 <= value["minimum_drop"] <= 1_000_000_000):
        raise ValueError("A minimum reduction requires a window and a positive amount")
    return dict(value)


def require_window(trigger, available):
    if "event_window" in trigger:
        size = trigger["event_window"]
        if type(size) is not int or not trigger.get("minimum", 1) <= size <= available:
            raise ValueError("Event window must cover the threshold and fit the scoped subject count")
    gate = trigger.get("resource_gate", {})
    if gate.get("window", 0) * (2 if "minimum_drop" in gate else 1) > available:
        raise ValueError("Not enough approved subjects for the measurement window")


def normalize_observer_trigger(value):
    fields(value, ("events", "minimum"), ("resource_gate", "event_window"))
    events = sequence(value["events"], len(TRIGGER_EVENTS))
    if (not events or any(not isinstance(item, str) or item not in TRIGGER_EVENTS for item in events) or
            len(set(events)) != len(events) or type(value["minimum"]) is not int or not 1 <= value["minimum"] <= 32):
        raise ValueError("Invalid observer terminal-event threshold")
    result = dict(events=[event for event in TRIGGER_EVENTS if event in events], minimum=value["minimum"])
    if "resource_gate" in value:
        result["resource_gate"] = normalize_resource_gate(value["resource_gate"])
    if "event_window" in value:
        result["event_window"] = value["event_window"]
        require_window(result, 32)
    return result


def series_wait(job):
    return [job["series_after"]] if "series_after" in job else []


def observer_inputs(team, jobs, job):
    """Authorize one static, metadata-only observer activation over passing prerequisites."""
    if "observe_jobs" not in job:
        if "observer_trigger" in job:
            raise ValueError("Observer trigger requires scoped observed jobs")
        return None
    selected = job["observe_jobs"]
    seat = next((s for s in team["nodes"] if s["id"] == job["seat"]), None)
    if (not seat or job["kind"] != "harness" or seat["effective"].get("harness") != "codex" or
            any(key in job for key in ("mcp", "acceptance", "guidance", "retrieval_query", "restart_context")) or
            job.get("paths") or job.get("files") or job.get("disclose") or
            set(seat["effective_context"]["inputs"]) - {"role_instructions"}):
        raise ValueError("Observer activation requires the restricted isolated report route, metadata-only seat context and no source, tools or shared guidance")
    if (not isinstance(selected, list) or not 1 <= len(selected) <= 32 or
            any(not isinstance(key, str) for key in selected) or len(set(selected)) != len(selected) or
            not set(selected) <= set(job["needs"])):
        raise ValueError("Select one to 32 exact observed prerequisite jobs")
    policy = next((p for p in observers(team) if p["seat"] == seat["id"]), None)
    if policy is None or policy["cadence"] != "live":
        raise ValueError("Observer activation requires an explicit live metadata subscription")
    if "controls" in policy:
        count = sum(other["seat"] == seat["id"] and "observe_jobs" in other for other in jobs)
        if count > policy["controls"]["max_activations"]:
            raise ValueError("Observer audience or activation limit excludes these jobs")
        if ("vote" not in observer_actions(policy) and any(
                job["id"] in other.get("adaptive_gate", {}).get("council", {}).get("advisors", []) for other in jobs)):
            raise ValueError("Observer subscription excludes council voting")
    index = {item["id"]: item for item in jobs}
    for key in selected:
        origin = index.get(key)
        if (not origin or origin["seat"] not in policy["subjects"] or origin.get("candidate") or
                origin["kind"] == "edit" or "acceptance" in origin or "mcp" in origin):
            raise ValueError("Observed prerequisite is outside the approved ordinary subject scope")
    result = dict(jobs=list(selected), subjects=policy["subjects"], events=policy["events"], limit=policy["limit"],
                  mode=policy["mode"], authority="metadata-only-no-intervention")
    if "observer_trigger" in job:
        trigger = normalize_observer_trigger(job["observer_trigger"])
        require_window(trigger, len(selected))
        if (trigger != job["observer_trigger"] or not set(trigger["events"]) <= set(policy["events"]) or
                set(selected).union(series_wait(job)) != set(job["needs"]) or trigger["minimum"] > len(selected) or
                len({index[key]["seat"] for key in selected}) != len(selected) or
                any(index[key]["seat"] == job["seat"] for key in selected) or
                any(field in job for field in ("quorum", "request_gate", "managed_reply", "fresh_action"))):
            raise ValueError("Conditional observer needs distinct scoped subjects, approved terminal events and metadata-only waits")
        result["trigger"] = trigger
    return result


ADAPTIVE_KINDS = ("replicate", "investigate", "reassign-settled", "escalate-fresh")


def normalize_adaptive_gate(raw):
    fields(raw, ("kind", "source", "events"), ("watch", "minimum", "veto_events", "council", "resource_gate", "event_window"))
    if raw["kind"] not in ADAPTIVE_KINDS:
        raise ValueError("Unsupported bounded adaptive action")
    from tool_catalog.checks import KEY, validate
    validate(KEY, raw["source"], "adaptive origin job")
    allowed = TRIGGER_EVENTS + ("attempt-blocked",)
    events = sequence(raw["events"], len(allowed))
    if not events or any(not isinstance(event, str) or event not in allowed for event in events) or len(set(events)) != len(events):
        raise ValueError("Invalid adaptive terminal events")
    if raw["kind"] == "reassign-settled" and not set(events) <= {"attempt-failed", "attempt-blocked", "job-blocked", "attempt-interrupted"}:
        raise ValueError("Reassignment requires settled unsuccessful work")
    result = dict(kind=raw["kind"], source=raw["source"], events=[event for event in allowed if event in events])
    if "watch" in raw:
        watched = sequence(raw["watch"], 31)
        for key in watched:
            validate(KEY, key, "adaptive watched job")
        if not watched or len(set(watched)) != len(watched) or raw["source"] in watched:
            raise ValueError("Adaptive watches require distinct additional jobs")
        minimum = raw.get("minimum")
        if type(minimum) is not int or not 1 <= minimum <= len(watched) + 1:
            raise ValueError("Adaptive threshold must cover one to all selected sources")
        result.update(watch=list(watched), minimum=minimum)
    elif "minimum" in raw:
        raise ValueError("Adaptive threshold needs additional watched jobs")
    if "veto_events" in raw:
        veto = sequence(raw["veto_events"], len(allowed))
        if (not veto or any(not isinstance(event, str) or event not in allowed for event in veto) or
                len(set(veto)) != len(veto) or set(veto) & set(events)):
            raise ValueError("Adaptive veto events must be distinct from activation events")
        result["veto_events"] = [event for event in allowed if event in veto]
    if "resource_gate" in raw:
        result["resource_gate"] = normalize_resource_gate(raw["resource_gate"])
    if "event_window" in raw:
        result["event_window"] = raw["event_window"]
        require_window(result, len(adaptive_sources(result)))
    if "council" in raw:
        council = raw["council"]
        fields(council, ("advisors", "minimum_support"))
        advisors = sequence(council["advisors"], 16)
        for key in advisors:
            validate(KEY, key, "adaptive advisor job")
        minimum = council["minimum_support"]
        if (not advisors or len(set(advisors)) != len(advisors) or
                set(advisors) & {raw["source"], *raw.get("watch", [])} or
                type(minimum) is not int or not 1 <= minimum <= len(advisors)):
            raise ValueError("Invalid adaptive advisory council or support threshold")
        result["council"] = dict(advisors=list(advisors), minimum_support=minimum)
    return result


def adaptive_sources(gate):
    return [gate["source"], *gate.get("watch", [])]


def adaptive_waits(gate):
    return adaptive_sources(gate) + gate.get("council", {}).get("advisors", [])


def require_adaptive_gate(team, jobs, job):
    if "adaptive_gate" not in job:
        return
    raw = normalize_adaptive_gate(job["adaptive_gate"])
    require_window(raw, len(adaptive_sources(raw)))
    index = {item["id"]: item for item in jobs}
    origin = index.get(raw["source"])
    seat = next((item for item in team["nodes"] if item["id"] == job["seat"]), None)
    excluded = ("mcp", "acceptance", "guidance", "observe_jobs", "observer_trigger", "managed_reply", "fresh_action", "restart_context", "quorum", "request_gate")
    if (raw != job["adaptive_gate"] or not origin or not seat or job["kind"] != "harness" or
            origin["kind"] != "harness" or origin["seat"] == job["seat"] or set(job["needs"]) != set(adaptive_waits(raw) + series_wait(job)) or
            any(key in job or key in origin for key in excluded) or
            seat["effective"].get("harness") != "codex" or
            set(seat["effective_context"]["inputs"]) - {"role_instructions", "source"} or
            job.get("disclose") or not set(job["paths"]) <= set(origin["paths"])):
        raise ValueError("Adaptive action requires a distinct restricted ordinary report seat, exact source metadata wait and no expanded scope")
    subjects = [index.get(key) for key in adaptive_sources(raw)]
    if (any(not item or item["kind"] != "harness" or any(key in item for key in excluded) for item in subjects) or
            len({item["seat"] for item in subjects}) != len(subjects) or job["seat"] in {item["seat"] for item in subjects}):
        raise ValueError("Adaptive watches require distinct ordinary report subjects, separate from the action")
    if "council" in raw:
        seats = {job["seat"], *(item["seat"] for item in subjects)}
        for key in raw["council"]["advisors"]:
            advisor = index.get(key)
            if not advisor or advisor["seat"] in seats or "observer_trigger" not in advisor:
                raise ValueError("Adaptive council requires distinct conditional metadata observers")
            observed = observer_inputs(team, jobs, advisor)
            if (observed is None or observed["mode"] != "advisory" or
                    set(observed["jobs"]) != set(adaptive_sources(raw)) or
                    sum(key in item.get("adaptive_gate", {}).get("council", {}).get("advisors", []) for item in jobs) != 1):
                raise ValueError("Council advisor must observe the exact subjects of one action with advisory authority")
            seats.add(advisor["seat"])
    if raw["kind"] == "replicate" and (job["instruction"] != origin["instruction"] or
            job["paths"] != origin["paths"] or job.get("retrieval_query") != origin.get("retrieval_query")):
        raise ValueError("Bounded replication must keep the exact task, paths and query")


def projection(team):
    return dict(mode="typed" if "architecture" in team else "legacy", nodes=[
        dict(id=seat["id"], role=seat.get("custom_role", {}).get("label", seat["role"])) for seat in team["nodes"]],
        organization=[dict(source=seat["parent"], target=seat["id"]) for seat in team["nodes"] if seat["parent"]],
        dependencies=[dict(source=need, target=seat["id"]) for seat in team["nodes"] for need in seat["needs"]],
        groups=team.get("architecture", {}).get("groups", []),
        channels=team.get("architecture", {}).get("edges", []), observers=observers(team), coverage="planned-only")


def routes(team, jobs, choices):
    """Compile explicitly selected static report exchanges. No native live messaging.

    A request is a completed requester report consumed by a preapproved responder.
    A reply is a later job of that requester consuming that responder's output.
    Both are ordinary DAG handoffs, not permission to spawn or steer sessions.
    """
    from tool_catalog.checks import KEY, digest, validate as validate_value
    seats = {item["id"]: item for item in team["nodes"]}
    edges = channels(team, jobs)
    index = {job["id"]: job for job in jobs}
    # Validate choices before looking across jobs for correlation partners.
    if not isinstance(choices, dict) or not set(choices) <= index.keys():
        raise ValueError("Unknown graph route owner")
    for selected in choices.values():
        if not isinstance(selected, dict):
            raise ValueError("Graph route choices must be an object")
        for dep, choice in selected.items():
            validate_value(KEY, dep, "disclosed prerequisite job ID")
            fields(choice, ("kind",), ("request",))
            if choice["kind"] not in ("share", "request", "reply") or ("request" in choice) != (choice["kind"] == "reply"):
                raise ValueError("Unsupported static graph exchange")
            if "request" in choice:
                validate_value(KEY, choice["request"], "correlated request job ID")
    result = {}
    replies = set()
    for job in jobs:
        key, target = job["id"], job["seat"]
        require_behavior(seats.get(target, {}), job)
        chosen = choices.get(key, {})
        if not isinstance(chosen, dict):
            raise ValueError("Graph route choices must be an object")
        disclosed = job.get("disclose", [])
        if job["kind"] == "tool":
            if disclosed or chosen:
                raise ValueError("Tool jobs do not consume graph message content")
            result[key] = {}
            continue
        if "acceptance" in job:
            disclosed = list(job["acceptance"])
            if chosen or job.get("disclose", disclosed) != disclosed:
                raise ValueError("Source-blind acceptance uses only its fixed evidence channels")
        if not isinstance(disclosed, list) or len(set(disclosed)) != len(disclosed) or not set(disclosed) <= set(job["needs"]) or not set(chosen) <= set(disclosed):
            raise ValueError("Graph routes must select exact disclosed prerequisite jobs")
        compiled = {}
        for dep in disclosed:
            if dep not in index:
                raise ValueError("Unknown graph disclosure prerequisite")
            owner = index[dep]
            origin = owner["seat"]
            choice = chosen.get(dep, {"kind": "share"})
            fields(choice, ("kind",), ("request",))
            kind = choice["kind"]
            if kind not in ("share", "request", "reply") or ("request" in choice) != (kind == "reply"):
                raise ValueError("Unsupported static graph exchange")
            if origin == target and kind == "share":
                compiled[dep] = dict(kind="self", pass_on="full-authorized")
                continue
            edge = edges.get((kind, origin, target))
            if not edge or edge["pass_on"] == "none":
                raise ValueError("No authorized directional content channel for " + dep + " -> " + key)
            if edge["pass_on"] == "targeted" and (not job.get("retrieval_query") or "acceptance" in job):
                raise ValueError("Targeted graph channel requires an ordinary targeted retrieval job")
            record = dict(kind=kind, edge=edge["id"], pass_on=edge["pass_on"])
            if edge["pass_on"] in ("assignment-only", "minimal", "custom"):
                if (any(entry["kind"] != "harness" or "acceptance" in entry or "mcp" in entry
                        for entry in (owner, job)) or "quorum" in job or "request_gate" in job):
                    raise ValueError("Filtered sharing requires ordinary reports outside request barriers")
                if edge["pass_on"] == "custom":
                    record["report_fields"] = edge["report_fields"]
            if kind != "share":
                def ordinary(item):
                    return item["kind"] == "harness" and "acceptance" not in item and "mcp" not in item
                if not ordinary(owner) or not ordinary(job):
                    raise ValueError("Correlated graph exchanges require ordinary report jobs")
                if kind == "request":
                    req, responder = dep, key
                else:
                    req, responder = choice["request"], dep
                    original = index.get(req)
                    if (not original or not ordinary(original) or original["seat"] != target or
                            req not in owner["needs"] or req not in owner.get("disclose", []) or
                            choices.get(dep, {}).get(req, {}).get("kind") != "request"):
                        raise ValueError("Reply has no matching prior request from the recipient")
                    if (req, responder) in replies:
                        raise ValueError("Duplicate static reply to the same request")
                    replies.add((req, responder))
                record.update(request_job=req, responder_job=responder,
                              correlation=digest(dict(request=req, responder=responder)))
            compiled[dep] = record
        result[key] = compiled
    return result


def require_plan(plan):
    team = plan["assignment"].get("team", {})
    if any("observe_jobs" in job or "adaptive_gate" in job for job in plan["jobs"]) and ("work_contract" not in plan or "amendment" in plan):
        raise ValueError("Observer activation requires an ordinary cumulative work contract")
    if "architecture" not in team:
        if any("graph_routes" in job or "observe_jobs" in job or "observer_input" in job or "observer_trigger" in job or "adaptive_gate" in job for job in plan["jobs"]):
            raise ValueError("Graph routes require explicit graph mode")
        return
    choices = {}
    for job in plan["jobs"]:
        if "graph_routes" not in job or not isinstance(job["graph_routes"], dict):
            raise ValueError("Missing frozen graph routing")
        for record in job["graph_routes"].values():
            if not isinstance(record, dict) or record.get("kind") not in ("self", "share", "request", "reply") or (record.get("kind") == "reply" and "request_job" not in record):
                raise ValueError("Invalid frozen graph routing")
        choices[job["id"]] = {
            key: dict(kind=record["kind"], **({"request": record["request_job"]} if record["kind"] == "reply" else {}))
            for key, record in job["graph_routes"].items() if record["kind"] in ("request", "reply")}
    for job in plan["jobs"]:
        require_adaptive_gate(team, plan["jobs"], job)
        observed = observer_inputs(team, plan["jobs"], job)
        if observed != job.get("observer_input"):
            raise ValueError("Frozen observer input changed")
    expected = routes(team, plan["jobs"], choices)
    if any(job["graph_routes"] != expected[job["id"]] for job in plan["jobs"]):
        raise ValueError("Frozen graph routing changed")
