"""Explicit, literal Markdown exchange for selected project notes."""

import json
import re

from team_builder.store import Conflict
from tool_catalog.checks import HASH, digest, validate
from . import agents, journal, registration, task_context, task_continuity, task_inbox, tasks


MAX_NOTES = 8
MAX_MARKDOWN_BYTES = 24 * 1024
MAX_PROPOSALS = 128
TITLE = "# Apollo project notes"
NOTE_LINK = re.compile(r"- \[Note ([1-8])\]\(#note-\1\)")
SOURCE_NOTE = re.compile(r"Source note `(note-[a-f0-9]{32})` version `([1-9][0-9]{0,7})`")
CHECKSUM = re.compile(r"(Original|Content) SHA-256 `([a-f0-9]{64})`")


def authorized(db, key, task, revision=None):
    row = tasks.read(db, key, task)
    if revision is not None:
        task_continuity.observe_revision(row, revision)
    if row["state"] == "retired" or agents.read(db, key, row["agent_id"])["state"] != "active":
        raise Conflict("Choose a task with its current active project owner")
    return row


def selected_notes(db, row, selected):
    if (not isinstance(selected, list) or not 1 <= len(selected) <= MAX_NOTES or
            any(not isinstance(item, dict) or set(item) != {"id", "version"}
                or not isinstance(item["id"], str) or type(item["version"]) is not int for item in selected)):
        raise ValueError("Choose one to eight exact note IDs and versions")
    entries = task_context.notes(db, row)
    ids = [item["id"] for item in selected]
    if len(set(ids)) != len(ids):
        raise ValueError("Select each note once")
    result = []
    for item in selected:
        found = entries.get(item["id"])
        if found is None or item["version"] != found["version"]:
            raise Conflict("A selected note changed or is outside the current owner scope")
        result.append(found)
    return result


def portable_body(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def checked_document(markdown):
    if (not isinstance(markdown, str) or not markdown or "\x00" in markdown or
            len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES):
        raise ValueError("Supply a Markdown note bundle of at most 24 KiB")
    return portable_body(markdown)


def render(task, notes):
    lines = [TITLE, "", "Format 1", f"Source task `{task}`", ""]
    lines.extend(f"- [Note {index}](#note-{index})" for index in range(1, len(notes) + 1))
    for index, note in enumerate(notes, 1):
        body = portable_body(note["body"])
        lines.extend(("", f"## Note {index}", "",
                      f"Source note `{note['id']}` version `{note['version']}`",
                      f"Original SHA-256 `{note['hash']}`", f"Content SHA-256 `{digest(body)}`", ""))
        # Indented Markdown blocks render user text literally, including HTML and links.
        lines.extend("    " + line for line in body.split("\n"))
    return checked_document("\n".join(lines) + "\n")


def export_notes(project, task, *, revision, selected):
    if not isinstance(revision, str) or not tasks.REVISION.fullmatch(revision):
        raise ValueError("Supply the current task revision")
    workspace, key = task_continuity.workspace_for(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = authorized(db, key, task, revision)
        notes = selected_notes(db, row, selected)
        markdown = render(task, notes)
        return dict(markdown=markdown, sha256=digest(markdown), selected=selected)


def parse(markdown):
    document = checked_document(markdown)
    lines = (document[:-1] if document.endswith("\n") else document).split("\n")
    if len(lines) < 12 or lines[:3] != [TITLE, "", "Format 1"] or lines[4] != "":
        raise ValueError("Use an Apollo project note bundle")
    source = re.fullmatch(r"Source task `(task-[a-f0-9]{32})`", lines[3])
    if source is None:
        raise ValueError("The bundle source reference is invalid")
    cursor = 5
    while cursor < len(lines) and NOTE_LINK.fullmatch(lines[cursor]):
        if int(NOTE_LINK.fullmatch(lines[cursor])[1]) != cursor - 4:
            raise ValueError("The bundle links must address its exact internal notes")
        cursor += 1
    count = cursor - 5
    if not 1 <= count <= MAX_NOTES:
        raise ValueError("Choose one to eight internally linked notes")
    notes, ids = [], set()
    for index in range(1, count + 1):
        if lines[cursor:cursor+3] != ["", f"## Note {index}", ""] or cursor + 7 >= len(lines):
            raise ValueError("The bundle contains an unexpected section or link")
        note = SOURCE_NOTE.fullmatch(lines[cursor + 3])
        original = CHECKSUM.fullmatch(lines[cursor + 4])
        body_hash = CHECKSUM.fullmatch(lines[cursor + 5])
        if (note is None or note[1] in ids or original is None or original[1] != "Original" or
                body_hash is None or body_hash[1] != "Content" or lines[cursor + 6] != ""):
            raise ValueError("The note provenance fields are invalid")
        ids.add(note[1])
        cursor += 7
        body_lines = []
        while cursor < len(lines) and lines[cursor].startswith("    "):
            body_lines.append(lines[cursor][4:])
            cursor += 1
        body = "\n".join(body_lines)
        if not body.strip() or len(body) > 4000 or task_context.length(body) > 8192 or digest(body) != body_hash[2]:
            raise ValueError("The literal note body changed or exceeds the note limit")
        notes.append(dict(id=note[1], version=int(note[2]), original_sha256=original[2],
                          content_sha256=body_hash[2], body=body))
    if cursor != len(lines):
        raise ValueError("The bundle contains content outside its literal notes")
    return dict(source_task=source[1], notes=notes)


def import_notes(project, task, *, revision, markdown, approval=None):
    if not isinstance(revision, str) or not tasks.REVISION.fullmatch(revision):
        raise ValueError("Supply the current task revision")
    parsed = parse(markdown)
    if approval is not None:
        validate(HASH, approval, "note import approval")
    workspace, key = task_continuity.workspace_for(project)
    with journal.connection(workspace) if approval is None else journal.transaction(workspace) as db:
        if approval is None:
            db.execute("BEGIN")
        row = authorized(db, key, task, revision)
        proposal = dict(parsed, task=task, revision=revision, owner=tasks.ownership(row),
                        source_authority="unverified document reference", state="proposal")
        identifier = digest(proposal)
        if approval is None:
            return dict(id=identifier, proposal=proposal, saved=False)
        if identifier != approval:
            raise Conflict("The note content or its receiving owner changed. Review the current preview.")
        _, _, admissions = registration.inspect(db, workspace)
        registration.require_tracked(admissions)
        schema = journal.execution_schema(db)
        db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.note_import_proposals (id TEXT PRIMARY KEY, "
                   "project TEXT NOT NULL, task TEXT NOT NULL, document TEXT NOT NULL, "
                   "FOREIGN KEY(project,task) REFERENCES tasks(project,id))")
        exists = db.execute("SELECT document FROM note_import_proposals WHERE id=?", (identifier,)).fetchone()
        if exists is None:
            if db.execute("SELECT count(*) FROM note_import_proposals WHERE project=? AND task=?", (key, task)).fetchone()[0] >= MAX_PROPOSALS:
                raise Conflict("The task note proposal limit is reached")
            task_inbox.initialize(db)
            task_inbox.retain(db, key, len(journal.encoded(proposal).encode("utf-8")))
            db.execute("INSERT INTO note_import_proposals VALUES (?,?,?,?)",
                       (identifier, key, task, journal.encoded(proposal)))
            tasks.event(db, row, "note-import-proposed", proposal=identifier,
                        notes=[dict(id=note["id"], version=note["version"]) for note in parsed["notes"]])
        elif json.loads(exists["document"]) != proposal:
            raise Conflict("The stored note proposal changed")
        return dict(id=identifier, proposal=proposal, saved=True)


def status(project, task, *, after=0, limit=10):
    tasks.page(after, limit)
    workspace, key = task_continuity.workspace_for(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = authorized(db, key, task)
        owner = tasks.ownership(row)
        records = db.execute("SELECT id,document FROM note_import_proposals WHERE project=? AND task=? "
                             "ORDER BY rowid DESC", (key, task)).fetchall() if journal.exists_table(db, "note_import_proposals") else []
        proposals = []
        for item in records:
            record = json.loads(item["document"])
            if digest(record) != item["id"]:
                raise Conflict("A note import proposal changed")
            if record["owner"] == owner:
                proposals.append(dict(id=item["id"], **record))
        return dict(task=task, revision=row["revision"], owner=owner, proposals=proposals[after:after + limit],
                    next_after=after + limit if len(proposals) > after + limit else None,
                    notes=[dict(id=note["id"], version=note["version"], summary=note["body"].splitlines()[0][:120])
                           for note in task_context.notes(db, row).values()])
