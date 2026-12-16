"""Project-local, content-addressed copies of closed-vocabulary OTLP pages."""

import json

from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import journal, trace

TABLE = "retained_trace_pages"
MAX_PAGES = 64
MAX_BYTES = 128 * 1024


def retain(project, run, through, *, after=0, limit=50):
    trace.number(through, "through", 1, trace.MAX_CURSOR)
    page = trace.otlp(project, run, through=through, after=after, limit=limit)
    attributes = page["resourceSpans"][0]["resource"]["attributes"]
    actual = next(int(i["value"]["intValue"]) for i in attributes if i["key"] == "apollo.through")
    if actual != through or after >= through:
        raise ValueError("Choose an existing trace range")
    doc = dict(version=1, run=run, after=after, through=through, limit=limit, page=page)
    key = digest(doc)
    raw = journal.encoded(doc)
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Choose a smaller trace page")
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, run TEXT NOT NULL, "
                   "document TEXT NOT NULL)")
        existing = db.execute(f"SELECT document FROM {TABLE} WHERE id=? AND run=?", (key, run)).fetchone()
        if existing:
            if existing[0] != raw:
                raise ValueError("Retained trace changed")
        else:
            if db.execute(f"SELECT count(*) FROM {TABLE} WHERE run=?", (run,)).fetchone()[0] >= MAX_PAGES:
                raise ValueError("Delete a retained page before saving another")
            db.execute(f"INSERT INTO {TABLE} VALUES (?,?,?)", (key, run, raw))
    return dict(id=key, after=after, through=through, limit=limit)


def access(project, run, key=None, *, remove=False):
    validate(HASH, run, "run")
    if key is not None:
        validate(HASH, key, "retained page")
    if remove and key is None:
        raise ValueError("Choose one retained page to remove")
    # Use the trace reader's project check without loading later events.
    trace.read(project, run, through=0)
    with database(project, read_only=not remove) as db:
        db.execute("BEGIN IMMEDIATE" if remove else "BEGIN")
        rows = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
            if remove:
                if db.execute(f"DELETE FROM {TABLE} WHERE run=? AND id=?", (run, key)).rowcount != 1:
                    raise ValueError("Unknown retained trace page")
                return dict(removed=key, journal="unchanged")
            rows = db.execute(f"SELECT id,document FROM {TABLE} WHERE run=? AND length(CAST(document AS BLOB))<=? "
                              "ORDER BY rowid LIMIT ?", (run, MAX_BYTES, MAX_PAGES)).fetchall()
    records = []
    for identity, raw in rows:
        if key is not None and identity != key:
            continue
        doc = json.loads(raw, object_pairs_hook=trace.unique_fields)
        if not isinstance(doc, dict) or digest(doc) != identity or doc.get("run") != run or doc.get("version") != 1:
            raise ValueError("Retained trace changed")
        bounds = {field: doc[field] for field in ("after", "through", "limit")}
        trace.number(bounds["after"], "after", 0, trace.MAX_CURSOR)
        trace.number(bounds["through"], "through", bounds["after"] + 1, trace.MAX_CURSOR)
        trace.number(bounds["limit"], "limit", 1, trace.PAGE_LIMIT)
        if key is not None:
            # Never trust stored attributes or strings as exportable telemetry.
            current = trace.otlp(project, run, **bounds)
            if digest(current) != digest(doc["page"]):
                raise ValueError("Retained trace no longer matches the journal")
            return current
        records.append(dict(id=identity, **bounds))
    if key is not None:
        raise ValueError("Unknown retained trace page")
    return dict(pages=records, maximum=MAX_PAGES)
