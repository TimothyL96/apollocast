"""Immutable reusable configuration components in the existing profile store.

Versions are content-addressed. Materialization is explicit and produces a
normal team draft; neither references nor reusable instructions confer grants.
"""

import json

from tool_catalog.checks import HASH, digest, validate
from . import model
from run_engine import graph

VERSION = 1
KINDS = ("role", "agent", "team", "workflow", "profile")
TABLE = "configuration_versions"


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Invalid reusable configuration fields")


def get(db, key, kind=None):
    validate(HASH, key, "configuration version")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
        raise ValueError("Unknown configuration version")
    row = db.execute(f"SELECT document FROM {TABLE} WHERE id=?", (key,)).fetchone()
    if row is None:
        raise ValueError("Unknown configuration version")
    doc = json.loads(row[0])
    if not isinstance(doc, dict) or digest(doc) != key or doc.get("version") != VERSION or doc.get("kind") not in KINDS or (kind and doc["kind"] != kind):
        raise ValueError("Configuration version or reference kind changed")
    return doc


def body(db, key, kind):
    return get(db, key, kind)["definition"]


def materialize_team(db, value):
    fields(value, ("slots", "nodes"), ("next_id", "architecture"))
    if not isinstance(value["nodes"], list) or len(value["nodes"]) > model.MAX_SEATS:
        raise ValueError("Invalid reusable team size")
    nodes = []
    for member in value["nodes"]:
        fields(member, ("id", "parent", "agent"), ("name", "name_mode", "needs"))
        agent = body(db, member["agent"], "agent")
        role = body(db, agent["role"], "role")
        # The behavior capability remains the existing validated runtime role.
        seat = model.new_seat(role["base_role"], member["id"], member["parent"])
        seat.update(settings=agent["settings"], instructions=role["instructions"],
                    name=member.get("name", ""), name_mode=member.get("name_mode", "id"))
        if "context" in agent:
            seat["context"] = agent["context"]
        if "needs" in member:
            if "architecture" not in value:
                raise ValueError("Reusable dependencies require graph mode")
            seat["needs"] = member["needs"]
        if "custom_role" in role:
            seat["custom_role"] = role["custom_role"]
        nodes.append(seat)
    return model.profile_template(dict(slots=value["slots"], next_id=value.get("next_id", len(nodes) + 1),
                                       nodes=nodes, defaults={}, role_defaults={},
                                       **({"architecture": value["architecture"]} if "architecture" in value else {})))


def portable_spec(spec, workflow):
    """Reusable job intent, never a reusable local file/tool/attempt grant.

    Structural validation here; the existing planner validates the full
    topology, disclosure, roles, policy and budgets against the selected
    assignment when instantiated. No external origin or native action is
    portable. This is deliberately a report-only template, not a second plan.
    """
    from run_engine.limits import MAX_JOBS, MAX_PLAN_SPEC_BYTES
    fields(spec, ("jobs", "work_contract"), ("review", "retry_policy", "series", "exchange", "preservation"))
    if not isinstance(spec["jobs"], list) or not 1 <= len(spec["jobs"]) <= MAX_JOBS:
        raise ValueError("Portable workflow needs bounded report jobs")
    if len(json.dumps(spec, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_PLAN_SPEC_BYTES:
        raise ValueError("Portable workflow exceeds the existing plan size limit")
    keys = set()
    from tool_catalog.checks import KEY
    for job in spec["jobs"]:
        fields(job, ("id", "seat", "kind", "instruction", "paths"),
               ("needs", "disclose", "routes", "observe_jobs", "observer_trigger", "adaptive_gate", "quorum", "request_gate",
                "request_payload", "max_requests", "retrieval_query", "restart_context", "timeout_seconds"))
        validate(KEY, job["id"], "portable workflow job ID")
        validate(KEY, job["seat"], "portable workflow seat ID")
        if job["kind"] != "harness" or job["paths"] != [] or job["id"] in keys:
            raise ValueError("Portable workflows require unique read-only report jobs without file grants")
        keys.add(job["id"])
    from run_engine import controller, exchange, memory
    if "series" in spec:
        controller.validate(spec["series"], {job["id"]: job for job in spec["jobs"]})
    if "exchange" in spec:
        exchange.expand(spec)
    if "preservation" in spec:
        memory.preservation_policy(spec, spec["preservation"])
    contract = spec["work_contract"]
    if (not isinstance(contract, dict) or contract.get("participation", "exact") != workflow["participation"] or
            contract.get("max_attempts_per_job", 3) != workflow["max_attempts_per_job"] or
            any(key.startswith("managed_child_") for key in contract)):
        raise ValueError("Portable workflow must retain its declared participation and attempt cap without external child authority")
    return spec


def normalize(db, kind, value):
    if kind == "role":
        fields(value, ("base_role", "instructions"), ("custom_role",))
        if value["base_role"] not in model.ROLES:
            raise ValueError("Unknown supported role behavior")
        return dict(base_role=value["base_role"], instructions=model.string(
            value["instructions"], "reusable role instructions", limit=model.MAX_INSTRUCTIONS),
            **({"custom_role": graph.role(value["custom_role"])} if "custom_role" in value else {}))
    if kind == "agent":
        fields(value, ("role", "settings"), ("context",))
        role = body(db, value["role"], "role")
        result = dict(role=value["role"], settings=model.options(value["settings"]))
        if "context" in value:
            result["context"] = model.validate_context(value["context"], role["base_role"])
        return result
    if kind == "team":
        normalized = materialize_team(db, value)
        return dict(slots=normalized["slots"], next_id=normalized["next_id"], nodes=[dict(id=seat["id"], parent=seat["parent"],
                    agent=member["agent"], name_mode=seat["name_mode"], name=seat["name"],
                    **({"needs": seat["needs"]} if "architecture" in normalized else {}))
                    for member, seat in zip(value["nodes"], normalized["nodes"])],
                    **({"architecture": normalized["architecture"]} if "architecture" in normalized else {}))
    if kind == "workflow":
        fields(value, ("participation", "max_attempts_per_job"), ("spec",))
        if value["participation"] not in ("exact", "minimum", "adaptive") or type(value["max_attempts_per_job"]) is not int or not 1 <= value["max_attempts_per_job"] <= 3:
            raise ValueError("Invalid reusable workflow participation or attempt limit")
        if "spec" in value:
            portable_spec(value["spec"], value)
        elif value["participation"] != "exact":
            raise ValueError("Minimum/adaptive workflows need an explicit portable job specification")
        return dict(value)
    if kind == "profile":
        fields(value, ("team", "workflow"), ("composition",))
        team = body(db, value["team"], "team")
        workflow = body(db, value["workflow"], "workflow")
        if "spec" in workflow and not {job["seat"] for job in workflow["spec"]["jobs"]} <= {seat["id"] for seat in team["nodes"]}:
            raise ValueError("Portable workflow owners must exist in the selected team version")
        if "composition" in value:
            composition = value["composition"]
            fields(composition, ("versions", "slots", "preview_sha256"), ("include_workflows",))
            preview = compose_preview(db, composition["versions"], slots=composition["slots"],
                                      include_workflows=composition.get("include_workflows", False))
            if preview["id"] != composition["preview_sha256"] or signature(preview["team"]) != signature(materialize_team(db, team)):
                raise ValueError("Composition provenance does not match the pinned team")
            if composition.get("include_workflows") and workflow != preview["workflow"]:
                raise ValueError("Composition provenance does not match the pinned workflow")
        return dict(value)
    raise ValueError("Unsupported reusable configuration kind")


def put(db, kind, definition):
    doc = dict(version=VERSION, kind=kind, definition=normalize(db, kind, definition))
    key = digest(doc)
    db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, document TEXT NOT NULL)")
    db.execute(f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?)", (key, json.dumps(doc, sort_keys=True)))
    if get(db, key) != doc:
        raise ValueError("Configuration version collision")
    return dict(id=key, **doc)


def role_definition(seat):
    return dict(base_role=seat["role"], instructions=seat["instructions"],
                **({"custom_role": seat["custom_role"]} if "custom_role" in seat else {}))


def role_version(seat):
    return digest(dict(version=VERSION, kind="role", definition=role_definition(seat)))


def agent_definition(team, seat):
    layers = [("team", team["defaults"]), ("role", team["role_defaults"].get(seat["role"], {})),
              ("seat", seat["settings"])]
    settings = {key: value for _, values in layers for key, value in values.items()}
    sources = {key: layer for layer, values in layers for key in values}
    return dict(role=role_version(seat), settings=settings,
                **({"context": seat["context"]} if "context" in seat else {})), sources


def agent_lineage(team):
    portable = model.profile_template(team)
    originals = {node["id"]: node for node in team["nodes"]}
    result = {}
    for seat in portable["nodes"]:
        definition, sources = agent_definition(portable, seat)
        original = originals[seat["id"]]
        setup = model.seat_setup(original)
        overrides = {key: original[key]["mode"] for key in ("context_override", "instructions_override")
                     if key in original}
        result[seat["id"]] = dict(agent_sha256=digest(dict(version=VERSION, kind="agent", definition=definition)),
                                  setting_sources=sources, overrides=overrides,
                                  context_default=setup["context_default_source"],
                                  instructions_default=setup["instructions_default_source"],
                                  context_mode=setup["effective_context"]["mode"])
    return result


def pin(db, team, *, composition=None, workflow_definition=None):
    portable = model.profile_template(team)
    members = []
    for seat in portable["nodes"]:
        put(db, "role", role_definition(seat))
        definition, _ = agent_definition(portable, seat)
        agent = put(db, "agent", definition)
        members.append(dict(id=seat["id"], parent=seat["parent"], agent=agent["id"],
                            name_mode=seat["name_mode"], name=seat["name"],
                            **({"needs": seat["needs"]} if "architecture" in portable else {})))
    roster = put(db, "team", dict(slots=portable["slots"], next_id=portable["next_id"], nodes=members,
                    **({"architecture": portable["architecture"]} if "architecture" in portable else {})))
    workflow = put(db, "workflow", workflow_definition if workflow_definition is not None else dict(participation="exact", max_attempts_per_job=3))
    result = put(db, "profile", dict(team=roster["id"], workflow=workflow["id"],
                                     **({"composition": composition} if composition is not None else {})))
    return dict(**result, exclusions=["tool grants", "local guidance references", "assignment scope and notes", "credentials"],
                workflow_application="explicit execution specification only")


def restore(db, key):
    profile = body(db, key, "profile")
    team = materialize_team(db, body(db, profile["team"], "team"))
    workflow = body(db, profile["workflow"], "workflow")
    return team, workflow


def exists(db, table):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def retired(db, key):
    return exists(db, "configuration_retired") and bool(db.execute(
        "SELECT 1 FROM configuration_retired WHERE id=?", (key,)).fetchone())


def component_ids(db, key):
    """Exact transitive component versions; references cannot grant authority."""
    result = {}
    def visit(version, kind):
        if version in result:
            if result[version] != kind:
                raise ValueError("Inconsistent configuration reference kind")
            return
        doc = get(db, version, kind)
        result[version] = kind
        definition = doc["definition"]
        if kind == "profile":
            visit(definition["team"], "team")
            visit(definition["workflow"], "workflow")
        elif kind == "team":
            for node in definition["nodes"]:
                visit(node["agent"], "agent")
        elif kind == "agent":
            visit(definition["role"], "role")
    visit(key, "profile")
    return result


def selectable(db, key):
    ids = component_ids(db, key)
    if any(retired(db, version) for version in ids):
        raise ValueError("A pinned configuration component is retired; select an active version")
    return ids


def signature(team):
    portable = model.profile_template(team)
    return dict(slots=portable["slots"], next_id=portable["next_id"], nodes=[dict(
        id=seat["id"], parent=seat["parent"], role=seat["role"], name=seat["name"], name_mode=seat["name_mode"],
        instructions=seat["instructions"], settings={**portable["defaults"],
            **portable["role_defaults"].get(seat["role"], {}), **seat["settings"]},
        **({"context": seat["context"]} if "context" in seat else {}),
        **({"custom_role": seat["custom_role"]} if "custom_role" in seat else {}),
        **({"needs": seat["needs"]} if "architecture" in portable else {})) for seat in portable["nodes"]],
        **({"architecture": portable["architecture"]} if "architecture" in portable else {}))


def lineage(db, key, team, *, new=True):
    ids = selectable(db, key) if new else component_ids(db, key)
    materialized, workflow = restore(db, key)
    if signature(materialized) != signature(team):
        raise ValueError("The assignment no longer matches the selected reusable configuration; pin the effective configuration again")
    return dict(version=VERSION, profile=key, components=ids, team_sha256=digest(signature(team)),
                workflow=workflow, authority="separate-approved-job-manifest")


def require_lineage(db, plan, *, new=False):
    if "configuration_lineage" in plan:
        actual = plan["configuration_lineage"]
        if actual != lineage(db, actual["profile"], plan["assignment"]["team"], new=new):
            raise ValueError("The frozen reusable configuration lineage changed")


def default(db):
    if not exists(db, "configuration_default"):
        return None
    row = db.execute("SELECT id FROM configuration_default WHERE singleton=1").fetchone()
    return row[0] if row else None


def set_default(db, key):
    if key is not None:
        selectable(db, key)
    db.execute("CREATE TABLE IF NOT EXISTS configuration_default (singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT NOT NULL)")
    db.execute("DELETE FROM configuration_default")
    if key is not None:
        db.execute("INSERT INTO configuration_default VALUES (1,?)", (key,))
    return dict(default=key)


def retire(db, key):
    get(db, key)
    selected = default(db)
    if selected and key in component_ids(db, selected):
        raise ValueError("Clear or replace the selected default before retiring its component")
    db.execute("CREATE TABLE IF NOT EXISTS configuration_retired (id TEXT PRIMARY KEY)")
    db.execute("INSERT OR IGNORE INTO configuration_retired VALUES (?)", (key,))
    return dict(id=key, retired=True, historical_versions_preserved=True)


def catalogue(db, *, after=None, limit=50):
    if after is not None:
        validate(HASH, after, "configuration page cursor")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Configuration page limit must be one to 100")
    rows = db.execute(f"SELECT id FROM {TABLE} WHERE id>? ORDER BY id LIMIT ?", (after or "", limit + 1)).fetchall() if exists(db, TABLE) else []
    records = []
    for (key,) in rows[:limit]:
        doc = get(db, key)
        records.append(dict(id=key, kind=doc["kind"], retired=retired(db, key)))
    return dict(versions=records, default=default(db), next_after=records[-1]["id"] if len(rows)>limit else None)


def compose_report_workflows(components, source_slots, slots):
    """Remap explicit one-claim report workflows into independent populations.

    Do not concatenate opaque JSON or infer new connections. Preserve source
    participation, per-population claim limits and nested resource constraints.
    Contracts requiring cross-run origins, independent reviewer seats, or
    controller/retry semantics not representable in one spec are refused.
    The ordinary planner remains the executable validation boundary.
    """
    import copy
    from run_engine.limits import MAX_JOBS
    jobs, authors, criteria, required, groups = [], [], [], [], {}
    modes, depths = [], []
    series, exchange_policy, captures = None, None, []
    extra_jobs = 0
    total = 0
    for component, old_slots in zip(components, source_slots):
        workflow = component["source_workflow"]
        if "spec" not in workflow or workflow["max_attempts_per_job"] != 1:
            raise ValueError("Workflow composition requires an explicit one-claim report workflow in every population")
        spec = copy.deepcopy(workflow["spec"])
        portable_spec(spec, workflow)
        source_count = len(spec["jobs"])
        if "exchange" in spec:
            from run_engine import exchange
            if exchange_policy is not None:
                raise ValueError("Independent exchange schedules need separate plans")
            expanded = exchange.expand(spec)
            source_count = len(expanded["jobs"])
            extra_jobs = source_count - len(spec["jobs"])
        if "retry_policy" in spec or any("restart_context" in job for job in spec["jobs"]):
            raise ValueError("Retry controllers and restart context are not portable across composed workflows")
        if "review" not in spec:
            raise ValueError("Every composed workflow needs an explicit review checkpoint")
        review = spec["review"]
        fields(review, ("authors", "criteria"), ("candidates",))
        if review.get("candidates"):
            raise ValueError("Composed report workflows cannot carry committed-file review grants")
        if not isinstance(review["criteria"], list) or not review["criteria"]:
            raise ValueError("Every composed workflow needs evidence-backed criteria")
        prefix = component["population"]
        mapping = {job["id"]: f"{prefix}-job-{i}" for i, job in enumerate(spec["jobs"], 1)}
        def ref(key):
            if not isinstance(key, str) or key not in mapping:
                raise ValueError("Unknown job reference in a composed workflow")
            return mapping[key]
        def refs(values):
            if not isinstance(values, list) or any(not isinstance(value, str) for value in values) or len(set(values)) != len(values):
                raise ValueError("Composed workflow references must be a unique list")
            return [ref(key) for key in values]
        if "exchange" in spec:
            exchange_policy = spec["exchange"]
            for field in ("requester", "continuation"):
                exchange_policy[field] = ref(exchange_policy[field])
            for rule in exchange_policy.get("rules", []):
                rule["member"] = ref(rule["member"])
                if "from_member" in rule:
                    rule["from_member"] = ref(rule["from_member"])
            if "limits" in exchange_policy:
                exchange_policy["limits"] = {ref(key): bounds for key, bounds in exchange_policy["limits"].items()}
        for job in spec["jobs"]:
            seat = job["seat"]
            if seat not in component["seats"]:
                raise ValueError("Composed workflow seat is not in its source population")
            job.update(id=ref(job["id"]), seat=component["seats"][seat])
            for field in ("needs", "disclose", "observe_jobs"):
                if field in job:
                    job[field] = refs(job[field])
            if "request_gate" in job:
                job["request_gate"] = ref(job["request_gate"])
            if "routes" in job:
                routes = {}
                if not isinstance(job["routes"], dict):
                    raise ValueError("Invalid source routes")
                for origin, route in job["routes"].items():
                    fields(route, ("kind",), ("request",))
                    if "request" in route:
                        route["request"] = ref(route["request"])
                    routes[ref(origin)] = route
                job["routes"] = routes
            if "quorum" in job:
                from run_engine import quorum
                q = quorum.normalize(job["quorum"])
                q["members"] = refs(q["members"])
                if "required_available" in q:
                    q["required_available"] = refs(q["required_available"])
                job["quorum"] = q
            if "observer_trigger" in job:
                job["observer_trigger"] = graph.normalize_observer_trigger(job["observer_trigger"])
            if "adaptive_gate" in job:
                gate = graph.normalize_adaptive_gate(job["adaptive_gate"])
                gate["source"] = ref(gate["source"])
                if "watch" in gate:
                    gate["watch"] = refs(gate["watch"])
                if "council" in gate:
                    gate["council"]["advisors"] = refs(gate["council"]["advisors"])
                job["adaptive_gate"] = gate
        if "series" in spec:
            if series is not None:
                raise ValueError("Independent series cannot share one plan-wide ordered controller")
            series = dict(spec["series"], jobs=refs(spec["series"]["jobs"]))
        if "preservation" in spec:
            capture = spec["preservation"]
            captures.append(dict(capture, jobs=refs(capture["jobs"])))
        authors.extend(refs(review["authors"]))
        criterion_ids = {}
        for i, criterion in enumerate(review["criteria"], 1):
            fields(criterion, ("id", "requested", "evidence"))
            from tool_catalog.checks import KEY
            validate(KEY, criterion["id"], "composed criterion ID")
            if criterion["id"] in criterion_ids:
                raise ValueError("Duplicate source review criterion")
            key = f"{prefix}-criterion-{i}"
            criterion_ids[criterion["id"]] = key
            criteria.append(dict(criterion, id=key, evidence=refs(criterion["evidence"])))
        component.update(jobs=mapping, criteria=criterion_ids)
        contract = spec["work_contract"]
        fields(contract, (), ("participation", "max_attempts_per_job", "max_activations", "required_jobs", "max_depth", "group_limits"))
        mode = workflow["participation"]
        modes.append(mode)
        if mode == "exact":
            if "required_jobs" in contract:
                raise ValueError("Exact source participation cannot select a subset")
            required.extend(mapping.values())
        else:
            if not contract.get("required_jobs"):
                raise ValueError("Composed optional participation requires explicit required jobs")
            required.extend(refs(contract["required_jobs"]))
        limit = contract.get("max_activations", source_count)
        if type(limit) is not int or not 1 <= limit <= source_count:
            raise ValueError("Invalid source one-claim activation limit")
        total += limit
        depth = contract.get("max_depth")
        if depth is not None and (type(depth) is not int or depth < 1):
            raise ValueError("Invalid source depth bound")
        depths.append(depth)
        groups[prefix] = dict(max_activations=limit, max_parallel=min(old_slots, slots, len(mapping)))
        if not isinstance(contract.get("group_limits", {}), dict):
            raise ValueError("Invalid source group limits")
        for key, limits in contract.get("group_limits", {}).items():
            if key not in component["groups"]:
                raise ValueError("Unknown composed resource group")
            fields(limits, (), ("max_activations", "max_parallel"))
            if not limits or any(type(value) is not int or value < 1 for value in limits.values()):
                raise ValueError("Invalid source resource group limits")
            groups[component["groups"][key]] = dict(limits)
            if "max_parallel" in limits:
                groups[component["groups"][key]]["max_parallel"] = min(limits["max_parallel"], slots)
        jobs.extend(spec["jobs"])
    if len(jobs) + extra_jobs > MAX_JOBS or len(criteria) > 128 or len(set(depths)) != 1:
        raise ValueError("Composed workflow exceeds a bound or has incompatible depth policies")
    mode = "adaptive" if "adaptive" in modes else "minimum" if "minimum" in modes else "exact"
    contract = dict(participation=mode, max_attempts_per_job=1, max_activations=total, group_limits=groups)
    if mode != "exact":
        contract["required_jobs"] = required
    if depths[0] is not None:
        contract["max_depth"] = depths[0]
    result = dict(jobs=jobs, work_contract=contract, review=dict(authors=authors, criteria=criteria))
    if exchange_policy:
        result["exchange"] = exchange_policy
        exchange.expand(result)
    if series:
        result["series"] = series
    if captures:
        # Each selected report can settle at most once in these workflows.
        # A smaller allowance in any component cannot safely be pooled.
        if len(captures) > 1 and any("minimum_prompt_bytes" in c for c in captures):
            raise ValueError("Keep prompt-triggered capture policies in separate workflows")
        if len(captures) > 1 and any(c["max_captures"] < len(c["jobs"]) for c in captures):
            raise ValueError("Cannot pool contested capture allowances across populations")
        from run_engine import memory
        combined = captures[0] if len(captures) == 1 else dict(
            jobs=[job for c in captures for job in c["jobs"]], fallback="settlement",
            max_captures=sum(len(c["jobs"]) for c in captures))
        memory.preservation_policy(result, combined)
        result["preservation"] = combined
    return dict(participation=mode, max_attempts_per_job=1, spec=result)


def compose_preview(db, versions, *, slots, include_workflows=False):
    """Compose exact active profile versions as independent typed subgraphs.

    A repeated profile is a separate population. Every reference is remapped;
    no cross-population channel, local scope, grant, or workflow policy is
    inferred. The caller previews before pinning an immutable result.
    """
    import copy
    if not isinstance(versions, list) or not 2 <= len(versions) <= 8:
        raise ValueError("Compose two to eight reusable populations")
    if type(include_workflows) is not bool:
        raise ValueError("Choose explicitly whether to compose portable workflows")
    nodes, groups, edges, observers, components, source_slots = [], [], [], [], [], []
    for number, key in enumerate(versions, 1):
        selectable(db, key)
        team, workflow = restore(db, key)
        source_slots.append(team["slots"])
        if not team['nodes']:
            raise ValueError("A composed population needs at least one seat")
        if 'architecture' not in team:
            raise ValueError("Compose typed graph profiles; convert legacy profiles explicitly first")
        prefix = 'population-' + str(number)
        architecture = team['architecture']
        # Bounded sequential IDs avoid truncation/collision of 64-character
        # source IDs. Keep an explicit source-to-result manifest for inspection.
        seat_ids = {seat['id']: f'{prefix}-seat-{i}' for i, seat in enumerate(team['nodes'], 1)}
        group_ids = {group['id']: f'{prefix}-group-{i}' for i, group in enumerate(architecture['groups'], 1)}
        endpoint_ids = dict(seat_ids, **group_ids)
        nested = {member for group in architecture['groups'] for member in group['members']}
        groups.append(dict(id=prefix, label=f'Population {number}', parent=None,
                           members=[seat_ids[s['id']] for s in team['nodes'] if s['id'] not in nested]))
        for original in team['nodes']:
            seat = copy.deepcopy(original)
            seat.update(id=seat_ids[original['id']], parent=seat_ids[original['parent']] if original['parent'] else None,
                        needs=[seat_ids[k] for k in original['needs']], tools=[], note='', scope='')
            seat.pop('guidance', None)
            nodes.append(seat)
        for group in architecture['groups']:
            groups.append(dict(group, id=group_ids[group['id']],
                               parent=group_ids[group['parent']] if group['parent'] else prefix,
                               members=[seat_ids[k] for k in group['members']]))
        edge_ids = {}
        for i, edge in enumerate(architecture['edges'], 1):
            edge_ids[edge["id"]] = f'{prefix}-edge-{i}'
            edges.append(dict(edge, id=edge_ids[edge["id"]], source=endpoint_ids[edge['source']], target=endpoint_ids[edge['target']]))
        for observer in architecture.get('observers', []):
            observers.append(dict(observer, seat=seat_ids[observer['seat']]))
            if "edge_ids" in observer:
                observers[-1]["edge_ids"] = [edge_ids[key] for key in observer["edge_ids"]]
        components.append(dict(profile=key, population=prefix, seats=seat_ids, groups=group_ids,
                               source_workflow=workflow))
    architecture = dict(version=graph.VERSION, groups=groups, edges=edges)
    if observers:
        architecture['observers'] = observers
    team = model.validate_team(dict(slots=slots, next_id=len(nodes)+1, nodes=nodes,
                                    defaults={}, role_defaults={}, architecture=architecture))
    # Deliberately do not combine conflicting workflow defaults or infer a
    # resource envelope from the source profiles.
    result = dict(version=VERSION, versions=list(versions), slots=slots, components=components, team=team,
                  authority='grant-free-composition; no-cross-population-channels; explicit-workflow-and-plan-required')
    if include_workflows:
        result["workflow"] = compose_report_workflows(components, source_slots, slots)
        result["authority"] = "grant-free-composition; independent-report-workflows; separate-plan-approval-required"
        result["include_workflows"] = True
    return dict(id=digest(result), **result)


def compose(db, versions, *, slots, approval=None, include_workflows=False):
    preview = compose_preview(db, versions, slots=slots, include_workflows=include_workflows)
    if approval is None:
        return dict(preview, saved=False)
    validate(HASH, approval, 'composition preview digest')
    if approval != preview['id']:
        raise ValueError('Composition preview changed')
    provenance = dict(versions=list(versions), slots=slots, preview_sha256=preview["id"])
    if include_workflows:
        provenance["include_workflows"] = True
    composed = pin(db, preview["team"], composition=provenance, workflow_definition=preview.get("workflow"))
    return dict(preview, saved=True, profile=composed['id'])


def workflow_preview(project, assignment, revision, version):
    """Instantiate an exact saved report workflow through ordinary plan preview."""
    from .store import database, get_ticket, Conflict
    from run_engine import planner
    import copy
    with database(project, read_only=True) as db:
        ticket = get_ticket(db, assignment)
        if type(revision) is not int or revision != ticket["revision"]:
            raise Conflict("Assignment changed before workflow preview")
        record = lineage(db, version, ticket["team"])
        workflow = record["workflow"]
        if "spec" not in workflow:
            raise ValueError("Selected profile has defaults only, not a portable execution specification")
        spec = dict(copy.deepcopy(workflow["spec"]), configuration_version=version)
    plan = planner.make_plan(project, assignment, spec, allow_unready=True)
    if plan["assignment"]["revision"] != revision:
        raise Conflict("Assignment changed during workflow preview")
    return dict(profile=version, assignment_revision=revision, spec=spec, plan=plan,
                approved=False, started=False, authority="ordinary-plan-approval-required")
