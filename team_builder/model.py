"""Portable ticket drafts and reusable team templates."""

import copy
import hashlib
import re

from run_engine import acceptance, graph
from run_engine.limits import MAX_SEATS, MAX_SLOTS


ROLES = ("coordinator", "sub-orchestrator", "worker", "reviewer")
MANAGERS = ("coordinator", "sub-orchestrator")
OPTIONS = ("harness", "provider", "model", "reasoning")
MAX_INSTRUCTIONS = 12000
MAX_INSTRUCTION_OVERRIDE = 4000
CONTEXT_VERSION = 1
STANDARD_CONTEXT = "standard"
ACCEPTANCE_CONTEXT = "source-blind-acceptance"
CONTEXT_INPUTS = ("role_instructions", "assignment_note", "written_scope", "source",
                  "dependency_outputs", "native_tool")
OPTIONAL_CONTEXT_INPUTS = CONTEXT_INPUTS[1:]
ROLE_INSTRUCTIONS = {
    "coordinator": "Connect job results to the assignment’s acceptance criteria. Identify prerequisites, "
                   "conflicting results and decisions that need attention. Summarize the next handoff.",
    "sub-orchestrator": "Coordinate the assigned branch. Reconcile prerequisite results, identify blockers "
                        "and summarize the handoff to the coordinator.",
    "worker": "Complete the requested work within the approved scope. Check the result against the job "
              "requirements and report what you verified and any gaps.",
    "reviewer": "Assess the result against the acceptance criteria and the requested checks. Cite the evidence "
                "for findings and distinguish observed failures from gaps in verification.",
}
SEAT_SETUP_FIELDS = ("context_default", "effective_context", "instructions_default", "effective_instructions")
SEAT_PREVIEW_FIELDS = (*SEAT_SETUP_FIELDS, "context_default_source", "instructions_default_source")
SEAT_CUSTOMIZATION_FIELDS = ("context_override", "context_mode", "instructions_override")
NAMES = ("Arden", "Ash", "Aster", "Briar", "Cass", "Cove", "Eden", "Elm",
         "Fern", "Finch", "Indigo", "Jules", "Kit", "Linden", "Mica", "Piper",
         "Reed", "Robin", "Rowan", "Sage", "Scout", "Sol", "Wren", "Vale")


def string(value, label, *, required=False, limit=4000):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Invalid {label} (maximum {limit} characters)")
    return value.strip()


def mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"Invalid {label}")
    return value


def options(raw):
    raw = mapping(raw, "runtime settings")
    if set(raw).difference(OPTIONS):
        raise ValueError("Unknown runtime setting")
    return {k: string(v, k, limit=160) for k, v in raw.items() if v != ""}


def context_groups(inputs, allowed):
    if (not isinstance(inputs, list) or any(item not in allowed for item in inputs)
            or len(inputs) != len(set(inputs))):
        raise ValueError("Seat context inputs must be unique supported input groups")
    return [item for item in allowed if item in inputs]


def validate_context(raw, role):
    raw = mapping(raw, "seat context")
    if (raw.keys() != {"version", "mode", "inputs"} or type(raw["version"]) is not int
            or raw["version"] != CONTEXT_VERSION):
        raise ValueError("Invalid seat context version or fields")
    mode, inputs = raw["mode"], raw["inputs"]
    if mode not in (STANDARD_CONTEXT, ACCEPTANCE_CONTEXT):
        raise ValueError("Unknown seat context mode")
    inputs = context_groups(inputs, CONTEXT_INPUTS)
    if mode == ACCEPTANCE_CONTEXT and (role != "reviewer" or inputs):
        raise ValueError("Source-blind context requires a reviewer seat and fixed acceptance inputs")
    return dict(version=CONTEXT_VERSION, mode=mode, inputs=inputs)


def seat_context(seat):
    if "context" in seat:
        return validate_context(seat["context"], seat["role"])
    return dict(version=CONTEXT_VERSION, mode=STANDARD_CONTEXT, inputs=list(CONTEXT_INPUTS))


def seat_defaults():
    return dict(context=dict(version=CONTEXT_VERSION, mode=STANDARD_CONTEXT, inputs=list(OPTIONAL_CONTEXT_INPUTS)),
                instructions=ROLE_INSTRUCTIONS, acceptance_instructions=acceptance.INSTRUCTIONS[acceptance.DEFAULT_PROTOCOL],
                instructions_limit=MAX_INSTRUCTIONS, override_limit=MAX_INSTRUCTION_OVERRIDE)


def override(raw, label, field):
    raw = mapping(raw, label)
    if raw.keys() != {"mode", field} or raw["mode"] not in ("add", "replace"):
        raise ValueError(f"Invalid {label} mode or fields")
    return raw["mode"], raw[field]


def seat_setup(seat):
    saved = seat_context(seat)
    role = seat["role"]
    context_default = dict(version=CONTEXT_VERSION, mode=STANDARD_CONTEXT, inputs=[
        group for group in OPTIONAL_CONTEXT_INPUTS if saved["mode"] == ACCEPTANCE_CONTEXT or group in saved["inputs"]])
    # Earlier profiles could explicitly withhold their stored instructions.
    saved_instructions = seat["instructions"] if "role_instructions" in saved["inputs"] else ""
    instructions_default = saved_instructions or ROLE_INSTRUCTIONS[role]
    mode = seat.get("context_mode", saved["mode"])
    inputs = context_default["inputs"]
    if extra := seat.get("context_override"):
        inputs = [group for group in OPTIONAL_CONTEXT_INPUTS if group in extra["inputs"] or
                  (extra["mode"] == "add" and group in inputs)]
    guidance = instructions_default
    if extra := seat.get("instructions_override"):
        guidance = instructions_default + "\n\n" + extra["text"] if extra["mode"] == "add" else extra["text"]
        guidance = string(guidance, "effective instructions", required=True, limit=MAX_INSTRUCTIONS)
    return dict(context_default=context_default, instructions_default=instructions_default,
                context_default_source="profile" if "context" in seat and saved["mode"] == STANDARD_CONTEXT else "role",
                instructions_default_source="profile" if saved_instructions else "role",
                effective_context=dict(version=CONTEXT_VERSION, mode=mode,
                                       inputs=[] if mode == ACCEPTANCE_CONTEXT else inputs),
                effective_instructions="" if mode == ACCEPTANCE_CONTEXT else guidance)


def new_seat(role, key, parent):
    return dict(id=key, role=role, parent=parent, name_mode="id", name="",
                instructions="", note="", scope="", needs=[], tools=[], settings={})


def preset(roles):
    nodes = [new_seat(role, f"{role}-{n}", None if n == 1 else "coordinator-1")
             for n, role in enumerate(roles, 1)]
    return dict(slots=2, next_id=len(nodes) + 1, nodes=nodes, defaults={}, role_defaults={})


LEGACY_PRESETS = {"Delivery": preset(("coordinator", "worker", "worker", "reviewer")),
                  "Checks only": preset(()), "Custom": preset(("coordinator",))}


def architecture_preset(seats, *, edges=(), groups=(), observers=()):
    """Editable topology only: no jobs, grants, paid routes or automatic actions."""
    nodes = []
    for key, title, behaviors, parent, guidance in seats:
        node = new_seat("reviewer" if key == "checker" else "worker", key, parent)
        node.update(custom_role=graph.role(dict(label=title, behaviors=list(behaviors))),
                    instructions=guidance,
                    context=dict(version=CONTEXT_VERSION, mode=STANDARD_CONTEXT, inputs=["role_instructions"] if set(behaviors) == {"observe"} else list(CONTEXT_INPUTS)))
        nodes.append(node)
    architecture = dict(version=1, groups=list(groups), edges=[dict(id="channel-" + str(i), kind=kind,
        source=origin, target=target, pass_on=policy) for i, (kind, origin, target, policy) in enumerate(edges, 1)])
    if observers:
        architecture["observers"] = list(observers)
    return dict(slots=min(2, len(nodes)), next_id=len(nodes) + 1, nodes=nodes, defaults={},
                role_defaults={}, architecture=architecture)


# All entries are optional starting configurations; profiles remain editable and
# jobs/explicit permissions must be supplied separately. No hidden coordinator.
SOLO = ("specialist", "Specialist", ("report", "edit", "check"), None,
        "Work on the approved task and distinguish evidence from assumptions.")
FIRST = ("first", "Initial investigator", ("report",), None, "Investigate the task independently.")
SECOND = ("second", "Independent challenger", ("report",), None, "Seek alternative explanations and counterexamples.")
JUDGE = ("compare", "Evidence comparator", ("report", "check"), None,
         "Compare selected findings; distinguish independent evidence and unresolved disagreement.")
LEAD = ("lead", "Branch lead", ("report",), None, "Prepare specific questions and reconcile selected results.")
WORKER = ("worker", "Specialist", ("report", "edit"), "lead", "Perform the approved branch task.")
WATCH = ("watch", "Optional observer", ("observe",), None, "Observe only explicitly subscribed metadata.")
GRAPH_PRESETS = {
    "Graph / Focused solo": architecture_preset([SOLO]),
    "Graph / Fresh refinement": architecture_preset([FIRST,
        ("refine", "Fresh refiner", ("report",), None, "Reassess selected evidence in a fresh activation.")],
        edges=[("share", "first", "refine", "targeted")]),
    "Graph / Independent challenge": architecture_preset([FIRST, SECOND, JUDGE],
        edges=[("share", "first", "compare", "full-authorized"), ("share", "second", "compare", "full-authorized")]),
    "Graph / Discovery": architecture_preset([FIRST, SECOND, JUDGE],
        edges=[("request", "compare", "first", "full-authorized"), ("reply", "first", "compare", "targeted"),
               ("request", "compare", "second", "full-authorized"), ("reply", "second", "compare", "targeted")]),
    "Graph / Maker-checker": architecture_preset([
        ("maker", "Implementer", ("edit", "report"), None, "Implement the approved scoped change."),
        ("checker", "Independent checker", ("check", "report"), None, "Check evidence against protected acceptance criteria.")],
        edges=[("share", "maker", "checker", "full-authorized")]),
    "Graph / Hierarchical handoff": architecture_preset([LEAD, WORKER],
        edges=[("request", "lead", "worker", "full-authorized"), ("reply", "worker", "lead", "full-authorized"),
               ("delegate", "lead", "worker", "none")]),
    "Graph / Competing populations": architecture_preset([FIRST, SECOND, JUDGE],
        groups=[dict(id="population-a", label="Population A", parent=None, members=["first"]),
                dict(id="population-b", label="Population B", parent=None, members=["second"])],
        edges=[("share", "population-a", "compare", "full-authorized"),
               ("share", "population-b", "compare", "full-authorized")]),
    "Graph / Bounded hybrid": architecture_preset([LEAD, WORKER, SECOND, WATCH],
        groups=[dict(id="branch", label="Delivery branch", parent=None, members=["lead", "worker"])],
        edges=[("request", "lead", "worker", "full-authorized"), ("reply", "worker", "lead", "targeted"),
               ("share", "second", "lead", "targeted"), ("observe", "branch", "watch", "none")],
        observers=[dict(seat="watch", mode="advisory", cadence="final", events=["attempt-failed", "job-blocked"], limit=25)]),
}
PRESETS = dict(LEGACY_PRESETS, **GRAPH_PRESETS)
DEFAULT_PROFILE = "Graph / Focused solo"


def integer(value, label, upper):
    if type(value) is not int or not 1 <= value <= upper:
        raise ValueError(f"{label} must be between 1 and {upper}")
    return value


def check_graph(edges, label):
    finished = set()
    ancestors = set()

    def visit(key):
        if key in ancestors:
            raise ValueError(f"Cycle in {label}")
        if key in finished:
            return
        ancestors.add(key)
        for target in edges[key]:
            if target not in edges:
                raise ValueError(f"Unknown seat in {label}")
            visit(target)
        ancestors.remove(key)
        finished.add(key)

    for key in edges:
        visit(key)


def validate_team(raw):
    raw = mapping(raw, "team")
    slots = integer(raw.get("slots"), "Parallel slots", MAX_SLOTS)
    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or len(nodes) > MAX_SEATS:
        raise ValueError(f"A team can contain at most {MAX_SEATS} seats")
    clean = {}
    for node in nodes:
        node = mapping(node, "seat")
        key = string(node.get("id"), "seat ID", required=True, limit=64)
        if not re.fullmatch("[a-z][a-z0-9-]*", key) or key in clean:
            raise ValueError("Seat IDs must be unique lowercase identifiers")
        role = node.get("role")
        if role not in ROLES:
            raise ValueError("Unknown role")
        parent = node.get("parent")
        if parent is not None and not isinstance(parent, str):
            raise ValueError("Invalid reporting parent")
        seat = new_seat(role, key, parent)
        mode = node.get("name_mode", "id")
        if mode not in ("custom", "generated", "id"):
            raise ValueError("Unknown naming mode")
        seat.update(name_mode=mode, settings=options(node.get("settings", {})))
        if "context" in node:
            seat["context"] = validate_context(node["context"], role)
        if "context_mode" in node:
            route = node["context_mode"]
            if role != "reviewer" or route not in (STANDARD_CONTEXT, ACCEPTANCE_CONTEXT):
                raise ValueError("A seat context route override needs a reviewer and a supported mode")
            seat["context_mode"] = route
        if "context_override" in node:
            choice, values = override(node["context_override"], "context override", "inputs")
            values = context_groups(values, OPTIONAL_CONTEXT_INPUTS)
            if choice == "replace" or values:
                seat["context_override"] = dict(mode=choice, inputs=values)
        if "instructions_override" in node:
            choice, value = override(node["instructions_override"], "instructions override", "text")
            value = string(value, "instructions override", limit=MAX_INSTRUCTION_OVERRIDE)
            if value:
                seat["instructions_override"] = dict(mode=choice, text=value)
        if mode in ("custom", "generated"):
            seat["name"] = string(node.get("name", ""), "seat name", required=mode == "custom", limit=80)
        seat["instructions"] = string(node.get("instructions", ""), "instructions", limit=MAX_INSTRUCTIONS)
        for field in ("note", "scope"):
            seat[field] = string(node.get(field, ""), field)
        if "instructions_override" in seat:
            seat_setup(seat)  # Check the length of the resolved guidance before saving.
        needs = node.get("needs", [])
        if not isinstance(needs, list) or not all(isinstance(k, str) for k in needs):
            raise ValueError("Invalid dependency list")
        seat["needs"] = list(dict.fromkeys(needs))
        pins = node.get("tools", [])
        if (not isinstance(pins, list) or len(pins) > 128 or
                any(not isinstance(p, str) or not re.fullmatch(
                    r"[a-z][a-z0-9-]{0,47}@[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", p) for p in pins)):
            raise ValueError("Seat tools must be pinned as name@version")
        seat["tools"] = list(dict.fromkeys(pins))
        if "guidance" in node:
            from .shared_guidance import refs
            selected = refs(node["guidance"])
            if selected:
                seat["guidance"] = selected
        if "custom_role" in node:
            if "architecture" not in raw:
                raise ValueError("Custom role behavior needs explicit graph mode")
            seat["custom_role"] = graph.role(node["custom_role"])
        clean[key] = seat
    roots = [s for s in clean.values() if s["role"] == "coordinator"]
    if "architecture" not in raw:
        if clean and (len(roots) != 1 or roots[0]["parent"] is not None):
            raise ValueError("Choose one coordinator at the root")
        for seat in clean.values():
            if seat["role"] != "coordinator" and clean.get(seat["parent"], {}).get("role") not in MANAGERS:
                raise ValueError("A seat must report to a coordinator or sub-orchestrator")
    else:
        for seat in clean.values():
            if seat["parent"] is not None and seat["parent"] not in clean:
                raise ValueError("Unknown graph reporting parent")
    check_graph({k: [s["parent"]] if s["parent"] else [] for k, s in clean.items()}, "reporting tree")
    check_graph({k: s["needs"] for k, s in clean.items()}, "job dependencies")
    roles = mapping(raw.get("role_defaults", {}), "role defaults")
    if set(roles).difference(ROLES):
        raise ValueError("Unknown role in defaults")
    next_id = integer(raw.get("next_id", len(clean) + 1), "Next seat number", 2 ** 31 - 1)
    result = dict(slots=slots, next_id=next_id, nodes=list(clean.values()), defaults=options(raw.get("defaults", {})),
                  role_defaults={role: options(settings) for role, settings in roles.items()})
    if "architecture" in raw:
        result["architecture"] = graph.validate(raw["architecture"], clean)
    if "guidance" in raw:
        from .shared_guidance import refs
        selected = refs(raw["guidance"])
        if selected:
            result["guidance"] = selected
    return result


def display_names(team, ticket_id):
    names = {}
    used = set()
    for node in team["nodes"]:
        if node["name_mode"] != "generated" or node["name"]:
            name = node["id"] if node["name_mode"] == "id" else node["name"]
            if name.casefold() in used:
                raise ValueError("Seat names must be unique")
            used.add(name.casefold())
            names[node["id"]] = name
    for node in sorted(team["nodes"], key=lambda s: s["id"]):
        if node["name_mode"] == "generated" and not node["name"]:
            seed = hashlib.sha256((ticket_id + "/" + node["id"]).encode()).digest()
            base = NAMES[int.from_bytes(seed[:4], "big") % len(NAMES)]
            name, count = base, 1
            while name.casefold() in used:
                count += 1
                name = f"{base} {count}"
            node["name"] = names[node["id"]] = name
            used.add(name.casefold())
    return names


def template(team):
    result = validate_team(team)
    for node in result["nodes"]:
        node.update(note="", scope="")
        if "architecture" not in result:
            node["needs"] = []
        if node["name_mode"] == "generated":
            node["name"] = ""
    return result


def profile_template(team):
    result = template(team)
    for seat in result["nodes"]:
        if not any(field in seat for field in SEAT_CUSTOMIZATION_FIELDS):
            continue
        setup = seat_setup(seat)
        effective = setup["effective_context"]
        saved = seat_context(seat)
        if effective["mode"] == ACCEPTANCE_CONTEXT:
            seat["context"] = effective
        else:
            # Retain the legacy opt-in for portable profiles with stored guidance.
            if "instructions_override" in seat or "role_instructions" in saved["inputs"]:
                effective["inputs"] = ["role_instructions", *effective["inputs"]]
                if "instructions_override" in seat:
                    seat["instructions"] = setup["effective_instructions"]
            if "context" in seat or "context_override" in seat:
                seat["context"] = effective
        for field in SEAT_CUSTOMIZATION_FIELDS:
            seat.pop(field, None)
    return result


def ticket_fields(raw):
    raw = mapping(raw, "assignment")
    return {"title": string(raw.get("title"), "assignment title", required=True, limit=180),
            "criteria": string(raw.get("criteria", ""), "acceptance criteria", limit=8000),
            "team": validate_team(raw.get("team"))}


def describe(ticket):
    result = copy.deepcopy(ticket)
    team = result["team"]
    names = display_names(team, ticket["id"])
    for node in team["nodes"]:
        node.setdefault("tools", [])  # Drafts saved before the local catalog.
        node["display_name"] = names[node["id"]]
        node["effective"] = {**team["defaults"], **team["role_defaults"].get(node["role"], {}),
                             **node["settings"]}
        node.update(seat_setup(node))
    return result
