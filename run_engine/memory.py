"""Operator-only scoped raw references and disposable derived evidence views.

Canonical source and report bytes remain in Git and the existing attempt store.
Derived records never confer access and never silently enter a model prompt.
"""
import json

from team_builder.run_evidence import preview
from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate

VERSION = 1
MAX_VIEW_BYTES = 32 * 1024
MAX_ARTIFACT_BYTES = 8 * 1024
MAX_CLAIMS = 64
MAX_RECORD_BYTES = 256 * 1024
MAX_PAGE = 50
TABLE = "derived_evidence_views"
REDACTIONS = "scoped_evidence_redactions"


PRESERVATION = "proactive_preservation"
MAX_PRESERVATIONS = 8


def preservation_policy(plan, raw):
    """Freeze a bounded metadata checkpoint fallback, with no inference calls."""
    if not isinstance(raw, dict) or set(raw) - {"minimum_prompt_bytes"} != {"jobs", "max_captures", "fallback"}:
        raise ValueError("Preservation requires jobs, max_captures and settlement fallback")
    jobs, limit = raw["jobs"], raw["max_captures"]
    if (not isinstance(jobs, list) or not jobs or len(jobs) > len(plan["jobs"]) or
            any(not isinstance(job, str) for job in jobs) or len(set(jobs)) != len(jobs) or
            type(limit) is not int or not 1 <= limit <= MAX_PRESERVATIONS or raw["fallback"] != "settlement"):
        raise ValueError("Choose distinct report jobs, one to eight captures and settlement fallback")
    eligible = {job["id"] for job in plan["jobs"] if job["kind"] == "harness" and "acceptance" not in job}
    if not set(jobs) <= eligible:
        raise ValueError("Preservation supports ordinary report jobs only")
    condition = {}
    if "minimum_prompt_bytes" in raw:
        minimum = raw["minimum_prompt_bytes"]
        if type(minimum) is not int or not 1 <= minimum <= 1000000000:
            raise ValueError("Choose a positive prompt size up to one billion bytes")
        condition["minimum_prompt_bytes"] = minimum
    return dict(version=1, jobs=sorted(jobs), max_captures=limit, fallback="settlement", **condition,
                pressure="unknown", authority="approved-metadata-checkpoint-only")


def require_amendment(prior, proposed):
    """Avoid resetting capture allowances across an approved run successor."""
    if "preservation" not in prior and "preservation" not in proposed:
        return
    if (prior.get("preservation") != proposed.get("preservation") or
            any(plan.get("work_contract", {}).get("participation") != "exact" for plan in (prior, proposed))):
        raise ValueError("Preservation across amendments requires an unchanged policy and an exact cumulative contract")


def _retired(run, job, attempt, key):
    return dict(retired=True, run=run, job=job, attempt=attempt, checkpoint=key)


def _captures(db, chain):
    # Count even withheld records. Only the current run can return references.
    return sum(db.execute(f"SELECT count(*) FROM {PRESERVATION} WHERE run=?", (key,)).fetchone()[0]
               for key in chain)


def _preservation_plan(project, run, job):
    from . import journal
    validate(HASH, run, "run ID")
    validate(KEY, job, "job ID")
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        if digest(plan) != run:
            raise ValueError("Approved preservation plan changed")
        policy = plan.get("preservation")
        if not policy or preservation_policy(plan, {k: policy[k] for k in ("jobs", "max_captures", "fallback", "minimum_prompt_bytes") if k in policy}) != policy:
            raise ValueError("Run has no valid approved preservation policy")
        if job not in policy["jobs"]:
            raise ValueError("Job is outside the approved preservation policy")
        from . import amendment
        chain = amendment.contract_lineage(db, run, plan)
    return workspace, plan, policy, chain


def capture_context(project, db, run, plan, job, attempt, through):
    """Freeze metadata from the same prefix as the checkpoint, without copying report text."""
    from . import collective, trace
    rows, complete = trace.trace_window(db, run, through)
    specs = {item["id"]: item for item in plan["jobs"]}
    if not complete:
        raise ValueError("Checkpoint history is incomplete")
    required = set(plan.get("work_contract", {}).get("required_jobs", specs))
    pending = required.difference(plan.get("amendment", {}).get("carried", {}))
    decisions, failures, dispatches, ends = [], [], [], []
    for row in rows:
        event = trace.decode(row, run, specs)
        if event is None:
            raise ValueError("Invalid checkpoint history")
        key, kind = event["job"], event["kind"]
        if kind == "attempt-passed":
            pending.discard(key)
        elif kind == "control-accepted":
            requeued = event["details"].get("requeued", [])
            if not isinstance(requeued, list) or any(not isinstance(k, str) or k not in specs for k in requeued):
                raise ValueError("Invalid checkpoint retry scope")
            pending.update(required.intersection(requeued))
            if job in requeued:
                decisions.append(event["id"])
        elif kind == "attempt-started" and key in required:
            pending.add(key)
        if key != job:
            continue
        if kind in ("attempt-failed", "attempt-blocked", "attempt-interrupted", "attempt-cancelled"):
            failures.append(event["id"])
        if kind in ("attempt-started", "job-skipped"):
            decisions.append(event["id"])
        if event["attempt"] == attempt:
            if kind == "attempt-dispatched":
                dispatches.append(event)
            if kind in collective.OBSERVED_TERMINAL:
                ends.append(event)
    size, exposure = None, None
    if len(dispatches) == len(ends) == 1:
        dispatch = dispatches[0]
        size = collective.measured_prompt_bytes(project, db, run, plan, dict(job=job, attempt=attempt), dispatch, ends[0])
        exposure = dict(event=dispatch["id"], inputs_sha256=digest(dispatch["details"].get("communications", [])))
    return dict(goal_sha256=digest({k: plan["assignment"][k] for k in ("title", "criteria")}),
                contract_sha256=digest(plan.get("work_contract")), input_sha256=digest(specs[job]),
                unfinished_required=sorted(pending), decisions=decisions, failures=failures,
                exposure=exposure, prompt_bytes=size)


def proactive_checkpoint(project, run, job, attempt):
    """Capture one settled report's scoped references, within the frozen budget.

    The scheduler calls this after settlement. It does not dispatch a model,
    alter the attempt, extend a budget, or inject text into a future prompt.
    """
    from . import continuation, journal, trace
    if not trace.bounded_id(attempt):
        raise ValueError("Invalid preservation attempt")
    workspace, plan, policy, chain = _preservation_plan(project, run, job)
    spec = next(item for item in plan["jobs"] if item["id"] == job)
    for _ in range(3):
        view = inspect(project, run, job)
        with journal.connection(workspace) as db:
            db.execute("BEGIN")
            journal.get_run(db, project, workspace, run)
            history = continuation.history(project, db, run, spec)
            current = [item for item in history if item["attempt"] == attempt]
            if len(current) != 1 or history[-1] != current[0] or current[0]["state"] not in ("passed", "failed", "blocked"):
                raise ValueError("Preservation needs one verified settled attempt")
            pin = continuation.journal_pin(db, run, plan)
            context = capture_context(project, db, run, plan, job, attempt, pin["through"])
        if pin["through"] == view["view"]["manifest"]["through"]:
            break
    else:
        raise ValueError("The run kept advancing while preserving; a later settlement may retry")
    minimum = policy.get("minimum_prompt_bytes")
    trigger = "settlement"
    if minimum and context["prompt_bytes"] is not None:
        if context["prompt_bytes"] < minimum:
            return dict(state="below-threshold", prompt_bytes=context["prompt_bytes"], minimum=minimum)
        trigger = "prompt-bytes"
    doc = dict(version=2, run=run, job=job, attempt=attempt, policy_sha256=digest(policy),
               trigger=trigger, context=context, pressure="unknown", manifest=view["manifest"],
               journal=pin, history=history, source_revision=plan["commit"],
               claims=view["view"]["manifest"]["claimed"],
               authority="scoped-metadata-not-verified-memory")
    if len(chain) > 1:
        doc["claims"] += sum(plan["amendment"]["prior_claims"].values())
        doc["lineage_sha256"] = digest(chain)
    key = digest(doc)
    encoded = json.dumps(doc, sort_keys=True)
    if len(encoded.encode("utf-8")) > MAX_RECORD_BYTES:
        raise ValueError("Preservation checkpoint exceeds its size limit")
    # Lock in scheduler order. An amendment must not begin spending the
    # remaining budget while a late callback still charges its predecessor.
    with journal.connection(workspace, write=True) as locked, database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        if (journal.superseded_by(locked, run) or continuation.journal_pin(locked, run, plan) != pin or
                digest(json.loads(journal.get_run(locked, project, workspace, run)["plan"])) != run):
            raise ValueError("Run changed before preservation settlement")
        require_visibility(db, run, job, view)
        db.execute(f"CREATE TABLE IF NOT EXISTS {PRESERVATION} (run TEXT NOT NULL, job TEXT NOT NULL, "
                   "attempt TEXT NOT NULL, id TEXT NOT NULL, document TEXT NOT NULL, PRIMARY KEY(run,attempt))")
        existing = db.execute(f"SELECT id,document FROM {PRESERVATION} WHERE run=? AND attempt=?", (run, attempt)).fetchone()
        if existing:
            prior = json.loads(existing[1])
            if prior == _retired(run, job, attempt, existing[0]):
                return dict(state="retired", id=existing[0])
            if digest(prior) != existing[0] or prior["job"] != job:
                raise ValueError("Preservation checkpoint changed")
            return dict(id=existing[0], state="already-preserved", checkpoint=prior)
        count = _captures(db, chain)
        if count >= policy["max_captures"]:
            return dict(state="budget-exhausted", used=count, limit=policy["max_captures"])
        db.execute(f"INSERT INTO {PRESERVATION} VALUES (?,?,?,?,?)", (run, job, attempt, key, encoded))
    return dict(id=key, state="preserved", checkpoint=doc, used=count + 1, limit=policy["max_captures"])


def preservation_status(project, run, job):
    """Inspect this job's bounded checkpoint metadata, never captured content."""
    from . import journal
    workspace, _, policy, chain = _preservation_plan(project, run, job)
    inspect(project, run, job)
    with journal.connection(workspace) as journal_db:
        settled = [row[0] for row in journal_db.execute(
            "SELECT id FROM attempts WHERE run=? AND job=? AND state IN ('passed','failed','blocked') ORDER BY rowid", (run, job))]
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        inherited = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (PRESERVATION,)).fetchone():
            inherited = _captures(db, chain[:-1])
            used = _captures(db, chain)
            rows = db.execute(f"SELECT id,document,attempt FROM {PRESERVATION} WHERE run=? AND job=? ORDER BY rowid", (run, job)).fetchall()
        else:
            used, rows = 0, []
    records, retired = [], set()
    for key, raw, attempt in rows:
        doc = json.loads(raw)
        if doc == _retired(run, job, attempt, key):
            retired.add(attempt)
            continue
        if digest(doc) != key or doc["attempt"] != attempt or doc["run"] != run or doc["job"] != job:
            raise ValueError("Preservation checkpoint changed")
        records.append(dict(id=key, attempt=doc["attempt"], through=doc["journal"]["through"],
                            state=doc["history"][-1]["state"], source_revision=doc["source_revision"],
                            claims=doc["claims"], pressure=doc["pressure"], trigger=doc["trigger"],
                            prompt_bytes=doc.get("context", {}).get("prompt_bytes")))
    captured = {item["attempt"] for item in records}
    return dict(policy=policy, used=used, approvals=len(chain), inherited=inherited, remaining=max(0, policy["max_captures"] - used), checkpoints=records,
                retired=len(retired),
                settled_without_checkpoint=[attempt for attempt in settled if attempt not in captured | retired],
                access="metadata-only; historical checkpoints need current scope and evidence revalidation",
                missing_reason="Check the prompt threshold, remaining budget, scope and capture status")


def verify_preservation(project, run, job, key):
    """Revalidate a saved historical reference against current authorization."""
    from . import continuation, contracts, journal
    validate(HASH, key, "preservation checkpoint ID")
    workspace, plan, policy, chain = _preservation_plan(project, run, job)
    with database(project, read_only=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (PRESERVATION,)).fetchone():
            raise ValueError("Unknown preservation checkpoint")
        row = db.execute(f"SELECT document FROM {PRESERVATION} WHERE run=? AND job=? AND id=?", (run, job, key)).fetchone()
    if not row:
        raise ValueError("Unknown preservation checkpoint in this scope")
    doc = json.loads(row[0])
    if doc.get("retired"):
        raise ValueError("Preservation checkpoint is outside current scope")
    if (digest(doc) != key or doc.get("run") != run or doc.get("job") != job or
            doc.get("policy_sha256") != digest(policy) or doc.get("source_revision") != plan["commit"]):
        raise ValueError("Preservation checkpoint changed")
    current = inspect(project, run, job)
    current_by_id = {item["id"]: item for item in current["manifest"]["artifacts"]}
    if any(current_by_id.get(item["id"]) != item for item in doc["manifest"]["artifacts"]):
        raise ValueError("Preserved artifact is unavailable or outside current scope")
    spec = next(item for item in plan["jobs"] if item["id"] == job)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        journal.get_run(db, project, workspace, run)
        if continuation.journal_pin(db, run, plan, through=doc["journal"]["through"]) != doc["journal"]:
            raise ValueError("Preservation journal prefix changed")
        history = continuation.history(project, db, run, spec)
        if doc.get("version") == 2:
            current_context = capture_context(project, db, run, plan, job, doc["attempt"], doc["journal"]["through"])
            if current_context != doc.get("context"):
                raise ValueError("Preserved context changed")
        elif doc.get("version") != 1:
            raise ValueError("Unsupported preservation checkpoint")
        if history[:len(doc["history"])] != doc["history"]:
            raise ValueError("Preserved attempt history changed")
        claims = sum(contracts.counts(db, run).values())
        if len(chain) > 1:
            if doc.get("lineage_sha256") != digest(chain):
                raise ValueError("Preservation approval lineage changed")
            claims += sum(plan["amendment"]["prior_claims"].values())
        if claims < doc["claims"]:
            raise ValueError("Preserved cumulative claims regressed")
    # Confirm the current scope again after the journal snapshot, including any
    # concurrent visibility or source revision change. No historical text is returned.
    if inspect(project, run, job)["id"] != current["id"]:
        raise ValueError("Current scoped evidence changed during validation")
    return dict(id=key, run=run, job=job, attempt=doc["attempt"],
                state="references-verified", claimed_at_capture=doc["claims"], claims_now=claims,
                captured_through=doc["journal"]["through"], pressure="unknown", context=doc.get("context"),
                authority="metadata-only-not-native-resume-or-task-acceptance")


def artifact_id(kind, origin):
    return digest(dict(version=VERSION, kind=kind, origin=origin))


def visibility(db, run, job):
    from . import report_archive
    removed = sorted(report_archive.retired(db, run))
    withheld = sorted(redactions(db, run, job))
    return digest(dict(retired=removed, withheld=withheld) if removed else withheld)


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
        # Remove derived references without refunding a spent capture or
        # exposing the retired record through a repeated settlement callback.
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (PRESERVATION,)).fetchone():
            rows = db.execute(f"SELECT attempt,id FROM {PRESERVATION} WHERE run=? AND job=?", (run, job)).fetchall()
            for attempt, key in rows:
                db.execute(f"UPDATE {PRESERVATION} SET document=? WHERE run=? AND job=? AND attempt=?",
                           (json.dumps(_retired(run, job, attempt, key)), run, job, attempt))
    repository_map.invalidate(run, job)
    return dict(run=run, job=job, artifact=artifact, removed_views=removed,
                scope="operator-memory-and-context-map", canonical_evidence="retained")


def require_visibility(db, run, job, view):
    # Serialize policy updates with claim saves without holding a project
    # write lock during Git or workspace reads.
    if visibility(db, run, job) != view["view"]["visibility_sha256"]:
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
                                    redacted=item["redacted"],
                                    **({k: item[k] for k in ("selection", "partial_lines")} if "selection" in item else {}))
                               for item in view["archive"]])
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
                    line in item.get("partial_lines", []) or "redacted]" in lines[line-1] or (item["truncated"] and line == len(lines))):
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
    if (not isinstance(doc, dict) or set(doc) != {"version", "manifest", "claims"} or
            type(doc["version"]) is not int or doc["version"] != VERSION or digest(doc) != key or
            not isinstance(doc["manifest"], dict) or doc["manifest"].get("run") != run or
            doc["manifest"].get("job") != job or not isinstance(doc["claims"], list) or
            any(not isinstance(claim, dict) for claim in doc["claims"])):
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
        if not item["truncated"] and not item["redacted"] and "selection" not in item:
            groups.setdefault(item["text_sha256"], []).append(item["id"])
    # Removal and withholding may race reconstruction. Never return a record
    # already retired while its Git and journal evidence was being rebuilt.
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        require_visibility(db, run, job, view)
        if stored(db, run, job, key) != doc:
            raise ValueError("Derived evidence view changed during lookup")
    snapshot = view["view"]
    coverage = dict(source_revision=snapshot["manifest"]["source_revision"],
                    excluded_order_only=len(snapshot["order_only"]), withheld=snapshot["withheld_artifacts"],
                    unavailable=[dict(job=entry["job"], status=entry["status"]) for entry in snapshot["handoffs"]
                                 if entry["status"] != "verified-retained"],
                    truncated=sum(item["truncated"] for item in snapshot["archive"]),
                    redacted=sum(item["redacted"] for item in snapshot["archive"]),
                    targeted=snapshot.get("targeted_selection"), native_utilization="unknown")
    return dict(id=key, **doc, relationships=index, evidence=snapshot["archive"], coverage=coverage,
                repeated_text=[ids for ids in groups.values() if len(ids) > 1],
                authority="operator-selected-not-verified-claim")


def search(project, run, job, key, query, *, include_related=False):
    """Search cited lines only, after exact scope and evidence revalidation."""
    from . import retrieval
    retrieval.validate_query(query)
    if type(include_related) is not bool:
        raise ValueError("Choose whether to include related cited lines")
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
    related = []
    omitted_links = 0
    if include_related:
        # Traverse one explicit hop. A cited alternative may use none of
        # the original search words, and must retain its own attribution.
        direct = {item["claim"] for item in matches}
        adjacent = {other for item in matches for other in
                    [*item["opposes"], *item["opposed_by"], item["alternative_to"], *item["alternatives"]]}
        for claim in saved["claims"]:
            if claim["id"] not in adjacent or claim["id"] in direct:
                continue
            for ref in claim["evidence"]:
                if len(related) >= retrieval.MAX_MATCHES:
                    omitted_links += 1
                    continue
                line = lines[ref["artifact"]][ref["line"] - 1]
                excerpt = preview(line, limit=retrieval.MAX_LINE_BYTES)
                origin = artifacts[ref["artifact"]]["origin"]
                related.append(dict(claim=claim["id"], kind=claim["kind"], evidence=ref,
                                    holder=origin.get("holder"), file=origin.get("file", {}).get("path"),
                                    text=excerpt["text"], truncated=excerpt["truncated"]))
    return dict(run=run, job=job, view_id=key, checkpoint=saved["manifest"]["checkpoint"],
                matches=matches, omitted_matches=omitted, coverage=saved["coverage"],
                cited_claims=len(saved["claims"]), matching_claims=len({item["claim"] for item in matches}),
                unresolved=[item["id"] for item in saved["claims"] if item["kind"] == "unresolved"],
                **(dict(related=related, omitted_related=omitted_links) if include_related else {}),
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
