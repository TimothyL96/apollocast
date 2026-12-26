"""Project agent identities, immutable role references and lifecycle controls."""

import json
import re

from team_builder.model import string
from team_builder.store import Conflict, Missing
from . import journal


IDENTIFIER = re.compile(r"agent-[0-9a-f]{32}")
STATES = {"pause": ("active", "paused"), "resume": ("paused", "active")}


def initialize(db):
    schema = journal.execution_schema(db)
    for statement in (
        "CREATE TABLE IF NOT EXISTS {schema}.agents (id TEXT PRIMARY KEY, project TEXT NOT NULL, "
        "alias TEXT NOT NULL, state TEXT NOT NULL, revision TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS {schema}.agents_in_project ON agents(project)",
        "CREATE TABLE IF NOT EXISTS {schema}.agent_events (id TEXT PRIMARY KEY, agent TEXT NOT NULL "
        "REFERENCES agents(id), document TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS {schema}.agent_assignments (project TEXT NOT NULL, assignment TEXT NOT NULL, "
        "seat TEXT NOT NULL, agent TEXT NOT NULL REFERENCES agents(id), PRIMARY KEY(project,assignment,seat))",
        "CREATE TABLE IF NOT EXISTS {schema}.agent_roles (agent TEXT NOT NULL REFERENCES agents(id), "
        "role_version TEXT NOT NULL, PRIMARY KEY(agent,role_version))",
        "CREATE TABLE IF NOT EXISTS {schema}.run_agents (run TEXT NOT NULL REFERENCES execution(id), "
        "seat TEXT NOT NULL, agent TEXT NOT NULL, role_version TEXT NOT NULL, "
        "PRIMARY KEY(run,seat), FOREIGN KEY(agent,role_version) REFERENCES agent_roles(agent,role_version))",
    ):
        db.execute(statement.format(schema=schema))


def _event(db, agent, revision, action, alias, state):
    db.execute("INSERT INTO agent_events VALUES (?,?,?)", (revision, agent,
               journal.encoded(dict(at=journal.timestamp(), action=action, alias=alias, state=state))))


def read(db, project, agent):
    if not isinstance(agent, str) or not IDENTIFIER.fullmatch(agent):
        raise ValueError("Invalid project agent ID")
    row = db.execute("SELECT * FROM agents WHERE project=? AND id=?", (project, agent)).fetchone()
    if row is None:
        raise Missing("No such agent in the selected project")
    return dict(row)


def attach(db, project, seat, role, *, assignment=None, identity=None):
    """Only a specific assignment may supply an implicit identity for its seat."""
    if identity is None and assignment:
        row = db.execute("SELECT agent FROM agent_assignments WHERE project=? AND assignment=? AND seat=?",
                         (project, assignment, seat)).fetchone()
        identity = row[0] if row else None
    if identity is None:
        identity, revision = journal.unique_id("agent"), journal.unique_id("agent-rev")
        db.execute("INSERT INTO agents VALUES (?,?,?,'active',?)", (identity, project, seat, revision))
        _event(db, identity, revision, "create", seat, "active")
    elif read(db, project, identity)["state"] != "active":
        raise Conflict("Choose an active project agent")
    if assignment:
        db.execute("INSERT INTO agent_assignments VALUES (?,?,?,?) "
                   "ON CONFLICT(project,assignment,seat) DO UPDATE SET agent=excluded.agent",
                   (project, assignment, seat, identity))
    db.execute("INSERT OR IGNORE INTO agent_roles VALUES (?,?)", (identity, role))
    return identity


def bind(db, run, plan, pin):
    from .tasks import role_pin

    assignment = plan["assignment"]
    involved = {j["seat"] for j in plan["jobs"]} | {pin["agent"]}
    seats = [s for s in assignment["team"]["nodes"] if s["id"] in involved] or [None]
    used = set()
    for seat in seats:
        key = seat["id"] if seat else "local-check"
        role = role_pin(seat)
        identity = pin["agent_id"] if key == pin["agent"] else None
        agent = attach(db, plan["project"], key, role, assignment=assignment["id"], identity=identity)
        if agent in used:
            raise Conflict("Use different agents for separate team seats")
        used.add(agent)
        db.execute("INSERT INTO run_agents VALUES (?,?,?,?)", (run, key, agent, role))


def require_roles(db, run, plan):
    from .tasks import role_pin

    seats = {s["id"]: s for s in plan["assignment"]["team"]["nodes"]}
    used = set()
    for key, agent, role in db.execute("SELECT seat,agent,role_version FROM run_agents WHERE run=?", (run,)):
        if agent in used or (key not in seats and (seats or key != "local-check")) or role_pin(seats.get(key)) != role:
            raise Conflict("The approved agent or role changed. Review the team again.")
        used.add(agent)


def blocker(db, run, plan, pin):
    """A missing or cross-project role link must not reactivate a retired agent."""
    owner = read(db, plan["project"], pin["agent_id"])
    if owner["state"] != "active":
        return "The task owner is " + owner["state"]
    rows = db.execute("SELECT r.seat,r.agent,r.role_version,a.state FROM run_agents r "
                      "JOIN agents a ON a.id=r.agent JOIN agent_roles ar ON ar.agent=a.id AND ar.role_version=r.role_version "
                      "WHERE r.run=? AND a.project=?", (run, plan["project"])).fetchall()
    bindings = {row[0]: row for row in rows}
    if set(bindings) != {j["seat"] for j in plan["jobs"]} | {pin["agent"]}:
        return "An approved agent binding is missing"
    if tuple(bindings[pin["agent"]][1:3]) != (pin["agent_id"], pin["role_version"]):
        return "The approved owner role changed"
    for job in plan["jobs"]:
        member = bindings.get(job["seat"])
        if not member or member[3] != "active":
            return "An assigned agent is paused, retired or missing"
    return None


def perform(project, action, args):
    from . import planner, tasks
    if action == "agents":
        planner.known_fields(args, (), ("after", "limit"), "agent list")
        after, limit = args.get("after", 0), args.get("limit", 100)
        tasks.page(after, limit)
        scope = tasks.scope(project)
        if scope:
            workspace, project_key = scope
            with journal.connection(workspace) as db:
                if journal.exists_table(db, "agents"):
                    rows = db.execute("SELECT rowid AS cursor,* FROM agents WHERE project=? AND rowid>? ORDER BY rowid LIMIT ?",
                                      (project_key, after, limit + 1)).fetchall()
                    return dict(agents=[dict(row) for row in rows[:limit]],
                                next_after=rows[limit - 1]["cursor"] if len(rows) > limit else None)
        return dict(agents=[], next_after=None)
    fields = ("id", "revision", "action")
    method = args.get("action")
    planner.known_fields(args, fields + (("alias",) if method == "rename" else ()), (), "agent control")
    if method not in ("rename", "retire", *STATES):
        raise ValueError("Invalid agent action")
    workspace = journal.location(project)
    with journal.transaction(workspace) as db:
        initialize(db)
        key = journal.project_key(project, workspace)
        row = read(db, key, args["id"])
        if args["revision"] != row["revision"] or row["state"] == "retired":
            raise Conflict("Stale or retired project agent")
        if method == "rename":
            row["alias"] = string(args["alias"], "agent name", required=True, limit=120)
        else:
            if db.execute("SELECT 1 FROM run_agents r JOIN execution e ON e.id=r.run WHERE r.agent=? "
                          "AND (e.owner IS NOT NULL OR e.state IN ('running','pausing','cancelling','interrupted'))",
                          (row["id"],)).fetchone():
                raise Conflict("Pause the running task and settle its attempts first")
            if method == "retire":
                row["state"] = "retired"
            else:
                previous, state = STATES[method]
                if row["state"] != previous:
                    raise Conflict("Agent state changed")
                row["state"] = state
        row["revision"] = journal.unique_id("agent-rev")
        db.execute("UPDATE agents SET alias=:alias, state=:state, revision=:revision WHERE id=:id", row)
        _event(db, row["id"], row["revision"], method, row["alias"], row["state"])
        return row


def configure(parser, command):
    parser.add_argument("action", choices=("list", "rename", "pause", "resume", "retire"))
    parser.add_argument("id", nargs="?")
    parser.add_argument("--revision")
    parser.add_argument("--alias")
    parser.add_argument("--after", type=int)
    parser.add_argument("--limit", type=int)


def execute(args, project):
    request = {k: getattr(args, k) for k in ("id", "alias", "revision", "after", "limit") if getattr(args, k) is not None}
    if args.action != "list":
        request["action"] = args.action
    print(json.dumps(perform(project, "agents" if args.action == "list" else "agent-change", request), indent=2))
    return 0
