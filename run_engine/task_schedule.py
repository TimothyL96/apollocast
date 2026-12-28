"""Explicit local recurrence checks using the task and ordinary approval journal."""

import json
from datetime import datetime, timedelta, timezone
try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # Python 3.8 ships without an IANA database reader.
    ZoneInfo = None
    ZoneInfoNotFoundError = KeyError

from team_builder.store import Conflict, Missing
from tool_catalog.checks import HASH, digest, validate
from . import agents, journal, task_continuity, task_inbox, task_routing, tasks


MAX_OCCURRENCES = 100
CONTROLS = {"pause", "resume", "cancel"}


def initialize(db):
    schema = journal.execution_schema(db)
    if db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='index' AND name='task_occurrences_slot'").fetchone():
        return
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.task_schedules (project TEXT NOT NULL, task TEXT NOT NULL, "
        "id TEXT NOT NULL UNIQUE, version INTEGER NOT NULL, state TEXT NOT NULL, cursor INTEGER NOT NULL, "
        "seen_at TEXT, document TEXT NOT NULL, PRIMARY KEY(project,task), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id))")
    legacy = journal.exists_table(db, "task_occurrences")
    if legacy:
        # The old table's UNIQUE constraint cannot be dropped in place.
        db.execute(f"ALTER TABLE {schema}.task_occurrences RENAME TO task_occurrences_legacy")
    db.execute(f"CREATE TABLE {schema}.task_occurrences (id TEXT PRIMARY KEY, schedule TEXT NOT NULL "
        "REFERENCES task_schedules(id), version INTEGER NOT NULL, due TEXT NOT NULL, state TEXT NOT NULL, "
        "run TEXT REFERENCES execution(id), document TEXT NOT NULL)")
    if legacy:
        db.execute(f"INSERT INTO {schema}.task_occurrences(rowid,id,schedule,version,due,state,run,document) "
                   f"SELECT rowid,id,schedule,version,due,state,run,document FROM {schema}.task_occurrences_legacy")
        db.execute(f"DROP TABLE {schema}.task_occurrences_legacy")
    db.execute(f"CREATE UNIQUE INDEX {schema}.task_occurrences_slot ON task_occurrences(schedule,due,version)")


def local_now():
    return datetime.now(timezone.utc)


def instant(value):
    if (not isinstance(value, str) or not 12 <= len(value) <= 32 or
            value[10] not in ("T", " ") or not value.endswith("Z")):
        raise ValueError("Supply an ISO 8601 UTC timestamp ending in Z")
    try:
        when = datetime.fromisoformat(value[:-1])
    except ValueError as error:
        raise ValueError("Invalid UTC time") from error
    if when.tzinfo is not None:
        raise ValueError("Supply an ISO 8601 UTC timestamp ending in Z")
    return when.replace(tzinfo=timezone.utc)


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def zone(name):
    if name == "UTC":
        return timezone.utc
    if not isinstance(name, str) or not 0 < len(name) <= 80 or ZoneInfo is None:
        raise ValueError("Use UTC or an available IANA time zone")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as error:
        raise ValueError("That IANA time zone is unavailable on this host") from error


def local_time(value):
    if not isinstance(value, str) or len(value) != 16 or value[10] != "T":
        raise ValueError("Supply a local start as YYYY-MM-DDTHH:MM")
    try:
        date = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("Invalid local start") from error
    if date.tzinfo is not None:
        raise ValueError("Select the time zone separately from the local start")
    return date


def calendar_due(rule, cursor):
    candidate = local_time(rule["local_start"]) + timedelta(days=cursor * rule["interval_days"])
    selected = zone(rule["time_zone"])
    aware = candidate.replace(tzinfo=selected, fold=0)
    utc = aware.astimezone(timezone.utc)
    exists = utc.astimezone(selected).replace(tzinfo=None) == candidate
    return candidate.isoformat(timespec="minutes"), utc, exists


def normalize(rule):
    fields = {"local_start", "time_zone", "expires_at", "interval_days", "max_occurrences", "missed", "grace_seconds"}
    if not isinstance(rule, dict) or set(rule) != fields:
        raise ValueError("Supply local start, zone, interval, expiry, occurrence limit and missed-run policy")
    if (type(rule["interval_days"]) is not int or not 1 <= rule["interval_days"] <= 365 or
            type(rule["max_occurrences"]) is not int or not 1 <= rule["max_occurrences"] <= MAX_OCCURRENCES or
            type(rule["grace_seconds"]) is not int or not 60 <= rule["grace_seconds"] <= 3600 or
            rule["missed"] not in ("skip", "keep-latest")):
        raise ValueError("Invalid recurrence interval, occurrence limit, grace period or missed-run policy")
    try:
        _, starts, _ = calendar_due(rule, 0)
        calendar_due(rule, rule["max_occurrences"] - 1)
    except OverflowError as error:
        raise ValueError("The recurrence exceeds the supported calendar") from error
    expires = instant(rule["expires_at"])
    if expires <= starts:
        raise ValueError("Recurrence expiry must follow its first due time")
    return dict(rule, expires_at=utc_text(expires))


def existing(db, row):
    return db.execute("SELECT * FROM task_schedules WHERE project=? AND task=?", (row["project"], row["id"])).fetchone() \
        if journal.exists_table(db, "task_schedules") else None


def occurrence_blocker(item, document):
    return document.get("held_reason", document.get("blocker")) if item["state"] == "held" else None


def occurrence_view(item):
    document = json.loads(item["document"])
    blocker = occurrence_blocker(item, document)
    document.pop("held_reason", None)
    return dict(document, id=item["id"], state=item["state"], run=item["run"], blocker=blocker)


def view(db, row):
    configured = existing(db, row)
    if configured is None:
        return dict(task=row["id"], revision=row["revision"], schedule=None, occurrences=[])
    items = db.execute("SELECT * FROM task_occurrences WHERE schedule=? ORDER BY rowid DESC LIMIT ?",
                       (configured["id"], MAX_OCCURRENCES)).fetchall()
    return dict(task=row["id"], revision=row["revision"],
                schedule=dict(configured, document=json.loads(configured["document"])),
                occurrences=[occurrence_view(item) for item in reversed(items)])


def status(project, task):
    workspace, key = task_continuity.workspace_for(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        return view(db, tasks.read(db, key, task))


def configure(project, task, *, revision, rule, approval=None):
    rule = normalize(rule)
    if approval is not None:
        validate(HASH, approval, "schedule review digest")
    workspace, key = task_continuity.workspace_for(project)
    with journal.transaction(workspace) if approval is not None else journal.connection(workspace) as db:
        if approval is None:
            db.execute("BEGIN")
        row = tasks.read(db, key, task)
        task_continuity.observe_revision(row, revision)
        if row["state"] == "retired" or agents.read(db, key, row["agent_id"])["state"] != "active":
            raise Conflict("The task needs an active project owner before configuring recurrence")
        previous = existing(db, row)
        version = previous["version"] + 1 if previous else 1
        proposal = dict(task=task, project=key, task_revision=revision, owner=tasks.ownership(row),
                        schedule=previous["id"] if previous else None, version=version, rule=rule)
        checksum = digest(proposal)
        if approval is None:
            return dict(proposal, digest=checksum, applied=False)
        if approval != checksum:
            raise Conflict("The recurrence changed. Review the exact current proposal.")
        initialize(db)
        record = journal.encoded(dict(proposal, digest=checksum, reviewed_at=journal.timestamp()))
        if previous:
            db.execute("UPDATE task_schedules SET version=?,state='enabled',cursor=0,document=? "
                       "WHERE project=? AND task=?", (version, record, key, task))
            db.execute("UPDATE task_occurrences SET state='superseded' WHERE schedule=? AND state IN ('approval-needed','held','approved')",
                       (previous["id"],))
        else:
            db.execute("INSERT INTO task_schedules VALUES (?,?,?,?,'enabled',0,NULL,?)",
                       (key, task, journal.unique_id("schedule"), version, record))
        task_continuity.change_revision(db, row, "schedule-enabled", schedule_version=version, approval=checksum)
        return view(db, tasks.read(db, key, task))


def control(project, task, *, revision, operation):
    if operation not in CONTROLS:
        raise ValueError("Choose whether to pause, resume or cancel recurrence")
    with task_inbox.write(project, task) as (db, row, _):
        task_continuity.observe_revision(row, revision)
        configured = existing(db, row)
        if configured is None or configured["state"] == "cancelled":
            raise Conflict("There is no controllable recurrence for this task")
        if operation == "resume" and json.loads(configured["document"])["owner"] != tasks.ownership(row):
            raise Conflict("The task owner changed. Review a new recurrence revision.")
        state = {"pause": "paused", "resume": "enabled", "cancel": "cancelled"}[operation]
        db.execute("UPDATE task_schedules SET state=? WHERE project=? AND task=?", (state, row["project"], task))
        if state == "cancelled":
            db.execute("UPDATE task_occurrences SET state='cancelled' WHERE schedule=? AND state IN ('approval-needed','held','approved')",
                       (configured["id"],))
        task_continuity.change_revision(db, row, "schedule-" + operation, schedule=configured["id"])
        return view(db, tasks.read(db, row["project"], task))


def hold(db, row, configured):
    owner = json.loads(configured["document"])["owner"]
    if row["state"] != "active":
        return "The task is " + row["state"]
    if owner != tasks.ownership(row) or agents.read(db, row["project"], row["agent_id"])["state"] != "active":
        return "The recurrence needs review for the current active owner"
    return (tasks.unsettled(db, row) or task_continuity.wait_problem(db, row) or
            ("Saved steering still needs routing" if task_routing.unsettled(db, row) else None))


def refresh_pending(db, schedule, version, blocker):
    state = "held" if blocker else "approval-needed"
    pending = db.execute("SELECT id,state,document FROM task_occurrences WHERE schedule=? AND version=? "
                         "AND state IN ('held','approval-needed')", (schedule, version)).fetchall()
    for item in pending:
        document = json.loads(item["document"])
        if blocker and occurrence_blocker(item, document) != blocker:
            document["held_reason"] = blocker
            db.execute("UPDATE task_occurrences SET state=?,document=? WHERE id=?",
                       (state, journal.encoded(document), item["id"]))
        elif item["state"] != state:
            db.execute("UPDATE task_occurrences SET state=? WHERE id=?", (state, item["id"]))


def tick(project, task, *, clock=None):
    """Observe due occurrences without starting or granting any work."""
    wall = clock if clock is not None else local_now()
    if not isinstance(wall, datetime) or wall.utcoffset() is None:
        raise ValueError("The scheduler clock must provide an aware timestamp")
    wall = wall.astimezone(timezone.utc)
    with task_inbox.write(project, task) as (db, row, _):
        configured = existing(db, row)
        if configured is None or configured["state"] == "cancelled":
            return view(db, row)
        schedule, version = configured["id"], configured["version"]
        enabled = configured["state"] == "enabled"
        rule = json.loads(configured["document"])["rule"]
        observed = max(wall, instant(configured["seen_at"])) if configured["seen_at"] else wall
        expires = instant(rule["expires_at"])
        cursor, slots = configured["cursor"], []
        while enabled and cursor < rule["max_occurrences"]:
            local, due, exists = calendar_due(rule, cursor)
            if due > observed or due >= expires:
                break
            slots.append((cursor, local, due, exists))
            cursor += 1
        if slots:
            initialize(db)
        last_valid = next((due for _, _, due, exists in reversed(slots) if exists), None)
        blocker = hold(db, row, configured) if enabled and observed < expires else None
        for ordinal, local, due, exists in slots:
            due_text = utc_text(due)
            # A revision can replace pending work, but a spent slot keeps its original run and version.
            if db.execute("SELECT 1 FROM task_occurrences WHERE schedule=? AND due=? AND state='started'",
                          (schedule, due_text)).fetchone():
                continue
            future_work = observed < expires and exists and (
                observed - due <= timedelta(seconds=rule["grace_seconds"]) or
                rule["missed"] == "keep-latest" and due == last_valid)
            state = ("calendar-skip" if not exists else "missed" if not future_work else
                     "held" if blocker else "approval-needed")
            document = dict(schedule=schedule, version=version, task=task, ordinal=ordinal + 1,
                            local_due=local, utc_due=due_text, observed_at=utc_text(observed),
                            blocker=blocker if state == "held" else None)
            identifier = digest([schedule, version, document["utc_due"]])
            inserted = db.execute("INSERT INTO task_occurrences VALUES (?,?,?,?,?,NULL,?) ON CONFLICT(id) DO NOTHING",
                                  (identifier, schedule, version, due_text, state, journal.encoded(document)))
            if inserted.rowcount:
                tasks.event(db, row, "schedule-occurrence", occurrence=identifier, state=state, due=document["utc_due"])
        db.execute("UPDATE task_schedules SET cursor=?,seen_at=? WHERE id=?", (cursor, utc_text(observed), schedule))
        if observed >= expires:
            db.execute("UPDATE task_occurrences SET state='expired' WHERE schedule=? AND version=? "
                       "AND state IN ('held','approval-needed','approved')", (schedule, version))
        elif enabled:
            refresh_pending(db, schedule, version, blocker)
        return view(db, row)


def find(db, row, identifier):
    validate(HASH, identifier, "scheduled occurrence ID")
    configured = existing(db, row)
    if configured is None:
        raise Missing("No recurrence in this task")
    occurrence = db.execute("SELECT * FROM task_occurrences WHERE id=? AND schedule=?",
                            (identifier, configured["id"])).fetchone()
    if occurrence is None:
        raise Missing("No such occurrence in this task")
    return configured, occurrence


def current_problem(db, row, configured, occurrence):
    scheduled = json.loads(configured["document"])
    now = local_now()
    observed = max(now, instant(configured["seen_at"])) if configured["seen_at"] else now
    if (configured["state"] != "enabled" or occurrence["version"] != configured["version"] or
            instant(occurrence["due"]) > now or observed >= instant(scheduled["rule"]["expires_at"]) or
            occurrence["state"] not in ("approval-needed", "approved", "started")):
        return "The occurrence is paused, expired or no longer current"
    if row["state"] != "active" or scheduled["owner"] != tasks.ownership(row):
        return "The scheduled occurrence needs review for the current task owner"
    return None


def plan_binding(project, workspace, owner, occurrence):
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, journal.project_key(project, workspace), owner["id"])
        configured, item = find(db, row, occurrence)
        why = current_problem(db, row, configured, item) or hold(db, row, configured)
        if why:
            raise Conflict(why)
        return dict(id=occurrence, schedule=configured["id"], version=item["version"], due=item["due"])


def require_current(db, row, plan, run, *, approval=False):
    pin = plan.get("occurrence")
    if pin is None:
        return
    configured, item = find(db, row, pin["id"])
    problem = current_problem(db, row, configured, item)
    if problem:
        raise Conflict(problem)
    if pin != dict(id=item["id"], schedule=configured["id"], version=item["version"], due=item["due"]):
        raise Conflict("The exact scheduled occurrence changed")
    if item["run"] not in (None, run) or not approval and item["run"] != run:
        raise Conflict("This occurrence already belongs to a different run approval")
    if approval and item["run"] is None:
        db.execute("UPDATE task_occurrences SET run=?,state='approved' WHERE id=? AND run IS NULL", (run, item["id"]))


def started(db, plan, run):
    pin = plan.get("occurrence")
    if pin is not None:
        db.execute("UPDATE task_occurrences SET state='started' WHERE id=? AND run=? AND state='approved'",
                   (pin["id"], run))
