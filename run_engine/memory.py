"""Operator-only scoped raw references and disposable derived evidence views.

Canonical source and report bytes remain in Git and the existing attempt store.
Derived records never confer access and never silently enter a model prompt.
"""
import json

from team_builder.run_evidence import preview
from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate

VERSION = 1
MAX_VIEW_BYTES = 32 * 1024
MAX_ARTIFACT_BYTES = 8 * 1024
MAX_CLAIMS = 64
MAX_RECORD_BYTES = 256 * 1024
MAX_PAGE = 50
TABLE = "derived_evidence_views"
REDACTIONS = "scoped_evidence_redactions"


def artifact_id(kind, origin):
    return digest(dict(version=VERSION, kind=kind, origin=origin))


def redactions(db, run, job):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (REDACTIONS,)).fetchone():
        return set()
    return {row[0] for row in db.execute(
        f"SELECT artifact FROM {REDACTIONS} WHERE run=? AND job=?", (run, job))}


def redact(project, run, job, *, approval, artifact):
    """Retire one reference from operator lookup. Preserve audited run inputs.

    Every derived view in this exact scope references the complete bounded
    archive, even when the operator selected claims from only one file.
    """
    from . import repository_map
    validate(HASH, approval, "approved evidence view ID")
    validate(HASH, artifact, "artifact ID")
    view = inspect(project, run, job)
    if view["id"] != approval or not any(a["id"] == artifact for a in view["view"]["archive"]):
        raise ValueError("Select an artifact from the current scoped memory view")
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        require_visibility(db, run, job, view)
        db.execute(f"CREATE TABLE IF NOT EXISTS {REDACTIONS} (run TEXT NOT NULL, job TEXT NOT NULL, "
                   "artifact TEXT NOT NULL, PRIMARY KEY(run,job,artifact))")
        db.execute(f"INSERT INTO {REDACTIONS} VALUES (?,?,?)", (run, job, artifact))
        removed = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
            removed = db.execute(f"DELETE FROM {TABLE} WHERE run=? AND job=?", (run, job)).rowcount
    repository_map.invalidate(run, job)
    return dict(run=run, job=job, artifact=artifact, removed_views=removed,
                scope="operator-memory-and-context-map", canonical_evidence="retained")


def require_visibility(db, run, job, view):
    # Serialize policy updates with claim saves without holding a project
    # write lock during Git or workspace reads.
    if digest(sorted(redactions(db, run, job))) != view["view"]["visibility_sha256"]:
        raise ValueError("The scoped evidence view changed; inspect it again")


def artifact(kind, origin, content, budget, *, incomplete=False):
    key = artifact_id(kind, origin)
    safe = preview(content, limit=min(budget, MAX_ARTIFACT_BYTES))
    return dict(id=key, kind=kind, origin=origin, text=safe["text"], redacted=safe["redacted"],
                truncated=incomplete or safe["truncated"], line_basis="redacted-view")


def inspect(project, run, job, *, query=None, checkpoint=None):
    from . import foundation
    view = foundation.scoped(project, run, job, query=query, checkpoint=checkpoint, include_archive=True)
    manifest = dict(version=VERSION, run=run, job=job, checkpoint=view["checkpoint"],
                    artifacts=[dict(id=item["id"], text_sha256=digest(item["text"]), truncated=item["truncated"],
                                    redacted=item["redacted"]) for item in view["archive"]])
    return dict(id=digest(manifest), manifest=manifest, view=view, coverage="bounded-approved-snapshot",
                retention="canonical-artifacts-in-existing-store; derived-views-only",
                authority="operator-inspection-only")


def normalize_claims(view, claims):
    """Human-selected, exact evidence lines, not automatic fact adjudication."""
    if not isinstance(claims, list) or len(claims) > MAX_CLAIMS:
        raise ValueError("Choose up to 64 evidence claims")
    artifacts = {item["id"]: item for item in view["view"]["archive"]}
    result, seen = [], set()
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("A claim requires a kind and cited lines")
        fields = {"kind", "evidence", "opposes"}
        if claim.get("kind") == "alternative":
            fields.add("alternative_to")
            prior = claim.get("alternative_to")
            if not isinstance(prior, str) or prior not in seen:
                raise ValueError("An alternative needs an earlier claim from this view")
        if (set(claim) != fields or
                claim["kind"] not in ("finding", "hypothesis", "counterexample", "unresolved", "alternative") or
                not isinstance(claim["evidence"], list) or not 1 <= len(claim["evidence"]) <= 8 or
                not isinstance(claim["opposes"], list) or len(claim["opposes"]) > MAX_CLAIMS or
                any(not isinstance(key, str) or key not in seen for key in claim["opposes"]) or
                len(set(claim["opposes"])) != len(claim["opposes"])):
            raise ValueError("A claim requires selected evidence and valid earlier contradiction references")
        references = []
        for ref in claim["evidence"]:
            if not isinstance(ref, dict) or set(ref) != {"artifact", "line"}:
                raise ValueError("Choose an exact artifact and redacted-view line")
            validate(HASH, ref["artifact"], "evidence artifact ID")
            item = artifacts.get(ref["artifact"])
            line = ref["line"]
            lines = item["text"].splitlines() if item else []
            if (type(line) is not int or not 1 <= line <= len(lines) or not lines[line-1].strip() or
                    "redacted]" in lines[line-1] or (item["truncated"] and line == len(lines))):
                raise ValueError("Claim evidence is missing, excluded, redacted or truncated")
            if ref in references:
                raise ValueError("Duplicate claim evidence reference")
            references.append(ref)
        body = dict(kind=claim["kind"], evidence=references, opposes=claim["opposes"])
        if claim["kind"] == "alternative":
            body["alternative_to"] = claim["alternative_to"]
        key = digest(body)
        if key in seen:
            raise ValueError("Duplicate claim")
        seen.add(key)
        result.append(dict(id=key, **body))
    return result


def save(project, run, job, *, approval, claims, query=None):
    validate(HASH, approval, "approved evidence view ID")
    view = inspect(project, run, job, query=query)
    if view["id"] != approval:
        raise ValueError("The scoped evidence view changed; inspect it again")
    normalized = normalize_claims(view, claims)
    doc = dict(version=VERSION, manifest=view["manifest"], claims=normalized)
    key = digest(doc)
    encoded = json.dumps(doc, sort_keys=True)
    if len(encoded.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ValueError("Too many evidence links for one saved view")
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        require_visibility(db, run, job, view)
        db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, run TEXT NOT NULL, job TEXT NOT NULL, document TEXT NOT NULL)")
        db.execute(f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?,?,?)", (key, run, job, encoded))
        if json.loads(db.execute(f"SELECT document FROM {TABLE} WHERE id=?", (key,)).fetchone()[0]) != doc:
            raise ValueError("Derived evidence view identity changed")
    # A concurrent run or source change may make a saved view immediately stale;
    # it cannot be read as current without the full revalidation below.
    return dict(id=key, **doc, authority="operator-selected-not-verified-claim")


def stored(db, run, job, key):
    validate(HASH, key, "derived evidence view ID")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
        raise ValueError("Unknown derived view in this scope")
    row = db.execute(f"SELECT document FROM {TABLE} WHERE id=? AND run=? AND job=? AND length(CAST(document AS BLOB))<=?",
                     (key, run, job, MAX_RECORD_BYTES)).fetchone()
    if row is None:
        raise ValueError("Unknown derived view in this scope")
    doc = json.loads(row[0])
    if (digest(doc) != key or doc["version"] != VERSION or doc["manifest"]["run"] != run or doc["manifest"]["job"] != job):
        raise ValueError("Derived evidence view changed")
    return doc


def load(project, run, job, key):
    with database(project, read_only=True) as db:
        doc = stored(db, run, job, key)
    view = inspect(project, run, job, checkpoint=doc["manifest"]["checkpoint"])
    if view["manifest"] != doc["manifest"]:
        raise ValueError("Derived evidence view is stale")
    claims = [{k: v for k, v in item.items() if k != "id"} for item in doc["claims"]]
    if normalize_claims(view, claims) != doc["claims"]:
        raise ValueError("Derived claim evidence changed")
    # Rebuild reverse references only after the exact current disclosure
    # and every selected evidence line have been validated.
    by_artifact = {item["id"]: item for item in view["view"]["archive"]}
    index = {claim["id"]: dict(opposed_by=[], holders=[], files=[]) for claim in doc["claims"]}
    for claim in doc["claims"]:
        entry = index[claim["id"]]
        if "alternative_to" in claim:
            index[claim["alternative_to"]].setdefault("alternatives", []).append(claim["id"])
        for other in claim["opposes"]:
            index[other]["opposed_by"].append(claim["id"])
        for ref in claim["evidence"]:
            origin = by_artifact[ref["artifact"]]["origin"]
            if "holder" in origin and origin["holder"] not in entry["holders"]:
                entry["holders"].append(origin["holder"])
            if "file" in origin and origin["file"]["path"] not in entry["files"]:
                entry["files"].append(origin["file"]["path"])
    # Group equal visible text without merging origins or equating truncated previews.
    groups = {}
    for item in view["manifest"]["artifacts"]:
        if not item["truncated"] and not item["redacted"]:
            groups.setdefault(item["text_sha256"], []).append(item["id"])
    return dict(id=key, **doc, relationships=index, evidence=view["view"]["archive"],
                repeated_text=[ids for ids in groups.values() if len(ids) > 1],
                authority="operator-selected-not-verified-claim")


def search(project, run, job, key, query):
    """Search cited lines only, after exact scope and evidence revalidation."""
    from . import retrieval
    retrieval.validate_query(query)
    saved = load(project, run, job, key)
    artifacts = {a["id"]: a for a in saved["evidence"]}
    lines = {k: v["text"].splitlines() for k, v in artifacts.items()}
    matches, omitted = [], 0
    for claim in saved["claims"]:
        for ref in claim["evidence"]:
            artifact = artifacts[ref["artifact"]]
            line = lines[ref["artifact"]][ref["line"] - 1]
            selected = retrieval.select(line, query, retrieval.MAX_MATCHES - len(matches))
            omitted += selected["omitted_matches"]
            if selected["matches"]:
                excerpt = selected["matches"][0]
                origin = artifact["origin"]
                links = saved["relationships"][claim["id"]]
                matches.append(dict(claim=claim["id"], kind=claim["kind"], evidence=ref,
                                    holder=origin.get("holder"), file=origin.get("file", {}).get("path"),
                                    opposes=claim["opposes"], opposed_by=links["opposed_by"],
                                    alternative_to=claim.get("alternative_to"), alternatives=links.get("alternatives", []),
                                    text=excerpt["text"], truncated=excerpt["truncated"]))
    return dict(run=run, job=job, view_id=key, checkpoint=saved["manifest"]["checkpoint"],
                matches=matches, omitted_matches=omitted,
                status="selected" if matches else "no-match-in-cited-lines",
                authority="operator-selected-not-verified-claim")


def catalog(project, run, job, *, after=None, limit=20):
    """Discover saved derived records without exposing stale evidence bodies.

    The current view is validated once, and every returned record is scoped to
    the exact approved run/job. A stale record can be removed but not loaded.
    Pagination is by digest, not creation time, and is a local snapshot.
    """
    from . import journal
    from tool_catalog.checks import KEY
    validate(KEY, job, "job ID")
    if after is not None:
        validate(HASH, after, "memory page cursor")
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("Choose one to 50 memory records per page")
    workspace = journal.location(project)
    with journal.connection(workspace) as run_db:
        plan = json.loads(journal.get_run(run_db, project, workspace, run)["plan"])
        if not any(j["id"] == job and j["kind"] == "harness" and "acceptance" not in j for j in plan["jobs"]):
            raise ValueError("Memory catalog requires an approved ordinary report job")
    try:
        view = inspect(project, run, job)
    except (ValueError, OSError, KeyError, TypeError):
        view = None
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone():
            keys = []
        else:
            keys = [row[0] for row in db.execute(
                f"SELECT id FROM {TABLE} WHERE run=? AND job=? AND length(id)=64 AND id NOT GLOB '*[^0-9a-f]*' AND id>? ORDER BY id LIMIT ?",
                (run, job, after or "", limit+1))]
        records = []
        for key in keys[:limit]:
            status = "invalid-record"
            try:
                doc = stored(db, run, job, key)
                if view is None or doc["manifest"] != view["manifest"]:
                    status = "stale-or-unavailable"
                else:
                    claims = [{k: v for k, v in item.items() if k != "id"} for item in doc["claims"]]
                    if normalize_claims(view, claims) == doc["claims"]:
                        status = "current"
            except (ValueError, KeyError, TypeError, RecursionError):
                pass
            records.append(dict(id=key, status=status))
    return dict(version=VERSION, run=run, job=job, records=records,
                next_after=keys[limit-1] if len(keys) > limit else None,
                current_checkpoint=view["manifest"]["checkpoint"] if view else None,
                authority="operator-metadata-only; load-revalidates-current-scope")


def remove(project, run, job, key):
    # Explicitly remove a derived view even if its source has become stale.
    # Do not erase canonical audit evidence needed for an approved run.
    from . import journal
    workspace = journal.location(project)
    with journal.connection(workspace) as run_db:
        journal.get_run(run_db, project, workspace, run)
    with database(project) as db:
        stored(db, run, job, key)
        db.execute(f"DELETE FROM {TABLE} WHERE id=? AND run=? AND job=?", (key, run, job))
    return dict(id=key, removed=True, canonical_evidence="retained")
