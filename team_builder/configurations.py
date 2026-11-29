"""Immutable reusable configuration components in the existing profile store.

Versions are content-addressed. Materialization is explicit and produces a
normal team draft; neither references nor reusable instructions confer grants.
"""

import json

from tool_catalog.checks import HASH, digest, validate
from . import model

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
    fields(value, ("slots", "nodes"), ("next_id",))
    if not isinstance(value["nodes"], list) or len(value["nodes"]) > model.MAX_SEATS:
        raise ValueError("Invalid reusable team size")
    nodes = []
    for member in value["nodes"]:
        fields(member, ("id", "parent", "agent"), ("name", "name_mode"))
        agent = body(db, member["agent"], "agent")
        role = body(db, agent["role"], "role")
        # The behavior capability remains the existing validated runtime role.
        seat = model.new_seat(role["base_role"], member["id"], member["parent"])
        seat.update(settings=agent["settings"], instructions=role["instructions"],
                    name=member.get("name", ""), name_mode=member.get("name_mode", "id"))
        if "context" in agent:
            seat["context"] = agent["context"]
        nodes.append(seat)
    return model.profile_template(dict(slots=value["slots"], next_id=value.get("next_id", len(nodes) + 1),
                                       nodes=nodes, defaults={}, role_defaults={}))


def normalize(db, kind, value):
    if kind == "role":
        fields(value, ("base_role", "instructions"))
        if value["base_role"] not in model.ROLES:
            raise ValueError("Unknown supported role behavior")
        return dict(base_role=value["base_role"], instructions=model.string(
            value["instructions"], "reusable role instructions", limit=model.MAX_INSTRUCTIONS))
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
                    agent=member["agent"], name_mode=seat["name_mode"], name=seat["name"])
                    for member, seat in zip(value["nodes"], normalized["nodes"])])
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
        role = put(db, "role", dict(base_role=seat["role"], instructions=seat["instructions"]))
        settings = {**portable["defaults"], **portable["role_defaults"].get(seat["role"], {}), **seat["settings"]}
        agent = put(db, "agent", dict(role=role["id"], settings=settings,
                    **({"context": seat["context"]} if "context" in seat else {})))
        members.append(dict(id=seat["id"], parent=seat["parent"], agent=agent["id"],
                            name_mode=seat["name_mode"], name=seat["name"]))
    roster = put(db, "team", dict(slots=portable["slots"], next_id=portable["next_id"], nodes=members))
    workflow = put(db, "workflow", dict(participation="exact", max_attempts_per_job=3))
    result = put(db, "profile", dict(team=roster["id"], workflow=workflow["id"]))
    return dict(**result, exclusions=["tool grants", "local guidance references", "assignment scope and notes", "credentials"],
                workflow_application="explicit execution specification only")


def restore(db, key):
    profile = body(db, key, "profile")
    team = materialize_team(db, body(db, profile["team"], "team"))
    workflow = body(db, profile["workflow"], "workflow")
    return team, workflow
