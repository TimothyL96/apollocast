"""Project-scoped task identity and authority over ordinary execution runs."""

import json
import re

from team_builder.model import string
from team_builder.store import Conflict, Missing, database, get_ticket
from tool_catalog.checks import HASH, KEY, digest, validate
from . import agents, journal, registration


TASK_ID = re.compile(r"task-[a-f0-9]{32}")
REVISION = re.compile(r"task-rev-[a-f0-9]{32}")
TITLE_LIMIT = 400
HISTORY_PAGE = 100
MAX_CURSOR = (1 << 63) - 1
ACTIONS = {
    "rename": ("title",),
    "pause": (),
    "resume": (),
    "restart": (),
    "retire": (),
    "transfer": ("agent", "role_version", "rationale"),
}


def initialize(db):
    agents.initialize(db)
    schema = journal.execution_schema(db)
    if not has_link_column(db):
        db.execute(f"ALTER TABLE {schema}.execution ADD COLUMN task_link TEXT")
    for statement in (
        "CREATE TABLE IF NOT EXISTS {schema}.tasks ("
        "project TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL, "
        "role_version TEXT NOT NULL, generation INTEGER NOT NULL, conversation TEXT NOT NULL, "
        "state TEXT NOT NULL, revision TEXT NOT NULL, active_run TEXT REFERENCES execution(id), "
        "agent_id TEXT NOT NULL REFERENCES agents(id), PRIMARY KEY(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.task_events ("
        "cursor INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, task TEXT NOT NULL, "
        "id TEXT NOT NULL UNIQUE, document TEXT NOT NULL, "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE INDEX IF NOT EXISTS {schema}.task_events_by_task ON task_events(project,task,cursor)",
        "CREATE TABLE IF NOT EXISTS {schema}.task_runs ("
        "run TEXT PRIMARY KEY REFERENCES execution(id), project TEXT NOT NULL, task TEXT NOT NULL, "
        "pin TEXT NOT NULL, FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE INDEX IF NOT EXISTS {schema}.task_runs_by_task ON task_runs(project,task)",
        "CREATE TABLE IF NOT EXISTS {schema}.task_review_runs (run TEXT PRIMARY KEY REFERENCES task_runs(run))",
        "CREATE TABLE IF NOT EXISTS {schema}.task_actions ("
        "id TEXT PRIMARY KEY, attempt TEXT NOT NULL UNIQUE REFERENCES attempts(id), "
        "run TEXT NOT NULL REFERENCES task_runs(run), effect TEXT NOT NULL, phase TEXT NOT NULL, "
        "document TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS {schema}.task_action_effects ON task_actions(run,phase,effect)",
    ):
        db.execute(statement.format(schema=schema))


def read(db, project, task):
    if not isinstance(task, str) or not TASK_ID.fullmatch(task):
        raise ValueError("Invalid task ID")
    row = db.execute("SELECT * FROM tasks WHERE project=? AND id=?", (project, task)).fetchone() \
        if journal.exists_table(db, "tasks") else None
    if row is None:
        raise Missing("No task with that ID in this project")
    return row


def page(after, limit):
    if type(after) is not int or type(limit) is not int or not 0 <= after <= MAX_CURSOR or not 1 <= limit <= HISTORY_PAGE:
        raise ValueError("Invalid task history page")


def event(db, row, kind, *, revision=None, **details):
    identifier = revision or journal.unique_id("task-event")
    record = dict(id=identifier, task=row["id"], at=journal.timestamp(), kind=kind, details=details)
    db.execute("INSERT INTO task_events(project,task,id,document) VALUES (?,?,?,?)",
               (row["project"], row["id"], identifier, journal.encoded(record)))
    return record


def ownership(row):
    return {key: row[key] for key in ("id", "agent", "agent_id", "role_version", "generation", "conversation")}


def create_record(db, project, title, agent, role_version, *, assignment=None, agent_id=None):
    identity = agents.attach(db, project, agent, role_version, assignment=assignment, identity=agent_id)
    task, conversation, revision = (journal.unique_id(prefix) for prefix in ("task", "conversation", "task-rev"))
    db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,1,?,'active',?,NULL,?)",
               (project, task, title, agent, role_version, conversation, revision, identity))
    row = read(db, project, task)
    event(db, row, "task-created", revision=revision, title=title, owner=ownership(row))
    return row


def role(agent, role_version):
    validate(KEY, agent, "owner agent ID")
    validate(HASH, role_version, "owner role version")


def assigned_role(project, assignment, agent):
    validate(KEY, assignment, "assignment ID")
    validate(KEY, agent, "owner agent ID")
    with database(project, read_only=True) as db:
        team = get_ticket(db, assignment)["team"]["nodes"]
    seat = next((item for item in team if item["id"] == agent), None)
    if seat is None and (team or agent != "local-check"):
        raise ValueError("The selected assignment has no agent with that ID")
    return role_pin(seat)


def scope(project):
    bound = journal.binding(project)
    return None if bound is None else (bound[0], journal.project_key(project, bound[0]))


def create(project, *, title, agent, role_version, workspace=None, assignment=None, agent_id=None):
    title = string(title, "task title", required=True, limit=TITLE_LIMIT)
    role(agent, role_version)
    workspace, limit, cap = journal.workspace_policy(project, workspace, None, None)
    with journal.approval_connection(workspace, limit) as db:
        if (db.execute("PRAGMA journal_mode").fetchone()[0] != "delete" or
                db.execute("PRAGMA synchronous").fetchone()[0] < 2):
            raise ValueError("Execution requires a durable workspace rollback journal")
        initialize(db)
        journal.bind_project(project, workspace, cap)
        row = create_record(db, journal.project_key(project, workspace), title, agent, role_version,
                            assignment=assignment, agent_id=agent_id)
        return snapshot(db, row)


def list_tasks(project, *, after=0, limit=HISTORY_PAGE):
    page(after, limit)
    configured = scope(project)
    if configured is None:
        return dict(tasks=[], next_after=None)
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        rows = db.execute("SELECT rowid AS cursor,* FROM tasks WHERE project=? AND rowid>? ORDER BY rowid LIMIT ?",
                          (key, after, limit + 1)).fetchall() if journal.exists_table(db, "tasks") else []
        return dict(tasks=[dict(row) for row in rows[:limit]],
                    next_after=rows[limit - 1]["cursor"] if len(rows) > limit else None)


def snapshot(db, row, *, after=0, limit=HISTORY_PAGE):
    records = db.execute("SELECT cursor,document FROM task_events WHERE project=? AND task=? AND cursor>? "
                         "ORDER BY cursor LIMIT ?", (row["project"], row["id"], after, limit + 1)).fetchall()
    return dict(row, events=[dict(json.loads(item["document"]), cursor=item["cursor"]) for item in records[:limit]],
                next_after=records[limit - 1]["cursor"] if len(records) > limit else None,
                blocker=unsettled(db, row))


def get_task(project, task, *, after=0, limit=HISTORY_PAGE):
    page(after, limit)
    configured = scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        return snapshot(db, read(db, key, task), after=after, limit=limit)


def role_pin(seat):
    """Version the runtime role without binding the owner's display name."""
    if seat is None:
        return digest(dict(role="local-check"))
    return digest({key: value for key, value in seat.items() if key not in ("display_name", "note")})


def require_role(plan, pin):
    team = plan["assignment"]["team"]["nodes"]
    seat = next((seat for seat in team if seat["id"] == pin["agent"]), None)
    if ((seat is None and (team or pin["agent"] != "local-check")) or
            role_pin(seat) != pin["role_version"]):
        raise Conflict("The selected assignment no longer supplies the task owner's role version")


def plan_pin(project, workspace, task, plan):
    with journal.connection(workspace) as db:
        row = read(db, journal.project_key(project, workspace), task)
        if row["state"] != "active":
            raise Conflict("The task must be active before approving its plan")
        pin = ownership(row)
        if agents.read(db, row["project"], pin["agent_id"])["state"] != "active":
            raise Conflict("Choose an active task owner")
    require_role(plan, pin)
    return pin


def linked(db, run):
    return (db.execute("SELECT * FROM task_runs WHERE run=?", (run,)).fetchone()
            if journal.exists_table(db, "task_runs") else None)


def has_link_column(db):
    schema = journal.execution_schema(db)
    return any(row[1] == "task_link" for row in db.execute(f"PRAGMA {schema}.table_info(execution)"))


def run_reference(db, run):
    return has_link_column(db) and db.execute("SELECT task_link FROM execution WHERE id=?", (run,)).fetchone()[0]


def unsettled(db, row, *, reviewing=False):
    run = row["active_run"]
    if run is None:
        return None
    current = db.execute("SELECT project,state,owner FROM execution WHERE id=?", (run,)).fetchone()
    if current is None or current["project"] != row["project"]:
        raise Conflict("The task's active run could not be verified")
    if (current["owner"] is not None or current["state"] in ("running", "pausing", "cancelling", "interrupted") or
            db.execute("SELECT 1 FROM attempts WHERE run=? AND state IN ('running','lease-unconfirmed')",
                       (run,)).fetchone()):
        return "Wait for the active run or reconcile its scheduler and attempts"
    # A queued retry blocks mutations but does not change the evidence until admission.
    if not reviewing and journal.dispatch_intent(db, run, current["state"], journal.revision(db, run)):
        return journal.PENDING_DISPATCH
    if db.execute("SELECT 1 FROM task_actions WHERE run=? AND effect='external' "
                  "AND phase IN ('intent','uncertain')", (run,)).fetchone():
        return "The dispatched action has an unresolved external effect"
    return None


def receives_owner_context(job, owner):
    return (owner is not None and job.get("seat") == owner and job["kind"] in ("harness", "edit") and
            not any(key in job for key in ("merge", "acceptance", "observe_jobs", "managed_reply", "fresh_action")))


def primary_seat(plan):
    """Prefer a designated owner, then the candidate author, then an ordinary reporter."""
    if plan.get("task"):
        return plan["task"]["agent"]
    jobs = plan["jobs"]
    for category in ("edit", "harness"):
        for job in jobs:
            if job["kind"] == category and receives_owner_context(job, job["seat"]):
                return job["seat"]
    if jobs:
        return jobs[0]["seat"]
    return next((seat["id"] for seat in plan["assignment"]["team"]["nodes"]), "local-check")


def bind_approval(db, plan, run, *, predecessor=None):
    """Link an approval under the ordinary journal writer, without revising its run ID."""
    from . import task_context, task_continuity, task_inbox, task_memory, task_routing, task_schedule

    initialize(db)
    pin = plan.get("task")
    existing = linked(db, run)
    if "task_memory" in plan and task_memory.freeze(db, plan) != plan["task_memory"]:
        raise Conflict("Saved memory changed. Review the current plan before approving it.")
    previous = linked(db, predecessor) if predecessor else None
    project = plan["project"]
    if existing is not None:
        reason = dispatch_problem(db, run, plan)
        if reason and pin is not None:
            raise Conflict(reason)
        return
    if run_reference(db, run) or pin is not None and predecessor and previous is None:
        raise Conflict("The run's original task link is missing")
    if previous is not None:
        inherited = json.loads(previous["pin"])
        if pin is not None and inherited["id"] != pin["id"]:
            raise Conflict("A reviewed amendment must stay on its original task")
        pin = pin or inherited
    if pin is None:
        title = plan["assignment"]["title"]
        seats = {s["id"]: s for s in plan["assignment"]["team"]["nodes"]}
        seat = seats.get(primary_seat(plan))
        row = create_record(db, project, title, seat["id"] if seat else "local-check", role_pin(seat),
                            assignment=plan["assignment"]["id"])
        pin = ownership(row)
    else:
        row = read(db, project, pin.get("id"))
        if ownership(row) != pin or row["state"] != "active":
            raise Conflict("The task owner or lifecycle changed. Preview and approve the current task plan.")
        require_role(plan, pin)
        input_problem = (task_context.problem(db, row, plan) or task_inbox.input_problem(db, row, plan)
                         or task_continuity.dispatch_problem(db, row, plan))
        if input_problem:
            raise Conflict(input_problem)
        problem = unsettled(db, row)
        if problem:
            raise Conflict(problem)
        if predecessor and row["active_run"] != predecessor:
            raise Conflict("The predecessor no longer owns the task's current approval")
        if not predecessor and row["active_run"]:
            prior = db.execute("SELECT state,plan FROM execution WHERE id=?", (row["active_run"],)).fetchone()
            prior_pin = json.loads(linked(db, row["active_run"])["pin"])
            if (prior["state"] in ("approved", "paused") and prior_pin == pin and
                    all(plan.get(key) == json.loads(prior["plan"]).get(key)
                        for key in ("task_context", "task_decisions", "task_memory")) and
                    not task_inbox.revises_inputs(plan, json.loads(prior["plan"]))):
                raise Conflict("The task already has an unstarted or paused approval. Settle or restart it first.")
    task_schedule.require_current(db, row, plan, run, approval=True)
    db.execute("INSERT INTO task_runs VALUES (?,?,?,?)", (run, project, row["id"], journal.encoded(pin)))
    if "review" in plan:
        db.execute("INSERT INTO task_review_runs VALUES (?)", (run,))
    agents.bind(db, run, plan, pin)
    db.execute("UPDATE execution SET task_link=? WHERE id=?", (row["id"], run))
    revision = journal.unique_id("task-rev")
    db.execute("UPDATE tasks SET active_run=?,revision=? WHERE project=? AND id=?", (run, revision, project, row["id"]))
    task_routing.index_plan(db, row, plan, run)
    event(db, row, "run-linked", revision=revision, run=run, predecessor=row["active_run"], owner=pin)


def dispatch_problem(db, run, plan=None, *, settling=False, reviewing=False):
    from . import task_continuity, task_inbox, task_schedule

    link = linked(db, run)
    if plan is None:
        plan = json.loads(db.execute("SELECT plan FROM execution WHERE id=?", (run,)).fetchone()[0])
    reference = run_reference(db, run)
    if link is None:
        return "The approved task link is missing" if "task" in plan or reference else None
    row = read(db, link["project"], link["task"])
    pin = json.loads(link["pin"])
    if (reference != row["id"] or row["project"] != plan["project"] or
            (plan.get("task") is not None and plan["task"] != pin)
            or row["active_run"] != run or ownership(row) != pin):
        return "This approval no longer belongs to the current task owner"
    if row["state"] != "active":
        return "The task is " + row["state"]
    if db.execute("SELECT 1 FROM task_actions WHERE run=? AND effect='external' AND phase='uncertain'",
                  (run,)).fetchone():
        return "The dispatched action has an unresolved external effect"
    if reviewing:
        return (unsettled(db, row, reviewing=True) or agents.blocker(db, run, plan, pin) or
                task_inbox.input_problem(db, row, plan, reviewing=True))
    if not settling:
        try:
            task_schedule.require_current(db, row, plan, run)
        except (Conflict, Missing) as error:
            return str(error)
    from . import task_context
    return (agents.blocker(db, run, plan, pin) or task_context.problem(db, row, plan) or
            task_inbox.input_problem(db, row, plan) or task_continuity.dispatch_problem(db, row, plan))


def run_view(db, run):
    link = linked(db, run)
    if link is None:
        return None
    row = read(db, link["project"], link["task"])
    return dict(approval=json.loads(link["pin"]), current=ownership(row), active_run=row["active_run"],
                state=row["state"], revision=row["revision"])


def action_intent(db, run, job, attempt, *, native=None):
    """Record approved target and exact input evidence at the relevant dispatch boundary."""
    link = linked(db, run)
    if link is None:
        return
    plan = json.loads(db.execute("SELECT plan FROM execution WHERE id=?", (run,)).fetchone()[0])
    spec = next(item for item in plan["jobs"] if item["id"] == job)
    identifier = journal.unique_id("action")
    from . import integration

    external = native is not None and (spec.get("mcp") or native.get("harness") == "direct" or
                                       integration.native_acp(native.get("harness")))
    runtime = native.get("harness", "local") if native else "local"
    controlled = runtime in ("local", "direct")
    row = read(db, link["project"], link["task"])
    record = dict(id=identifier, run=run, job=job, attempt=attempt, target=spec.get("tool", spec["seat"]),
                  inputs=digest(spec), approval=run, commit=plan["commit"], owner=json.loads(link["pin"]),
                  precondition=dict(task_revision=row["revision"], run_revision=journal.revision(db, run),
                                    assignment_revision=plan["assignment"]["revision"]),
                  actor=db.execute("SELECT agent FROM run_agents WHERE run=? AND seat=?", (run, spec["seat"])).fetchone()[0],
                  runtime=runtime, model_turns="none" if runtime=="local" else "apollo" if controlled else "installed",
                  coverage="local-operation" if runtime=="local" else "scoped-tools" if controlled else "provider-boundary",
                  internal_steps="journaled" if controlled else "unknown",
                  interrupt="between-operations" if controlled else "request-stop-or-next-launch",
                  dispatch=digest(native) if native is not None else None)
    db.execute("INSERT INTO task_actions VALUES (?,?,?,?,'intent',?)",
               (identifier, attempt, run, "external" if external else "local", journal.encoded(record)))
    event(db, row, "action-intent", effect="external" if external else "local", action=record)
    return identifier


def settle_action(db, run, attempt, *, uncertain=False):
    link = linked(db, run)
    if link is None:
        return
    action = db.execute("SELECT id,effect FROM task_actions WHERE run=? AND attempt=? AND phase='intent'",
                        (run, attempt)).fetchone()
    if action is not None:
        phase = "uncertain" if uncertain and action["effect"] == "external" else "settled"
        db.execute("UPDATE task_actions SET phase=? WHERE id=?", (phase, action["id"]))
        event(db, read(db, link["project"], link["task"]), "action-" + phase,
              run=run, attempt=attempt, action=action["id"])


def transfer_preview(row, options):
    return dict(task=row["id"], project=row["project"], action="transfer", revision=row["revision"],
                current=ownership(row), replacement=options, active_run=row["active_run"])


def change(project, task, action, *, revision, options=None, approval=None):
    from . import recovery

    if action not in ACTIONS or not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError("Choose a task action and its current revision")
    options = {} if options is None else options
    if not isinstance(options, dict) or set(options) - ({"agent_id"} if action == "transfer" else set()) != set(ACTIONS[action]) or (action != "transfer" and approval is not None):
        raise ValueError("Invalid task action fields")
    if action == "rename":
        options = dict(title=string(options["title"], "task title", required=True, limit=TITLE_LIMIT))
    if action == "transfer":
        role(options["agent"], options["role_version"])
        options = dict(options, rationale=string(options["rationale"], "transfer rationale", required=True, limit=4000))
        if approval is not None:
            validate(HASH, approval, "transfer approval")
    configured = scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    previewing = action == "transfer" and approval is None
    with (journal.connection(workspace) if previewing else journal.transaction(workspace)) as db:
        if previewing:
            db.execute("BEGIN")
        row = read(db, key, task)
        if row["revision"] != revision:
            raise Conflict("The task changed. Refresh its revision before continuing.")
        state = row["state"]
        if state == "retired" or (action == "pause" and state != "active") or (action == "resume" and state not in ("paused", "stopped")):
            raise Conflict("This action is unavailable in the current task state")
        if action in ("restart", "retire", "transfer", "resume"):
            problem = unsettled(db, row)
            if problem:
                raise Conflict(problem)
        if action == "transfer":
            if "agent_id" in options and agents.read(db, key, options["agent_id"])["state"] != "active":
                raise Conflict("Choose an active project agent")
            preview = transfer_preview(row, options)
            expected = digest(preview)
            if previewing:
                return dict(preview, digest=expected)
            if approval != expected:
                raise Conflict("The owner transfer changed. Review the current proposal before approving it.")

        _, _, admissions = registration.inspect(db, workspace)
        registration.require_tracked(admissions)
        if action in ("restart", "retire", "transfer", "resume") and any(item.run == row["active_run"] for item in admissions):
            raise Conflict("Reconcile the active run's admission before applying this task action")
        if action == "pause" and row["active_run"]:
            run = row["active_run"]
            current = journal.get_run(db, project, workspace, run)
            if current["state"] in ("running", "approved"):
                if journal.dispatch_intent(db, run, current["state"], journal.revision(db, run)):
                    raise Conflict(journal.PENDING_DISPATCH)
                admission = next((item for item in admissions if item.run == run), None)
                outcome, reason, _ = recovery.apply(db, project, run, current, admission, "pause", None, project_db=None)
                if outcome != "accepted":
                    raise Conflict(reason)
                journal.event(db, run, "task-paused", task=task)
        if action == "resume" and row["active_run"]:
            journal.event(db, row["active_run"], "task-resumed", task=task)
        updates = {key: row[key] for key in ("title", "agent", "agent_id", "role_version", "generation", "conversation", "state")}
        if action in ("restart", "transfer", "retire"):
            updates["generation"] += 1
        if action in ("restart", "transfer"):
            updates["conversation"] = journal.unique_id("conversation")
        updates["state"] = {"pause": "paused", "resume": "active",
                            "restart": "stopped" if state == "stopped" else "active",
                            "retire": "retired"}.get(action, state)
        updates.update({key: value for key, value in options.items() if key != "rationale"})
        if action == "transfer":
            updates["agent_id"] = agents.attach(db, key, updates["agent"], updates["role_version"],
                                                identity=options.get("agent_id"))
        fresh = journal.unique_id("task-rev")
        db.execute("UPDATE tasks SET title=:title,agent=:agent,agent_id=:agent_id,role_version=:role_version,generation=:generation,"
                   "conversation=:conversation,state=:state,revision=:revision WHERE project=:project AND id=:id",
                   dict(updates, revision=fresh, project=key, id=task))
        result = read(db, key, task)
        event(db, row, "task-" + action, revision=fresh, previous=ownership(row),
              owner=ownership(result), active_run=row["active_run"], state=result["state"],
              title=result["title"], options=options, approval=approval)
        return snapshot(db, result)
