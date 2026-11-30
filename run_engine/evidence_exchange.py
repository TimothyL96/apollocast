"""Durable, bounded query/reply over an explicitly opted-in delegation grant.

Only the original requester/reply recipient can ask for an excerpt of the
one reviewed report. The operator approves the exact redacted lexical result.
No arbitrary report lookup, model activation, new task or automatic disclosure.
"""
import json

from team_builder.run_evidence import preview as redact
from team_builder.store import database, Conflict
from tool_catalog.checks import HASH, KEY, digest, validate
from . import delegation, journal, retrieval, review

VERSION = 1
MAX_QUERIES = 4
TABLE = "delegation_evidence_queries"
RELEASES = "delegation_evidence_releases"


def initialize(db):
    db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, grant_id TEXT NOT NULL, "
               "correlation TEXT NOT NULL, document TEXT NOT NULL, UNIQUE(grant_id, correlation))")
    db.execute(f"CREATE TABLE IF NOT EXISTS {RELEASES} (query_id TEXT PRIMARY KEY, document TEXT NOT NULL)")


def permitted(grant, actor):
    if (grant.get("evidence_queries") is not True or grant["requester"] != grant["recipient"] or
            actor != grant["requester"] or grant["kind"] != "harness" or not grant.get("graph_route", {}).get("result")):
        raise ValueError("Evidence query is outside the explicitly approved reply route")


def clean_query(query):
    retrieval.validate_query(query)
    # Do not persist recognized credentials, hidden-reasoning markers, paths,
    # invisible controls, or text that fails to round-trip as UTF-8.
    if redact(query, limit=None)["redacted"] or any(0xD800 <= ord(c) <= 0xDFFF for c in query):
        raise ValueError("Choose a non-private lexical evidence query")
    return query


def stored(db, key, grant_id=None):
    validate(HASH, key, "evidence query ID")
    if not journal.exists_table(db, TABLE):
        raise ValueError("Unknown evidence query")
    row = db.execute(f"SELECT grant_id,correlation,document FROM {TABLE} WHERE id=?", (key,)).fetchone()
    if row is None or (grant_id is not None and row[0] != grant_id):
        raise ValueError("Unknown or unauthorized evidence query")
    doc = json.loads(row[2])
    if (digest(doc) != key or doc.get("version") != VERSION or doc.get("grant") != row[0] or
            doc.get("correlation") != row[1]):
        raise ValueError("Evidence query identity changed")
    clean_query(doc["query"])
    return doc


def require_request(db, key, grant_id=None):
    doc = stored(db, key, grant_id)
    grant, revoked, proposal = delegation.load_proposal(db, doc["proposal"])
    permitted(grant, doc["actor"])
    if grant["id"] != doc["grant"] or proposal["correlation"] != doc["task_correlation"]:
        raise ValueError("Evidence query task correlation changed")
    return doc, grant, revoked, proposal


def request(connection, proposal_id, correlation, query):
    validate(HASH, proposal_id, "proposal ID")
    validate(KEY, correlation, "evidence correlation")
    query = clean_query(query)
    project = connection.project
    connection.lookup(proposal_id)
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        grant = connection.authorized(db)
        permitted(grant, connection.actor)
        actual, _, proposal = delegation.load_proposal(db, proposal_id)
        if actual != grant:
            raise ValueError("Unknown or unauthorized proposal")
        initialize(db)
        doc = dict(version=VERSION, grant=grant["id"], proposal=proposal_id, actor=connection.actor,
                   task_correlation=proposal["correlation"], correlation=digest(correlation), query=query)
        key = digest(doc)
        existing = db.execute(f"SELECT id FROM {TABLE} WHERE grant_id=? AND correlation=?",
                              (grant["id"], doc["correlation"])).fetchone()
        if existing is not None:
            if existing[0] != key or stored(db, key, grant["id"]) != doc:
                raise ValueError("Evidence correlation already used for different content")
        else:
            if db.execute(f"SELECT count(*) FROM {TABLE} WHERE grant_id=?", (grant["id"],)).fetchone()[0] >= MAX_QUERIES:
                raise ValueError("Evidence query quota reached")
            db.execute(f"INSERT INTO {TABLE} VALUES (?,?,?,?)", (key, grant["id"], doc["correlation"], journal.encoded(doc)))
    return dict(id=key, proposal=proposal_id, correlation=doc["correlation"], state="requested",
                requires_operator_release=True, execution_started=False)


def list_requests(project, proposal_id):
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        grant, revoked, _ = delegation.load_proposal(db, proposal_id)
        delegation.current(project, db, grant, revoked)
        permitted(grant, grant["recipient"])
        if not journal.exists_table(db, TABLE):
            return []
        return [dict(id=row[0], **stored(db, row[0], grant["id"]),
                     state="release-recorded-revalidation-required" if row[1] else "awaiting-operator-release")
                for row in db.execute(f"SELECT q.id,r.query_id FROM {TABLE} q LEFT JOIN {RELEASES} r "
                                      "ON q.id=r.query_id WHERE q.grant_id=? ORDER BY q.rowid LIMIT ?",
                                      (grant["id"], MAX_QUERIES))]


def selection(project, doc, grant, proposal):
    admitted = delegation.approved_run(project, grant, proposal)
    if not admitted or admitted["superseded"] or admitted["state"] not in review.REVIEW_STATES:
        raise ValueError("Evidence query awaits a current reviewed report")
    report = review.inspect(project, admitted["id"])
    handoff, verdict = report["handoff"], report["verdict"]
    if (report.get("superseded_by") or handoff["issues"] or not verdict or verdict["verdict"] != "approved" or
            verdict["handoff"] != report["handoff_id"]):
        raise ValueError("Evidence query awaits a current approved report")
    job = handoff["jobs"][grant["job"]]
    evidence = job["observation"] or {}
    if job["state"] != "passed" or "report" not in evidence or "mcp" in evidence:
        raise ValueError("Evidence query requires the exact ordinary passing report")
    # Reopen the verified artifact; never load a path supplied by a requester.
    raw = review.candidate_report_bytes(project, admitted["id"], job["attempt"], evidence["report"])
    excerpt = retrieval.select(raw.decode("utf-8"), doc["query"], retrieval.MAX_PER_ARTIFACT)
    return dict(run=admitted["id"], handoff=report["handoff_id"], attempt=job["attempt"],
                report_sha256=evidence["report"]["sha256"], selection=excerpt)


def release_document(key, doc, evidence):
    return dict(version=VERSION, query_id=key, grant=doc["grant"], proposal=doc["proposal"],
                correlation=doc["correlation"], run=evidence["run"], handoff=evidence["handoff"],
                attempt=evidence["attempt"], report_sha256=evidence["report_sha256"],
                selection_sha256=digest(evidence["selection"]))


def preview(project, key, *, approval=None):
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        doc, grant, revoked, proposal = require_request(db, key)
        delegation.current(project, db, grant, revoked)
        from . import managed_requests
        managed_requests.require_origin(project, grant, proposal, project_db=db)
    evidence = selection(project, doc, grant, proposal)
    release = release_document(key, doc, evidence)
    pin = digest(release)
    if approval is not None:
        validate(HASH, approval, "evidence release digest")
        if approval != pin:
            raise Conflict("Evidence release preview changed")
        with database(project) as db:
            db.execute("BEGIN IMMEDIATE")
            current_doc, current_grant, revoked, _ = require_request(db, key)
            delegation.current(project, db, current_grant, revoked)
            if current_doc != doc or current_grant != grant:
                raise Conflict("Evidence query changed")
            initialize(db)
            db.execute(f"INSERT OR IGNORE INTO {RELEASES} VALUES (?,?)", (key, journal.encoded(release)))
            row = db.execute(f"SELECT document FROM {RELEASES} WHERE query_id=?", (key,)).fetchone()
            if json.loads(row[0]) != release:
                raise Conflict("Evidence query already has a different release")
    # Only the operator sees a preview. Save only the hash and exact evidence
    # reference; the recipient revalidates and derives the same redacted text.
    return dict(id=pin, query=dict(id=key, **doc), release=release, selection=evidence["selection"],
                saved=approval is not None, authority="operator-approved-excerpt-only")


def fetch(connection, key):
    project = connection.project
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        grant = connection.authorized(db)
        permitted(grant, connection.actor)
        doc, actual, _, proposal = require_request(db, key, grant["id"])
        if actual != grant or doc["actor"] != connection.actor:
            raise ValueError("Unknown or unauthorized evidence query")
        row = db.execute(f"SELECT document FROM {RELEASES} WHERE query_id=?", (key,)).fetchone()
        if row is None:
            return dict(id=key, state="awaiting-operator-release")
        approved = json.loads(row[0])
    evidence = selection(project, doc, grant, proposal)
    if approved != release_document(key, doc, evidence):
        raise ValueError("Released evidence changed or is stale")
    # Recheck lease, scope and revocation after reading the canonical report.
    connection.lookup(doc["proposal"])
    return dict(id=key, state="released", correlation=doc["correlation"],
                task_correlation=doc["task_correlation"], release=digest(approved), **evidence)
