"""One-time MCP discovery grants and account-local, project-scoped observations."""

import json
import sqlite3
import stat
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from orchestrate import HARNESSES
from run_engine import capabilities, registration
from tool_catalog.checks import digest
from .projects import identity
from .store import Conflict


REQUESTS = {"mcp-inventory": (), "mcp-inspect": ("source", "approved"),
            "mcp-check": ("source", "server", "endpoint", "revision", "approved"), "mcp-forget": ("source", "revision"),
            "mcp-setup-preview": ("source", "server", "revision", "target", "approved")}
HARNESS_LABELS = {"codex": "Codex", "claude": "Claude Code", "copilot": "GitHub Copilot CLI"}


def observed_at():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check_project(project, expected_identity):
    try:
        if identity(project) == expected_identity:
            return
    except OSError:
        pass
    raise Conflict("This project directory changed. Reopen it before inspecting MCP settings.")


@contextmanager
def cache(*, write=False):
    folder = registration.account_state_dir()
    if write:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        info = folder.lstat()
    except FileNotFoundError:
        yield None
        return
    if not stat.S_ISDIR(info.st_mode) or registration.redirected(info):
        raise ValueError("The inventory cache needs a regular account-local directory")
    path = registration.checked_database(folder / "mcp-inventory.sqlite3")
    if not write and not path.exists():
        yield None
        return
    with closing(sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                                 uri=True, timeout=5)) as db, db:
        if write:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS mcp_inspections ("
                       "project TEXT NOT NULL, source TEXT NOT NULL, generation TEXT NOT NULL, "
                       "document TEXT NOT NULL, PRIMARY KEY(project,source))")
        yield db


def snapshots(db, key):
    if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                    "AND name='mcp_inspections'").fetchone():
        return {}
    rows = db.execute("SELECT source,generation,document FROM mcp_inspections WHERE project=?", (key,))
    records = {}
    for source, generation, document in rows:
        inspection = json.loads(document)
        inspection.setdefault("revision", generation)
        records[source] = (generation, inspection)
    return records


def freshness(project, source, inspection):
    from . import mcp_sources

    if inspection is None:
        return "uninspected"
    if not inspection.get("source_revision") or not inspection.get("source_locator"):
        return "unknown"  # Legacy, missing or failed observations are historical only.
    return ("current" if mcp_sources.source_revision(project, source, inspection["source_locator"]) == inspection["source_revision"]
            else "stale")


def inventory(project, key):
    from . import mcp_sources
    from harness_discovery import discover

    with cache() as db:
        stored = snapshots(db, key)
    sources = []
    for source in mcp_sources.sources(project):
        inspection = stored[source["id"]][1] if source["id"] in stored else None
        sources.append(dict(source, inspection=inspection,
                            freshness=freshness(project, source["id"], inspection)))
    return dict(harnesses=[dict(id=name, label=HARNESS_LABELS[name], detected=discover(name)["detected"])
                           for name in HARNESSES], sources=sources,
                capability_manifest=capabilities.mcp_manifest(sources))


def perform(project, action, args, *, expected_identity=None):
    from . import mcp_sources

    if not isinstance(args, dict) or args.keys() != set(REQUESTS[action]):
        raise ValueError("Unexpected MCP inventory request fields")
    if expected_identity is None:
        expected_identity = identity(project)
    check_project(project, expected_identity)
    key = digest([registration.key_for(project), *expected_identity])
    if action == "mcp-inventory":
        result = inventory(project, key)
        check_project(project, expected_identity)
        return result
    source = args["source"]
    if not isinstance(source, str) or not any(item["id"] == source for item in mcp_sources.sources(project)):
        raise ValueError("Choose a listed configuration source")
    if action != "mcp-forget" and args["approved"] is not True:
        raise ValueError("This operation requires explicit approval for the selected source")
    with cache() as db:
        original = snapshots(db, key).get(source)
    if action == "mcp-setup-preview":
        target = next((item for item in mcp_sources.sources(project) if item["id"] == args["target"]), None)
        if target is None or target["id"] == source:
            raise ValueError("Select a different listed native configuration target")
        if (not original or original[1]["revision"] != args["revision"] or
                freshness(project, source, original[1]) != "current"):
            raise Conflict("The source changed. Inspect the current registration first.")
        server = next((row for row in original[1]["servers"] if row["name"] == args["server"]), None)
        if server is None:
            raise ValueError("Select a server from the inspected source")
        with cache() as db:
            saved = snapshots(db, key).get(target["id"])
        state = "unknown-target"
        target_freshness = freshness(project, target["id"], saved[1] if saved else None)
        if saved and target_freshness == "current":
            state = "possible-name-conflict" if any(row["name"] == server["name"] for row in saved[1]["servers"]) else "not-declared-in-inspected-target"
        with cache() as db:
            latest = snapshots(db, key)
        if (latest.get(source) != original or latest.get(target["id"]) != saved or
                freshness(project, source, original[1]) != "current" or
                freshness(project, target["id"], saved[1] if saved else None) != target_freshness):
            raise Conflict("Source or target observation changed. Refresh before previewing setup.")
        check_project(project, expected_identity)
        return dict(source=source, revision=original[1]["revision"], server=server["name"], transport=server["transport"],
                    target_observation=dict(freshness=target_freshness, revision=saved[1]["revision"] if saved else None),
                    configured_tools=server.get("declared_tools"), enabled=server.get("enabled"), target=target, state=state, apply_supported=False,
                    precedence="Native effective precedence and equivalent server identity are unverified.",
                    authentication="Use the selected client's own sign-in or native credential configuration; no secrets copied.",
                    action="Review the source and the selected native target. Register manually using that native client only if appropriate. Do not infer permission or equivalence from a matching name; no native change or connection was made.")
    if action == "mcp-inspect":
        check_project(project, expected_identity)
        observation = dict(mcp_sources.inspect_source(project, source), inspected_at=observed_at())
        for server in observation["servers"]:
            server["check"] = None
    elif action == "mcp-check":
        from . import mcp_check

        server_name, endpoint = args["server"], args["endpoint"]
        server = next((row for row in original[1]["servers"] if row["name"] == server_name), None) if original else None
        if (server is None or server["transport"] != "http" or server["enabled"] is False
                or server.get("checkable") is False):
            raise ValueError("Inspect the source and select an eligible HTTP server first")
        if original[1]["revision"] != args["revision"]:
            raise Conflict("The saved inspection changed. Refresh before checking.")
        mcp_check.validate_endpoint(endpoint)
        if freshness(project, source, original[1]) != "current":
            raise Conflict("The configuration changed or its revision is unknown. Inspect the source again.")
        check_project(project, expected_identity)
        if not mcp_sources.endpoint_matches(project, source, server_name, endpoint):
            raise Conflict("The address could not be matched to that server in this source. Inspect the source again.")
        check_project(project, expected_identity)
        if freshness(project, source, original[1]) != "current":
            raise Conflict("The configuration changed. Inspect the source again.")
        result = dict(mcp_check.check_endpoint(endpoint), checked_at=observed_at())
        if freshness(project, source, original[1]) != "current":
            raise Conflict("The configuration changed during the endpoint check. Inspect the source again.")

    # Never hold a scheduling or database lock across content reads or network checks.
    # The final short metadata identity check closes ordinary drift before saving.
    with cache(write=True) as db:
        check_project(project, expected_identity)
        current = snapshots(db, key).get(source)
        if (current and current[0]) != (original and original[0]):
            raise Conflict("The saved inspection changed. Refresh before continuing.")
        if action == "mcp-forget":
            if not current or current[1]["revision"] != args["revision"]:
                raise Conflict("This observation changed. Refresh before forgetting it.")
            db.execute("DELETE FROM mcp_inspections WHERE project=? AND source=?", (key, source))
        elif action == "mcp-inspect":
            if original and original[1]["revision"] != current[1]["revision"]:
                raise Conflict("The saved inspection changed. Refresh before continuing.")
            db.execute("INSERT OR REPLACE INTO mcp_inspections VALUES (?,?,?,?)",
                       (key, source, uuid.uuid4().hex, json.dumps(observation)))
        else:
            if freshness(project, source, current[1]) != "current":
                raise Conflict("The configuration changed. Inspect the source again.")
            document = current[1]
            row = next(row for row in document["servers"] if row["name"] == server_name)
            if row["check"] != server["check"]:
                raise Conflict("Another check finished for this server. Refresh to see its observation.")
            row["check"] = result
            document["revision"] = uuid.uuid4().hex
            db.execute("UPDATE mcp_inspections SET document=? WHERE project=? AND source=?",
                       (json.dumps(document), key, source))
        check_project(project, expected_identity)
    result = inventory(project, key)
    check_project(project, expected_identity)
    return result
