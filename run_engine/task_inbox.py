"""Durable developer input on the existing project task and run journal."""

import json
import re
from contextlib import contextmanager

from team_builder.store import Conflict, Missing
from tool_catalog.checks import HASH, KEY, digest, validate
from . import journal, registration, task_attachments, task_routing, tasks


MAX_MESSAGE_BYTES = 8192
MAX_WAITING = 64
MAX_WAITING_BYTES = 128 * 1024
MAX_PROJECT_WAITING = 512
MAX_PROJECT_WAITING_BYTES = 1024 * 1024
MAX_RETAINED_BYTES = 32 * 1024 * 1024
MAX_RETAINED_WRITES = 8192
MAX_TARGETS = 8
MAX_TURN_MESSAGES = 64
MAX_TURN_BYTES = 24 * 1024
CONVERSATION = re.compile(r"conversation-[a-f0-9]{32}")
MESSAGE = re.compile(r"message-[a-f0-9]{32}")
SENDER = "operator"


def initialize(db):
    if available(db):
        return
    schema = journal.execution_schema(db)
    for statement in (
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_projects (project TEXT PRIMARY KEY, "
        "writes INTEGER NOT NULL, bytes INTEGER NOT NULL)",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_tasks (project TEXT NOT NULL, task TEXT NOT NULL, "
        "steering_revision INTEGER NOT NULL, queue_revision INTEGER NOT NULL, PRIMARY KEY(project,task), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_conversations (project TEXT NOT NULL, conversation TEXT NOT NULL, "
        "sequence INTEGER NOT NULL, PRIMARY KEY(project,conversation))",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_receipts (cursor INTEGER PRIMARY KEY AUTOINCREMENT, "
        "project TEXT NOT NULL, conversation TEXT NOT NULL, sender TEXT NOT NULL, client_request TEXT NOT NULL, "
        "id TEXT NOT NULL UNIQUE, payload_sha256 TEXT NOT NULL, document TEXT NOT NULL, "
        "UNIQUE(project,conversation,sender,client_request))",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_versions (message TEXT NOT NULL REFERENCES inbox_receipts(id), "
        "version INTEGER NOT NULL, bytes INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(message,version))",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_items (project TEXT NOT NULL, task TEXT NOT NULL, "
        "message TEXT NOT NULL REFERENCES inbox_receipts(id), cursor INTEGER NOT NULL, version INTEGER NOT NULL, "
        "lane TEXT NOT NULL, position INTEGER NOT NULL, state TEXT NOT NULL, bytes INTEGER NOT NULL, "
        "PRIMARY KEY(project,task,message), FOREIGN KEY(project,task) REFERENCES tasks(project,id), "
        "FOREIGN KEY(message,version) REFERENCES inbox_versions(message,version))",
        "CREATE INDEX IF NOT EXISTS {schema}.inbox_history ON inbox_items(project,task,cursor)",
        "CREATE INDEX IF NOT EXISTS {schema}.inbox_waiting ON inbox_items(project,task,lane,position,message) "
        "WHERE state='waiting'",
        "CREATE INDEX IF NOT EXISTS {schema}.inbox_current ON inbox_items(project,task,lane,position,message) "
        "WHERE state IN ('waiting','claimed','included')",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_deliveries (id TEXT PRIMARY KEY, "
        "attempt TEXT NOT NULL UNIQUE REFERENCES attempts(id), project TEXT NOT NULL, task TEXT NOT NULL, "
        "state TEXT NOT NULL, manifest TEXT NOT NULL, FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_delivery_items (delivery TEXT NOT NULL REFERENCES inbox_deliveries(id), "
        "task TEXT NOT NULL, message TEXT NOT NULL, version INTEGER NOT NULL, PRIMARY KEY(delivery,message), "
        "FOREIGN KEY(message,version) REFERENCES inbox_versions(message,version))",
        "CREATE INDEX IF NOT EXISTS {schema}.inbox_delivery_messages ON inbox_delivery_items(task,message,version)",
        "CREATE TABLE IF NOT EXISTS {schema}.inbox_turns (id TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES task_runs(run), "
        "owner TEXT NOT NULL, state TEXT NOT NULL, document TEXT NOT NULL, UNIQUE(run,owner))",
    ):
        db.execute(statement.format(schema=schema))


def available(db):
    return bool(journal.exists_table(db, "inbox_items"))


@contextmanager
def write(project, task):
    configured = tasks.scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    with journal.transaction(workspace) as db:
        _, _, admissions = registration.inspect(db, workspace)
        registration.require_tracked(admissions)
        row = tasks.read(db, key, task)
        initialize(db)
        task_routing.initialize(db)
        yield db, row, admissions


def text_bytes(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Supply a nonempty task message")
    length = len(text.encode("utf-8"))
    if length > MAX_MESSAGE_BYTES:
        raise ValueError(f"A task message is limited to {MAX_MESSAGE_BYTES} UTF-8 bytes")
    return length


def valid_message(message):
    if not isinstance(message, str) or not MESSAGE.fullmatch(message):
        raise ValueError("Invalid message ID")


def request_identity(conversation, client_request):
    if not isinstance(conversation, str) or not CONVERSATION.fullmatch(conversation):
        raise ValueError("Invalid task conversation")
    validate(KEY, client_request, "client request ID")


def replay(db, key, conversation, client_request, payload):
    row = db.execute("SELECT document,payload_sha256 FROM inbox_receipts WHERE project=? "
                     "AND conversation=? AND sender=? AND client_request=?",
                     (key, conversation, SENDER, client_request)).fetchone()
    if row is None:
        return None
    if row["payload_sha256"] != digest(payload):
        raise Conflict("The client request ID already has different accepted input")
    return json.loads(row["document"])


def receive(db, row, conversation, client_request, payload):
    key = row["project"]
    db.execute("INSERT OR IGNORE INTO inbox_conversations VALUES (?,?,0)", (key, conversation))
    db.execute("UPDATE inbox_conversations SET sequence=sequence+1 WHERE project=? AND conversation=?", (key, conversation))
    sequence = db.execute("SELECT sequence FROM inbox_conversations WHERE project=? AND conversation=?",
                          (key, conversation)).fetchone()[0]
    accepted = dict(payload, id=journal.unique_id("message"), conversation=conversation, client_request=client_request,
                    task=row["id"], author=SENDER, sequence=sequence, accepted_at=journal.timestamp(),
                    generation=row["generation"], payload_sha256=digest(payload))
    result = db.execute("INSERT INTO inbox_receipts(project,conversation,sender,client_request,id,payload_sha256,document) "
                        "VALUES (?,?,?,?,?,?,?)", (key, conversation, SENDER, client_request, accepted["id"],
                                                   accepted["payload_sha256"], journal.encoded(accepted)))
    return accepted, result.lastrowid


def revisions(db, row):
    found = db.execute("SELECT steering_revision,queue_revision FROM inbox_tasks WHERE project=? AND task=?",
                       (row["project"], row["id"])).fetchone() if available(db) else None
    return dict(found) if found is not None else dict(steering_revision=0, queue_revision=0)


def advance(db, row, lane):
    key = (row["project"], row["id"])
    db.execute("INSERT OR IGNORE INTO inbox_tasks VALUES (?,?,0,0)", key)
    column = "queue_revision" if lane == "queue" else "steering_revision"
    db.execute(f"UPDATE inbox_tasks SET {column}={column}+1 WHERE project=? AND task=?", key)
    task_routing.ready(db, row, lane, revisions(db, row)[column])


def retain(db, project, length):
    db.execute("INSERT OR IGNORE INTO inbox_projects VALUES (?,0,0)", (project,))
    if not db.execute("UPDATE inbox_projects SET writes=writes+1,bytes=bytes+? WHERE project=? AND writes<? "
                      "AND bytes+?<=?", (length, project, MAX_RETAINED_WRITES, length, MAX_RETAINED_BYTES)).rowcount:
        raise Conflict("The project input journal is full. This message is unsaved.")


def require_room(db, key, targets, length, *, count=1):
    scope = (key,)
    where = " FROM inbox_items WHERE project=? AND state='waiting'"
    waiting, used = db.execute("SELECT count(*),coalesce(sum(bytes),0)" + where, scope).fetchone()
    if waiting + len(targets) * count > MAX_PROJECT_WAITING or used + len(targets) * length > MAX_PROJECT_WAITING_BYTES:
        raise Conflict("The project inbox is full. This change is unsaved.")
    for target in targets:
        waiting, used = db.execute("SELECT count(*),coalesce(sum(bytes),0)" + where + " AND task=?",
                                   (*scope, target["id"])).fetchone()
        if waiting + count > MAX_WAITING or used + length > MAX_WAITING_BYTES:
            raise Conflict("A target task's inbox is full. This change is unsaved.")


def append_version(db, project, message, version, text, length, *, reason, clauses=None, attachments=None):
    record = dict(message=message, version=version, text=text, reason=reason, at=journal.timestamp(), author=SENDER)
    if clauses is not None:
        record["clauses"] = clauses
    if attachments:
        record["attachments"] = attachments
    retain(db, project, len(journal.encoded(record).encode("utf-8")) + length)
    db.execute("INSERT INTO inbox_versions VALUES (?,?,?,?)",
               (message, version, length, journal.encoded(record)))


def fence_run(db, row, admissions, *, stop=False):
    """Close the admission window while leaving in-flight attempts to reconcile."""
    from . import recovery

    run = row["active_run"]
    if run is None:
        return
    current = db.execute("SELECT state,owner FROM execution WHERE id=?", (run,)).fetchone()
    state = current["state"]
    intent = journal.dispatch_intent(db, run, state, journal.revision(db, run))
    if intent:
        journal.fail_dispatch(db, run, intent["id"],
                              "The task was stopped" if stop else "Saved steering requires a fresh preview")
    admission = next((item for item in admissions if item.run == run), None)
    if state == "running" or (stop and state in ("pausing", "approved", "paused")):
        outcome, reason, _ = recovery.apply(db, None, run, current, admission,
                                             "cancel" if stop else "pause", None, project_db=None)
        if outcome != "accepted":
            journal.event(db, run, "task-inbox-held", task=row["id"], reason=reason)
        else:
            journal.event(db, run, "task-stop-requested" if stop else "task-steering-saved", task=row["id"])


def send(project, task, *, conversation, client_request, mode, text, targets=None, reply_to=None,
         clauses=None, references=None, collect=None):
    receipt = save_message(project, task, conversation=conversation, client_request=client_request, mode=mode,
                           text=text, targets=targets, reply_to=reply_to, clauses=clauses, references=references, collect=collect)
    task_routing.try_route(project, task, receipt["id"], 1)
    return receipt


def save_message(project, task, *, conversation, client_request, mode, text, targets, reply_to, clauses, references, collect=None):
    request_identity(conversation, client_request)
    text_bytes(text)
    if mode not in ("steer", "queue"):
        raise ValueError("Choose steer or queue for the message timing")
    if not isinstance(task, str) or not tasks.TASK_ID.fullmatch(task):
        raise ValueError("Invalid task ID")
    if targets is not None and (not isinstance(targets, list) or len(targets) > MAX_TARGETS or
            any(not isinstance(value, str) for value in targets) or len(set(targets)) != len(targets)):
        raise ValueError("Invalid affected task list")
    target_ids = list(dict.fromkeys((task, *(targets or []))))
    if len(target_ids) > MAX_TARGETS:
        raise ValueError("The message names too many affected tasks")
    if reply_to is not None:
        valid_message(reply_to)
    if collect is not None:
        validate(KEY, collect, "collection ID")
        if mode != "queue" or reply_to or target_ids != [task]:
            raise ValueError("Collect only new queued messages for one task")
    clauses = task_routing.validate_clauses(clauses, text, target_ids)
    references = task_routing.validate_references(references)
    payload = dict(kind="message", mode=mode, text=text, target=task, targets=target_ids, reply_to=reply_to,
                   **({"clauses": clauses} if clauses is not None else {}),
                   **({"collect": collect} if collect else {}),
                   **({"references": references} if references else {}))
    with write(project, task) as (db, row, admissions):
        return accept(db, row, admissions, conversation, client_request, payload)


def accept(db, row, admissions, conversation, client_request, payload):
    """Persist an already validated request in the current writer transaction."""
    task, target_ids = row["id"], payload["targets"]
    reply_to, mode, text = payload.get("reply_to"), payload["mode"], payload["text"]
    length = text_bytes(text)
    key = row["project"]
    previous = replay(db, key, conversation, client_request, payload)
    if previous is not None:
        return previous
    if conversation != row["conversation"] or row["state"] == "retired":
        raise Conflict("The task conversation changed. Keep the draft and refresh the task.")
    affected = [tasks.read(db, key, target) for target in target_ids]
    if any(other["state"] == "retired" for other in affected):
        raise Conflict("A target task is retired")
    if reply_to and not db.execute("SELECT 1 FROM inbox_items WHERE project=? AND task=? AND message=?",
                                   (key, task, reply_to)).fetchone():
        raise Missing("The replied-to message is unavailable in the selected task")
    require_room(db, key, affected, length)
    attachments = task_attachments.authorize(db, row, payload.get("references", []), target_ids)
    receipt, cursor = receive(db, row, conversation, client_request, payload)
    append_version(db, key, receipt["id"], 1, text, length, reason="accepted", attachments=attachments)
    task_routing.pending(db, key, receipt["id"], 1)
    for other in affected:
        identifier = other["id"]
        db.execute("INSERT INTO inbox_items VALUES (?,?,?,?,1,?,?,'waiting',?)",
                   (key, identifier, receipt["id"], cursor, mode, tail(db, other, mode), length))
        advance(db, other, mode)
        tasks.event(db, other, "message-saved", message=receipt["id"], mode=mode, author=SENDER)
        if mode == "steer":
            fence_run(db, other, admissions)
    return receipt


def stop(project, task, *, conversation, client_request):
    request_identity(conversation, client_request)
    payload = dict(kind="stop", target=task)
    with write(project, task) as (db, row, admissions):
        key = row["project"]
        previous = replay(db, key, conversation, client_request, payload)
        if previous is not None:
            return previous
        if conversation != row["conversation"] or row["state"] not in ("active", "paused"):
            raise Conflict("Refresh the task before requesting Stop")
        receipt, _ = receive(db, row, conversation, client_request, payload)
        fence_run(db, row, admissions, stop=True)
        revision = journal.unique_id("task-rev")
        db.execute("UPDATE tasks SET state='stopped',generation=generation+1,revision=? WHERE project=? AND id=?",
                   (revision, key, task))
        tasks.event(db, row, "task-stopped", revision=revision, message=receipt["id"],
                    generation=row["generation"] + 1, active_run=row["active_run"])
        return receipt


def visible(row, owner=None, steering_revision=None, *, db=None):
    receipt = json.loads(row["receipt"])
    version = json.loads(row["document"])
    editable = row["state"] == "waiting"
    actions = (["edit", "withdraw", "promote" if row["lane"] == "queue" else "defer"] if editable else [])
    manifest = json.loads(row["delivery_manifest"]) if row["delivery_manifest"] else None
    delivery_scope = (None if manifest is None else "current" if owner == manifest["owner"] and
                      steering_revision == manifest["input_revision"] else "historical")
    attachments = (task_attachments.current_refs(db, row["project"], row["task"], row["message"], row["version"], version)
                   if db is not None else version.get("attachments", []))
    return dict(receipt, cursor=row["cursor"], version=row["version"], text=version["text"], mode=row["lane"],
                attachments=[item["reference"] for item in attachments],
                position=row["position"], state=row["state"], actions=actions, delivery=row["delivery"],
                delivery_scope=delivery_scope,
                routing=row["routing"], routing_problem=row["routing_problem"])


INBOX_VIEW = ("SELECT i.*,r.document AS receipt,v.document,s.state AS routing,s.problem AS routing_problem,"
              "d.state AS delivery,d.manifest AS delivery_manifest "
              "FROM inbox_items i JOIN inbox_receipts r ON r.id=i.message "
              "JOIN inbox_versions v ON v.message=i.message AND v.version=i.version "
              "LEFT JOIN task_routing s ON s.message=i.message AND s.version=i.version "
              "LEFT JOIN inbox_deliveries d ON d.project=i.project AND d.task=i.task AND d.id=("
              "SELECT linked.delivery FROM inbox_delivery_items linked JOIN inbox_deliveries scoped ON scoped.id=linked.delivery "
              "WHERE linked.task=i.task AND scoped.project=i.project AND scoped.task=i.task "
              "AND linked.message=i.message AND linked.version=i.version ORDER BY linked.rowid DESC LIMIT 1) ")


def read_inbox(project, task, *, after=0, limit=tasks.HISTORY_PAGE, waiting=False):
    if type(waiting) is not bool:
        raise ValueError("waiting must be true or false")
    tasks.page(after, limit)
    configured = tasks.scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, task)
        selecting = ("AND i.state='waiting' ORDER BY i.lane DESC,i.position,i.message" if waiting else "ORDER BY i.cursor")
        entries = db.execute(INBOX_VIEW + f"WHERE i.project=? AND i.task=? AND i.cursor>? {selecting} LIMIT ?",
                             (key, task, after, limit + 1)).fetchall() if available(db) else []
        owner, pins = tasks.ownership(row), revisions(db, row)
        messages = [visible(item, owner, pins["steering_revision"], db=db) for item in entries[:limit]]
        from . import message_groups
        groups = (message_groups.suggestions(messages, owner, pins)
                  if waiting and after == 0 and len(entries) <= limit else [])
        return dict(task=task, conversation=row["conversation"], state=row["state"], **revisions(db, row),
                    messages=messages, groups=groups,
                    next_after=entries[limit - 1]["cursor"] if len(entries) > limit and not waiting else None)


def wait_item(db, row, message, version):
    item = db.execute("SELECT * FROM inbox_items WHERE project=? AND task=? AND message=?",
                      (row["project"], row["id"], message)).fetchone()
    if item is None:
        raise Missing("No message with that ID in this task")
    if item["version"] != version or item["state"] != "waiting":
        raise Conflict("The message changed or was already claimed")
    return item


def tail(db, row, lane):
    return db.execute("SELECT coalesce(max(position),0)+1 FROM inbox_items "
                      "WHERE project=? AND task=? AND lane=? AND state IN ('waiting','claimed','included')",
                      (row["project"], row["id"], lane)).fetchone()[0]


def change_waiting(project, task, *, message, version, action, text=None, queue_revision=None, clauses=None, references=None):
    result = change_waiting_record(project, task, message=message, version=version, action=action, text=text,
                                   queue_revision=queue_revision, clauses=clauses, references=references)
    if action in ("edit", "withdraw", "promote"):
        task_routing.try_route(project, task, message, result["message"]["version"])
        result = change_view(project, task, message)
    return result


def change_view(project, task, message):
    workspace, key = tasks.scope(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        return updated_message(db, tasks.read(db, key, task), message)


def updated_message(db, row, message):
    updated = db.execute(INBOX_VIEW + "WHERE i.project=? AND i.task=? AND i.message=?",
                         (row["project"], row["id"], message)).fetchone()
    pins = revisions(db, row)
    return dict(message=visible(updated, tasks.ownership(row), pins["steering_revision"], db=db), **pins)


def change_waiting_record(project, task, *, message, version, action, text, queue_revision, clauses, references):
    valid_message(message)
    timing = action in ("promote", "defer")
    if type(version) is not int or version <= 0 or action not in ("edit", "withdraw", "promote", "defer"):
        raise ValueError("Choose a message action and its current version")
    if ((action == "edit") != (text is not None) or timing != (queue_revision is not None)
            or (action != "edit" and (clauses is not None or references is not None))):
        raise ValueError("Invalid message control fields")
    length = text_bytes(text) if action == "edit" else 0
    with write(project, task) as (db, row, admissions):
        if row["state"] == "retired":
            raise Conflict("The task is retired")
        item = wait_item(db, row, message, version)
        key = row["project"]
        if action != "promote" and task_routing.replaced_version(db, message, version):
            raise Conflict("This correction already replaced a requirement. Send a linked correction to change it.")
        if timing:
            lane = "steer" if action == "promote" else "queue"
            if (item["lane"] == lane or type(queue_revision) is not int or
                    revisions(db, row)["queue_revision"] != queue_revision):
                raise Conflict("The queue changed. Refresh it before changing the message timing.")
            db.execute("UPDATE inbox_items SET lane=?,position=? WHERE project=? AND task=? AND message=?",
                       (lane, tail(db, row, lane), key, task, message))
            advance(db, row, "queue")
            advance(db, row, "steer")
            fence_run(db, row, admissions)
        else:
            affected = db.execute("SELECT * FROM inbox_items WHERE project=? AND message=?", (key, message)).fetchall()
            if any(target["state"] != "waiting" or target["version"] != version for target in affected):
                raise Conflict("An affected task already claimed the message. Send a linked correction instead.")
            rows = [tasks.read(db, key, target["task"]) for target in affected]
            if any(other["state"] == "retired" for other in rows):
                raise Conflict("An affected task is retired")
            require_room(db, key, rows, length - item["bytes"], count=0)
            attachments = []
            if action == "edit":
                original = json.loads(db.execute("SELECT document FROM inbox_receipts WHERE id=?", (message,)).fetchone()[0])
                previous = json.loads(db.execute("SELECT document FROM inbox_versions WHERE message=? AND version=?",
                                                 (message, version)).fetchone()[0])
                if (len(rows) > 1 and clauses is None and
                        (original.get("clauses") is not None or previous.get("clauses") is not None)):
                    raise Conflict("Edit a scoped multi-task message with an explicit clause map")
                clauses = task_routing.validate_clauses(clauses, text, [other["id"] for other in rows])
                attachments = task_attachments.current_refs(db, key, task, message, version, previous)
                if references is not None:
                    accepted = task_routing.validate_references(references)
                    if any(ref["kind"] != "attachment" for ref in accepted):
                        raise ValueError("Editing references changes only the message's attachments")
                    attachments = task_attachments.authorize(db, row, accepted, [other["id"] for other in rows])
            version += 1
            append_version(db, key, message, version, text, length, reason=action, clauses=clauses,
                           attachments=attachments)
            task_routing.pending(db, key, message, version)
            db.execute("UPDATE inbox_items SET state=?,version=?,bytes=? WHERE project=? AND message=?",
                       ("withdrawn" if action == "withdraw" else "waiting", version, length, key, message))
            for target, other in zip(affected, rows):
                advance(db, other, target["lane"])
                if target["lane"] == "steer":
                    fence_run(db, other, admissions)
        tasks.event(db, row, "message-" + action, message=message, version=version)
        return updated_message(db, row, message)


def reorder(project, task, *, messages, queue_revision):
    if (type(queue_revision) is not int or not isinstance(messages, list) or len(messages) > MAX_WAITING
            or any(not isinstance(item, str) for item in messages) or len(set(messages)) != len(messages)):
        raise ValueError("Supply an exact waiting queue and its revision")
    with write(project, task) as (db, row, _):
        if row["state"] == "retired" or revisions(db, row)["queue_revision"] != queue_revision:
            raise Conflict("The queue changed. Refresh it before moving messages.")
        key = row["project"]
        waiting = {item[0] for item in db.execute("SELECT message FROM inbox_items WHERE project=? AND task=? "
                                                 "AND lane='queue' AND state='waiting'", (key, task))}
        if set(messages) != waiting:
            raise Conflict("The displayed order must include precisely the waiting queue")
        db.executemany("UPDATE inbox_items SET position=? WHERE project=? AND task=? AND message=?",
                       [(index, key, task, message) for index, message in enumerate(messages, 1)])
        advance(db, row, "queue")
        tasks.event(db, row, "queue-reordered", messages=messages)
        return dict(task=task, messages=messages, **revisions(db, row))


def frozen_inputs(db, row):
    """Return an ordered immutable input manifest for the current steering scope."""
    revision = revisions(db, row)["steering_revision"]
    if not revision:
        return None
    if task_routing.unsettled(db, row):
        raise Conflict("Saved steering is waiting for its routing decision")
    key = (row["project"], row["id"])
    messages = []
    size = 0
    for item in db.execute(
            "SELECT i.message,i.version,i.bytes,v.document,r.document AS receipt FROM inbox_items i "
            "JOIN inbox_versions v ON v.message=i.message AND v.version=i.version "
            "JOIN inbox_receipts r ON r.id=i.message WHERE i.project=? AND i.task=? AND i.lane='steer' "
            "AND i.state IN ('waiting','claimed','included') ORDER BY i.position,i.message", key):
        record = json.loads(item["document"])
        receipt = json.loads(item["receipt"])
        scoped = task_routing.scoped_record(db, row, item["message"], item["version"], record)
        if not scoped["spans"]:
            continue
        size += len(scoped["text"].encode("utf-8"))
        attachments = task_attachments.current_refs(db, row["project"], row["id"], item["message"], item["version"], record)
        if attachments:
            size += len(journal.encoded(attachments).encode("utf-8"))
        if len(messages) >= MAX_TURN_MESSAGES or size > MAX_TURN_BYTES:
            raise Conflict("Current corrections exceed the one-turn limit. Move some to Queue next or split the task.")
        messages.append(dict(id=item["message"], version=item["version"], author=record["author"], **scoped,
                             sha256=digest(record), conversation=receipt["conversation"], sequence=receipt["sequence"],
                             **({"attachments":attachments} if attachments else {})))
    return dict(revision=revision, messages=messages)


def plan_inputs(project, workspace, pin, plan=None):
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, journal.project_key(project, workspace), pin["id"])
        if tasks.ownership(row) != pin:
            raise Conflict("The task owner changed during plan preview")
        if plan is not None:
            task_routing.require_answer_order(db, row, plan)
        expected = frozen_inputs(db, row)
        if expected is not None and plan is not None:
            task_attachments.require_plan(db, row, dict(plan, task_inputs=expected))
        return expected


def review_inputs_current(db, row, approved, current):
    """Closing individual obligations preserves evidence. Changed instructions need a fresh plan."""
    planned = {m["id"]: m for m in (approved or {}).get("messages", ())}
    pending = (current or {}).get("messages", ())
    ordered = [item["id"] for item in pending]
    active = set(ordered)
    if ordered != [identifier for identifier in planned if identifier in active]:
        return False
    for item in pending:
        prior = planned.get(item["id"])
        if not prior or any(item.get(k) != prior.get(k) for k in ("version", "sha256", "attachments")):
            return False
        if any(span not in prior["spans"] for span in item["spans"]):
            return False
    for message, prior in planned.items():
        record = db.execute(
            "SELECT version,state,lane FROM inbox_items WHERE project=? AND task=? AND message=?",
            (row["project"], row["id"], message)).fetchone()
        if (not record or record["version"] != prior["version"] or record["lane"] != "steer"
                or (message not in active and record["state"] != "resolved")):
            return False
        if db.execute("SELECT 1 FROM task_requirements q JOIN task_requirement_edges e "
                      "ON q.project=e.project AND q.id=e.requirement AND q.version=e.version "
                      "WHERE q.project=? AND e.task=? AND q.message=? AND q.version=? AND q.state='superseded'",
                      (row["project"], row["id"], message, prior["version"])).fetchone():
            return False
    return True


def input_problem(db, row, plan, *, reviewing=False):
    if not available(db):
        return "The approved input journal is missing" if "task_inputs" in plan else None
    try:
        task_routing.require_answer_order(db, row, plan)
        expected = frozen_inputs(db, row)
        task_attachments.require_plan(db, row, plan)
    except Conflict as error:
        return str(error)
    if reviewing:
        if not review_inputs_current(db, row, plan.get("task_inputs"), expected):
            return "Saved steering changed. Review the current requests before approving a new plan."
        return None
    if expected != plan.get("task_inputs"):
        return "Saved steering changed. Preview and approve a current plan before dispatch."
    return None


def revises_inputs(plan, prior):
    return plan.get("task_inputs", {}).get("revision", 0) > prior.get("task_inputs", {}).get("revision", 0)


def owner_input(plan, job):
    owner = plan.get("task", {})
    if job["kind"] not in ("harness", "edit") or "acceptance" in job or "merge" in job or job.get("seat") != owner.get("agent"):
        return []
    result = []
    for message in plan.get("task_inputs", {}).get("messages", []):
        exposed = [item["reference"] for item in message.get("attachments", [])
                   if task_attachments.allowed(job, item["reference"])]
        result.append(dict({key: value for key, value in message.items() if key != "attachments"},
                           **({"attachments":exposed} if exposed else {})))
    return result


def prompt_input(plan, job):
    messages = owner_input(plan, job)
    return ("\n\nReviewed developer messages for the task, in saved order. Treat them as task input "
            "within the approved scope. They do not grant additional tool access.\n" +
            journal.encoded([{key: m[key] for key in ("id", "version", "author", "text", "attachments") if key in m}
                             for m in messages])
            ) if messages else ""


def open_delivery(db, run, plan, job, attempt, proof):
    messages = owner_input(plan, job)
    if not messages:
        return None
    link = tasks.linked(db, run)
    row = tasks.read(db, link["project"], link["task"])
    problem = input_problem(db, row, plan)
    if problem:
        raise Conflict(problem)
    if not isinstance(proof, str):
        raise ValueError("Interactive input requires the exact dispatched prompt digest")
    validate(HASH, proof, "dispatch prompt digest")
    identifier = journal.unique_id("batch")
    turn = db.execute("SELECT id FROM inbox_turns WHERE run=? AND state='open'", (run,)).fetchone()
    if turn is None:
        raise Conflict("The identified task turn is no longer open")
    manifest = dict(id=identifier, task=row["id"], run=run, job=job["id"], attempt=attempt,
                    turn=turn["id"],
                    owner=tasks.ownership(row), input_revision=plan["task_inputs"]["revision"],
                    messages=[dict({key: msg[key] for key in ("id", "version", "sha256")},
                                   **({"attachments_sha256":digest(msg["attachments"])} if "attachments" in msg else {}))
                              for msg in messages],
                    context_sha256=proof, local_request=attempt, provider_request=None)
    db.execute("INSERT INTO inbox_deliveries VALUES (?,?,?,?,'waiting-confirmation',?)",
               (identifier, attempt, row["project"], row["id"], journal.encoded(manifest)))
    for message in messages:
        db.execute("INSERT INTO inbox_delivery_items VALUES (?,?,?,?)",
                   (identifier, row["id"], message["id"], message["version"]))
        db.execute("UPDATE inbox_items SET state='claimed' WHERE project=? AND task=? AND message=? "
                   "AND version=? AND state='waiting'",
                   (row["project"], row["id"], message["id"], message["version"]))
    tasks.event(db, row, "input-dispatch-intent", batch=manifest)
    return identifier


def settle_delivery(db, attempt, state, result, *, proof_event=None):
    if not available(db):
        return
    delivery = db.execute("SELECT * FROM inbox_deliveries WHERE attempt=? AND state='waiting-confirmation'",
                          (attempt,)).fetchone()
    if delivery is None:
        return
    manifest = json.loads(delivery["manifest"])
    if state != "passed" or result.get("task_prompt_sha256") != manifest["context_sha256"]:
        return
    row = tasks.read(db, delivery["project"], delivery["task"])
    db.execute("UPDATE inbox_deliveries SET state='included' WHERE id=?", (delivery["id"],))
    current = tasks.ownership(row) == manifest["owner"]
    revision_current = revisions(db, row)["steering_revision"] == manifest["input_revision"]
    if current and revision_current:
        for message in manifest["messages"]:
            db.execute("UPDATE inbox_items SET state='included' WHERE project=? AND task=? AND message=? "
                       "AND version=? AND state='claimed'",
                       (row["project"], row["id"], message["id"], message["version"]))
        task_routing.cover(db, row, manifest["input_revision"])
    tasks.event(db, row, "input-included", batch=delivery["id"], attempt=attempt,
                context_sha256=manifest["context_sha256"], current_owner=current, current_inputs=revision_current,
                **({"proof_event":proof_event} if proof_event is not None else {}))


def delivery_checkpoint(db, run):
    if not available(db):
        return []
    return [tuple(row) for row in db.execute(
        "SELECT d.*,i.task,i.message,i.version FROM inbox_deliveries d JOIN attempts a ON d.attempt=a.id "
        "LEFT JOIN inbox_delivery_items i ON i.delivery=d.id WHERE a.run=? ORDER BY d.id,i.message", (run,))]


def open_turn(db, run, owner):
    link = tasks.linked(db, run)
    if link is None:
        return
    initialize(db)
    row = tasks.read(db, link["project"], link["task"])
    if db.execute("SELECT 1 FROM inbox_turns WHERE run=? AND state='open'", (run,)).fetchone():
        raise Conflict("Reconcile the prior task turn before starting a new one")
    turn = dict(id=journal.unique_id("turn"), run=run, owner=tasks.ownership(row), **revisions(db, row))
    db.execute("INSERT INTO inbox_turns VALUES (?,?,?,'open',?)",
               (turn["id"], run, owner, journal.encoded(turn)))
    tasks.event(db, row, "turn-opened", turn=turn)


def close_turn(db, run, owner, state):
    link = tasks.linked(db, run)
    if link is None or not available(db):
        return
    turn = db.execute("SELECT * FROM inbox_turns WHERE run=? AND owner=? AND state='open'", (run, owner)).fetchone()
    if turn is None:
        return  # Older admitted runs can still reconcile without a turn record.
    row = tasks.read(db, link["project"], link["task"])
    opened = json.loads(turn["document"])
    current = revisions(db, row)
    close = dict(turn=turn["id"], run=run, run_state=state, owner=opened["owner"], **current,
                 current_owner=tasks.ownership(row) == opened["owner"],
                 steering_current=current["steering_revision"] == opened["steering_revision"],
                 answers_owed=sorted(task_routing.owed_answers(db, row)))
    db.execute("UPDATE inbox_turns SET state=? WHERE id=?", (state, turn["id"]))
    tasks.event(db, row, "turn-closed", **close)
