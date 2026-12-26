"""Resolve a saved assignment and explicit useful jobs into a frozen plan."""

import json

from team_builder.model import check_graph, integer, mapping, string
from team_builder import shared_guidance
from team_builder.store import database, get_ticket
from tool_catalog.checks import CSV_ROWS, JOIN, KEY, REF, SCOPE, check_scope, digest, validate
from tool_catalog.project_checks import recipe as project_check
from tool_catalog.registry import lookup
from . import acceptance, adapters, contracts, context, delivery, edits, integration, journal, source
from .limits import MAX_JOBS


def read_inputs(project, entry, ref, revision):
    inputs = json.loads(source.contents(project, entry).decode("utf-8"))
    if ref == CSV_ROWS and isinstance(inputs, dict) and "commit" not in inputs:
        # A committed criteria file cannot contain the ID of its enclosing commit.
        inputs["commit"] = revision
    return inputs


def known_fields(raw, required, optional, title):
    mapping(raw, title)
    if not set(required) <= raw.keys() or raw.keys() - set(required) - set(optional):
        raise ValueError(f"Invalid {title} fields")


def keys(value, label, *, limit=MAX_JOBS):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"Invalid {label}")
    for key in value:
        validate(KEY, key, label)
    if len(set(value)) != len(value):
        raise ValueError(f"Duplicate IDs in {label}")
    return value


def require_tool_grant(seats, seat, ref):
    if not has_seat_grant(seats, seat, ref):
        raise ValueError(f"Seat {seat} does not grant {ref}")


def has_seat_grant(seats, seat, ref):
    return (not seats and seat == "local-check") or ref in seats.get(seat, {}).get("tools", [])


def tool_job(project, db, rev, entries, raw, job, seats, allow_unready, verified_commits):
    ref = raw["tool"]
    validate(REF, ref, "pinned tool reference")
    if ref == JOIN:
        raise ValueError("Evidence joining belongs to the review checkpoint")
    try:
        tool = lookup(db, ref)
    except ValueError:
        if not allow_unready:
            raise
        tool = None
    if not allow_unready:
        require_tool_grant(seats, job["seat"], ref)
    if ("input" in raw) == ("input_file" in raw):
        raise ValueError("A tool job needs exactly one of input and input_file")
    entry = source.file_entry(project, entries, raw["input_file"], source.MAX_INPUT) if "input_file" in raw else None
    inputs = read_inputs(project, entry, ref, rev) if entry else raw["input"]
    if tool is None:
        job.update(tool=ref, tool_sha256=None, input_sha256=digest(inputs), inputs=inputs, input_file=entry,
                   permissions=[], dependencies=[])
        return
    if project_check(tool):
        if raw.get("candidate") is not True or entry is not None or inputs != {}:
            raise ValueError("Project checks need a combined candidate and no caller-supplied input values")
    else:
        validate(tool["inputs"], inputs)
    if ref == SCOPE:
        if inputs["head"] != rev:
            raise ValueError("A scope check's head must match this plan's Git commit")
        if inputs["base"] not in verified_commits:
            source.require_commit(project, inputs["base"])
            verified_commits.add(inputs["base"])
        check_scope(inputs, [])
    elif ref == CSV_ROWS:
        if inputs["commit"] != rev:
            raise ValueError("A CSV check's commit must match this plan's Git commit")
        job["observed_file"] = source.file_entry(project, entries, inputs["path"], source.MAX_CONTEXT)
        if len(set(inputs["expected"])) != len(inputs["expected"]):
            raise ValueError("CSV criterion expects unique row identities")
    job.update(tool=ref, tool_sha256=digest(tool), input_sha256=digest(inputs), inputs=inputs,
               input_file=entry, permissions=tool["permissions"], dependencies=tool["dependencies"])


def candidate_tool(db, raw, job, allow_unready):
    if raw.get("candidate") is not True or raw.get("input") != {} or "input_file" in raw:
        raise ValueError("Candidate checks require candidate:true and exactly an empty input object")
    if job["tool_sha256"] is not None:
        tool = lookup(db, job["tool"])
        if not project_check(tool):
            raise ValueError("Only a pinned project check can observe the combined candidate")
        job["check"] = tool["check"]
    elif not allow_unready:
        raise ValueError("Register and approve the project check first")
    job["candidate"] = True


def delivery_plan(specs):
    editors = sorted(key for key, job in specs.items() if job["kind"] == "edit")
    for job in specs.values():
        if job.get("candidate"):
            if not editors or set(editors) != set(job["needs"]):
                raise ValueError("A candidate-bound check must depend on exactly the combined edit jobs")
        if "acceptance" in job:
            evidence = job["acceptance"]
            if set(job["needs"]) != evidence.keys() or any(
                    key not in specs or not specs[key].get("candidate") for key in evidence):
                raise ValueError("Source-blind acceptance needs only the explicitly approved candidate checks")
    return dict(edits=editors, scope_sha256=delivery.SCOPE_PIN) if editors else None


def acceptance_evidence(raw, seat):
    if seat.get("role") != "reviewer" or seat["effective"].get("harness") != "codex":
        raise ValueError("Source-blind acceptance needs a Codex reviewer seat")
    evidence = mapping(raw, "approved acceptance evidence")
    if not evidence or len(evidence) > 32:
        raise ValueError("Source-blind acceptance needs one to 32 approved check outputs")
    for key, fields in evidence.items():
        validate(KEY, key, "acceptance check job ID")
        if not keys(fields, "approved numeric output field", limit=128):
            raise ValueError("Approve the exact numeric or boolean fields from each candidate check")
    return evidence


def make_plan(project, assignment, spec, *, workspace=None, workspace_slots=None, project_slots=None,
              allow_unready=False, task=None, occurrence=None, recall=True):
    validate(KEY, assignment, "assignment ID")
    known_fields(spec, ("jobs",), ("satisfaction", "review", "work_contract", "configuration_version",
                                  "retry_policy", "preservation", "exchange", "series", "navigation"), "execution specification")
    if not isinstance(spec["jobs"], list) or not 1 <= len(spec["jobs"]) <= MAX_JOBS:
        raise ValueError(f"Plan needs one to {MAX_JOBS} useful jobs")
    workspace, workspace_slots, project_slots = journal.workspace_policy(
        project, workspace, workspace_slots, project_slots)
    rev = source.head(project)
    # Include tree objects for creation grants so even a committed empty directory is reserved.
    has_new_paths = any(isinstance(raw, dict) and raw.get("kind") == "edit" and raw.get("new_paths")
                        for raw in spec["jobs"])
    entries = source.tree(project, rev, include_directories=has_new_paths)
    verified_commits = set()
    source_files = {}
    guidance_bytes = 0
    from . import navigation
    with database(project, read_only=True) as db:
        if not journal.exists_table(db, "tickets"):
            raise ValueError("Create and save an assignment before planning")
        ticket = get_ticket(db, assignment)
        if "navigation" in spec:
            navigation.defaults(spec["navigation"], {n["id"] for n in ticket["team"]["nodes"]})
        configuration_lineage = None
        if "configuration_version" in spec:
            from team_builder import configurations
            configuration_lineage = configurations.lineage(db, spec["configuration_version"], ticket["team"])
            portable = configuration_lineage["workflow"].get("spec")
            if portable is not None and {key: value for key, value in spec.items() if key != "configuration_version"} != portable:
                raise ValueError("Pinned workflow specification changed; remove its version or pin an edited copy")
        from . import graph
        if "exchange" in spec:
            from . import exchange
            spec = exchange.expand(spec)
        typed = "architecture" in ticket["team"]
        route_choices = {}
        seats = {s["id"]: s for s in ticket["team"]["nodes"]}
        specs = {}
        for raw in spec["jobs"]:
            common = ("id", "seat", "kind", "instruction")
            optional = ("needs",)
            if not isinstance(raw, dict) or raw.get("kind") not in ("tool", "harness", "edit"):
                raise ValueError("Job kind must be tool, harness or edit")
            if raw["kind"] == "tool":
                known_fields(raw, common + ("tool",), optional + ("input", "input_file", "candidate"), "tool job")
            elif "acceptance" in raw and raw["kind"] == "harness":
                known_fields(raw, common + ("acceptance",), optional + ("timeout_seconds",), "source-blind acceptance job")
            else:
                optional += ("guidance", "disclose", "native_skill")
                if typed:
                    optional += ("routes",)
                    if raw["kind"] == "harness":
                        optional += ("observe_jobs", "observer_trigger", "adaptive_gate", "managed_reply", "fresh_action", "quorum", "request_gate", "request_payload", "max_requests")
                if raw["kind"] == "harness":
                    optional += ("mcp", "restart_context", "retrieval_query", "navigation")
                edit_fields = ("write_paths", "new_paths", "merge") if raw["kind"] == "edit" else ()
                known_fields(raw, common + ("paths",), optional + ("timeout_seconds", "direct", "native_session",
                            "observe_native_children") + edit_fields, raw["kind"] + " job")
            job_id = raw["id"]
            validate(KEY, job_id, "job ID")
            if job_id in specs:
                raise ValueError("Duplicate job ID: " + job_id)
            seat = raw["seat"]
            validate(KEY, seat, "seat ID")
            if seat not in seats and (seat != "local-check" or raw["kind"] != "tool" or seats):
                raise ValueError("Unknown or unsupported owner: " + seat)
            policy = context.check_route(seats.get(seat, {}), raw)
            job = dict(id=job_id, seat=seat, kind=raw["kind"],
                       instruction=string(raw["instruction"], "job instruction", required=True),
                       needs=keys(raw.get("needs", []), "job dependency"))
            if raw["kind"] == "tool":
                tool_job(project, db, rev, entries, raw, job, seats, allow_unready, verified_commits)
                if "candidate" in raw:
                    candidate_tool(db, raw, job, allow_unready)
            else:
                paths = raw.get("paths", []) if "source" in policy["inputs"] else []
                # Jobs can reuse a manifest captured from the same committed tree.
                path_key = tuple(paths) if isinstance(paths, list) and all(isinstance(path, str) for path in paths) else None
                if path_key is None:
                    files = source.manifest(project, entries, paths)
                elif not path_key:
                    files = []
                else:
                    if path_key not in source_files:
                        source_files[path_key] = source.manifest(project, entries, paths)
                    files = source_files[path_key]
                job.update(paths=paths, files=files,
                           timeout_seconds=integer(raw.get("timeout_seconds", 300), "Timeout in seconds", 1800),
                           permissions=["read approved assignment and job intent",
                                        "write one local candidate output through the adapter"])
                harness = seats[seat]["effective"].get("harness")
                if "merge" in raw:
                    from . import candidate_lifecycle
                    if raw.get("guidance") or raw.get("needs") or raw.get("disclose") or raw.get("routes"):
                        raise ValueError("Merge edit does not receive guidance, dependencies or communication")
                    job["merge"] = candidate_lifecycle.freeze(project, raw["merge"])
                    job["permissions"] = ["reconstruct the exact reviewed parent edits locally; no model dispatch"]
                elif integration.needs_native_profile(harness):
                    job["native_profile"] = integration.native_profile(harness)
                    job["permissions"].append(
                        "use the trusted native account, provider and configuration at execution; native startup may load local extensions; no OS sandbox guarantee"
                        if integration.native_acp(harness) else
                        "use the locally reviewed Claude restricted Anthropic API route on POSIX; native managed policy must permit this work")
                if "merge" in raw:
                    pass  # No native prompt or shared guidance is supplied.
                elif "acceptance" not in raw:
                    guidance = shared_guidance.freeze(db, ticket["team"], seats[seat], raw.get("guidance", []))
                    if guidance:
                        guidance_bytes += sum(f["bytes"] for r in guidance["resources"] for f in r["files"])
                        if guidance_bytes > 2 * 1024 * 1024:
                            raise ValueError("Combined frozen guidance exceeds 2 MiB across the plan")
                        job["guidance"] = guidance
                        job["permissions"].append("supply selected shared text to the approved native account; no native skill activation or additional tool authority")
                elif seats[seat].get("guidance"):
                    raise ValueError("Source-blind acceptance cannot receive seat-specific shared guidance; remove the selection")
                if "acceptance" in raw:
                    job["acceptance"] = acceptance_evidence(raw["acceptance"], seats[seat])
                    job["acceptance_profile"] = adapters.ACCEPTANCE_PROFILE
                    job["acceptance_protocol"] = acceptance.DEFAULT_PROTOCOL
                    job["acceptance_instructions"] = acceptance.INSTRUCTIONS[job["acceptance_protocol"]]
                    job["permissions"] = ["read approved intent and selected candidate check output fields",
                                          "write one local acceptance report through the adapter"]
                if job["kind"] == "edit":
                    replacements, additions = raw.get("write_paths", []), raw.get("new_paths", [])
                    edits.write_scope(entries, job["files"], replacements, additions, rev)
                    check_scope(dict(allowed=replacements + additions), [])
                    job["write_paths"] = sorted(replacements)
                    if additions:
                        job["new_paths"] = sorted(additions)
                    job["permissions"].append("materialize a local patch for explicitly approved write paths")
                elif "mcp" in raw:
                    request = raw["mcp"]
                    known_fields(request, ("tool", "input"), (), "native MCP grant")
                    if seats[seat]["effective"].get("harness") != "codex" or request["tool"] != CSV_ROWS:
                        raise ValueError(f"Native MCP supports {CSV_ROWS} on a Codex report job")
                    grant = {"seat": seat}
                    tool_job(project, db, rev, entries, request, grant, seats, allow_unready, verified_commits)
                    job["mcp"] = grant
                    job["permissions"].append("run one native MCP CSV check with the exact approved input")
            if "navigation" in raw:
                job["navigation"] = navigation.freeze(project, db, rev, job, raw, seats[seat], spec.get("navigation", {}))
                nav = job["navigation"]
                job["permissions"].append("receive scoped " + nav["binding"]["request"]["operation"] + " evidence via " + nav["delivery"])
            if "native_skill" in raw:
                from . import native_skill
                if (raw["kind"] != "harness" or harness != "claude" or
                        any(key in raw for key in ("mcp", "acceptance", "managed_reply", "fresh_action", "request_payload"))):
                    raise ValueError("Native skills require an ordinary Claude report without other grants")
                skill = native_skill.freeze(db, raw["native_skill"])
                guidance_bytes += len(skill["content"].encode())
                if guidance_bytes > 2 * 1024 * 1024:
                    raise ValueError("Combined frozen guidance exceeds 2 MiB across the plan")
                job["native_skill"] = skill
                job["permissions"].append("invoke /" + skill["name"] + " with the approved report prompt only, no tools or hooks")
            if "retrieval_query" in raw:
                from . import retrieval
                if raw["kind"] != "harness" or "mcp" in raw or "acceptance" in raw:
                    raise ValueError("Targeted lexical retrieval supports ordinary report jobs only")
                job["retrieval_query"] = retrieval.validate_query(raw["retrieval_query"])
                job["permissions"].append("deliver bounded redacted lexical matches from approved source and selected prerequisites only")
            if "restart_context" in raw:
                if raw["restart_context"] != "structured" or "mcp" in raw or "acceptance" in raw or raw["kind"] != "harness":
                    raise ValueError("Structured restart supports ordinary report jobs only")
                job["restart_context"] = "structured"
                job["permissions"].append("on an explicitly approved retry, deliver validated metadata of this job's own retained attempts")
            if "max_requests" in raw:
                job["max_requests"] = raw["max_requests"]
            if "request_gate" in raw:
                validate(KEY, raw["request_gate"], "request source job ID")
                job["request_gate"] = raw["request_gate"]
                job["permissions"].append("activate only when the exact approved request source selects this report slot")
            if "request_payload" in raw:
                if raw["request_payload"] != "addressed" or "request_gate" not in job:
                    raise ValueError("Addressed payload needs an approved request gate")
                job["request_payload"] = "addressed"
                job["permissions"].append("receive only the exact addressed request text, not the requester report or other messages")
            if "quorum" in raw:
                from . import quorum
                job["quorum"] = quorum.normalize(raw["quorum"])
                job["permissions"].append("wait without a process for the approved optional report quorum; disclose only selected authorized results")
            if "disclose" in raw:
                job["disclose"] = keys(raw["disclose"], "disclosed dependencies")
            if "observe_jobs" in raw:
                job["observe_jobs"] = keys(raw["observe_jobs"], "observed prerequisite")
                if raw.get("paths"):
                    raise ValueError("Observer activation cannot select source paths")
                job["permissions"].append("read only approved lifecycle metadata for selected observed prerequisites; no intervention")
            if "observer_trigger" in raw:
                job["observer_trigger"] = graph.normalize_observer_trigger(raw["observer_trigger"])
                job["permissions"].append("activate only at the approved settled metadata threshold; no new authority")
            if "adaptive_gate" in raw:
                job["adaptive_gate"] = graph.normalize_adaptive_gate(raw["adaptive_gate"])
                job["permissions"].append("activate this exact optional report action on approved terminal metadata; no inherited output or authority")
            if "managed_reply" in raw:
                from . import managed_replies
                if raw.get("paths"):
                    raise ValueError("Managed reply cannot select source paths")
                managed_replies.require_job(seats[seat], job)
                job["managed_reply"] = managed_replies.snapshot(project, workspace, ticket, rev, seat,
                                                                raw["managed_reply"], project_db=db)
                job["permissions"].append("receive one exact reviewed managed reply and only its separately released selection, if selected")
            if "fresh_action" in raw:
                from . import fresh_actions
                if raw.get("paths", []) != job["paths"]:
                    raise ValueError("Fresh action source paths require explicit source context")
                fresh_actions.require_job(seats[seat], job)
                job["fresh_action"] = fresh_actions.snapshot(project, workspace, ticket, rev, job, raw["fresh_action"])
                job["permissions"].append("receive settled origin metadata only; separate approval and budget")
            if job["kind"] != "tool" and "merge" not in job and seats[seat]["effective"].get("harness") == "direct":
                from . import direct
                job["direct"] = direct.freeze(job, raw.get("direct", {}), seats[seat]["effective"])
                job["permissions"].append("send bounded model calls to the pinned direct API and use only the approved local tool contract")
            elif "direct" in raw:
                raise ValueError("Direct execution limits require an ordinary direct report or edit seat")
            if "native_session" in raw:
                from . import native_sessions
                job["native_session"] = native_sessions.freeze(job, raw["native_session"], harness, job.get("native_profile"))
                job["permissions"].append("use the exact approved native session operations and retain an owned local session receipt")
            if "observe_native_children" in raw:
                if (raw["observe_native_children"] is not True or harness != "codex" or
                        "merge" in job or "acceptance" in job):
                    raise ValueError("Native child observation needs an ordinary managed Codex report or edit")
                job["observe_native_children"] = True
                job["permissions"].append("record redacted status from reported native child events; no additional native authority")
            if typed:
                graph.require_behavior(seats.get(seat, {}), job)
                route_choices[job_id] = raw.get("routes", {})
                if raw["kind"] != "tool" and "acceptance" not in job:
                    job.setdefault("disclose", [])
            specs[job_id] = job

    if "series" in spec:
        from . import controller
        series = controller.bind(spec["series"], specs)
    by_seat = {}
    for job in specs.values():
        by_seat.setdefault(job["seat"], []).append(job["id"])
    for job in specs.values():
        missing_seats = []
        for seat_id in seats.get(job["seat"], {}).get("needs", []):
            if seat_id not in by_seat:
                if not allow_unready:
                    raise ValueError(f"Dependency seat {seat_id} has no useful job")
                missing_seats.append(seat_id)
                continue
            job["needs"] = list(dict.fromkeys(job["needs"] + by_seat[seat_id]))
        missing_jobs = [key for key in job["needs"] if key not in specs]
        if missing_seats or missing_jobs:
            if not allow_unready:
                raise ValueError("Unknown dependency for job " + job["id"])
            job["unresolved_dependencies"] = dict(seats=missing_seats, jobs=missing_jobs)
        if job["kind"] != "tool":
            seat = seats[job["seat"]]
            job["context"] = context.manifest(seat, job)
            if "retrieval_query" in job:
                disclosed = context.content_dependencies(job)
                if not job["files"] and not disclosed:
                    raise ValueError("Targeted retrieval needs approved source or content dependencies")
                if any(key not in specs or specs[key].get("candidate") or specs[key]["kind"] == "edit" or "mcp" in specs[key] for key in disclosed):
                    raise ValueError("Targeted retrieval does not support candidate, edit or native-tool handoffs")
            job["seat_instructions"] = "" if "acceptance" in job else seat["effective_instructions"]
            if context.includes(job, "source"):
                job["permissions"].append("read explicitly approved committed snapshots")
            if context.includes(job, "dependency_outputs"):
                job["permissions"].append("read approved prerequisite outputs")
    check_graph({key: [need for need in job["needs"] if need in specs] for key, job in specs.items()},
                "execution job dependencies")
    if typed:
        compiled_routes = graph.routes(ticket["team"], list(specs.values()), route_choices)
        for job in specs.values():
            job["graph_routes"] = compiled_routes[job["id"]]
            graph.require_adaptive_gate(ticket["team"], list(specs.values()), job)
            observed = graph.observer_inputs(ticket["team"], list(specs.values()), job)
            if observed is not None:
                job["observer_input"] = observed
    combined = delivery_plan(specs)
    satisfied = keys(spec.get("satisfaction", []), "satisfaction job ID")
    if satisfied and not ticket["criteria"]:
        raise ValueError("Set explicit assignment acceptance criteria for a satisfaction gate")
    for key in satisfied:
        job = specs.get(key)
        if (not job or job["kind"] != "tool" or job["needs"] or job.get("tool") == SCOPE or
                not job.get("input_file")):
            raise ValueError("Satisfaction requires an independent deterministic criterion job with committed inputs")
    if any(set(job["needs"]).intersection(satisfied) for job in specs.values()):
        raise ValueError("Satisfaction checks cannot also be ordinary job prerequisites")
    plan = dict(schema=1, workspace=str(workspace), project=journal.project_key(project, workspace),
                workspace_slots=workspace_slots, project_slots=project_slots, run_slots=ticket["team"]["slots"],
                assignment=ticket, commit=rev, satisfaction=satisfied, jobs=list(specs.values()))
    if task is not None:
        from . import task_continuity, task_inbox, task_schedule, tasks

        plan["task"] = tasks.plan_pin(project, workspace, task, plan)
        if occurrence is not None:
            plan["occurrence"] = task_schedule.plan_binding(project, workspace, plan["task"], occurrence)
        task_inputs = task_inbox.plan_inputs(project, workspace, plan["task"], plan)
        if task_inputs is not None:
            plan["task_inputs"] = task_inputs
        decisions = task_continuity.plan_material(project, workspace, plan["task"], rev)
        if decisions:
            plan["task_decisions"] = decisions
        from . import task_context
        with journal.connection(workspace) as context_db:
            context_db.execute("BEGIN")
            selected = task_context.freeze(context_db, tasks.read(context_db, plan["project"], task))
            if selected:
                plan["task_context"] = selected
    elif occurrence is not None:
        raise ValueError("A scheduled occurrence requires its durable task")
    if "navigation" in spec:
        plan["navigation"] = spec["navigation"]
    if combined:
        plan["delivery"] = combined
    if "review" in spec:
        from .review import freeze

        plan["review"] = freeze(project, entries, plan, spec["review"])
    elif any("acceptance" in job for job in specs.values()):
        raise ValueError("A source-blind acceptance job requires a human review checkpoint")
    if any("observe_jobs" in job or "adaptive_gate" in job for job in plan["jobs"]) and "work_contract" not in spec:
        raise ValueError("Observer activation requires an ordinary cumulative work contract")
    if any(job.get("restart_context") == "structured" for job in plan["jobs"]) and "work_contract" not in spec:
        raise ValueError("Structured restart requires a cumulative work contract")
    if configuration_lineage is not None:
        plan["configuration_lineage"] = configuration_lineage
    if any("quorum" in job or "request_gate" in job or "max_requests" in job for job in plan["jobs"]) and "work_contract" not in spec:
        raise ValueError("Optional quorum requires a cumulative work contract")
    if "exchange" in spec:
        plan["exchange"] = spec["exchange"]
        if "wait" in plan["exchange"]:
            for stage in plan["exchange"]["stages"]:
                specs[stage["continuation"]]["wait_for_requests"] = True
    if "series" in spec:
        plan["series"] = series
    codex_jobs = [job for job in plan["jobs"] if job["kind"] != "tool" and "merge" not in job and
                  seats[job["seat"]]["effective"].get("harness") == "codex"]
    if codex_jobs:
        executable_revision = adapters.codex_executable_revision()
        with database(project, read_only=True) as db:
            observation = integration.codex_observation(db, executable_revision)
        version = observation.get("version") if observation else adapters.CODEX_VERSION
        for job in codex_jobs:
            operation = adapters.codex_operation(job)
            job["native_profile"] = adapters.codex_expected_profile(operation, executable_revision, version)
    claude_jobs = [job for job in plan["jobs"] if job["kind"] == "harness" and
                   seats[job["seat"]]["effective"].get("harness") == "claude"]
    if claude_jobs:
        from . import claude
        route = claude.credential_route(project)
        for job in claude_jobs:
            job["credential_route"] = route
    if "work_contract" in spec:
        plan["work_contract"] = contracts.freeze(plan, spec["work_contract"])
    elif typed:
        graph.require_role_limits(plan, None)
    if "retry_policy" in spec:
        from . import policy
        plan["retry_policy"] = policy.freeze(plan, spec["retry_policy"])
    if "preservation" in spec:
        from . import memory
        plan["preservation"] = memory.preservation_policy(plan, spec["preservation"])
    from . import candidate_lifecycle
    candidate_lifecycle.require_plan(plan)
    from . import direct
    direct.require_plan(plan)
    from . import fresh_actions, managed_replies
    managed_replies.require_plan(plan)
    fresh_actions.require_plan(plan)
    if recall and any(job["kind"] != "tool" for job in plan["jobs"]):
        from . import task_memory
        with journal.connection(workspace) as db:
            db.execute("BEGIN")
            memory = task_memory.freeze(db, plan)
        if memory:
            plan["task_memory"] = memory
    return plan


def readiness(plan, project):
    from . import preparation

    return preparation.readiness(project, plan)
