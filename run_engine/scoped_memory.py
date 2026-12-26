"""Versioned operator notes for the account, project, folder and conversation."""

import re
from contextlib import contextmanager, nullcontext
from itertools import islice
from pathlib import Path

from team_builder.model import string
from team_builder.store import Conflict, Missing
from tool_catalog.checks import HASH, digest, validate

from . import journal, registration, source, task_inbox, tasks


SCOPES = ("general", "project", "folder", "session")
NOTE = re.compile(r"scoped-note-[a-f0-9]{32}")
MAX_NOTES = 256
MAX_BODY_BYTES = 8192
MAX_VERSION = (1 << 63) - 1
FIELDS = ("id", "version", "scope", "folder", "hash", "body", "author", "created")
REFERENCES = set(FIELDS[:5])
LATEST = (" AND NOT EXISTS (SELECT 1 FROM {schema}.scoped_notes newer "
          "WHERE newer.id=n.id AND newer.version>n.version)")


def _account_attached(db):
    if journal.execution_schema(db) != "execution_log":
        return False
    main = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
    return bool(main) and Path(main).resolve() == registration.registry_path().resolve()


@contextmanager
def _account(db):
    if _account_attached(db):
        yield db
    else:
        with registration.connection(write=False) as account:
            if account is not None:
                account.execute("BEGIN")
            yield account


def _initialize(db, schema):
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.scoped_notes ("
               "id TEXT NOT NULL,version INTEGER NOT NULL,scope TEXT NOT NULL,folder TEXT,hash TEXT NOT NULL,"
               "body TEXT,author TEXT NOT NULL,created TEXT NOT NULL,project TEXT,task TEXT,conversation TEXT,agent TEXT,"
               "PRIMARY KEY (id,version))")
    db.execute(f"CREATE INDEX IF NOT EXISTS {schema}.scoped_notes_audience "
               "ON scoped_notes(project,scope,task,conversation,agent)")
    db.execute(f"CREATE INDEX IF NOT EXISTS {schema}.scoped_notes_digest ON scoped_notes(scope,project,folder,hash)")


def _scope(scope, folder, *, saved=False):
    if scope not in SCOPES:
        raise ValueError("Choose general, project, folder or session memory")
    if scope == "folder":
        if folder is not None or not saved:
            source.safe_path(folder)
    elif folder is not None:
        raise ValueError("A folder applies only to folder memory")


def _body(text):
    text = string(text, "operator note", required=True, limit=4000)
    if len(journal.encoded(text).encode("utf-8")) > MAX_BODY_BYTES:
        raise ValueError("An operator note must fit in 8192 encoded bytes")
    return text


def _audience(project, owner, *, scope=None):
    if scope == "general":
        return ("n.scope='general' AND n.project IS NULL AND n.folder IS NULL "
                "AND n.task IS NULL AND n.conversation IS NULL AND n.agent IS NULL", ())
    project_only = "n.scope IN ('project','folder') AND n.task IS NULL AND n.conversation IS NULL AND n.agent IS NULL"
    if owner is None or scope in ("project", "folder"):
        return "n.project=? AND " + project_only, (project,)
    session = "n.scope='session' AND n.task=? AND n.conversation=? AND n.agent=?"
    key = (project, owner["id"], owner["conversation"], owner["agent_id"])
    return "n.project=? AND (" + (session if scope == "session" else "(" + project_only + ") OR " + session) + ")", key


def _item(row):
    item = dict(zip(FIELDS, row))
    _scope(item["scope"], item["folder"])
    if (not NOTE.fullmatch(item["id"]) or type(item["version"]) is not int or not 1 <= item["version"] <= MAX_VERSION or
            _body(item["body"]) != item["body"] or digest(item["body"]) != item["hash"]):
        raise Conflict("Scoped memory evidence changed")
    return item


def _rows(db, schema, audience, args, *, latest=True, limit=MAX_NOTES + 1):
    if db is None or not db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='scoped_notes'").fetchone():
        return []
    fields = ",".join("n." + key for key in FIELDS)
    recent = LATEST.format(schema=schema) if latest else ""
    return [_item(row) for row in db.execute(
        f"SELECT {fields} FROM {schema}.scoped_notes n WHERE n.body IS NOT NULL AND ({audience})" + recent +
        " ORDER BY n.created DESC,n.id LIMIT ?", (*args, limit))]


def has_session(db, row):
    """An implicit first plan only acquires its conversation during approval."""
    audience, args = _audience(row["project"], tasks.ownership(row), scope="session")
    return bool(_rows(db, journal.execution_schema(db), audience, args, limit=1))


def entries(db, project_key, owner=None):
    """Return applicable current notes. The caller decides which folders to disclose."""
    schema = journal.execution_schema(db)
    result = _rows(db, schema, *_audience(project_key, None))
    if owner is not None:
        result += _rows(db, schema, *_audience(project_key, owner, scope="session"))
    with _account(db) as account:
        result += _rows(account, "main", *_audience(project_key, None, scope="general"))
    without_session = sum(item["scope"] in ("project", "folder") for item in result)
    if (without_session > MAX_NOTES or sum(item["scope"] == "session" for item in result) > MAX_NOTES or
            sum(item["scope"] == "general" for item in result) > MAX_NOTES):
        raise Conflict("Scoped memory exceeds its storage limit")
    indexed = {item["id"]: item for item in result}
    if len(indexed) != len(result):
        raise Conflict("Scoped memory contains conflicting note identities")
    return indexed


def _reference(ref):
    if (not isinstance(ref, dict) or set(ref) != REFERENCES or not isinstance(ref["id"], str) or
            not NOTE.fullmatch(ref["id"]) or type(ref["version"]) is not int or not 1 <= ref["version"] <= MAX_VERSION):
        raise ValueError("Supply the exact scoped note reference")
    _scope(ref["scope"], ref["folder"])
    validate(HASH, ref["hash"], "note hash")


def _resolve(db, account, project, owner, ref, historical):
    scope = ref["scope"]
    if scope == "session" and owner is None:
        return None
    schema = "main" if scope == "general" else journal.execution_schema(db)
    store = account if scope == "general" else db
    audience, args = _audience(project, owner, scope=scope)
    rows = _rows(store, schema, audience + " AND n.id=? AND n.version=? AND n.scope=?",
                 (*args, ref["id"], ref["version"], scope), latest=not historical, limit=1)
    if rows and all(rows[0][key] == ref[key] for key in REFERENCES):
        return rows[0]
    return None


def resolve(db, project_key, owner, ref, *, historical=False):
    _reference(ref)
    with (_account(db) if ref["scope"] == "general" else nullcontext(None)) as account:
        return _resolve(db, account, project_key, owner, ref, historical)


def resolve_many(db, project_key, owner, refs, *, historical=False):
    maximum = 3 * MAX_NOTES  # Account, project/folder and session audiences.
    refs = list(islice(refs, maximum + 1))
    if len(refs) > maximum:
        raise ValueError("Too many scoped note references")
    for ref in refs:
        _reference(ref)
    with (_account(db) if any(ref["scope"] == "general" for ref in refs) else nullcontext(None)) as account:
        resolved = [_resolve(db, account, project_key, owner, ref, historical) for ref in refs]
    if any(item is None for item in resolved):
        raise Conflict("A saved memory changed or was forgotten. Preview the plan again.")
    return resolved


def inspect(project, task, *, scope="auto", query="", after=0, limit=20):
    if scope != "auto":
        raise ValueError("Choose auto to list applicable scoped memory")
    tasks.page(after, limit)
    query = string(query, "memory query", limit=400).casefold()
    configured = tasks.scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, task)
        owner = tasks.ownership(row)
        records = [item for item in entries(db, key, owner).values() if query in item["body"].casefold()]
    records.sort(key=lambda item: (item["created"], item["id"]), reverse=True)
    end = after + limit
    return dict(task=task, revision=row["revision"], owner=owner, notes=records[after:end], total=len(records),
                next_after=end if end < len(records) else None)


def change_note(project, task, revision, *, scope, folder=None, note=None, version=None, text=None, forget=False):
    _scope(scope, folder, saved=note is not None)
    if type(forget) is not bool or forget and (text is not None or note is None):
        raise ValueError("Choose the current note to forget or provide replacement text")
    if note is not None and (not isinstance(note, str) or not NOTE.fullmatch(note) or type(version) is not int or
                             not 1 <= version < MAX_VERSION):
        raise ValueError("Use the exact current note ID and version")
    if note is None and version is not None:
        raise ValueError("Supply a note ID with its version")
    if not forget:
        text = _body(text)
    with task_inbox.write(project, task) as (db, row, _):
        if row["revision"] != revision or row["state"] == "retired":
            raise Conflict("The task changed. Refresh before editing memory")
        if not _account_attached(db):
            raise ValueError("Scoped memory requires the account and workspace writer")
        schema = "main" if scope == "general" else journal.execution_schema(db)
        _initialize(db, schema)
        key, owner = row["project"], tasks.ownership(row)
        audience, args = _audience(key, owner, scope=scope)
        checksum = digest(text)
        if note is None:
            same = _rows(db, schema, audience + " AND n.scope=? AND n.folder IS ? AND n.hash=?",
                         (*args, scope, folder, checksum), limit=1)
            if same and same[0]["body"] == text:
                return dict(same[0], changed=False)
            count = db.execute(f"SELECT count(*) FROM {schema}.scoped_notes n WHERE n.body IS NOT NULL AND ({audience})" +
                               LATEST.format(schema=schema), args).fetchone()[0]
            if count >= MAX_NOTES:
                raise Conflict("Forget an unused note before saving another")
            note, version = journal.unique_id("scoped-note"), 0
        else:
            current = _rows(db, schema, audience + " AND n.id=?", (*args, note), limit=1)
            if not current or current[0]["version"] != version or current[0]["scope"] != scope:
                raise Conflict("The note or its scope changed. Refresh before editing")
            if folder is not None and folder != current[0]["folder"]:
                raise Conflict("The note folder cannot change")
            folder = current[0]["folder"]
            if not forget and current[0]["body"] == text:
                return dict(current[0], changed=False)
            if forget:
                db.execute(f"UPDATE {schema}.scoped_notes SET body=NULL WHERE id=?", (note,))
        item = dict(id=note, version=version + 1, scope=scope, folder=folder, hash=checksum, body=text,
                    author="operator", created=journal.timestamp())
        session = (row["id"], row["conversation"], row["agent_id"]) if scope == "session" else (None, None, None)
        db.execute(f"INSERT INTO {schema}.scoped_notes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (*[item[field] for field in FIELDS], None if scope == "general" else key, *session))
        tasks.event(db, row, "scoped-note-forgotten" if forget else "scoped-note-saved", note=note,
                    version=item["version"], scope=scope, sha256=item["hash"])
        return dict(item, changed=True)
