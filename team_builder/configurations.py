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
        fields(value, ("participation", "max_attempts_per_job"))
        if value["participation"] != "exact" or type(value["max_attempts_per_job"]) is not int or not 1 <= value["max_attempts_per_job"] <= 3:
            raise ValueError("Only exact static workflow defaults are supported")
        return dict(value)
    if kind == "profile":
        fields(value, ("team", "workflow"))
        body(db, value["team"], "team")
        body(db, value["workflow"], "workflow")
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


def pin(db, team):
    portable = model.profile_template(team)
    members = []
    for seat in portable["nodes"]:
        role = put(db, "role", dict(base_role=seat["role"], instructions=seat["instructions"],
                        **({"custom_role": seat["custom_role"]} if "custom_role" in seat else {})))
        settings = {**portable["defaults"], **portable["role_defaults"].get(seat["role"], {}), **seat["settings"]}
        agent = put(db, "agent", dict(role=role["id"], settings=settings,
                    **({"context": seat["context"]} if "context" in seat else {})))
        members.append(dict(id=seat["id"], parent=seat["parent"], agent=agent["id"],
                            name_mode=seat["name_mode"], name=seat["name"],
                            **({"needs": seat["needs"]} if "architecture" in portable else {})))
    roster = put(db, "team", dict(slots=portable["slots"], next_id=portable["next_id"], nodes=members,
                    **({"architecture": portable["architecture"]} if "architecture" in portable else {})))
    workflow = put(db, "workflow", dict(participation="exact", max_attempts_per_job=3))
    result = put(db, "profile", dict(team=roster["id"], workflow=workflow["id"]))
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
