"""Verify a frozen scheduler handoff and record the operator's independent verdict."""

import hashlib
import json
import sys

from team_builder.app import read_document
from team_builder.model import ACCEPTANCE_CONTEXT, string
from team_builder.store import Conflict, database, matches_ticket
from tool_catalog import project_checks
from tool_catalog.checks import HASH, JOIN, KEY, check_evidence, digest, validate
from tool_catalog.registry import lookup, stored
from . import contracts, context, delivery, edits, journal, native_mcp, planner, process, recovery, registration, scheduler, source, quorum


REVIEW_STATES = ("completed", "satisfied", "failed", "blocked")
RETURNABLE_STATES = ("passed", "failed", "blocked", "interrupted")
VERDICTS = ("approved", "changes-requested")
CHECKPOINT_JOB_KINDS = ("harness", "tool")
AUTHOR_JOB_KINDS = (*CHECKPOINT_JOB_KINDS, "edit")
NON_EVIDENCE_EVENTS = (*journal.NON_REVISION_EVENTS, "review-verdict", "control-unknown",
                       "run-superseded", "run-launch-failed")
MAX_INLINE_OBSERVATION = 48 * 1024


def freeze(project, entries, plan, raw):
    planner.known_fields(raw, ("authors", "criteria"), ("reviewer", "candidates"), "review checkpoint")
    if not plan["assignment"]["criteria"]:
        raise ValueError("Set assignment acceptance criteria before planning a review")
    jobs = {job["id"]: job for job in plan["jobs"]}
    seats = {seat["id"]: seat for seat in plan["assignment"]["team"]["nodes"]}
    authors = planner.keys(raw["authors"], "author job ID")
    if not authors or set(authors) - jobs.keys():
        raise ValueError("Review needs at least one planned author job")
    if any(jobs[key]["kind"] not in AUTHOR_JOB_KINDS for key in authors):
        raise ValueError("Choose planned author jobs")
    if any(seats.get(jobs[key]["seat"], {}).get("role") == "reviewer" for key in authors):
        raise ValueError("A reviewer seat cannot own an author job")
    edit_ids = set(plan.get("delivery", {}).get("edits", []))
    candidate_review = bool(edit_ids.intersection(authors) or any(
        job.get("candidate") or "acceptance" in job for job in jobs.values()))
    author_seats = {jobs[key]["seat"] for key in authors}
    if candidate_review and (not edit_ids or edit_ids - set(authors)):
        raise ValueError("A combined candidate review must name every edit job as an author")
    reviewer = raw.get("reviewer")
    if "reviewer" in raw:
        validate(KEY, reviewer, "reviewer seat ID")
        if seats.get(reviewer, {}).get("role") != "reviewer":
            raise ValueError("Choose a configured reviewer seat independent of the authors")
    acceptance_reviewer = reviewer and seats[reviewer]["effective_context"]["mode"] == ACCEPTANCE_CONTEXT
    criteria = raw["criteria"]
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 128:
        raise ValueError("Review needs between one and 128 evidence-backed criteria")
    clean = {}
    for item in criteria:
        planner.known_fields(item, ("id", "requested", "evidence"), (), "review criterion")
        key = item["id"]
        validate(KEY, key, "review criterion ID")
        if key in clean:
            raise ValueError("Duplicate review criterion: " + key)
        evidence = planner.keys(item["evidence"], "criterion evidence job ID")
        if not evidence or set(evidence) - jobs.keys():
            raise ValueError("Each criterion must cite at least one planned evidence job")
        if any(jobs[job]["kind"] not in CHECKPOINT_JOB_KINDS for job in evidence):
            raise ValueError("Review criteria require tool receipts or harness reports")
        if reviewer and not any(jobs[job]["seat"] == reviewer and
                                (jobs[job]["kind"] == "tool" or "mcp" in jobs[job]
                                 or (acceptance_reviewer and "acceptance" in jobs[job])) for job in evidence):
            raise ValueError("Each criterion needs an observation from the configured reviewer seat")
        if candidate_review and not any(jobs[job].get("candidate") and jobs[job]["seat"] not in author_seats
                                        for job in evidence):
            raise ValueError("Each delivery criterion needs an independent project check on the exact candidate")
        clean[key] = dict(id=key, requested=string(item["requested"], "requested observation", required=True),
                          evidence=evidence)
    paths = raw.get("candidates", [])
    if candidate_review and paths:
        raise ValueError("A combined candidate review reads the integrated tree")
    if not isinstance(paths, list):
        raise ValueError("Review candidates must be a list of committed file paths")
    for path in paths:
        source.safe_path(path)
    if len(set(paths)) != len(paths):
        raise ValueError("Review candidate paths must be unique")
    candidates = [dict(entry, sha256=hashlib.sha256(source.contents(project, entry)).hexdigest())
                  for entry in source.manifest(project, entries, paths)] if paths else []
    checkpoint = dict(authors=authors, reviewer=reviewer, criteria=list(clean.values()), candidates=candidates)
    if candidate_review:
        checkpoint["delivery"] = True
        used = {key for item in clean.values() for key in item["evidence"]}
        if any("acceptance" in job and job["id"] not in used for job in jobs.values()):
            raise ValueError("Bind each source-blind acceptance job to a review criterion")
    return checkpoint


def is_evidence_event(event):
    return event["kind"] not in NON_EVIDENCE_EVENTS and not (
        event["kind"] == "control-accepted" and event["details"].get("pending_admission"))


def recorded_verdict(db, run):
    """Return the decision for the current evidence generation, for recovery under the journal lock."""
    latest = None
    for item in db.execute("SELECT document FROM events WHERE run=? ORDER BY cursor DESC", (run,)):
        event = json.loads(item["document"])
        if event["kind"] == "review-verdict":
            latest = latest or event["details"]
        elif is_evidence_event(event):
            return latest if latest and latest["evidence_revision"] == event["id"] else None
    return None


def tool_observation(project, db, plan, run, job, attempt, recorded, received, receipts, *, combined=None):
    expected = dict(seat=job["seat"], tool=job["tool"], attempt=attempt, revision=plan["commit"],
                    input_sha256=job["input_sha256"])
    if job.get("candidate"):
        if combined is None:
            return expected, None, "candidate check lacks an exact verified combined tree"
        expected.update(revision=combined["commit"], input_sha256=digest(dict(commit=combined["commit"])))
    if recorded is None:
        return expected, None, "missing tool receipt"
    if not isinstance(recorded, dict):
        return expected, None, "invalid recorded tool receipt"
    receipt_id = recorded.get("id")
    try:
        validate(HASH, receipt_id, "receipt ID")
    except ValueError:
        return expected, None, "invalid recorded tool receipt ID"
    received.append(receipt_id)
    try:
        pinned = stored(db, "tool_receipts", receipt_id)
        if pinned is None:
            return expected, None, "missing stored tool receipt"
        if not isinstance(pinned, dict) or digest(pinned) != receipt_id or recorded != dict(pinned, id=receipt_id):
            raise ValueError("Tool receipt digest changed")
        tool = lookup(db, expected["tool"])
        if digest(tool) != job["tool_sha256"]:
            return expected, None, "stale approved tool contract"
        inputs = dict(commit=combined["commit"]) if job.get("candidate") else job["inputs"]
        validate(tool["inputs"], inputs)
        if digest(inputs) != expected["input_sha256"] or (
                job["input_file"] and planner.read_inputs(project, job["input_file"], job["tool"], plan["commit"]) != inputs):
            return expected, None, "stale approved tool inputs"
        if job.get("observed_file"):
            source.contents(project, job["observed_file"])
        if job.get("candidate"):
            project_checks.validate_receipt(tool, combined, pinned)
        for field in ("seat", "tool", "attempt", "revision", "input_sha256", "assignment", "plan_revision"):
            if not isinstance(pinned.get(field), str):
                # A legacy scoped revision is a valid standalone receipt, but never a scheduler observation.
                if field == "plan_revision":
                    return expected, None, "stale receipt plan revision"
                raise ValueError("Invalid tool receipt field")
        validate(tool["outputs"], pinned["outputs"], "recorded output")
        if pinned["disposition"] not in ("pass", "fail"):
            raise ValueError("Invalid tool receipt disposition")
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        return expected, None, "invalid tool receipt or approved inputs"
    receipts[receipt_id] = pinned
    if any(pinned[field] != value for field, value in expected.items()) or (
            pinned["assignment"] != plan["assignment"]["id"] or pinned["plan_revision"] != run):
        return expected, None, "stale tool receipt"
    observation = dict(inputs=inputs, receipt=recorded)
    if job.get("observed_file"):
        observation["observed_file"] = job["observed_file"]
    return expected, observation, None


def candidate_report_bytes(project, run, attempt, recorded):
    from . import report_archive
    report_archive.require_retained(project, run, attempt)
    data = _verified_report_bytes(project, run, attempt, recorded)
    report_archive.require_retained(project, run, attempt)
    return data


def _verified_report_bytes(project, run, attempt, recorded):
    if not isinstance(recorded, dict) or set(recorded) != {"sha256", "bytes", "path"}:
        raise ValueError("Missing or invalid candidate report reference")
    validate(KEY, attempt, "candidate attempt ID")
    validate(HASH, recorded["sha256"], "candidate report digest")
    path = scheduler.attempt_path(project, run, attempt) / "candidate.txt"
    size = recorded["bytes"]
    if (path.relative_to(project).as_posix() != recorded["path"] or type(size) is not int
            or not 0 < size <= process.OUTPUT_LIMIT or process.file_size(path) != size):
        raise ValueError("Candidate report size or location changed")
    return _read_exact_report(path, size, recorded["sha256"])


def _read_exact_report(path, size, expected):
    if process.file_size(path) != size:
        raise ValueError("Candidate report size changed")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    raw.decode("utf-8")
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Candidate report digest changed")
    return raw


def report_observation(project, run, job, attempt, recorded):
    candidate_report_bytes(project, run, attempt, recorded)
    for entry in job["files"]:
        source.contents(project, entry).decode("utf-8")
    return dict(inputs=job["files"], report=recorded)


def native_observation(project, db, plan, run, job, attempt, recorded, received, receipts):
    observed_ids, observed_receipts = [], {}
    slot, tool, issue = tool_observation(project, db, plan, run, job["mcp"], attempt,
                                         recorded.get("receipt"), observed_ids, observed_receipts)
    if issue:
        return slot, None, issue
    try:
        report = report_observation(project, run, job, attempt, recorded.get("candidate"))
        root = scheduler.attempt_path(project, run, attempt)
        receipt, evidence = native_mcp.inspect(project, root, plan, run, job, attempt, recorded["mcp"])
        if receipt != tool["receipt"] or evidence != recorded.get("mcp"):
            raise ValueError("Native MCP evidence changed")
    except (OSError, ValueError, KeyError, TypeError):
        return slot, None, "missing or invalid native MCP call evidence"
    received.extend(observed_ids)
    receipts.update(observed_receipts)
    return slot, dict(report, receipt=receipt, mcp=evidence, observed_file=tool["observed_file"]), None


def candidate_bytes(project, entry):
    data = source.contents(project, entry)
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("The committed candidate digest changed")
    return data


def inline_observation(observation):
    if "receipt" not in observation or len(journal.encoded(observation)) <= MAX_INLINE_OBSERVATION:
        return observation
    receipt = {key: value for key, value in observation["receipt"].items() if key not in ("outputs", "received")}
    return dict({key: value for key, value in observation.items() if key != "inputs"},
                receipt=receipt, details_omitted=True)


def evidence_events(db, run):
    latest = None
    returns = []
    kinds = {kind: {} for kind in ("attempt-started", "attempt-dispatched", "attempt-passed", "attempt-failed",
                                  "dependency-handoff", "attempt-progress")}
    for item in db.execute("SELECT cursor,document FROM events WHERE run=? ORDER BY cursor", (run,)):
        event = dict(json.loads(item["document"]), cursor=item["cursor"])
        kind = event["kind"]
        if is_evidence_event(event):
            latest = event["id"]
        if kind in kinds:
            kinds[kind].setdefault(event["attempt"], []).append(event)
        if kind == "review-verdict" and event["details"]["verdict"] == "changes-requested":
            returns.append(event)
    # A verdict must leave the handoff it decided byte-for-byte reproducible until new work starts.
    returned = {key: event["cursor"] for event in returns if event["details"]["evidence_revision"] != latest
                for key in event["details"]["jobs"]}
    return latest, kinds, returned


def context_observation(project, db, plan, run, job, attempt, combined, *, historical=False):
    return context_measurement(project, db, plan, run, job, attempt, combined, historical=historical)[0]


def context_measurement(project, db, plan, run, job, attempt, combined, *, historical=False):
    seat = next(seat for seat in plan["assignment"]["team"]["nodes"] if seat["id"] == job["seat"])
    context.require_manifest(seat, job)
    if job.get("quorum", {}).get("reply_format") == "status-v1":
        quorum.verify_reports(project, db, run, quorum.proof(db, run, job, attempt), plan=plan)
    checks = {item["id"] for item in plan["jobs"] if item.get("candidate")}
    items = scheduler.read_dependency_results(db, run, plan, job, candidate_checks=checks, attempt=attempt)
    deps = scheduler.context_inputs(project, plan, run, job, items, combined)
    if "retrieval_query" in job:
        from . import retrieval
        deps, _ = retrieval.dependencies(job, deps)
    from . import continuation
    restart = continuation.for_attempt(project, db, run, plan, job, attempt, historical=True)
    observation, adaptive = None, None
    if "adaptive_gate" in job:
        from . import collective
        adaptive = collective.adaptive_snapshot(db, run, plan, job, attempt, project=project)
    if "observe_jobs" in job:
        from . import collective
        observation = collective.observation_snapshot(db, run, plan, job, attempt, project=project)
    if adaptive is not None or (observation is not None and "observer_trigger" in job):
        dispatched, = journal.matching_events(db, run, attempt=attempt, kind="attempt-dispatched")
        details = dispatched["details"]
        if adaptive is not None and details.get("adaptive_metadata") != digest(adaptive):
            raise ValueError("Dispatched adaptive origin metadata changed")
        if observation is not None and details.get("observer_metadata") != dict(
                sha256=digest(observation), events=len(observation["events"]), total=observation["total"], jobs=observation["jobs"]):
            raise ValueError("Dispatched conditional observer metadata changed")
    if plan.get("delegation", {}).get("question") is not None:
        dispatched, = journal.matching_events(db, run, attempt=attempt, kind="attempt-dispatched")
        if dispatched["details"].get("managed_question") != digest(plan["delegation"]["question"]):
            raise ValueError("Dispatched managed question changed")
    prompt = scheduler.instruction(project, plan, job, seat, deps, restart=restart, observation=observation, adaptive=adaptive)
    prompt += "".join(scheduler.task_prompt_parts(project, plan, job, history_db=db if historical else None))
    encoded = prompt.encode("utf-8")
    return context.proof(run, job, attempt, hashlib.sha256(encoded).hexdigest()), len(encoded)


def closed_for_review(db, run, row):
    return (row["state"] in REVIEW_STATES and row["owner"] is None and not db.execute(
        "SELECT 1 FROM attempts WHERE run=? AND state IN (?,?)", (run, *scheduler.ACTIVE)).fetchone())


def job_evidence(project, db, project_db, run, row, plan, issues, *, combined=None, historical=False):
    revision, events, returned = evidence_events(db, run)
    states = {item["id"]: item["state"] for item in db.execute("SELECT id,state FROM jobs WHERE run=?", (run,))}
    observations, references = {}, {}
    expected, received, receipts = [], [], {}
    origins, carried_joins, starts, finishes = {run: events}, {}, {}, {}
    gates = set(plan["satisfaction"])
    review_jobs = set(plan["review"]["authors"])
    review_jobs.update(key for criterion in plan["review"]["criteria"] for key in criterion["evidence"])
    scope_receipts = {item["job"]: item for item in combined["edits"]} if combined else {}
    candidate_checks = {job["id"] for job in plan["jobs"] if job.get("candidate")}
    quorum_owners = quorum.owners(plan)
    try:
        quorum.verify_parallel_limits(db, run, plan)
    except (ValueError, KeyError, TypeError):
        issues.append("Approved optional group occupancy could not be verified")
    try:
        contracts.verify_group_limits(db, run, plan)
        contracts.managed_children(db, run, plan)
        contracts.require_child_allowance(db, plan, run)
    except (ValueError, KeyError, TypeError):
        issues.append("Approved nested resource or managed child allowance could not be verified (including cumulative claim replay)")
    for job in plan["jobs"]:
        key = job["id"]
        state = states.get(key, "missing")
        info = dict(seat=job["seat"], kind=job["kind"], state=state, author=key in plan["review"]["authors"],
                    attempt=None, observation=None)
        observations[key] = info
        try:
            attempt, origin_plan, provenance = journal.job_attempt(db, run, plan, job)
        except ValueError as error:
            issues.append(f"{key}: {error}")
            continue
        if attempt:
            info["attempt"] = attempt["id"]
        if row["state"] == "satisfied" and state == "skipped" and key not in gates and not attempt:
            continue
        if "timeout_seconds" in job.get("quorum", {}) and state == "blocked":
            timeouts = [e for e in journal.matching_events(db, run, kind="job-blocked")
                        if e["job"] == key and "quorum_timeout" in e["details"]]
            if timeouts:
                try:
                    timeout, = timeouts
                    info["quorum_timeout"] = quorum.timeout_proof(db, run, job, timeout)
                    if quorum.available_only(job):
                        quorum.verify_reports(project, db, run, info["quorum_timeout"], plan=plan)
                except (ValueError, KeyError, TypeError):
                    issues.append(f"{key}: approved quorum timeout could not be verified")
        if key in quorum_owners and state == "blocked":
            closures = [e for e in journal.matching_events(db, run, kind="job-blocked")
                        if e["job"] == key and "quorum_closed" in e["details"]]
            if closures:
                try:
                    closure, = closures
                    info["quorum_closed"] = quorum.closure_proof(db, run, plan, job, closure)
                except (ValueError, KeyError, TypeError):
                    issues.append(f"{key}: approved optional slot closure could not be verified")
        if key in quorum_owners:
            requests = [e for e in journal.matching_events(db, run, kind="control-accepted")
                        if e["job"] == key and e["details"].get("action") == "cancel-slot"]
            if requests or (attempt and state == "cancelled" and row["state"] != "cancelled"):
                try:
                    if attempt is None:
                        raise ValueError("Missing cancelled attempt")
                    terminal, = [e for e in journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-cancelled")
                                 if e["job"] == key and "slot_cancellation" in e["details"]]
                    if len(requests) != 1 or state != "cancelled":
                        raise ValueError("Optional cancellation did not settle as requested")
                    info["slot_cancellation"] = quorum.cancelled_attempt_proof(project, db, run, plan, job, terminal)
                except (ValueError, KeyError, TypeError, OSError):
                    issues.append(f"{key}: optional active cancellation could not be verified")
            elif state == "cancelled" and not attempt:
                try:
                    withdrawal, = [e for e in journal.matching_events(db, run, kind="job-cancelled")
                                   if e["job"] == key and "quorum_withdrawal" in e["details"]]
                    info["quorum_withdrawal"] = quorum.withdrawal_proof(project, db, run, plan, job, withdrawal)
                except (ValueError, KeyError, TypeError, OSError):
                    if row["state"] != "cancelled":
                        issues.append(f"{key}: optional withdrawal could not be verified")
        if "request_gate" in job and (attempt or state == "skipped"):
            try:
                info["request_gate"] = quorum.request_proof(project, db, run, plan, job, attempt["id"] if attempt else None)
            except (ValueError, KeyError, TypeError):
                issues.append(f"{key}: approved request selection could not be verified")
        if ("observer_trigger" in job or "adaptive_gate" in job) and (attempt or state == "skipped"):
            from . import collective
            try:
                info[collective.conditional_field(job)] = collective.observer_proof(db, run, job, attempt["id"] if attempt else None, project=project, plan=plan)
                if state == "skipped" and not attempt:
                    continue
            except (ValueError, KeyError, TypeError, OSError):
                issues.append(f"{key}: approved conditional activation threshold could not be verified")
        if (key in quorum_owners and states.get(quorum_owners[key]) == "passed" and
                state in ("failed", "blocked", "skipped", "cancelled")):
            info["optional_quorum_member"] = True
            continue
        prior_check = row["state"] == "completed" and state == "failed" and key in gates - review_jobs
        if prior_check:
            info["satisfaction_check"] = True
        elif state != "passed":
            issues.append(f"{key}: job {state}")
        if not attempt:
            issues.append(f"{key}: missing attempt")
            continue
        origin_run = attempt["run"]
        if origin_run not in origins:
            _, origins[origin_run], _ = evidence_events(db, origin_run)
        lifecycle = origins[origin_run]
        origin = lifecycle["attempt-started"].get(attempt["id"], [])
        if len(origin) != 1 or origin[0]["job"] != key or origin[0]["details"].get("seat") != job["seat"]:
            issues.append(f"{key}: missing, duplicate or invalid attempt ownership")
            continue
        starts[key] = origin[0]["cursor"]
        if state != attempt["state"] or state not in ("passed", "failed"):
            issues.append(f"{key}: stale or unavailable attempt")
            continue
        try:
            output = json.loads(attempt["result"]) if attempt["result"] else None
            if not isinstance(output, dict):
                raise ValueError("Expected an attempt result object")
            journal.verify_carried(output, provenance)
        except (ValueError, TypeError):
            issues.append(f"{key}: invalid attempt result")
            continue
        exp, rec, pins = ((expected, received, receipts) if not provenance else
                          carried_joins.setdefault(origin_run, ([], [], {})))
        if job["kind"] == "tool":
            slot, observation, issue = tool_observation(project, project_db, origin_plan, origin_run, job,
                                                        attempt["id"], output.get("receipt"),
                                                        [] if prior_check else rec,
                                                        {} if prior_check else pins, combined=combined)
            if not prior_check:
                exp.append(slot)
            if issue:
                issues.append(f"{key}: {issue}")
                continue
            receipt = observation["receipt"]
            if (state == "passed") != (receipt["disposition"] == "pass"):
                issues.append(f"{key}: invalid tool receipt disposition for attempt state")
                continue
            reference = dict(receipt=receipt["id"])
        elif "mcp" in job:
            slot, observation, issue = native_observation(project, project_db, origin_plan, origin_run, job,
                                                          attempt["id"], output, rec, pins)
            exp.append(slot)
            if issue:
                issues.append(f"{key}: {issue}")
                continue
            receipt = observation["receipt"]
            if (state == "passed") != (receipt["disposition"] == "pass"):
                issues.append(f"{key}: invalid native MCP receipt disposition for attempt state")
                continue
            reference = dict(receipt=receipt["id"], candidate=observation["report"]["sha256"],
                             mcp=digest(observation["mcp"]))
        elif state == "passed" and job["kind"] == "edit":
            patch = output.get("patch")
            try:
                root = scheduler.attempt_path(project, origin_run, attempt["id"])
                edits.verify(project, root, origin_plan, origin_run, job, attempt["id"], patch)
            except (OSError, ValueError, KeyError, TypeError):
                issues.append(f"{key}: missing or invalid patch receipt or approved inputs")
                continue
            observation = dict(patch=patch)
            reference = dict(patch=patch["id"])
            if key in scope_receipts:
                scope = output.get("scope")
                if not isinstance(scope, dict) or scope["id"] != scope_receipts[key]["scope"]:
                    issues.append(f"{key}: missing or invalid edit change-scope receipt")
                    continue
                include_scope(scope, exp, rec, pins)
                observation["scope"] = scope
        elif state == "passed":
            try:
                observation = report_observation(project, origin_run, job, attempt["id"], output.get("candidate"))
                if quorum.typed_reply(plan, job):
                    info["typed_reply"] = quorum.response_proof(project, db, run, plan, job, attempt["id"])
            except (OSError, ValueError, KeyError, TypeError, UnicodeError):
                issues.append(f"{key}: missing or invalid candidate report or approved inputs")
                continue
            reference = dict(candidate=observation["report"]["sha256"])
        else:
            continue
        finished = lifecycle["attempt-" + state].get(attempt["id"], [])
        if not (len(finished) == 1 and finished[0]["job"] == key and
                all(finished[0]["details"].get(field) == value for field, value in reference.items())):
            issues.append(f"{key}: missing, duplicate or invalid attempt result event")
            continue
        if job.get("candidate") or "acceptance" in job or candidate_checks.intersection(job["needs"]):
            if not combined or output.get("delivery") != combined["id"] or (
                    finished[0]["details"].get("delivery") != combined["id"]):
                issues.append(f"{key}: attempt does not belong to the exact combined candidate")
                continue
            observation["delivery"] = combined["id"]
        if "acceptance" in job:
            dispatched = events["attempt-dispatched"].get(attempt["id"], [])
            try:
                proof = delivery.acceptance_proof(run, job, attempt["id"], combined, observation["report"]["sha256"])
            except ValueError:
                proof = None
            if (proof is None or output.get("acceptance_proof") != proof or
                    finished[0]["details"].get("acceptance_proof") != proof["id"] or
                    len(dispatched) != 1 or dispatched[0]["job"] != key or
                    dispatched[0]["details"].get("permission_profile") != job["acceptance_profile"] or
                    dispatched[0]["details"].get("seat") != job["seat"] or
                    any(event["details"].get("stage") == "tool-observed"
                        for event in events["attempt-progress"].get(attempt["id"], []))):
                issues.append(f"{key}: source-blind acceptance proof or permission profile could not be verified")
                continue
            observation["acceptance_proof"] = proof
        if "merge" in job:
            from . import candidate_lifecycle
            try:
                proof = candidate_lifecycle.proof(origin_plan, job, output["patch"])
                if (not combined or combined["target"] != proof["target"] or output.get("merge") != proof or
                        finished[0]["details"].get("merge") != digest(proof) or
                        lifecycle["attempt-dispatched"].get(attempt["id"], [])):
                    raise ValueError("Deterministic merge proof changed")
            except (ValueError, KeyError, TypeError):
                issues.append(f"{key}: deterministic merge proof could not be verified")
                continue
            observation["merge"] = proof
        elif "context" in job:
            dispatched = lifecycle["attempt-dispatched"].get(attempt["id"], [])
            try:
                proof = context_observation(project, db, origin_plan, origin_run, job, attempt["id"], combined,
                                            historical=historical)
                dispatch, = dispatched
                if (dispatch["job"] != key or dispatch["details"].get("seat") != job["seat"]
                        or dispatch["details"].get("context_proof") != proof
                        or finished[0]["details"].get("context_proof") != proof["id"]
                        or output.get("context_proof") != proof):
                    raise ValueError("The dispatched context proof changed")
            except (StopIteration, OSError, ValueError, KeyError, TypeError, UnicodeError):
                issues.append(f"{key}: approved context proof could not be verified")
                continue
            observation["context_proof"] = proof
        info["observation"] = inline_observation(observation)
        if provenance:
            info["origin"] = provenance
        references[key] = dict(job=key, attempt=attempt["id"], **reference)
        finishes[key] = finished[0]["cursor"]

    invalid_handoffs = set()
    for job in plan["jobs"]:
        key = job["id"]
        if key not in references:
            continue
        origin_run = observations[key].get("origin", {}).get("run", run)
        try:
            declared = quorum.dependencies(db, origin_run, job, references[key]["attempt"])
        except (ValueError, KeyError, TypeError):
            issues.append(f"{key}: approved optional quorum could not be verified")
            observations[key]["observation"] = None
            invalid_handoffs.add(key)
            continue
        disclosed = [dep for dep in context.content_dependencies(job) if dep in declared]
        handoffs = origins[origin_run]["dependency-handoff"].get(references[key]["attempt"], [])
        recorded = [item["details"].get("inputs") for item in handoffs if item["job"] == key]
        wanted = [[references[dep] for dep in disclosed if dep in references]] if disclosed else []
        if any(dep not in references for dep in declared) or recorded != wanted or len(handoffs) != len(wanted):
            issue = "missing, stale or duplicate prerequisite handoff"
        elif any(finishes[dep] >= starts[key] for dep in declared if dep not in disclosed):
            issue = "order-only prerequisite did not pass before this attempt"
        else:
            continue
        issues.append(f"{key}: {issue}")
        observations[key]["observation"] = None
        invalid_handoffs.add(key)

    affected = recovery.affected_by(plan, invalid_handoffs) - invalid_handoffs
    for key in sorted(affected.intersection(references)):
        issues.append(f"{key}: prerequisite evidence could not be verified")
        observations[key]["observation"] = None

    for key, returned_at in returned.items():
        job = observations.get(key)
        if job and job["state"] == "passed" and job["observation"] is not None:
            if starts[key] > returned_at:
                continue
        issues.append(f"{key}: returned job needs a fresh verified successful attempt")

    if combined:
        include_scope(combined["scope"], expected, received, receipts)
    join_inputs = dict(expected=expected, received=received)
    join = check_evidence(join_inputs, receipts.get, dict(assignment=plan["assignment"]["id"], plan_revision=run),
                          scheduled=True)
    issues.extend(join["outputs"]["issues"])
    result = dict(tool=JOIN, input_sha256=digest(join_inputs), **join, **join_inputs)
    if carried_joins:
        result["carried"] = {}
        for origin, (slots, ids, records) in carried_joins.items():
            if slots or ids:
                inputs = dict(expected=slots, received=ids)
                checked = check_evidence(inputs, records.get, dict(assignment=plan["assignment"]["id"],
                                         plan_revision=origin), scheduled=True)
                result["carried"][origin] = dict(input_sha256=digest(inputs), **checked, **inputs)
                issues.extend(checked["outputs"]["issues"])
                if checked["disposition"] != "pass":
                    result["disposition"] = "fail"
                    result["outputs"]["issues"] = sorted(set(result["outputs"]["issues"] + checked["outputs"]["issues"]))
    return revision, observations, result


def include_scope(scope, expected, received, receipts):
    expected.append({key: scope[key] for key in ("seat", "tool", "attempt", "revision", "input_sha256")})
    received.append(scope["id"])
    receipts[scope["id"]] = {key: value for key, value in scope.items() if key != "id"}


def criterion_status(jobs):
    if any(job["observation"] is None for job in jobs):
        return "unverified"
    if any(job["state"] == "failed" for job in jobs):
        return "failed"
    return "passed" if any("receipt" in job["observation"] for job in jobs) else "reported"


def finding_resolutions(plan, handoff, findings):
    """Resolve exact verification subjects with fresh verified evidence in the successor."""
    if handoff["issues"] or handoff["state"] not in ("completed", "satisfied"):
        return {}
    jobs = {job["id"]: job for job in plan["jobs"]}
    criteria = {item["id"]: item for item in plan["review"]["criteria"]}
    observed = handoff["jobs"]

    def fresh(key):
        item = observed[key]
        return item["state"] == "passed" and item["observation"] is not None and "origin" not in item

    verified = {}
    for finding in findings:
        subject = finding.get("subject")
        if not subject:
            continue
        key = subject["key"]
        if subject["kind"] == "job":
            matching = jobs.get(key)
            evidence = [key]
        else:
            matching = criteria.get(key)
            evidence = matching["evidence"] if matching else []
        if matching and digest(matching) == subject["input_sha256"] and all(fresh(job) for job in evidence):
            verified[finding["id"]] = {job: observed[job]["attempt"] for job in evidence}
    return verified


def finding_dispositions(db, run, plan, *, excluding=None):
    """Retain the first explicit disposition with its original review identity."""
    dispositions = dict(plan.get("amendment", {}).get("dispositions", {}))
    for row in db.execute("SELECT document FROM events WHERE run=? ORDER BY cursor", (run,)):
        event = json.loads(row["document"])
        if event["kind"] != "review-verdict":
            continue
        decision = event["details"]
        if excluding is not None and decision["evidence_revision"] == excluding:
            continue
        for key, note in decision.get("dispositions", {}).items():
            dispositions.setdefault(key, dict(run=run, event=event["id"], handoff=decision["handoff"],
                                              by=decision["by"], note=note))
    return dispositions


def build_handoff(project, db, project_db, run, row, *, historical=False):
    plan = json.loads(row["plan"])
    if "review" not in plan:
        raise ValueError("This run has no approved review checkpoint")
    review = plan["review"]
    issues = []
    if not closed_for_review(db, run, row):
        issues.append("The run has not closed for review")
    successor = journal.superseded_by(db, run)
    if not (historical or successor):
        from . import tasks
        try:
            problem = tasks.dispatch_problem(db, run, plan, reviewing=True)
        except (ValueError, KeyError, TypeError):
            problem = "The current task owner or instructions could not be verified"
        if problem:
            issues.append(problem)
        try:
            if source.head(project) != plan["commit"]:
                issues.append("stale project HEAD")
            if not matches_ticket(project_db, plan["assignment"]):
                issues.append("stale assignment revision")
        except (OSError, ValueError):
            issues.append("The current project inputs could not be verified")
    if "origin" in plan.get("delegation", {}):
        from . import managed_requests
        try:
            managed_requests.require_admitted_origin(project, plan, db=db, project_db=project_db)
        except (ValueError, OSError, KeyError, TypeError):
            issues.append("Reviewed managed request origin could not be verified")
    for entry in review["candidates"]:
        try:
            candidate_bytes(project, entry)
        except (OSError, ValueError):
            issues.append("missing or invalid committed candidate " + entry["path"])
    combined = None
    if review.get("delivery") and closed_for_review(db, run, row):
        try:
            with delivery.resolve(project, db, run, plan) as (candidate, _, _):
                delivery.verify_seal(db, run, candidate)
                combined = candidate
        except (OSError, ValueError) as error:
            issues.append(str(error) if isinstance(error, delivery.DeliveryError) else "Combined candidate is invalid")
    revision, observations, join = job_evidence(project, db, project_db, run, row, plan, issues, combined=combined,
                                                historical=historical or bool(successor))
    criteria = []
    for criterion in review["criteria"]:
        state = criterion_status([observations[key] for key in criterion["evidence"]])
        criteria.append(dict(criterion, state=state))
        if state in ("unverified", "failed"):
            issues.append(f"{criterion['id']}: criterion {state}")
    handoff = dict(schema=1, run=run, commit=plan["commit"], evidence_revision=revision, state=row["state"],
                   assignment=dict(id=plan["assignment"]["id"], revision=plan["assignment"]["revision"],
                                   criteria=plan["assignment"]["criteria"]),
                   authors=review["authors"], reviewer=review["reviewer"], candidates=review["candidates"],
                   criteria=criteria, jobs=observations, join=join, issues=sorted(set(issues)))
    if review.get("delivery"):
        handoff["delivery"] = combined
    if "amendment" in plan:
        amendment = plan["amendment"]
        handoff["amendment"] = {key: amendment[key] for key in ("parent", "handoff", "historical_handoff",
                                                               "depth", "findings")}
        handoff["amendment"]["resolutions"] = finding_resolutions(plan, handoff, amendment["findings"])
        dispositions = finding_dispositions(db, run, plan, excluding=revision)
        if dispositions:
            handoff["amendment"]["dispositions"] = dispositions
    handoff_id = digest(handoff)
    decision = recorded_verdict(db, run)
    result = dict(handoff_id=handoff_id, handoff=handoff,
                  verdict=decision if decision and decision["handoff"] == handoff_id else None)
    if successor:
        result["superseded_by"] = successor
    return result


def public_report(report):
    handoff = report["handoff"]
    jobs = dict(handoff["jobs"])
    for key, job in jobs.items():
        observation = job["observation"] or {}
        if "mcp" in observation:
            visible = native_mcp.public_evidence(observation["mcp"])
            if visible is not observation["mcp"]:
                jobs[key] = dict(job, observation=dict(observation, mcp=visible))
    return dict(report, handoff=dict(handoff, jobs=jobs))


def received_matches(received, report):
    if (not isinstance(received, dict) or received.keys() != report.keys() or
            received["handoff_id"] != report["handoff_id"] or not isinstance(received["handoff"], dict)):
        return False
    verdict = received["verdict"]
    try:
        supplied = digest(received["handoff"])
        return (supplied == report["handoff_id"] or supplied == digest(public_report(report)["handoff"])) and (
            verdict is None or isinstance(verdict, dict) and digest(verdict) == digest(report["verdict"]))
    except (TypeError, ValueError, RecursionError):
        return False


def progress_receipt(project, run, *, expected=None):
    """Rebuild a small evidence receipt. It cannot approve a run or release an artifact."""
    if expected is not None:
        validate(HASH, expected, "progress receipt digest")
    workspace = journal.location(project)
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        report = build_handoff(project, db, project_db, run, row)
        handoff = report["handoff"]
        verdict = report["verdict"]
        specs = {job["id"]: job for job in plan["jobs"]}

        def evidence(key):
            info = handoff["jobs"][key]
            origin = info.get("origin", {}).get("run", run)
            identity = contracts.identity(plan, origin, specs[key])
            return dict(job=key, run=origin, task=identity["task"], agent=identity["agent"],
                        attempt=info["attempt"], observation_sha256=digest(info["observation"])
                        if info["observation"] is not None else None)

        checks = [dict(id=c["id"], state=c["state"], evidence=[evidence(job) for job in c["evidence"]])
                  for c in handoff["criteria"]]
        current = not report.get("superseded_by") and closed_for_review(db, run, row)
        if not current:
            state = "superseded" if report.get("superseded_by") else "in-progress"
        elif any(c["state"] == "failed" for c in checks):
            state = "failed"
        elif handoff["issues"] or not checks or handoff["state"] not in ("completed", "satisfied"):
            state = "unverified"
        elif any(c["state"] != "passed" for c in checks):
            state = "reported"
        else:
            state = "checks-passed"
        candidate = handoff.get("delivery")
        receipt = dict(version=2, run=run, handoff=report["handoff_id"], source_revision=plan["commit"],
                       assignment_revision=plan["assignment"]["revision"], evaluator_sha256=digest(plan["review"]),
                       candidate_tree=candidate["target"] if candidate else None,
                       candidate=dict(id=candidate["id"], commit=candidate["commit"],
                                      patch=candidate["sha256"], edits=candidate["edits"]) if candidate else None,
                       committed_files=[f["sha256"] for f in handoff["candidates"]],
                       checks=checks, state=state, issue_count=len(handoff["issues"]),
                       verdict=verdict["verdict"] if verdict else None, superseded_by=report.get("superseded_by"),
                       authority="evidence-only")
        key = digest(receipt)
        if expected is not None and (expected != key or not current):
            raise ValueError("Progress receipt changed or is no longer current")
        return dict(id=key, **receipt)


def inspect(project, run, *, received=None, export=None, export_handoff=None, export_patch=None):
    approved_digest = export_handoff if export_patch is None else export_patch
    if approved_digest is not None:
        validate(HASH, approved_digest, "handoff digest")
    workspace = journal.location(project)
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        report = build_handoff(project, db, project_db, run, row)
        if received is not None and (report.get("superseded_by") or not received_matches(received, report)):
            raise ValueError("The received review handoff is invalid or stale. Inspect the current handoff.")
        if export is not None or approved_digest is not None:
            decision = report["verdict"]
            if (report.get("superseded_by") or not decision or decision["verdict"] != "approved" or report["handoff"]["issues"] or
                    decision["handoff"] != report["handoff_id"]):
                raise ValueError("Export requires a current approved review handoff")
            if approved_digest is not None:
                if approved_digest != report["handoff_id"]:
                    raise ValueError("The review handoff changed. Export the exact current approved handoff digest.")
                if export_patch is not None:
                    combined = report["handoff"].get("delivery")
                    if not combined:
                        raise ValueError("This approved handoff has no combined patch")
                    plan = json.loads(row["plan"])
                    with delivery.resolve(project, db, run, plan) as (candidate, patch, _):
                        if candidate != combined:
                            raise ValueError("The exact reviewed combined candidate changed")
                        return delivery.export(candidate, patch, approved_digest)
                from .handoff_export import render
                return render(report, lambda key: stored(project_db, "tool_receipts", key))
            entry = next((item for item in report["handoff"]["candidates"] if item["path"] == export), None)
            if not entry:
                raise ValueError("Choose a committed candidate file from the reviewed handoff")
            return candidate_bytes(project, entry)
        return public_report(report)


def decide(project, run, *, handoff, verdict, by, note, jobs=(), dispositions=None):
    validate(HASH, handoff, "handoff digest")
    by = string(by, "human reviewer name", required=True, limit=80)
    note = string(note, "verdict note", required=True)
    if not isinstance(jobs, (list, tuple)):
        raise ValueError("Return jobs must be a list of job IDs")
    jobs = sorted(planner.keys(list(jobs), "returned job ID"))
    if verdict not in VERDICTS or verdict == "approved" and jobs:
        raise ValueError("Only a changes-requested verdict can return jobs")
    workspace = journal.location(project)
    with journal.transaction(workspace) as db, database(project, read_only=True) as project_db:
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        if journal.superseded_by(db, run):
            raise ValueError("This run has been superseded. Review its successor.")
        report = build_handoff(project, db, project_db, run, row)
        evidence = report["handoff"]
        if handoff != report["handoff_id"]:
            raise ValueError("The review handoff changed. Inspect the current handoff before recording a verdict.")
        _, _, admissions = registration.inspect(db, workspace, run)
        if not closed_for_review(db, run, row) or any(admission.run == run for admission in admissions):
            raise ValueError("Close the run before recording a verdict")
        plan = json.loads(row["plan"])
        if source.head(project) != plan["commit"] or not matches_ticket(project_db, plan["assignment"]):
            raise ValueError("The approved project inputs changed. Preview and approve a new plan.")
        author_seats = {evidence["jobs"][key]["seat"] for key in evidence["authors"]}
        author_names = {seat["display_name"].casefold() for seat in plan["assignment"]["team"]["nodes"]
                        if seat["id"] in author_seats}
        if by.casefold() in {name.casefold() for name in author_seats} | author_names:
            raise ValueError("The human reviewer must be independent of the author seats")
        if set(jobs) - evidence["jobs"].keys():
            raise ValueError("Choose returned jobs from the frozen handoff")
        for key in jobs:
            state = evidence["jobs"][key]["state"]
            if state not in RETURNABLE_STATES:
                raise ValueError(f"Returned job {key} has state {state} and cannot be retried")
        amendment = evidence.get("amendment", {})
        findings = {item["id"] for item in amendment.get("findings", [])}
        if dispositions is None:
            dispositions = {}
        if not isinstance(dispositions, dict) or dispositions.keys() - findings:
            raise ValueError("Choose finding dispositions from the current handoff")
        prior_dispositions = amendment.get("dispositions", {})
        if prior_dispositions.keys() & dispositions.keys():
            raise ValueError("These findings already have recorded review dispositions")
        dispositions = {key: string(reason, "finding disposition", required=True) for key, reason in dispositions.items()}
        if verdict == "approved" and (findings - dispositions.keys() - prior_dispositions.keys()
                                      - amendment.get("resolutions", {}).keys()):
            raise ValueError("Record a disposition for every open finding before approval")
        if verdict == "approved" and (row["state"] not in ("completed", "satisfied") or evidence["issues"]):
            raise ValueError("Approval requires verified evidence for every criterion and a successful run")
        decision = dict(handoff=handoff, verdict=verdict, by=by, note=note, jobs=jobs,
                        evidence_revision=evidence["evidence_revision"])
        if dispositions:
            decision["dispositions"] = dispositions
        current = recorded_verdict(db, run)
        if current and current != decision:
            raise ValueError("A verdict is already recorded for this evidence generation")
        if not current:
            if journal.dispatch_intent(db, run, row["state"], journal.revision(db, run)):
                raise Conflict(journal.PENDING_DISPATCH)
            journal.event(db, run, "review-verdict", **decision)
            db.commit()
        return public_report(dict(report, verdict=decision))


def configure(parser, _command):
    parser.add_argument("id", help="approved run digest")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--verify", metavar="FILE", help="verify a received handoff JSON file or - for stdin")
    actions.add_argument("--verdict", choices=VERDICTS, help="record a human review decision")
    actions.add_argument("--export-candidate", metavar="PATH", help="print a reviewed committed candidate as raw bytes")
    actions.add_argument("--export-handoff", metavar="DIGEST", help="print a bounded Markdown summary of an exact approval")
    actions.add_argument("--export-patch", metavar="DIGEST", help="print the patch for an exact approved combined handoff")
    parser.add_argument("--handoff", metavar="DIGEST", help="exact handoff ID required for a verdict")
    parser.add_argument("--by", help="human reviewer name")
    parser.add_argument("--note", help="verdict reasoning or requested changes")
    parser.add_argument("--return-job", action="append", default=[], metavar="JOB", help="return a job for retry")
    parser.add_argument("--dispose-finding", action="append", nargs=2, default=[], metavar=("FINDING", "REASON"),
                        help="record an explicit reviewer disposition for an open finding")


def execute(args, project):
    if args.verdict:
        dispositions = dict(args.dispose_finding)
        if len(dispositions) != len(args.dispose_finding):
            raise ValueError("Supply each finding disposition once")
        result = decide(project, args.id, handoff=args.handoff, verdict=args.verdict, by=args.by,
                        note=args.note, jobs=args.return_job, dispositions=dispositions)
    else:
        if any(value is not None for value in (args.handoff, args.by, args.note)) or args.return_job or args.dispose_finding:
            raise ValueError("Verdict options require --verdict")
        received = read_document(args.verify) if args.verify is not None else None
        if args.verify is not None and not isinstance(received, dict):
            raise ValueError("A received handoff must be a JSON object")
        result = inspect(project, args.id, received=received, export=args.export_candidate,
                         export_handoff=args.export_handoff, export_patch=args.export_patch)
        if args.export_candidate is not None or args.export_handoff is not None or args.export_patch is not None:
            sys.stdout.buffer.write(result)
            return 0
    print(json.dumps(result, indent=2))
    if not args.verdict and result["handoff"]["issues"]:
        return 2
    return 0
