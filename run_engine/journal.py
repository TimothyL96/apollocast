"""An approved workspace owns its concurrency counters and event history."""

import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path

from orchestrate import RUNS, STATE, exists_as
from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import diagnostics, registration
from .limits import MAX_SLOTS


MAX_ATTEMPTS = 3
# Transient text and observed child milestones cannot change an operator's control target.
NON_REVISION_EVENTS = ("control-stale", "control-rejected", "attempt-progress", "direct-stream", "native-child-observed")
DISPATCH_STATES = {
    "start": ("approved",),
    "resume": ("paused",),
    "retry": ("paused", "failed", "blocked", "completed", "satisfied"),
}
PENDING_DISPATCH = "A scheduler launch is pending. Wait for it to settle or retry that launch."


def superseded_by(db, run):
    if exists_table(db, "amendments"):
        row = db.execute("SELECT successor FROM amendments WHERE parent=?", (run,)).fetchone()
        if row:
            return row["successor"]
    return None


def base_plan(plan):
    return {key: value for key, value in plan.items() if key != "amendment"}


def approved_task_owner(db, run):
    from . import tasks

    link = tasks.linked(db, run)
    return (json.loads(link["pin"]) if link is not None and tasks.run_reference(db, run) == link["task"] else None)


def same_execution_inputs(previous, following, before, after, *, prior_owner=None):
    """Carry only exact approval context and identical job inputs."""
    from . import task_context, task_continuity, task_inbox

    fields = ("schema", "workspace", "project", "commit", "workspace_slots", "project_slots",
              "run_slots", "assignment")
    return (before == after and all(previous[field] == following[field] for field in fields)
            and (previous.get("task") == following.get("task") or
                 "task" not in previous and following.get("task") == prior_owner)
            and task_context.recipient(previous, before) == task_context.recipient(following, after)
            and task_inbox.owner_input(previous, before) == task_inbox.owner_input(following, after)
            and task_continuity.render(previous, before) == task_continuity.render(following, after)
            and (before["id"] in previous["satisfaction"]) == (after["id"] in following["satisfaction"])
            and (before["kind"] != "edit" or previous["delivery"]["scope_sha256"] ==
                 following["delivery"]["scope_sha256"]))


def job_attempt(db, run, plan, job):
    """Read the current attempt and, when carried, its original approved plan and reference."""
    row = db.execute("SELECT * FROM attempts WHERE run=? AND job=? ORDER BY rowid DESC LIMIT 1",
                     (run, job["id"])).fetchone()
    if row is not None:
        return row, plan, None
    provenance = plan.get("amendment", {}).get("carried", {}).get(job["id"])
    if provenance is None:
        return None, plan, None
    origin = provenance["run"]
    origin_row = db.execute("SELECT plan FROM execution WHERE id=? AND project=?", (origin, plan["project"])).fetchone()
    row = db.execute("SELECT * FROM attempts WHERE run=? AND job=? AND id=?", (
        origin, job["id"], provenance["attempt"])).fetchone()
    if origin_row is None or row is None or row["state"] != "passed":
        raise ValueError("Original attempt is missing or changed for " + job["id"])
    original = json.loads(origin_row["plan"])
    prior_job = next((candidate for candidate in original["jobs"] if candidate["id"] == job["id"]), None)
    if (digest(original) != origin or not same_execution_inputs(
            original, plan, prior_job, job, prior_owner=approved_task_owner(db, origin))
            or job.get("candidate") or "acceptance" in job):
        raise ValueError("Original attempt inputs changed for " + job["id"])
    return row, original, provenance


def evidence_references(output):
    """Name the immutable artifacts used from an attempt."""
    refs = {field: output[field][key] for field, key in (
        ("receipt", "id"), ("candidate", "sha256"), ("patch", "id"), ("scope", "id"), ("context_proof", "id"))
        if isinstance(output.get(field), dict) and key in output[field]}
    if "mcp" in output:
        refs["mcp"] = digest(output["mcp"])
    return refs


def verify_carried(output, provenance):
    if provenance is not None and evidence_references(output) != provenance["evidence"]:
        raise ValueError("Carried attempt evidence changed")


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def chargeable_attempts(db, run, job):
    # A paused reservation is recorded even when work never dispatched.
    return db.execute("SELECT count(*) FROM attempts WHERE run=? AND job=? AND state<>'deferred'",
                      (run, job)).fetchone()[0]


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def unique_id(prefix):
    return prefix + "-" + uuid.uuid4().hex


def exists_table(db, table):
    schema = execution_schema(db)
    return db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def execution_schema(db):
    return "execution_log" if any(row[1] == "execution_log" for row in db.execute(
        "PRAGMA database_list")) else "main"


def binding(project):
    with database(project, read_only=True) as db:
        if exists_table(db, "execution_binding"):
            row = db.execute("SELECT workspace, slots FROM execution_binding WHERE id=1").fetchone()
            if row:
                return Path(row[0]), row[1]
    return None


def checked_state(project):
    if not all(exists_as(project, d, "directory") for d in (STATE, RUNS)):
        raise ValueError("Prepare the workspace and project with prepare --select workspace --apply")


def path_for(workspace):
    checked_state(workspace)
    return registration.checked_database(workspace / RUNS / "execution.sqlite3")


@contextmanager
def connection(workspace, write=False):
    with (registration.WRITE_LOCK if write else nullcontext()), _connection(workspace, write=write) as db:
        yield db


@contextmanager
def _connection(workspace, *, write):
    path = path_for(workspace)
    uri = str(path) if write else path.as_uri() + "?mode=ro" if path.exists() else ":memory:"
    with closing(sqlite3.connect(uri, uri=not write, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db


@contextmanager
def transaction(workspace):
    path_for(workspace)
    with registration.connection(write=True, workspace=workspace) as db:
        yield db


def initialize_recovery(db):
    schema = execution_schema(db)
    for table, column in (("execution", "reason"), ("attempts", "evidence")):
        if column not in {row[1] for row in db.execute(f"PRAGMA {schema}.table_info({table})")}:
            db.execute(f"ALTER TABLE {schema}.{table} ADD COLUMN {column} TEXT")
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.controls ("
               "run TEXT NOT NULL REFERENCES execution(id), action TEXT NOT NULL, expected TEXT NOT NULL, "
               "job TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY(run,action,expected,job))")


def initialize(db):
    # No executescript here: it commits the transaction opened by connection().
    for statement in (
        "CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY CHECK(id=1), slots INTEGER NOT NULL)",
        "CREATE TABLE IF NOT EXISTS journal_identity (id INTEGER PRIMARY KEY CHECK(id=1), generation TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS execution (id TEXT PRIMARY KEY, project TEXT NOT NULL, "
        "plan TEXT NOT NULL, state TEXT NOT NULL, owner TEXT)",
        "CREATE TABLE IF NOT EXISTS jobs (run TEXT NOT NULL REFERENCES execution(id), "
        "id TEXT NOT NULL, state TEXT NOT NULL, reason TEXT, PRIMARY KEY(run,id))",
        "CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, run TEXT NOT NULL, "
        "job TEXT NOT NULL, state TEXT NOT NULL, result TEXT, "
        "FOREIGN KEY(run,job) REFERENCES jobs(run,id))",
        "CREATE INDEX IF NOT EXISTS active_attempts ON attempts(state,run)",
        "CREATE TABLE IF NOT EXISTS events (cursor INTEGER PRIMARY KEY AUTOINCREMENT, "
        "id TEXT UNIQUE NOT NULL, run TEXT NOT NULL REFERENCES execution(id), "
        "document TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS run_events ON events(run,cursor)",
    ):
        db.execute(statement)
    db.execute("INSERT OR IGNORE INTO journal_identity VALUES (1,?)", (unique_id("journal"),))
    initialize_recovery(db)


def configured_slots(workspace):
    with connection(workspace) as db:
        if exists_table(db, "policy"):
            row = db.execute("SELECT slots FROM policy WHERE id=1").fetchone()
            if row:
                return row[0]
    return None


def configured_ancestor(path):
    return next((parent for parent in path.parents
                 if (parent / RUNS / "execution.sqlite3").is_file() and
                 configured_slots(parent) is not None), None)


def require_workspace_registration(workspace):
    if workspace.resolve(strict=True) != workspace:
        raise ValueError("The approved workspace path now points to a different directory")
    if configured_ancestor(workspace) is not None:
        raise ValueError("This scope is inside a different configured workspace")
    registration.require(workspace)


def project_key(project, workspace):
    try:
        return os.path.normcase(project.relative_to(workspace).as_posix()).replace("\\", "/")
    except ValueError as error:
        raise ValueError("The workspace must be the project or a containing directory") from error


def workspace_policy(project, workspace, workspace_slots, project_slots):
    checked_state(project)
    range_error = f"Limits must satisfy 1 <= project slots <= workspace slots <= {MAX_SLOTS}"
    if any(value is not None and (type(value) is not int or not 1 <= value <= MAX_SLOTS)
           for value in (workspace_slots, project_slots)):
        raise ValueError(range_error)
    saved = binding(project)
    # A descendant cannot quietly open a second queue below a configured workspace.
    inherited = configured_ancestor(project)
    if workspace is not None:
        workspace = workspace.resolve(strict=True)
    else:
        workspace = saved[0] if saved else inherited or project
    checked_state(workspace)
    project_key(project, workspace)
    if inherited is not None and inherited != workspace:
        raise ValueError("This project is inside a different configured workspace")
    if saved and saved[0] != workspace:
        raise ValueError("This project is already bound to a different workspace")
    existing = configured_slots(workspace)
    if existing is not None and workspace_slots is not None and existing != workspace_slots:
        raise ValueError(f"The workspace limit is already configured as {existing}")
    if saved and project_slots is not None and saved[1] != project_slots:
        raise ValueError(f"The project limit is already configured as {saved[1]}")
    limit = existing if existing is not None else workspace_slots if workspace_slots is not None else 2
    cap = saved[1] if saved else project_slots if project_slots is not None else limit
    if type(limit) is not int or type(cap) is not int or not 1 <= cap <= limit <= MAX_SLOTS:
        raise ValueError(range_error)
    return workspace, limit, cap


def event(db, run, kind, *, job=None, attempt=None, recorded_at=None, **details):
    key = unique_id("e")
    doc = dict(id=key, run=run, kind=kind, at=recorded_at if recorded_at is not None else timestamp(),
               job=job, attempt=attempt, details=details)
    db.execute("INSERT INTO events(id,run,document) VALUES (?,?,?)", (key, run, encoded(doc)))
    return key


def matching_events(db, run, *, attempt=None, kind=None):
    """Filter journal events without requiring SQLite's JSON extension."""
    for row in db.execute("SELECT document FROM events WHERE run=? ORDER BY cursor", (run,)):
        item = json.loads(row[0])
        if ((attempt is None or item.get("attempt") == attempt)
                and (kind is None or item.get("kind") == kind)):
            yield item


def revision(db, run):
    for row in db.execute("SELECT id,document FROM events WHERE run=? ORDER BY cursor DESC", (run,)):
        if json.loads(row[1])["kind"] not in NON_REVISION_EVENTS:
            return row[0]
    return None


def dispatch_intent(db, run, state, current_revision):
    row = db.execute("SELECT document FROM events WHERE run=? AND id=?", (run, current_revision)).fetchone()
    if row:
        event = json.loads(row[0])
        details = event["details"]
        if event["kind"] == "control-accepted" and details.get("action") in DISPATCH_STATES:
            states = DISPATCH_STATES[details["action"]] if details.get("pending_admission") else ("approved",)
            if state in states:
                return event
    return None


def fail_dispatch(db, run, expected, reason):
    db.execute("UPDATE execution SET reason=? WHERE id=?", (reason, run))
    event(db, run, "run-launch-failed", expected=expected, reason=reason)


def timing_events(db, run, state):
    attempts, started, ended = {}, None, None
    rows = db.execute("SELECT document FROM events WHERE run=? AND "
                      "(document LIKE '%\"attempt\":\"a-%' OR document LIKE '%\"kind\":\"run-%') ORDER BY cursor", (run,))
    for row in rows:
        event = json.loads(row["document"])
        at, kind, attempt = event["at"], event["kind"], event["attempt"]
        if kind == "run-started":
            started, ended = started or at, None
        elif attempt:
            records = attempts.setdefault(attempt, {})
            if kind == "attempt-progress":
                records.setdefault(kind, []).append(event)
            else:
                if kind in records:
                    records.setdefault("duplicate_kinds", set()).add(kind)
                records[kind] = event
        elif kind == "run-" + state:
            ended = at
    return attempts, started, ended


def elapsed(started, ended):
    if started is None or ended is None:
        return None
    delta = datetime.fromisoformat(ended) - datetime.fromisoformat(started)
    return round(max(0, delta.total_seconds()) * 1000)


def attempt_metrics(state, events, result, captured_at):
    started = events.get("attempt-started", {}).get("at")
    usage = diagnostics.safe_usage(result.get("usage"))
    progress = []
    for event in events.get("attempt-progress", ()):
        fields = diagnostics.safe_progress(event["details"])
        if fields is None or fields["stage"] == "tool-observations":
            continue
        usage = fields.get("usage", usage)
        reason = fields.get("reason")
        item = dict(stage=fields["stage"], at=event["at"], advice=diagnostics.REASONS.get(reason))
        if fields.get("provisional"):
            item["provisional"] = True
        progress.append(item)
    if state == "running":
        observed = progress[-1]["at"] if progress else events.get("attempt-dispatched", {}).get("at", started)
        end = captured_at or observed
    else:
        end = events.get("attempt-" + state, {}).get("at")
    return dict(elapsed_ms=elapsed(started, end), progress=progress, usage=usage)


@contextmanager
def approval_connection(workspace, limit):
    """Prepare the ordinary workspace ledger and serialize its initial writers."""
    with registration.approve(workspace) as admissions, connection(workspace, write=True) as db:
        if admissions:
            registration.verify_journal(db, workspace, admissions)
        initialize(db)
        db.execute("INSERT OR IGNORE INTO policy VALUES (1,?)", (limit,))
        if db.execute("SELECT slots FROM policy WHERE id=1").fetchone()[0] != limit:
            raise ValueError("The workspace limit changed. Preview the plan again.")
        yield db


def bind_project(project, workspace, cap, *, db=None):
    if db is None:
        with database(project) as project_db:
            project_db.execute("BEGIN IMMEDIATE")
            bind_project(project, workspace, cap, db=project_db)
        return
    db.execute("CREATE TABLE IF NOT EXISTS execution_binding (id INTEGER PRIMARY KEY "
               "CHECK(id=1), workspace TEXT NOT NULL, slots INTEGER NOT NULL)")
    current = db.execute("SELECT workspace,slots FROM execution_binding WHERE id=1").fetchone()
    policy = (str(workspace), cap)
    if current and current != policy:
        raise ValueError("This project was bound to a different execution policy")
    db.execute("INSERT OR IGNORE INTO execution_binding VALUES (1,?,?)", policy)


def save_approval(project, plan, expected, *, draft_revision=None):
    from . import candidate_lifecycle, contracts, delegation, fresh_actions, managed_replies, policy, preparation, tasks

    policy.require(plan)
    validate(HASH, expected, "plan digest")
    if digest(plan) != expected:
        raise ValueError("Plan inputs changed. Preview the plan before approving this revision.")
    candidate_lifecycle.require_current(project, plan)
    fresh_actions.require_current(project, plan)
    workspace = Path(plan["workspace"])
    workspace_policy(project, workspace, plan["workspace_slots"], plan["project_slots"])
    if project_key(project, workspace) != plan["project"]:
        raise ValueError("This preview belongs to another project")
    preparation.require_head(project, plan)
    with database(project, read_only=True) as project_db, project_db:
        project_db.execute("BEGIN")
        preparation.require_current(project_db, plan, draft_revision)
        preparation.require_approval(project_db, plan, expected, project=project)
        delegation.require_approval(project_db, plan, project=project)
        managed_replies.require_current(project, plan, project_db=project_db)
    preparation.require_native_compatibility(plan, project=project)
    with approval_connection(workspace, plan["workspace_slots"]) as db:
        # No other write path holds the project DB while acquiring the workspace DB.
        # A crash after binding but before approval commits can repeat this approval.
        with database(project) as project_db:
            project_db.execute("BEGIN IMMEDIATE")
            preparation.require_current(project_db, plan, draft_revision)
            preparation.require_approval(project_db, plan, expected, project=project)
            delegation.require_approval(project_db, plan, project=project, workspace_db=db)
            managed_replies.require_current(project, plan, db=db, project_db=project_db)
            fresh_actions.require_current(project, plan, db=db)
            preparation.require_head(project, plan)
            bind_project(project, workspace, plan["project_slots"], db=project_db)
        contracts.require_child_allowance(db, plan, expected)
        row = db.execute("SELECT plan,owner FROM execution WHERE id=?", (expected,)).fetchone()
        if row is not None:
            if json.loads(row["plan"]) != plan:
                raise ValueError("Plan digest collision or journal changed")
            if row["owner"] is None or tasks.linked(db, expected) is not None or "task" in plan:
                tasks.bind_approval(db, plan, expected)
            delegation.record_admission(db, plan, expected)
            return
        db.execute("INSERT INTO execution(id,project,plan,state,owner) VALUES (?,?,?,'approved',NULL)",
                   (expected, plan["project"], encoded(plan)))
        tasks.bind_approval(db, plan, expected)
        db.executemany("INSERT INTO jobs(run,id,state) VALUES (?,?,'pending')",
                       ((expected, job["id"]) for job in plan["jobs"]))
        delegation.record_admission(db, plan, expected)
        event(db, expected, "plan-approved", assignment=plan["assignment"]["id"],
              assignment_revision=plan["assignment"]["revision"],
              **({"delegation": plan["delegation"]} if "delegation" in plan else {}))


def get_run(db, project, workspace, run):
    validate(HASH, run, "run ID")
    row = None
    if exists_table(db, "execution"):
        row = db.execute("SELECT * FROM execution WHERE id=? AND project=?",
                         (run, project_key(project, workspace))).fetchone()
    if row is None:
        raise ValueError("No approved run with that ID in this project")
    if digest(json.loads(row["plan"])) != run:
        raise ValueError("The approved plan has changed on disk")
    return row


def location(project):
    configured = binding(project)
    if configured is None:
        raise ValueError("Approve a plan in this project first")
    workspace = configured[0]
    project_key(project, workspace)
    return workspace


def status_snapshot(db, project, workspace, run, after):
    from . import decisions, tasks

    captured_at = timestamp()
    row = get_run(db, project, workspace, run)
    plan = json.loads(row["plan"])
    jobs = {r["id"]: dict(state=r["state"], reason=r["reason"], attempts=[]) for r in
            db.execute("SELECT * FROM jobs WHERE run=? ORDER BY rowid", (run,))}
    activity, _, _ = timing_events(db, run, row["state"])
    for item in db.execute("SELECT * FROM attempts WHERE run=? ORDER BY rowid", (run,)):
        result = json.loads(item["result"]) if item["result"] else None
        if result and isinstance(result.get("mcp"), dict):
            from .native_mcp import public_evidence

            result["mcp"] = public_evidence(result["mcp"])
        attempt_events = activity.get(item["id"], {})
        details = attempt_events.get("attempt-" + item["state"], {}).get("details", {})
        jobs[item["job"]]["attempts"].append(dict(id=item["id"], state=item["state"], result=result,
                                                 reason=details.get("reason"),
                                                 **attempt_metrics(item["state"], attempt_events, result or {}, captured_at)))
    for key, origin in plan.get("amendment", {}).get("carried", {}).items():
        if jobs[key]["state"] == "passed" and not jobs[key]["attempts"]:
            jobs[key]["origin"] = origin
    events = [dict(json.loads(r["document"]), cursor=r["cursor"]) for r in db.execute(
        "SELECT cursor,document FROM events WHERE run=? AND cursor>? ORDER BY cursor", (run, after))]
    revision_id = revision(db, run)
    successor = superseded_by(db, run)
    task = tasks.run_view(db, run)
    blocker = tasks.dispatch_problem(db, run, plan) if task else None
    pending = successor is None and dispatch_intent(db, run, row["state"], revision_id) is not None
    return dict(id=run, state=row["state"], reason=row["reason"] if "reason" in row.keys() else None,
                revision=revision_id, plan=plan, jobs=jobs, events=events, superseded_by=successor,
                task=task, task_blocker=blocker, launch_pending=pending,
                decisions=decisions.project(db, run, plan, row["state"], revision_id, jobs, task, blocker,
                                            pending, successor))


def status(project, run, *, after=0):
    workspace = location(project)
    try:
        with connection(workspace) as db:
            db.execute("BEGIN")
            result = status_snapshot(db, project, workspace, run, after)
    except sqlite3.OperationalError as error:
        if "readonly" not in str(error):
            raise
        # SQLite may need to roll back a hot on-disk journal after process exit.
        with transaction(workspace) as db:
            result = status_snapshot(db, project, workspace, run, after)
    try:
        issue = registration.issue(workspace, run)
    except (OSError, ValueError, sqlite3.Error):
        issue = "The account admission registry could not be read"
    if issue:
        result["recovery_blocker"] = issue
    return result


def set_job(db, run, job, state, reason=None):
    db.execute("UPDATE jobs SET state=?,reason=? WHERE run=? AND id=?", (state, reason, run, job))
    event(db, run, "job-" + state, job=job, reason=reason)


def request_cancel(project, run, *, revision):
    from .recovery import control

    return control(project, run, "cancel", revision=revision)
