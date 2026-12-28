"""Metadata-only references to already approved project input."""

import json

from team_builder.store import Conflict
from tool_catalog.checks import HASH, OID, digest, validate
from . import context, journal, source, tasks


MAX_ATTACHMENTS = 8


def reference(value):
    if set(value) != {"kind", "project", "run", "commit", "path", "blob"}:
        raise ValueError("An attachment reference requires the exact project, run, commit, path and blob")
    project = value["project"]
    if project != ".":
        source.safe_path(project)
    validate(HASH, value["run"], "attachment approval")
    validate(OID, value["commit"], "attachment commit")
    validate(OID, value["blob"], "attachment blob")
    source.safe_path(value["path"])


def allowed(job, ref):
    return (job["kind"] in ("harness", "edit") and "acceptance" not in job and "merge" not in job and
            context.includes(job, "source") and
            any(item["path"] == ref["path"] and item["blob"] == ref["blob"] for item in job["files"]))


def owner_allows(plan, owner, ref):
    return (plan["project"] == ref["project"] and plan["commit"] == ref["commit"] and
            any(tasks.receives_owner_context(job, owner["agent"]) and allowed(job, ref) for job in plan["jobs"]))


def origin(db, row, ref, owner):
    link = tasks.linked(db, ref["run"])
    if (link is None or link["project"] != row["project"] or link["task"] != row["id"] or
            json.loads(link["pin"]) != owner):
        raise Conflict("The attachment approval is outside this task owner's source scope")
    stored = db.execute("SELECT plan FROM execution WHERE id=? AND project=?",
                        (ref["run"], row["project"])).fetchone()
    if stored is None:
        raise Conflict("The attachment's source approval is unavailable")
    plan = json.loads(stored["plan"])
    if digest(plan) != ref["run"] or not owner_allows(plan, owner, ref):
        raise Conflict("The attachment does not match the approved project, revision, path and blob")


def authorize(db, row, references, targets):
    selected = [item for item in references if item["kind"] == "attachment"]
    if not selected:
        return []
    if targets != [row["id"]] or len(selected) > MAX_ATTACHMENTS:
        raise ValueError("Attach approved references to one task and limit each message to eight attachments")
    owner = tasks.ownership(row)
    for item in selected:
        if item["run"] != row["active_run"]:
            raise Conflict("Select an attachment from the task's current approved run")
        origin(db, row, item, owner)
    return [dict(reference=item, owner=owner) for item in selected]


def require_plan(db, row, plan):
    current = tasks.ownership(row)
    for message in plan.get("task_inputs", {}).get("messages", []):
        for pinned in message.get("attachments", []):
            ref = pinned["reference"]
            if pinned["owner"] != current or not owner_allows(plan, current, ref):
                raise Conflict("An attachment is outside the approved owner or source scope. Review or remove the reference.")
            origin(db, row, ref, current)


def current_refs(db, project, task, message, version, edition):
    if not edition.get("attachments"):
        return []
    if journal.exists_table(db, "inbox_attachment_detach") and db.execute(
            "SELECT 1 FROM inbox_attachment_detach WHERE project=? AND task=? AND message=? AND version=?",
            (project, task, message, version)).fetchone():
        return []
    return edition["attachments"]


def detach(project, task, *, message, version):
    """Remove a reference from future input without rewriting prior delivery or approval."""
    from team_builder.store import Missing
    from . import task_inbox

    task_inbox.valid_message(message)
    if type(version) is not int or version < 1:
        raise ValueError("Supply the current attachment message version")
    with task_inbox.write(project, task) as (db, row, admissions):
        key = row["project"]
        item = db.execute("SELECT i.version,i.lane,i.state,v.document FROM inbox_items i JOIN inbox_versions v "
                          "ON i.message=v.message AND i.version=v.version WHERE i.project=? AND i.task=? AND i.message=?",
                          (key, task, message)).fetchone()
        if item is None:
            raise Missing("The attachment message is unavailable in this task")
        if row["state"] == "retired" or item["version"] != version or item["state"] in ("withdrawn", "resolved"):
            raise Conflict("The attachment message is no longer current")
        edition = json.loads(item["document"])
        if not current_refs(db, key, task, message, version, edition):
            raise Conflict("The selected message has no current attachments")
        schema = journal.execution_schema(db)
        db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.inbox_attachment_detach ("
                   "project TEXT NOT NULL, task TEXT NOT NULL, message TEXT NOT NULL, version INTEGER NOT NULL, "
                   "PRIMARY KEY(project,task,message,version), FOREIGN KEY(project,task) REFERENCES tasks(project,id), "
                   "FOREIGN KEY(message,version) REFERENCES inbox_versions(message,version))")
        db.execute("INSERT INTO inbox_attachment_detach VALUES (?,?,?,?)", (key, task, message, version))
        task_inbox.advance(db, row, item["lane"])
        if item["lane"] == "steer":
            task_inbox.fence_run(db, row, admissions)
        tasks.event(db, row, "attachment-references-detached", message=message, version=version)
        return task_inbox.updated_message(db, row, message)
