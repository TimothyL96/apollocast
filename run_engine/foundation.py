"""Bounded, operator-only projections of approved work and retained evidence.

The journal and committed source are canonical. These projections do not
execute tools/models, grant access, or assert native session portability.
"""

import ast
import json
import math
from collections import deque
from pathlib import PurePosixPath

from team_builder.run_evidence import display, preview
from team_builder.store import database
from team_builder import configurations, shared_guidance
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, context, journal, preparation, scheduler, source, trace


VERSION = 1
MAX_MATCHES = 24
MAX_SYMBOLS = 128


def read(project, run):
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        result = _read_run(project, workspace, db, run)
        if result["contract"] is not None:
            from . import amendment
            plan = json.loads(journal.get_run(db, project, workspace, run)["plan"])
            chain = [run]
            if result["claim_replay"] == "pass":
                chain = amendment.contract_lineage(db, run, plan)
            earlier = [_read_run(project, workspace, db, key) for key in chain[:-1]]
            result["accounting"] = accounting([*earlier, result])
        if "managed_child_limit" in (result["contract"] or {}):
            plan = json.loads(journal.get_run(db, project, workspace, run)["plan"])
            children = contracts.managed_children(db, run, plan)
            result["managed_children"] = children
            result["subtree_resources"] = subtree_resources(result, children, [
                _read_run(project, workspace, db, child["run"]) for child in children["children"]])
        return result


def reported_cost(views):
    import math
    amounts = [view["usage"]["cost"]["reported_usd"] for view in views
               if view["usage"]["cost"]["reported_usd"] is not None]
    return math.fsum(amounts) if amounts else None


def accounting(views):
    """Aggregate claims and currency observations only across verified runs."""
    current = views[-1]
    reserve = current["reservation"]
    runs = []
    for view in views:
        cost = view["usage"]["cost"]
        runs.append(dict(run=view["run"], claimed=view["claimed"], outstanding=view["outstanding"],
                         coverage=view["coverage"], cost=cost, fields=view["resource_observation"]["fields"]))
    charged = sum(item["claimed"] for item in runs)
    outstanding = sum(item["outstanding"] for item in runs)
    complete = charged == reserve["claimed"] and all(item["coverage"] == "complete" for item in runs)
    return dict(runs=runs, coverage="complete" if complete else "partial", claims=charged if complete else None,
                held=outstanding, settled=charged-outstanding if complete else None,
                protected=reserve["protected_unstarted"] + reserve.get("protected_verification", 0)
                + reserve.get("protected_managed_children", 0), discretionary=reserve["discretionary"],
                reported_usd=reported_cost(views),
                unknown_cost_attempts=sum(item["cost"]["attempts_unknown"] for item in runs) if complete else None,
                provider_spend_enforcement="unsupported", billable_cost="unknown")


def _read_run(project, workspace, db, run):
    from . import bottlenecks
    row = journal.get_run(db, project, workspace, run)
    plan = json.loads(row["plan"])
    contracts.require(plan)
    claim_replay = "not-applicable"
    if "work_contract" in plan:
        try:
            contracts.verify_group_limits(db, run, plan)
            claim_replay = "pass"
        except (ValueError, KeyError, TypeError):
            # Preserve inspectable task outcome, but never qualify an
            # invalid mechanism or admit further work on its evidence.
            claim_replay = "fail"
    through = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
    records, complete = trace.trace_window(db, run, through)
    projection = trace.Projection(db, run, plan, complete, project)
    last, observed_events = {}, []
    transfers, exposure_count = [], 0
    for record in records:
        decoded = trace.decode(record, run, projection.specs)
        event = projection.observe(decoded)
        if event:
            observed_events.append(decoded)
            for item in event.get("handoffs", ()):
                if item["phase"] != "dispatched":
                    continue
                exposure_count += 1
                if len(transfers) < 256:
                    transfers.append(dict(event=event["id"], origin=item["origin"], recipient=item["recipient"],
                                          kind=item["kind"], sha256=item["sha256"], bytes=item["bytes"],
                                          truncated=item["truncated"]))
        if event and event.get("attempt"):
            last[event["attempt"]] = event["id"]
    states = dict(db.execute("SELECT id,state FROM jobs WHERE run=?", (run,)))
    used = contracts.counts(db, run)
    identities = contracts.bound_identities(plan, run)
    models, tools = projection.calls()
    by_claim = {call["claim_event"]: call for call in models if call.get("claim_event")}
    attempts = []
    for key, observed in projection.attempts.items():
        observed = by_claim.get(observed.get("claim_event"), observed)
        if observed["job"] not in projection.specs:
            continue
        claims = observed["claimed_at"]
        dispatch = observed["dispatched_at"]
        end = observed["ended_at"]
        attempts.append(dict(id=key, **identities[observed["job"]],
                             state=observed["state"], preparation_ms=trace.elapsed(claims, dispatch),
                             execution_ms=trace.elapsed(dispatch, end), elapsed_ms=trace.elapsed(claims, end),
                             claim_event=observed.get("claim_event"), dispatch_event=observed.get("dispatch_event"),
                             terminal_event=observed.get("terminal_event"), last_event=last.get(key),
                             usage=observed["usage"], references=observed["references"],
                             request_ref=observed.get("request_ref"), repeat_request=observed.get("repeat_request", False),
                             request_conflict=observed.get("request_conflict", False),
                             native_session=observed.get('session_ref')))
    retained = {row[0]: (row[1], row[2]) for row in db.execute(
        "SELECT id,job,state FROM attempts WHERE run=?", (run,))}
    observed_states = {item["id"]: (item["job"], item["state"]) for item in attempts}
    required = plan.get("work_contract", {}).get("required_jobs", [])
    passed = [key for key in required if states.get(key) == "passed"]
    full = projection.complete and projection.clean and retained == observed_states and claim_replay != "fail"
    projection.complete = full
    result = dict(version=VERSION, run=run, through=through, revision=journal.revision(db, run),
                  source_revision=plan["commit"], state=row["state"], contract=plan.get("work_contract"),
                  identities=list(identities.values()),
                  agent_lineage=configurations.agent_lineage(plan["assignment"]["team"]) if "work_contract" in plan else {},
                  participants=dict(required=sorted({identities[key]["seat"] for key in required}),
                                    completed=sorted({identities[key]["seat"] for key in passed})),
                  participation=dict(required=required, passed=passed, missing=sorted(set(required)-set(passed)),
                                     coverage=plan.get("work_contract", {}).get("participation", "legacy"),
                                     optional=plan.get("work_contract", {}).get("optional_jobs", []),
                                     optional_skipped=[key for key in plan.get("work_contract", {}).get("optional_jobs", []) if states.get(key) == "skipped"]),
                  reservation=contracts.reservation(plan, used), claimed=sum(used.values()), claim_replay=claim_replay,
                  outstanding=db.execute("SELECT count(*) FROM attempts WHERE run=? AND state IN (?,?)",
                                         (run, *scheduler.ACTIVE)).fetchone()[0],
                  attempts=attempts, usage=projection.usage(models, tools),
                  observations=projection.observations(),
                  exposure=dict(transfers=transfers, count=exposure_count, phase="dispatch",
                                coverage="complete" if full and projection.handoff_coverage and
                                exposure_count == len(transfers) else "partial"),
                  coverage="complete" if full else "partial",
                  configuration_lineage=plan.get("configuration_lineage"),
                  resource_observation=resource_observation(models, full, tools),
                  bottlenecks=bottlenecks.project(plan, observed_events, projection.attempts, states, full),
                  admission_time=bottlenecks.admission_time(observed_events, full, row["state"]),
                  mechanism_acceptance="not-evaluated", task_outcome="not-evaluated",
                  lifecycle=dict(native_resume="unsupported", native_compact="unsupported",
                                 native_fork="unsupported", native_steer="unsupported",
                                 continuation="existing-approved-retry-or-resume"))
    # Snapshot identity covers the recorded journal watermark and exact
    # authorized plan; it is not a new approval or resume token.
    deadline = contracts.claim_deadline(db, run, plan)
    if deadline:
        result["claim_before"] = deadline.isoformat().replace("+00:00", "Z")
    result["checkpoint"] = digest({k: result[k] for k in ("run", "through", "revision", "source_revision",
                                                         "state", "claimed", "outstanding", "participation")})
    return result


def resource_observation(models, complete, tools=()):
    """Separate reported fields, missing fields and known zero; never sum
    unlike provider fields or infer subscription charges."""
    from .diagnostics import TOKEN_FIELDS
    fields = {}
    settled = complete and all(call.get("state") not in scheduler.ACTIVE for call in models)
    for field in TOKEN_FIELDS:
        values = [call["usage"]["tokens"][field] for call in models
                  if call.get("usage") and call["usage"].get("tokens") and field in call["usage"]["tokens"]]
        fields[field] = dict(reported=sum(values) if values else None, attempts_reported=len(values),
                             attempts_missing=len(models)-len(values),
                             coverage="complete" if settled and len(values) == len(models) and values else
                             "not-applicable" if complete and not models else "partial" if values else "unknown")
    costs = [call["usage"]["reported_cost_usd"] for call in models
             if call.get("usage") and "reported_cost_usd" in call["usage"]]
    charge = dict(reported_usd=math.fsum(costs) if costs else None, estimated_usd=None,
                  attempts_reported=len(costs), attempts_missing=len(models) - len(costs),
                  coverage="complete" if settled and costs and len(costs) == len(models) else
                  "not-applicable" if complete and not models else "partial" if costs else "unknown",
                  subscription="unknown", personal_charge="not-established")
    # A native permission request is not evidence of a completed call.
    summaries = [call.get("tool_calls") or {} for call in models]
    external = sum(item["kind"] != "acp-permission" for summary in summaries for item in summary.get("calls", ()))
    return dict(fields=fields, observed_model_attempts=len(models), charge=charge,
                tools=dict(local_dispatches=sum(call["dispatch_cursor"] is not None for call in tools),
                           local_receipts=sum("receipt" in call["references"] for call in tools),
                           native_calls_observed=external,
                           native_attempts_unknown=sum(s.get("coverage") != "complete" for s in summaries)),
                attempt_population="complete" if complete else "partial-retained",
                basis="provider-reported-per-field; cache-and-reasoning-may-be-subsets",
                billable_cost="not-established", quota="unknown")


def subtree_resources(root, children, descendants):
    """One transaction, one verified descendant lineage, no second ledger.

    Child approvals consume permanent capacity even before a child is started.
    Root and child claims are distinct; unused child allowance is not refunded.
    Reported usage remains per run to avoid treating unlike provider token
    fields as a single comparable unit.
    """
    runs = [root, *descendants]
    records = [dict(run=view["run"], checkpoint=view["checkpoint"], through=view["through"],
                    state=view["state"], claimed=view["claimed"], outstanding=view["outstanding"],
                    coverage=view["coverage"], claim_replay=view["claim_replay"],
                    usage=view["usage"], resource_observation=view["resource_observation"],
                    admission_time=view["admission_time"]) for view in runs]
    claimed = sum(view["claimed"] for view in runs)
    capacity = root["contract"]["max_activations"]
    unclaimed_children = children["limit"] - children["claimed"]
    if claimed != root["claimed"] + children["claimed"] or claimed + unclaimed_children > capacity:
        raise ValueError("Managed subtree claims exceed the frozen root envelope")
    return dict(checkpoint=digest(dict(root=root["checkpoint"], children=children,
                                      runs=[r["checkpoint"] for r in records])),
                max_activations=capacity, claimed=claimed,
                outstanding=sum(view["outstanding"] for view in runs),
                reserved_child_approvals=children["reserved"], protected_unclaimed_child_claims=unclaimed_children,
                discretionary=root["reservation"]["discretionary"],
                coverage="complete" if all(r["coverage"] == "complete" for r in records) else "partial",
                reported_usd=reported_cost(runs),
                unknown_cost_attempts=sum(item["usage"]["cost"]["attempts_unknown"] for item in runs)
                if all(item["coverage"] == "complete" for item in runs) else None,
                usage_basis="per-run-reported-not-cross-provider-normalized", runs=records)


def symbols(path, text):
    if PurePosixPath(path).suffix != ".py":
        return dict(coverage="unsupported-language", items=[])
    # Source labels extracted from a redacted line can disclose hidden
    # material. Do not use rewritten line numbers as Git references.
    if preview(text, limit=None)["redacted"]:
        return dict(coverage="redacted-source", items=[])
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return dict(coverage="parse-failed", items=[])
    items, calls = [], []
    pending = deque([(tree, (), None)])
    omitted_calls = 0
    # Static syntactic evidence only: dynamic dispatch and alias rebinding
    # are unresolved, never inferred from matching a method name alone.
    while pending:
        node, scope, enclosing = pending.popleft()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "class" if isinstance(node, ast.ClassDef) else "method" if enclosing == "class" else "function"
            scope = (*scope, node.name)
            enclosing = kind
            items.append(dict(kind=kind, name=display(node.name), qualified_name=display(".".join(scope)),
                              line=node.lineno, end_line=getattr(node, "end_lineno", None)))
            if kind == "class":
                for base in node.bases:
                    name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else None
                    if name in ("Protocol", "ABC"):
                        items[-1]["interface_hint"] = name
                        break
        elif isinstance(node, ast.Import):
            for name in node.names:
                items.append(dict(kind="import", name=display(name.name), line=node.lineno,
                                  module_binding=display(name.asname or name.name)))
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            if node.module is not None:
                items.append(dict(kind="import", name=display(prefix + node.module), line=node.lineno,
                                  bindings=[dict(local=display(alias.asname or alias.name), name=display(alias.name))
                                            for alias in node.names[:16] if alias.name != "*"],
                                  omitted_bindings=max(0, len(node.names) - 16)))
            else:
                for alias in node.names:
                    items.append(dict(kind="import", name=display(prefix + alias.name), line=node.lineno))
        elif isinstance(node, ast.Call):
            callee = node.func
            parts = []
            while isinstance(callee, ast.Attribute) and len(parts) < 8:
                parts.append(callee.attr)
                callee = callee.value
            if isinstance(callee, ast.Name):
                name = ".".join([callee.id, *reversed(parts)])
            else:
                name = None
            if len(calls) < MAX_SYMBOLS:
                calls.append(dict(line=node.lineno, scope=display(".".join(scope)) or None,
                                  callee=display(name), resolution="unresolved-static-call"))
            else:
                omitted_calls += 1
        if len(items) >= MAX_SYMBOLS:
            return dict(coverage="partial-static", items=items[:MAX_SYMBOLS], calls=calls,
                        call_coverage="partial-static", omitted_calls=None)
        pending.extend((child, scope, enclosing) for child in ast.iter_child_nodes(node))
    return dict(coverage="static-only", items=items, calls=calls,
                call_coverage="partial-static" if omitted_calls else "static-only", omitted_calls=omitted_calls)


def lexical(text, query, remaining, *, incomplete=False):
    from . import retrieval
    if query is None:
        return dict(status="not-requested", matches=[], omitted_matches=None, source_incomplete=incomplete)
    return retrieval.select(text, query, remaining, incomplete=incomplete)


def matches(text, query, remaining):
    return lexical(text, query, remaining)["matches"]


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
    for name, value in refs.items():
        if finished[0]["details"].get(name) != value:
            raise ValueError("Dependency reference changed")
    return finished[0]["id"]


def lookup_evidence(files, handoffs, query, withheld, excluded):
    """Describe a lexical question within this grant, without inferring factual completeness."""
    gaps = []
    holders = []
    for item in files + handoffs:
        lookup = item["lookup"]
        origin = dict(job=item["job"], holder=item["holder"]) if "job" in item else dict(path=item["path"])
        if item["matches"]:
            holders.append(dict(**origin, lines=[hit["redacted_view_line"] for hit in item["matches"]]))
        if "job" in item and item["status"] != "verified-retained":
            gaps.append(dict(**origin, reason=item["status"]))
        elif any(hit["truncated"] for hit in item["matches"]):
            gaps.append(dict(**origin, reason="partial-line"))
        elif lookup["omitted_matches"] or lookup["source_incomplete"]:
            gaps.append(dict(**origin, reason="partial-input"))
    status = ("not-requested" if query is None else "matches" if holders else
              "insufficient-coverage" if gaps or withheld else "no-match-in-authorized-inputs")
    return dict(status=status, holders=holders, gaps=gaps, withheld=withheld,
                order_only=excluded, factual_sufficiency="unknown")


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
        withheld = memory.redactions(project_db, run, job_id)
        visibility = memory.visibility(project_db, run, job_id)
        if visibility != digest([]):
            manifest["visibility_sha256"] = visibility
        scope = dict(project=plan["project"], run=run, job=job_id, source_revision=plan["commit"],
                     input_sha256=digest(job), visibility_sha256=visibility)
        key = digest(manifest)
        if checkpoint is not None and checkpoint != key:
            raise ValueError("The scoped checkpoint changed; inspect current approved inputs again")
        files, handoffs, found = [], [], 0
        archive = []
        budget = memory.MAX_VIEW_BYTES
        targeted = "retrieval_query" in job
        from . import quorum
        attempt = journal.job_attempt(db, run, plan, job)[0]
        if attempt and job.get("quorum", {}).get("reply_format") == "status-v1":
            quorum.verify_reports(project, db, run, quorum.proof(db, run, job, attempt["id"]), plan=plan)
        released = set(quorum.dependencies(db, run, job, attempt["id"] if attempt else None))
        if "request_gate" in job:
            if attempt:
                quorum.request_proof(project, db, run, plan, job, attempt["id"])
            else:
                released.clear()
        if targeted or context.content_dependencies(job):
            from . import retrieval
            delivered, targeted_files, projection = retrieval.scoped_selection(
                project, db, run, plan, job, released, attempt)

        def archive_item(kind, origin, text, *, incomplete=False, selected=None):
            nonlocal budget
            if include_archive:
                if selected is not None:
                    incomplete = selected.get("source_incomplete", False)
                item = memory.artifact(kind, origin, text, budget, incomplete=incomplete)
                if selected is not None:
                    item["selection"] = selected["status"]
                    item["partial_lines"] = [hit["redacted_view_line"] for hit in selected["matches"] if hit["truncated"]]
                archive.append(item)
                budget -= len(item["text"].encode("utf-8"))
        for entry in job["files"] if context.includes(job, "source") else []:
            source.safe_path(entry["path"])
            origin = dict(source_revision=plan["commit"], file=entry)
            if memory.artifact_id("committed-source", origin) in withheld:
                continue
            selected = targeted_files.get(entry["path"]) if targeted else None
            if targeted and selected is None:
                continue
            if targeted:
                text = retrieval.projected_text(selected)
                parsed = dict(coverage="targeted-excerpts-only", items=[])
            else:
                text = source.contents(project, entry).decode("utf-8")
                parsed = repository_map.analyze(scope, entry, text, symbols)
            selection = lexical(text, query, MAX_MATCHES - found, incomplete=targeted)
            found += len(selection["matches"])
            files.append(dict(**entry, symbols=parsed, matches=selection["matches"],
                              lookup={k: v for k, v in selection.items() if k != "matches"}))
            archive_item("committed-source", origin, text, selected=selected)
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
                origin = dict(job=dep, holder=owner["seat"], event=event, attempt=item["attempt"],
                              run=item.get("origin_run", run), references=journal.evidence_references(item))
                if memory.artifact_id("retained-handoff", origin) in withheld:
                    record["status"] = "withheld-by-operator"
                    record["lookup"] = dict(status=record["status"], omitted_matches=None, source_incomplete=True)
                    handoffs.append(record)
                    continue
                selected = delivered.get(dep) if targeted else None
                if dep not in delivered:
                    record.update(status=projection["phase"],
                                  lookup=dict(status=projection["phase"], omitted_matches=None, source_incomplete=True))
                    handoffs.append(record)
                    continue
                if targeted:
                    data = dict(content=retrieval.projected_text(selected), excerpt=True, selection="redacted-lexical")
                else:
                    data = delivered[dep]
                if quorum.typed_reply(plan, owner):
                    record["typed_reply"] = quorum.response_proof(project, db, run, plan, owner, item["attempt"])
                selection = lexical(data["content"], query, MAX_MATCHES - found, incomplete=data["excerpt"])
                found += len(selection["matches"])
                record.update(status="verified-retained", event=event, attempt=item["attempt"],
                              origin_run=item.get("origin_run", run), references=journal.evidence_references(item),
                              matches=selection["matches"], truncated=data["excerpt"],
                              lookup={k: v for k, v in selection.items() if k != "matches"},
                              content_scope=data.get("selection", "authorized-report-or-receipt"))
                archive_item("retained-handoff", origin, data["content"], incomplete=data["excerpt"] and not targeted, selected=selected)
            if "lookup" not in record:
                record["lookup"] = dict(status="not-requested" if query is None else record["status"],
                                        omitted_matches=None, source_incomplete=True)
            handoffs.append(record)
        order_only = context.manifest(seat, job)["order_only_dependencies"]
        # Check the mutable project revision again before returning a live view.
        preparation.require_head(project, plan)
        return dict(version=VERSION, checkpoint=key, manifest=manifest, identity=contracts.identity(plan, run, job),
                    source=files, handoffs=handoffs, order_only=order_only,
                    evidence_lookup=lookup_evidence(files, handoffs, query, len(withheld), len(order_only)),
                    visibility_sha256=visibility, withheld_artifacts=len(withheld),
                    repository=repository_map.build(files, plan["commit"], scope=scope, query=query),
                    coverage="approved-snapshot-only", match_limit=MAX_MATCHES, matches_returned=found,
                    retrieval_coverage=dict(status="not-requested" if query is None else "partial" if withheld or any(
                        item["lookup"]["source_incomplete"] or item["lookup"]["omitted_matches"] for item in files+handoffs)
                        else "complete-within-authorized-lexical-snapshot",
                        excluded_order_only=len(order_only)),
                    match_limit_reached=found >= MAX_MATCHES,
                    native_isolation="unverified", continuation="inspection-only",
                    **({"targeted_selection": projection} if targeted else
                       {"handoff_selection": projection} if context.content_dependencies(job) else {}),
                    **({"archive": archive} if include_archive else {}))
