"""Bounded, operator-only projections of approved work and retained evidence.

The journal and committed source are canonical. These projections do not
execute tools/models, grant access, or assert native session portability.
"""

import ast
import json
from collections import Counter
from pathlib import PurePosixPath

from team_builder.run_evidence import display, preview
from team_builder.store import database
from team_builder import shared_guidance
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, context, journal, preparation, scheduler, source, trace


VERSION = 1
MAX_MATCHES = 24
MAX_SYMBOLS = 128


def read(project, run):
    from . import bottlenecks
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        contracts.require(plan)
        contracts.verify_group_limits(db, run, plan)
        through = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
        records, complete = trace.trace_window(db, run, through)
        projection = trace.Projection(db, run, plan, complete)
        last, observed_events = {}, []
        for record in records:
            decoded = trace.decode(record, run, projection.specs)
            event = projection.observe(decoded)
            if event:
                observed_events.append(decoded)
            if event and event.get("attempt"):
                last[event["attempt"]] = event["id"]
        states = dict(db.execute("SELECT id,state FROM jobs WHERE run=?", (run,)))
        used = contracts.counts(db, run)
        attempts = []
        for key, observed in projection.attempts.items():
            if observed["job"] not in projection.specs:
                continue
            claims = observed["claimed_at"]
            dispatch = observed["dispatched_at"]
            end = observed["ended_at"]
            attempts.append(dict(id=key, **contracts.identity(plan, run, projection.specs[observed["job"]]),
                                 state=observed["state"], preparation_ms=trace.elapsed(claims, dispatch),
                                 execution_ms=trace.elapsed(dispatch, end), elapsed_ms=trace.elapsed(claims, end),
                                 last_event=last.get(key), usage=observed["usage"], references=observed["references"],
                                 native_session=None))
        retained = {row[0]: (row[1], row[2]) for row in db.execute(
            "SELECT id,job,state FROM attempts WHERE run=?", (run,))}
        observed_states = {item["id"]: (item["job"], item["state"]) for item in attempts}
        models, tools = projection.calls()
        required = plan.get("work_contract", {}).get("required_jobs", [])
        passed = [key for key in required if states.get(key) == "passed"]
        full = projection.complete and projection.clean and retained == observed_states
        result = dict(version=VERSION, run=run, through=through, revision=journal.revision(db, run),
                      source_revision=plan["commit"], state=row["state"], contract=plan.get("work_contract"),
                      identities=[contracts.identity(plan, run, job) for job in plan["jobs"]],
                      participation=dict(required=required, passed=passed, missing=sorted(set(required)-set(passed)),
                                         coverage=plan.get("work_contract", {}).get("participation", "legacy"),
                                         optional=plan.get("work_contract", {}).get("optional_jobs", []),
                                         optional_skipped=[key for key in plan.get("work_contract", {}).get("optional_jobs", []) if states.get(key) == "skipped"]),
                      reservation=contracts.reservation(plan, used), claimed=sum(used.values()),
                      **({"managed_children": contracts.managed_children(db, run, plan)} if "managed_child_limit" in plan.get("work_contract", {}) else {}),
                      outstanding=db.execute("SELECT count(*) FROM attempts WHERE run=? AND state IN (?,?)",
                                             (run, *scheduler.ACTIVE)).fetchone()[0],
                      attempts=attempts, usage=projection.usage(models, tools),
                      coverage="complete" if full else "partial",
                      configuration_lineage=plan.get("configuration_lineage"),
                      bottlenecks=bottlenecks.project(plan, observed_events, projection.attempts, states, full),
                      mechanism_acceptance="not-evaluated", task_outcome="not-evaluated",
                      lifecycle=dict(native_resume="unsupported", native_compact="unsupported",
                                     native_fork="unsupported", native_steer="unsupported",
                                     continuation="existing-approved-retry-or-resume"))
        # Snapshot identity covers the recorded journal watermark and exact
        # authorized plan; it is not a new approval or resume token.
        result["checkpoint"] = digest({k: result[k] for k in ("run", "through", "revision", "source_revision",
                                                             "state", "claimed", "outstanding", "participation")})
        return result


def symbols(path, text):
    if PurePosixPath(path).suffix != ".py":
        return dict(coverage="unsupported-language", items=[])
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return dict(coverage="parse-failed", items=[])
    items = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            items.append(dict(kind="class" if isinstance(node, ast.ClassDef) else "function",
                              name=display(node.name), line=node.lineno))
        elif isinstance(node, ast.Import):
            for name in node.names:
                items.append(dict(kind="import", name=display(name.name), line=node.lineno))
        elif isinstance(node, ast.ImportFrom):
            items.append(dict(kind="import", name=display("." * node.level + (node.module or "")), line=node.lineno))
        if len(items) >= MAX_SYMBOLS:
            return dict(coverage="partial-static", items=items[:MAX_SYMBOLS])
    return dict(coverage="static-only", items=items)


def matches(text, query, remaining):
    if query is None:
        return []
    # Redact whole text before matching; private blocks must not become visible
    # because a query happened to select a line inside them.
    safe = preview(text, limit=None)["text"]
    found = []
    for index, line in enumerate(safe.splitlines(), 1):
        if query.casefold() in line.casefold():
            found.append(dict(redacted_view_line=index, text=display(line)))
            if len(found) >= remaining:
                break
    return found


def verify_origin(db, run, owner, item, *, state="passed"):
    origin = item.get("origin_run", run)
    events = list(journal.matching_events(db, origin, attempt=item["attempt"]))
    started = [e for e in events if e["kind"] == "attempt-started"]
    finished = [e for e in events if e["kind"] == "attempt-" + state]
    if (len(started) != 1 or len(finished) != 1 or
            started[0]["job"] != owner["id"] or started[0]["details"].get("seat") != owner["seat"] or
            finished[0]["job"] != owner["id"]):
        raise ValueError("Dependency lifecycle evidence is missing or ambiguous")
    refs = journal.evidence_references(item)
    for name in ("candidate", "receipt", "patch", "mcp", "context_proof"):
        if name in refs and finished[0]["details"].get(name) != refs[name]:
            raise ValueError("Dependency reference changed")
    return finished[0]["id"]


def scoped(project, run, job_id, *, query=None, checkpoint=None, include_archive=False):
    """Inspect only a job's approved source and selected prerequisite evidence.

    This is a local operator view, not an agent-side retrieval service. No
    native privacy/host containment is inferred from a prompt's scope.
    """
    validate(KEY, job_id, "job ID")
    if query is not None and (not isinstance(query, str) or not 1 <= len(query.strip()) <= 128 or
                              len(query) > 128 or any(ord(c) < 32 for c in query)):
        raise ValueError("Choose a nonempty lexical query of at most 128 characters")
    if checkpoint is not None:
        validate(HASH, checkpoint, "checkpoint digest")
    from . import memory, repository_map
    workspace = journal.location(project)
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        contracts.require(plan)
        preparation.require_head(project, plan)
        preparation.require_current(project_db, plan)
        owners = {job["id"]: job for job in plan["jobs"]}
        job = owners.get(job_id)
        if job is None or job["kind"] != "harness" or "acceptance" in job:
            raise ValueError("Scoped lookup currently supports ordinary report jobs only")
        if row["state"] in ("cancelled", "cancelling", "interrupted") or journal.superseded_by(db, run):
            raise ValueError("The run is cancelled, superseded or requires reconciliation")
        seats = preparation.seats_for(plan)
        seat = seats[job["seat"]]
        context.require_manifest(seat, job)
        shared_guidance.require_current(project_db, plan, job, seat)
        through = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
        manifest = dict(run=run, job=job_id, source_revision=plan["commit"], through=through,
                        revision=journal.revision(db, run), input_sha256=digest(job), state=row["state"],
                        claimed=sum(contracts.counts(db, run).values()))
        key = digest(manifest)
        if checkpoint is not None and checkpoint != key:
            raise ValueError("The scoped checkpoint changed; inspect current approved inputs again")
        files, handoffs, found = [], [], 0
        archive = []
        budget = memory.MAX_VIEW_BYTES
        def archive_item(kind, origin, text, *, incomplete=False):
            nonlocal budget
            if include_archive:
                item = memory.artifact(kind, origin, text, budget, incomplete=incomplete)
                archive.append(item)
                budget -= len(item["text"].encode("utf-8"))
        for entry in job["files"] if context.includes(job, "source") else []:
            source.safe_path(entry["path"])
            text = source.contents(project, entry).decode("utf-8")
            hits = matches(text, query, MAX_MATCHES - found) if found < MAX_MATCHES else []
            found += len(hits)
            files.append(dict(**entry, symbols=symbols(entry["path"], text), matches=hits))
            archive_item("committed-source", dict(source_revision=plan["commit"], file=entry), text)
        from . import quorum
        attempt = journal.job_attempt(db, run, plan, job)[0] if "quorum" in job or "request_gate" in job else None
        released = set(quorum.dependencies(db, run, job, attempt["id"] if attempt else None))
        if "request_gate" in job:
            if attempt:
                quorum.request_proof(project, db, run, plan, job, attempt["id"])
            else:
                released.clear()
        for dep in context.content_dependencies(job):
            owner = owners[dep]
            status = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, dep)).fetchone()
            record = dict(job=dep, holder=owner["seat"], status="unavailable", references={}, matches=[])
            if dep not in released:
                record["status"] = "not-selected-by-request" if "request_gate" in job else "not-selected-by-quorum"
            elif owner.get("candidate") or owner["kind"] == "edit" or "mcp" in owner:
                record["status"] = "unsupported-in-lookup"
            elif status and status[0] == "passed":
                scoped_job = job
                # Before any claim, hard prerequisites remain inspectable under
                # the existing grant; no optional result is released yet.
                if not attempt:
                    scoped_job = dict(job, needs=[dep])
                    scoped_job.pop("quorum", None)
                item, = scheduler.read_dependency_results(db, run, plan, scoped_job, candidate_checks=(),
                                                          attempt=attempt["id"] if attempt else None, only=[dep])
                event = verify_origin(db, run, owner, item)
                data, = scheduler.dependency_content(project, plan, run, [item], request_target=job)
                if quorum.typed_reply(plan, owner):
                    record["typed_reply"] = quorum.response_proof(project, db, run, plan, owner, item["attempt"])
                hits = matches(data["content"], query, MAX_MATCHES - found) if found < MAX_MATCHES else []
                found += len(hits)
                record.update(status="verified-retained", event=event, attempt=item["attempt"],
                              origin_run=item.get("origin_run", run), references=journal.evidence_references(item),
                              matches=hits, truncated=data["excerpt"])
                archive_item("retained-handoff", dict(job=dep, holder=owner["seat"], event=event,
                    attempt=item["attempt"], run=item.get("origin_run", run), references=record["references"]),
                    data["content"], incomplete=data["excerpt"])
            handoffs.append(record)
        # Check the mutable project revision again before returning a live view.
        preparation.require_head(project, plan)
        return dict(version=VERSION, checkpoint=key, manifest=manifest, identity=contracts.identity(plan, run, job),
                    source=files, handoffs=handoffs, order_only=context.manifest(seat, job)["order_only_dependencies"],
                    repository=repository_map.build(files, plan["commit"]),
                    coverage="approved-snapshot-only", match_limit=MAX_MATCHES, matches_returned=found,
                    match_limit_reached=found >= MAX_MATCHES,
                    native_isolation="unverified", continuation="inspection-only",
                    **({"archive": archive} if include_archive else {}))
