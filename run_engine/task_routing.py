"""Project-scoped routing of saved task input and retained answer obligations."""

import json
import re

from team_builder.store import Conflict, Missing
from tool_catalog.checks import HASH, KEY, digest, validate
from . import journal, tasks


KINDS = {"work", "constraint", "answer", "followup"}
REFERENCE_KINDS = {"issue", "path", "symbol", "artifact", "requirement"}
MAX_CLAUSES = 24
MAX_REFERENCES = 16
ANSWER_WORDS = re.compile(r"\b(?:why|explain|tell me|report|what remains|compare|answer)\b", re.I)
CONSTRAINT_WORDS = re.compile(r"\b(?:do not|don['’]?t|must not|never|keep|preserve|cannot)\b", re.I)
PROHIBITION_START = re.compile(r"^(?:do not|don['’]?t|never)\b", re.I)
QUESTION_START = re.compile(r"^(?:how|why|what|which|where|when|who)\b|"
                            r"^(?:is|are|was|were|did|do|does|have|has|can|could)\s+"
                            r"(?:we|you|it|they|there|this|that)\b", re.I)
ANSWER_START = re.compile(r"^(?:answer(?: me)?|explain|tell me|report on|summarize)\b", re.I)
WORK_VERB = r"(?:add|change|edit|update|modify|fix|remove|delete|replace|implement|write|create|record|merge|apply|rename)"
WORK_START = re.compile(r"^(?:(?:can|could|would)\s+you\s+(?:please\s+)?)?" + WORK_VERB + r"\b", re.I)
WORK_AFTER = re.compile(r"(?:[,;.!?]\s*|\b(?:and|then|also)\s+)(?:please\s+)?" + WORK_VERB + r"\b", re.I)
ANSWER_FIRST = re.compile(r"^(?:answer(?: me)?|explain|tell me why)\s+first\b", re.I)
ANSWER_ORDER_PROBLEM = "Publish the outstanding answer marked before work to unlock task edits."


def initialize(db):
    if journal.exists_table(db, "task_ready"):
        return
    schema = journal.execution_schema(db)
    for statement in (
        "CREATE TABLE IF NOT EXISTS {schema}.task_routing (message TEXT NOT NULL REFERENCES inbox_receipts(id), "
        "version INTEGER NOT NULL, project TEXT NOT NULL, state TEXT NOT NULL, decision TEXT, problem TEXT, "
        "PRIMARY KEY(message,version))",
        "CREATE TABLE IF NOT EXISTS {schema}.task_requirements (cursor INTEGER PRIMARY KEY AUTOINCREMENT, "
        "project TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, message TEXT NOT NULL, "
        "kind TEXT NOT NULL, state TEXT NOT NULL, document TEXT NOT NULL, UNIQUE(project,id,version))",
        "CREATE INDEX IF NOT EXISTS {schema}.task_requirements_source ON task_requirements(project,message,version)",
        "CREATE TABLE IF NOT EXISTS {schema}.task_requirement_edges (project TEXT NOT NULL, task TEXT NOT NULL, "
        "requirement TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL, PRIMARY KEY(project,task,requirement,version), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id), "
        "FOREIGN KEY(project,requirement,version) REFERENCES task_requirements(project,id,version))",
        "CREATE TABLE IF NOT EXISTS {schema}.task_ready (project TEXT NOT NULL, task TEXT NOT NULL, lane TEXT NOT NULL, "
        "desired_revision INTEGER NOT NULL, covered_revision INTEGER NOT NULL, PRIMARY KEY(project,task,lane), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.task_references (project TEXT NOT NULL, task TEXT NOT NULL, "
        "kind TEXT NOT NULL, value TEXT NOT NULL, run TEXT NOT NULL REFERENCES execution(id), "
        "PRIMARY KEY(project,task,kind,value), FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE INDEX IF NOT EXISTS {schema}.task_reference_find ON task_references(project,kind,value,task)",
        "CREATE TABLE IF NOT EXISTS {schema}.task_answers (id TEXT PRIMARY KEY, project TEXT NOT NULL, task TEXT NOT NULL, "
        "client_request TEXT NOT NULL, payload_sha256 TEXT NOT NULL, document TEXT NOT NULL, "
        "UNIQUE(project,task,client_request), FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
    ):
        db.execute(statement.format(schema=schema))


def validate_references(references):
    from . import task_attachments

    if references is None:
        return []
    if not isinstance(references, list) or len(references) > MAX_REFERENCES:
        raise ValueError("Invalid task references")
    for ref in references:
        if not isinstance(ref, dict):
            raise ValueError("Invalid task reference")
        if ref.get("kind") == "attachment":
            task_attachments.reference(ref)
        elif (set(ref) != {"kind", "value"} or not isinstance(ref["kind"], str) or
              ref["kind"] not in REFERENCE_KINDS or not isinstance(ref["value"], str) or
              not 0 < len(ref["value"]) <= 300 or any(ord(char) < 32 for char in ref["value"])):
            raise ValueError("Invalid task reference")
    if len({digest(ref) for ref in references}) != len(references):
        raise ValueError("Duplicate task references")
    return references


def validate_clauses(clauses, text, targets):
    if clauses is None:
        return None
    if not isinstance(clauses, list) or not 1 <= len(clauses) <= MAX_CLAUSES:
        raise ValueError("Supply a bounded list of task clauses")
    cursor = 0
    for clause in clauses:
        if (not isinstance(clause, dict) or not {"start", "end", "kind"} <= clause.keys() or
                set(clause) - {"start", "end", "kind", "targets", "replaces", "before_work"}):
            raise ValueError("Invalid task clause fields")
        start, end, kind = clause["start"], clause["end"], clause["kind"]
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(text) or
                not isinstance(kind, str) or kind not in KINDS or text[cursor:start].strip() or not text[start:end].strip()):
            raise ValueError("Task clauses must cover the text in order without dropping content")
        if "before_work" in clause and (kind != "answer" or clause["before_work"] is not True):
            raise ValueError("Only an answer clause can specify before_work: true")
        selected = clause.get("targets", targets)
        if (not isinstance(selected, list) or not selected or any(target not in targets for target in selected) or
                len(set(selected)) != len(selected)):
            raise ValueError("A clause can only select authorized message targets")
        replacement = clause.get("replaces")
        if replacement is not None:
            if (not isinstance(replacement, dict) or set(replacement) != {"id", "version"} or
                    type(replacement["version"]) is not int or replacement["version"] < 1):
                raise ValueError("A replacement requires the exact requirement ID and version")
            validate(HASH, replacement["id"], "superseded requirement")
        cursor = end
    if text[cursor:].strip():
        raise ValueError("Task clauses must include the whole message")
    return clauses


def inferred_clauses(text):
    """Preserve whole-source spans when natural-language scope is uncertain."""
    opening = re.sub(r"^(?:please\s+)?(?:(?:u|you)\s+need\s+to\s+)?", "", text.strip(), count=1, flags=re.I)
    asks = bool(QUESTION_START.match(opening) or ANSWER_START.match(opening))
    question = opening.endswith("?")
    work = bool(WORK_START.match(opening) or WORK_AFTER.search(opening))
    simple_question = question and not any(char in opening[:-1] for char in ".;\n")
    claims = ["work"] if work or not (asks or simple_question or PROHIBITION_START.match(opening)) else []
    if asks or ANSWER_WORDS.search(text) or question:
        claims.append("answer")
    if CONSTRAINT_WORDS.search(text):
        claims.append("constraint")
    ordered = work and ANSWER_FIRST.match(opening)
    return [dict(start=0, end=len(text), kind=kind,
                 **({"before_work": True} if kind == "answer" and ordered else {})) for kind in claims]


def pending(db, key, message, version):
    initialize(db)
    db.execute("INSERT INTO task_routing VALUES (?,?,?,'pending',NULL,NULL)", (message, version, key))


def ready(db, row, lane, desired):
    initialize(db)
    key = (row["project"], row["id"], lane)
    db.execute("INSERT OR IGNORE INTO task_ready VALUES (?,?,?,0,0)", key)
    db.execute("UPDATE task_ready SET desired_revision=? WHERE project=? AND task=? AND lane=?", (desired, *key))


def unsettled(db, row):
    if not journal.exists_table(db, "task_routing"):
        return False
    return db.execute("SELECT 1 FROM inbox_items i JOIN task_routing r ON r.message=i.message AND r.version=i.version "
                      "WHERE i.project=? AND i.task=? AND i.lane='steer' AND i.state='waiting' AND r.state='pending' LIMIT 1",
                      (row["project"], row["id"])).fetchone() is not None


def index_plan(db, row, plan, run):
    initialize(db)
    key = (row["project"], row["id"])
    db.execute("DELETE FROM task_references WHERE project=? AND task=?", key)
    references = {("issue", plan["assignment"]["id"]), ("artifact", run)}
    for job in plan["jobs"]:
        for field in ("paths", "write_paths", "new_paths"):
            references.update(("path", path) for path in job.get(field, ()) if isinstance(path, str))
        for item in job.get("files", []):
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                references.add(("path", item["path"]))
    db.executemany("INSERT INTO task_references VALUES (?,?,?,?,?)",
                   ((*key, kind, value, run) for kind, value in sorted(references)))


def suggested_tasks(db, key, references, explicit):
    matches = {}
    for reference in references:
        if reference["kind"] == "attachment":
            continue
        kind, value = reference["kind"], reference["value"]
        if kind == "requirement":
            related = db.execute("SELECT DISTINCT e.task FROM task_requirement_edges e JOIN task_requirements q "
                                 "ON q.project=e.project AND q.id=e.requirement AND q.version=e.version "
                                 "WHERE e.project=? AND e.requirement=? AND q.state='open' ORDER BY e.task LIMIT 9", (key, value))
        else:
            related = db.execute("SELECT task FROM task_references WHERE project=? AND kind=? AND value=? "
                                 "ORDER BY task LIMIT 9", (key, kind, value))
        for item in related:
            if item["task"] not in explicit:
                matches.setdefault(item["task"], []).append(reference)
    return [dict(task=task, references=matches[task]) for task in sorted(matches)[:8]]


def replace_requirement(db, key, replacement, targets):
    old = db.execute("SELECT * FROM task_requirements WHERE project=? AND id=? AND version=? AND state='open'",
                     (key, replacement["id"], replacement["version"])).fetchone()
    if old is None:
        raise Conflict("The targeted requirement changed. Review the exact current requirement before replacing it.")
    exposed = {row[0] for row in db.execute(
        "SELECT task FROM task_requirement_edges WHERE project=? AND requirement=? AND version=?",
        (key, replacement["id"], replacement["version"]))}
    if exposed != set(targets):
        raise Conflict("A replacement must explicitly cover every affected task")
    db.execute("UPDATE task_requirements SET state='superseded' WHERE cursor=?", (old["cursor"],))
    return old["message"]


def replaced_version(db, message, version):
    record = db.execute("SELECT decision FROM task_routing WHERE message=? AND version=?",
                        (message, version)).fetchone()
    return bool(record and record[0] and any(item.get("replaces") for item in json.loads(record[0])["requirements"]))


def settle_source(db, key, task, message):
    remaining = db.execute(
        "SELECT 1 FROM task_requirement_edges e JOIN task_requirements q "
        "ON e.project=q.project AND e.requirement=q.id AND e.version=q.version "
        "WHERE e.project=? AND e.task=? AND q.message=? AND q.state='open' AND e.state='open' LIMIT 1",
        (key, task, message)).fetchone()
    if not remaining:
        db.execute("UPDATE inbox_items SET state='resolved' WHERE project=? AND task=? AND message=? "
                   "AND state IN ('waiting','claimed','included')", (key, task, message))


def cover(db, row, revision):
    if journal.exists_table(db, "task_ready"):
        db.execute("UPDATE task_ready SET covered_revision=max(covered_revision,?) WHERE project=? AND task=? "
                   "AND lane='steer' AND desired_revision=?",
                   (revision, row["project"], row["id"], revision))


def route_saved(project, task, message, *, version=None):
    """Resolve a saved receipt, with immutable input and current task pins under one writer."""
    from . import task_inbox

    task_inbox.valid_message(message)
    with task_inbox.write(project, task) as (db, row, _):
        return resolve(db, row, message, version=version)


def resolve(db, row, message, *, version=None):
    """Apply the same routing rules to an accepted receipt during live use or replay."""
    task = row["id"]
    key = row["project"]
    item = db.execute("SELECT i.*,r.document AS receipt,v.document FROM inbox_items i "
                      "JOIN inbox_receipts r ON r.id=i.message "
                      "JOIN inbox_versions v ON v.message=i.message AND v.version=i.version "
                      "WHERE i.project=? AND i.task=? AND i.message=?", (key, task, message)).fetchone()
    if item is None:
        raise Missing("No saved message with that ID in this task")
    if version is not None and (type(version) is not int or version != item["version"]):
        raise Conflict("The saved routing input version changed")
    route = db.execute("SELECT * FROM task_routing WHERE message=? AND version=?", (message, item["version"])).fetchone()
    if route is None:
        raise Missing("No pending routing decision for this input version")
    if route["decision"] is not None:
        return json.loads(route["decision"])
    receipt, edition = json.loads(item["receipt"]), json.loads(item["document"])
    # The selected task and explicit affected targets always outrank suggested links.
    target_ids = receipt["targets"]
    owners = [tasks.read(db, key, target) for target in target_ids]
    if any(owner["state"] == "retired" for owner in owners):
        raise Conflict("A routing target retired. Preserve the message and resolve its target before continuing.")
    text = edition["text"]
    typed = receipt.get("clauses") if item["version"] == 1 else edition.get("clauses")
    clauses = [] if text is None else typed or inferred_clauses(text)
    for clause in clauses:
        if clause.get("replaces") is None:
            continue
        for endpoint in clause.get("targets", target_ids):
            lane = db.execute("SELECT lane FROM inbox_items WHERE project=? AND task=? AND message=?",
                              (key, endpoint, message)).fetchone()[0]
            if lane != "steer":
                raise Conflict("A queued replacement takes effect only after promotion in every affected task.")
    db.execute("UPDATE task_requirements SET state='superseded' WHERE project=? AND message=? AND state='open'",
               (key, message))
    records = []
    previous_inputs = set()
    for ordinal, clause in enumerate(clauses):
        endpoints = clause.get("targets", target_ids)
        replacement = clause.get("replaces")
        if replacement is not None:
            earlier = replace_requirement(db, key, replacement, endpoints)
            previous_inputs.update((endpoint, earlier) for endpoint in endpoints)
        version = item["version"]
        requirement = digest([message, ordinal, clause["kind"]])
        record = dict(id=requirement, version=version, message=message, kind=clause["kind"],
                      start=clause["start"], end=clause["end"], text=text[clause["start"]:clause["end"]],
                      author=receipt["author"], targets=endpoints, replaces=replacement,
                      source_sha256=digest(edition), classification="explicit" if typed else "unreviewed",
                      **({"before_work": True} if clause.get("before_work") else {}))
        db.execute("INSERT INTO task_requirements(project,id,version,message,kind,state,document) "
                   "VALUES (?,?,?,?,?,'open',?)",
                   (key, requirement, version, message, clause["kind"], journal.encoded(record)))
        db.executemany("INSERT INTO task_requirement_edges VALUES (?,?,?,?,'open')",
                       [(key, target, requirement, version) for target in endpoints])
        records.append(record)
    previous_inputs.update((target, message) for target in target_ids)
    for endpoint, source in sorted(previous_inputs):
        settle_source(db, key, endpoint, source)
    decision = dict(message=message, version=item["version"], targets=target_ids, requirements=records,
                    suggestions=suggested_tasks(db, key, receipt.get("references", []), target_ids),
                    sources=[dict(task=owner["id"], revision=owner["revision"], run=owner["active_run"])
                             for owner in owners])
    db.execute("UPDATE task_routing SET state='routed',decision=?,problem=NULL WHERE message=? AND version=?",
               (journal.encoded(decision), message, item["version"]))
    for owner in owners:
        tasks.event(db, owner, "message-routed", message=message, version=item["version"],
                    recipient=tasks.ownership(owner),
                    requirements=[record["id"] for record in records if owner["id"] in record["targets"]])
    return decision


def try_route(project, task, message, version):
    from . import task_inbox

    try:
        return route_saved(project, task, message, version=version)
    except Conflict as error:
        # Acceptance already committed. Keep the routing hold and its reason.
        with task_inbox.write(project, task) as (db, row, _):
            current = db.execute("SELECT 1 FROM inbox_items WHERE project=? AND task=? AND message=? AND version=?",
                                 (row["project"], row["id"], message, version)).fetchone()
            if current:
                db.execute("UPDATE task_routing SET problem=? WHERE project=? AND message=? AND version=? AND state='pending'",
                           (str(error), row["project"], message, version))
        return None


def scoped_record(db, row, message, version, edition):
    """Expose only the source spans routed to this owner."""
    if not journal.exists_table(db, "task_routing"):
        raise Conflict("The approved input routing journal is missing")
    decision = db.execute("SELECT decision FROM task_routing WHERE project=? AND message=? AND version=?",
                          (row["project"], message, version)).fetchone()
    if decision is None or decision["decision"] is None:
        raise Conflict("The exact task input routing could not be verified")
    expected = {record["id"]: record for record in json.loads(decision["decision"])["requirements"]
                if row["id"] in record["targets"]}
    entries = db.execute(
        "SELECT q.document,q.state AS requirement_state,e.state AS recipient_state "
        "FROM task_requirement_edges e JOIN task_requirements q "
        "ON e.project=q.project AND e.requirement=q.id AND e.version=q.version "
        "WHERE e.project=? AND e.task=? AND q.message=? AND q.version=?",
        (row["project"], row["id"], message, version)).fetchall()
    decoded = [json.loads(item["document"]) for item in entries]
    checksum = digest(edition)
    text = edition["text"]
    if ({item["id"]: item for item in decoded} != expected or
            any(item["source_sha256"] != checksum or not 0 <= item["start"] < item["end"] <= len(text)
                for item in decoded)):
        raise Conflict("The exact scoped input no longer matches its approved source spans")
    records = [item for entry, item in zip(entries, decoded)
               if entry["requirement_state"] == "open" and entry["recipient_state"] == "open"]
    spans = sorted({(item["start"], item["end"]) for item in records})
    return dict(text="\n".join(text[start:end] for start, end in spans), spans=[list(span) for span in spans])


def link_outcome(db, row, identifier, version, **details):
    schema = journal.execution_schema(db)
    db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.task_outcomes (project TEXT NOT NULL, task TEXT NOT NULL,"
               "requirement TEXT NOT NULL, version INTEGER NOT NULL, document TEXT NOT NULL,"
               "PRIMARY KEY(project,task,requirement,version),"
               "FOREIGN KEY(project,task,requirement,version) REFERENCES task_requirement_edges(project,task,requirement,version))")
    db.execute("INSERT INTO task_outcomes VALUES (?,?,?,?,?)",
               (row["project"], row["id"], identifier, version, journal.encoded(details)))


def outcome(db, row, part):
    record = db.execute("SELECT document FROM task_outcomes WHERE project=? AND task=? AND requirement=? AND version=?",
                        (row["project"], row["id"], part["id"], part["version"])).fetchone()
    if not record:
        return
    proof = json.loads(record[0])
    if "answer" in proof:
        entry = db.execute("SELECT document FROM task_answers WHERE project=? AND task=? AND id=?",
                           (row["project"], row["id"], proof["answer"])).fetchone()
        if entry:
            reply = json.loads(entry[0])
            proof["text"] = reply["text"][proof["start"]:proof["end"]]
    part["outcome"] = proof


def requirements(project, task, *, after=0, limit=tasks.HISTORY_PAGE):
    from . import task_inbox

    tasks.page(after, limit)
    configured = tasks.scope(project)
    if configured is None:
        raise Missing("No task with that ID in this project")
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, task)
        result = dict(task=task, revision=row["revision"], requirements=[], answers=[], ready=[], next_after=None,
                      **task_inbox.revisions(db, row))
        if not journal.exists_table(db, "task_routing"):
            return result
        entries = db.execute("SELECT q.cursor,q.document,CASE WHEN q.state='open' THEN e.state ELSE q.state END AS state,"
                             "i.lane,i.position FROM task_requirement_edges e "
                             "JOIN task_requirements q ON e.project=q.project AND e.requirement=q.id AND e.version=q.version "
                             "JOIN inbox_items i ON i.project=e.project AND i.task=e.task AND i.message=q.message "
                             "WHERE e.project=? AND e.task=? AND q.cursor>? ORDER BY q.cursor LIMIT ?",
                             (key, task, after, limit + 1)).fetchall()
        result["requirements"] = [dict(json.loads(item["document"]), cursor=item["cursor"], state=item["state"],
                                       timing=item["lane"], position=item["position"]) for item in entries[:limit]]
        result["next_after"] = entries[limit - 1]["cursor"] if len(entries) > limit else None
        if journal.exists_table(db, "task_outcomes"):
            for part in result["requirements"]:
                if part["state"] in ("answered", "verified"):
                    outcome(db, row, part)
        result["ready"] = [dict(item) for item in db.execute(
            "SELECT lane,desired_revision,covered_revision FROM task_ready WHERE project=? AND task=? ORDER BY lane",
            (key, task))]
        result["answers"] = [json.loads(item[0]) for item in db.execute(
            "SELECT document FROM task_answers WHERE project=? AND task=? ORDER BY rowid DESC LIMIT ?", (key, task, limit))]
        return result


def answer_parts(parts, text):
    if not isinstance(parts, list) or not 1 <= len(parts) <= 4 * MAX_CLAUSES:
        raise ValueError("Supply the exact requirements addressed by this reply")
    seen = set()
    for part in parts:
        if not isinstance(part, dict) or set(part) != {"id", "version", "start", "end"}:
            raise ValueError("Invalid reply span fields")
        validate(HASH, part["id"], "answer requirement ID")
        if (type(part["version"]) is not int or part["version"] < 1 or type(part["start"]) is not int
                or type(part["end"]) is not int or not 0 <= part["start"] < part["end"] <= len(text)
                or not text[part["start"]:part["end"]].strip() or part["id"] in seen):
            raise ValueError("Invalid or repeated reply span")
        seen.add(part["id"])
    return {(part["id"], part["version"]) for part in parts}


def due_answers(db, row):
    if not journal.exists_table(db, "task_routing"):
        return ()
    return db.execute(
        "SELECT q.id,q.version,q.document FROM task_requirement_edges e JOIN task_requirements q "
        "ON q.project=e.project AND q.id=e.requirement AND q.version=e.version "
        "JOIN inbox_items i ON i.project=e.project AND i.task=e.task AND i.message=q.message AND i.version=q.version "
        "WHERE e.project=? AND e.task=? AND i.lane='steer' AND q.kind='answer' AND q.state='open' AND e.state='open' "
        "AND i.state IN ('waiting','claimed','included')",
        (row["project"], row["id"]))


def owed_answers(db, row):
    return {(item["id"], item["version"]) for item in due_answers(db, row)}


def changes_work(job):
    return (job["kind"] == "edit" or bool({"merge", "mcp", "native_skill", "native_session"} & job.keys())
            or job.get("navigation", {}).get("delivery") == "mcp")


def require_answer_order(db, row, plan=None):
    if plan is not None and not any(changes_work(job) for job in plan.get("jobs", ())):
        return
    if any(json.loads(item["document"]).get("before_work") is True for item in due_answers(db, row)):
        raise Conflict(ANSWER_ORDER_PROBLEM)


def publish_answer(project, task, *, client_request, revision, steering_revision, text, parts, partial=False):
    from . import task_inbox

    validate(KEY, client_request, "client request ID")
    if type(partial) is not bool:
        raise ValueError("Partial publication must be true or false")
    length = task_inbox.text_bytes(text)
    cited = answer_parts(parts, text)
    payload = dict(revision=revision, steering_revision=steering_revision, text=text, parts=parts,
                   **({"partial": True} if partial else {}))
    checksum = digest(payload)
    with task_inbox.write(project, task) as (db, row, admissions):
        key = row["project"]
        previous = db.execute("SELECT payload_sha256,document FROM task_answers WHERE project=? AND task=? AND client_request=?",
                              (key, task, client_request)).fetchone()
        if previous is not None:
            if previous["payload_sha256"] != checksum:
                raise Conflict("The reply request ID already has different accepted content")
            return json.loads(previous["document"])
        if (row["state"] != "active" or row["revision"] != revision or type(steering_revision) is not int
                or task_inbox.revisions(db, row)["steering_revision"] != steering_revision or unsettled(db, row)):
            raise Conflict("The task or its current inputs changed. Review the outstanding answers again.")
        owed = owed_answers(db, row)
        if partial and not cited <= owed:
            raise Conflict("A partial reply must reference only exact outstanding answers due in this task")
        if not partial and owed != cited:
            raise Conflict("The reply must cover exactly the outstanding answers due in this task")
        task_inbox.retain(db, key, length + len(journal.encoded(payload).encode("utf-8")))
        receipt = dict(payload, id=journal.unique_id("answer"), task=task, client_request=client_request,
                       state="published-locally", published_at=journal.timestamp(), owner=tasks.ownership(row))
        db.execute("INSERT INTO task_answers VALUES (?,?,?,?,?,?)",
                   (receipt["id"], key, task, client_request, checksum, journal.encoded(receipt)))
        db.executemany("UPDATE task_requirement_edges SET state='answered' WHERE project=? AND task=? "
                       "AND requirement=? AND version=?",
                       [(key, task, identifier, version) for identifier, version in sorted(cited)])
        for span in parts:
            link_outcome(db, row, span["id"], span["version"], answer=receipt["id"],
                         start=span["start"], end=span["end"])
        for identifier, version in sorted(cited):
            message = db.execute("SELECT message FROM task_requirements WHERE project=? AND id=? AND version=?",
                                 (key, identifier, version)).fetchone()[0]
            settle_source(db, key, task, message)
        task_inbox.advance(db, row, "steer")
        task_inbox.fence_run(db, row, admissions)
        tasks.event(db, row, "answer-published", answer=receipt["id"], requirements=sorted(cited))
        return receipt


def verify_work(project, task, *, requirement, version, run, handoff, criterion, revision, steering_revision):
    """Resolve one task obligation with a current independently approved check."""
    from team_builder.store import database
    from . import review, task_inbox

    for value, label in ((requirement, "requirement ID"), (run, "evidence run"), (handoff, "handoff digest")):
        validate(HASH, value, label)
    validate(KEY, criterion, "criterion ID")
    if type(version) is not int or version < 1 or type(steering_revision) is not int:
        raise ValueError("Supply exact requirement and steering versions")
    workspace, _ = tasks.scope(project) or (None, None)
    with task_inbox.write(project, task) as (db, row, admissions):
        key = row["project"]
        if (row["revision"] != revision or task_inbox.revisions(db, row)["steering_revision"] != steering_revision
                or unsettled(db, row)):
            raise Conflict("The task input changed. Review the exact requirement and evidence again.")
        require_answer_order(db, row)
        source = db.execute("SELECT q.message FROM task_requirement_edges e JOIN task_requirements q "
                            "ON e.project=q.project AND e.requirement=q.id AND e.version=q.version "
                            "WHERE e.project=? AND e.task=? AND q.id=? AND q.version=? AND q.state='open' "
                            "AND e.state='open' AND q.kind IN ('work','followup')",
                            (key, task, requirement, version)).fetchone()
        link = tasks.linked(db, run)
        if source is None or link is None or link["project"] != key or link["task"] != task or row["active_run"] != run:
            raise Conflict("The current approved run does not cover that task requirement")
        if row["state"] != "active" or tasks.ownership(row) != json.loads(link["pin"]):
            raise Conflict("The approved task owner changed. Review the change with the new owner.")
        execution = journal.get_run(db, project, workspace, run)
        plan = json.loads(execution["plan"])
        if not any(item["id"] == source["message"] and item["version"] == version
                   for item in plan.get("task_inputs", {}).get("messages", ())):
            raise Conflict("The reviewed plan did not approve this requirement version")
        verdict = review.recorded_verdict(db, run)
        if not verdict or verdict["verdict"] != "approved" or verdict["handoff"] != handoff:
            raise Conflict("The criterion needs an exact independent approval")
        with database(project, read_only=True) as project_db:
            project_db.execute("BEGIN")
            report = review.build_handoff(project, db, project_db, run, execution)
        if (report["handoff_id"] != handoff or report["handoff"]["issues"] or
                not any(item["id"] == criterion and item["state"] == "passed" for item in report["handoff"]["criteria"])):
            raise Conflict("The approved criterion could not be reverified")
        db.execute("UPDATE task_requirement_edges SET state='verified' WHERE project=? AND task=? AND requirement=? AND version=?",
                   (key, task, requirement, version))
        link_outcome(db, row, requirement, version, run=run, handoff=handoff, criterion=criterion,
                     checks=next(item["evidence"] for item in report["handoff"]["criteria"] if item["id"] == criterion))
        settle_source(db, key, task, source["message"])
        task_inbox.advance(db, row, "steer")
        task_inbox.fence_run(db, row, admissions)
        return tasks.event(db, row, "requirement-verified", requirement=requirement, version=version, run=run,
                           handoff=handoff, criterion=criterion)
