"""Project-local storage shared by the CLI and Team Builder."""

import json
import sqlite3
import stat
import threading
import uuid
from contextlib import closing, contextmanager, nullcontext
from weakref import WeakValueDictionary

from orchestrate import RUNS, STATE, exists_as
from run_engine.limits import planning_limits
from .model import (DEFAULT_PROFILE, PRESETS, LEGACY_PRESETS, SEAT_PREVIEW_FIELDS, describe, display_names, mapping, profile_template, seat_defaults,
                    string, template, ticket_fields)


LEGACY_PROFILE_INSTRUCTIONS_LIMIT = 4000
_WRITE_LOCKS = WeakValueDictionary()
_WRITE_LOCKS_GUARD = threading.Lock()


class Conflict(ValueError):
    pass


class Missing(ValueError):
    pass


@contextmanager
def database(project, *, read_only=False):
    lock = nullcontext()
    if not read_only:
        with _WRITE_LOCKS_GUARD:
            lock = _WRITE_LOCKS.get(project)
            if lock is None:
                lock = _WRITE_LOCKS[project] = threading.Lock()
    with lock, _database(project, read_only=read_only) as db:
        yield db


@contextmanager
def _database(project, *, read_only):
    for directory in (STATE, RUNS):
        if not exists_as(project, directory, "directory"):
            raise ValueError("Prepare this project first with prepare --select workspace --apply")
    path = project / STATE / "builder.sqlite3"
    for filename in (path.name, path.name + "-journal", path.name + "-shm", path.name + "-wal"):
        try:
            info = (path.parent / filename).lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Project database must be a regular project-local file")
    if read_only:
        uri = path.as_uri() + "?mode=ro" if path.exists() else ":memory:"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            yield db
        return
    with closing(sqlite3.connect(str(path), timeout=5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS tickets "
                   "(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, draft TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS profiles "
                   "(name TEXT PRIMARY KEY COLLATE NOCASE, team TEXT NOT NULL)")
        yield db


def get_ticket(db, key):
    row = db.execute("SELECT revision, draft FROM tickets WHERE id = ?", (key,)).fetchone()
    if row is None:
        raise Missing("Unknown assignment")
    return describe(dict(id=key, revision=row[0], **json.loads(row[1])))


def editable_ticket(ticket):
    nodes = [{key: value for key, value in seat.items() if key not in SEAT_PREVIEW_FIELDS}
             for seat in ticket["team"]["nodes"]]
    return dict(ticket, team=dict(ticket["team"], nodes=nodes))


def matches_ticket(db, approved):
    # Approved plans freeze computed guidance. Compare the draft inputs across runtime versions.
    return editable_ticket(get_ticket(db, approved["id"])) == editable_ticket(approved)


def profile(db, name):
    name = string(name, "profile name", required=True, limit=80)
    for key in LEGACY_PRESETS:
        if key.casefold() == name.casefold():
            return LEGACY_PRESETS[key]
    # A name added to the built-in catalogue must not shadow a pre-existing
    # user profile. Existing saved profiles keep their exact-name semantics.
    row = db.execute("SELECT team FROM profiles WHERE name = ?", (name,)).fetchone()
    if row is not None:
        return template(json.loads(row[0]))
    for key in PRESETS:
        if key.casefold() == name.casefold():
            # Do not expose a hidden built-in through a differently cased alias.
            if any(saved[0].casefold() == key.casefold() for saved in db.execute("SELECT name FROM profiles")):
                break
            return PRESETS[key]
    raise Missing("Unknown profile")


def starting_team(db, selected=None, *, expected_default=None):
    from . import configurations

    if selected is not None:
        if expected_default is not None:
            raise ValueError("Choose a named profile or the reviewed project default")
        return profile(db, selected)
    default = configurations.default(db)
    if expected_default is not None and default != expected_default:
        raise Conflict("The project default changed. Refresh the starting profiles.")
    if default is not None:
        configurations.selectable(db, default)
        return configurations.restore(db, default)[0]
    return PRESETS[DEFAULT_PROFILE]


def needs_extended_instructions(team):
    return any(len(seat.get("instructions", "")) > LEGACY_PROFILE_INSTRUCTIONS_LIMIT for seat in team["nodes"])


def profile_version(team):
    if "architecture" in team:
        return 5
    if team.get("guidance") or any(seat.get("guidance") for seat in team["nodes"]):
        return 4  # Opaque local resource references, never personal paths or contents.
    if needs_extended_instructions(team):
        return 3
    return 2 if any("context" in seat for seat in team["nodes"]) else 1


def save_profile(db, name, team, *, version=None):
    name = string(name, "profile name", required=True, limit=80)
    data = profile_template(team)
    minimum = profile_version(data)
    if version in (1, 2, 3, 4) and minimum == 5:
        raise ValueError("Graph profiles require profile version 5")
    if version in (1, 2, 3) and minimum == 4:
        raise ValueError("Profiles with shared guidance references require profile version 4")
    if version in (1, 2) and (minimum == 3 or needs_extended_instructions(team)):
        raise ValueError("Profiles with instructions above 4,000 characters require profile version 3")
    if version == 1 and minimum == 2:
        raise ValueError("Profiles with seat context require profile version 2")
    # Check explicit labels without baking ticket-specific generated names into the template.
    display_names(template(data), "profile")
    if name.casefold() in (key.casefold() for key in PRESETS):
        raise Conflict("Choose a new profile name")
    try:
        db.execute("INSERT INTO profiles VALUES (?, ?)", (name, json.dumps(data)))
    except sqlite3.IntegrityError as error:
        raise Conflict("A profile with that name already exists") from error
    return {"name": name}


def profile_summary(name, team, built_in):
    nodes = team["nodes"]

    def runtime(node):
        effective = {**team.get("defaults", {}), **team.get("role_defaults", {}).get(node["role"], {}),
                     **node.get("settings", {})}
        return dict(id=node["id"], harness=effective.get("harness"), model=effective.get("model"),
                    tool_count=len(node.get("tools", [])),
                    guidance_count=len(set(team.get("guidance", []) + node.get("guidance", []))))

    return {
        "name": name,
        "built_in": built_in,
        "seats": len(nodes),
        "slots": team["slots"],
        **({"starter_behaviors": sorted({behavior for node in nodes for behavior in
           node.get("custom_role", {}).get("behaviors", ["report", "edit"]) if behavior in ("report", "edit")})}
           if "architecture" in team else {}),
        "runtime_summary": [runtime(node) for node in nodes[:5]],
        "cast": [{k: node[k] for k in ("id", "role", "name_mode", "name")} for node in nodes[:5]],
    }


def perform(project, action, args):
    args = mapping(args, "request")
    with database(project) as db:
        if action == "list":
            tickets = [{"id": key, "title": json.loads(draft)["title"]}
                       for key, draft in db.execute("SELECT id, draft FROM tickets ORDER BY rowid DESC")]
            saved = [row[0] for row in db.execute("SELECT name FROM profiles ORDER BY name")]
            occupied = {name.casefold() for name in saved}
            profiles = [name for name in PRESETS if name.casefold() not in occupied] + saved
            from . import shared_guidance
            return dict(project=project.name, tickets=tickets, profiles=profiles, seat_defaults=seat_defaults(),
                        shared_guidance=[shared_guidance.public(item) for item in shared_guidance.documents(db).values()],
                        planning_limits=planning_limits())
        if action in ("profile-pin", "profile-version", "profile-put", "profile-restore", "profile-compose", "profile-versions",
                      "profile-default", "profile-retire"):
            from . import configurations

            if action not in ("profile-version", "profile-versions") and not (action == "profile-default" and "version_id" not in args):
                db.execute("BEGIN IMMEDIATE")
            if action == "profile-versions":
                return configurations.catalogue(db, after=args.get("after"), limit=args.get("limit", 50))
            if action == "profile-default":
                if "version_id" not in args:
                    default = configurations.default(db)
                    summary = dict(default=default)
                    if default and args.get("summary") is True:
                        try:
                            team = starting_team(db, expected_default=default)
                            summary["profile"] = profile_summary("Project default", team, False)
                        except (ValueError, KeyError, TypeError):
                            summary["unavailable"] = True
                    return summary
                return configurations.set_default(db, args["version_id"])
            if action == "profile-retire":
                return configurations.retire(db, args.get("version_id"))
            if action == "profile-compose":
                return configurations.compose(db, args.get("versions"), slots=args.get("slots"), approval=args.get("approval"),
                                              include_workflows=args.get("include_workflows", False))
            if action == "profile-pin":
                return configurations.pin(db, profile(db, args.get("name")))
            if action == "profile-version":
                key = args.get("version_id")
                return dict(id=key, **configurations.get(db, key))
            if action == "profile-put":
                document = args.get("definition")
                configurations.fields(document, ("kind", "definition"))
                return configurations.put(db, document["kind"], document["definition"])
            configurations.selectable(db, args.get("version_id"))
            team, workflow = configurations.restore(db, args.get("version_id"))
            result = save_profile(db, args.get("name"), team)
            return dict(**result, version_id=args["version_id"], work_contract_defaults=workflow)
        if action == "profile-library":
            saved = [profile_summary(name, template(json.loads(team)), False)
                     for name, team in db.execute("SELECT name, team FROM profiles ORDER BY name")]
            occupied = {item["name"].casefold() for item in saved}
            built_ins = [profile_summary(name, team, True) for name, team in PRESETS.items()
                         if name.casefold() not in occupied]
            return built_ins + saved
        if action == "create":
            db.execute("BEGIN IMMEDIATE")
            key = "t-" + uuid.uuid4().hex[:12]
            team = starting_team(db, args.get("profile"), expected_default=args.get("expected_default"))
            draft = ticket_fields(dict(title=args.get("title"), criteria=args.get("criteria", ""), team=team))
            display_names(draft["team"], key)
            db.execute("INSERT INTO tickets VALUES (?, 1, ?)", (key, json.dumps(draft)))
            return get_ticket(db, key)
        if action in ("export", "import"):
            if action == "export":
                team = profile(db, args.get("name"))
                return {"version": profile_version(team), "team": team}
            portable = mapping(args.get("profile"), "profile document")
            version = portable.get("version")
            if type(version) is not int or version not in (1, 2, 3, 4, 5):
                raise ValueError("Unsupported profile version")
            return save_profile(db, args.get("name"), portable.get("team"), version=version)
        key = string(args.get("id"), "assignment ID", required=True, limit=64)
        if action == "get":
            return get_ticket(db, key)
        if action == "preview":
            return describe(dict(id=key, **ticket_fields(args)))
        # Serialize checking the expected revision and publishing the result.
        db.execute("BEGIN IMMEDIATE")
        current = get_ticket(db, key)
        if type(args.get("revision")) is not int or args["revision"] != current["revision"]:
            raise Conflict("This assignment changed. Reload the saved assignment before editing again.")
        if action == "save-profile":
            return save_profile(db, args.get("name"), current["team"])
        if action != "update":
            raise ValueError("Unknown action")
        draft = ticket_fields(args)
        display_names(draft["team"], key)
        db.execute("UPDATE tickets SET revision = revision + 1, draft = ? WHERE id = ?",
                   (json.dumps(draft), key))
        return get_ticket(db, key)
