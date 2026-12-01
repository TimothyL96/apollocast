"""Operator-approved fresh report actions, never hidden in-run reallocation.

The settled origin retains its attempts and budget. The new plan has its own
explicit one-activation contract. Only origin metadata and an authorized subset
of committed source may cross; no report, tools, native state or grant follows.
"""
import json
from contextlib import ExitStack
from pathlib import Path

from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, journal, planner, review

KINDS = ("replicate", "investigate", "reassign-settled", "escalate-fresh")


def request(raw):
    planner.known_fields(raw, ("kind", "run", "job"), (), "fresh action")
    if raw["kind"] not in KINDS:
        raise ValueError("Unsupported fresh action")
    validate(HASH, raw["run"], "origin run")
    validate(KEY, raw["job"], "origin job")
    return dict(raw)


def require_job(seat, job):
    if (job["kind"] != "harness" or seat.get("effective", {}).get("harness") != "codex" or
            set(seat["effective_context"]["inputs"]) - {"role_instructions", "source"} or job["needs"] or
            job.get("disclose") or any(field in job for field in ("mcp", "acceptance", "guidance", "observe_jobs", "adaptive_gate", "managed_reply", "restart_context"))):
        raise ValueError("Fresh action requires an ordinary isolated report with only role and approved source context")


def snapshot(project, workspace, assignment, commit, job, raw, *, db=None):
    selected = request(raw)
    with ExitStack() as stack:
        if db is None:
            db = stack.enter_context(journal.connection(workspace))
            db.execute("BEGIN")
        run = selected["run"]
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        if (not review.closed_for_review(db, run, row) or journal.superseded_by(db, run) or
                plan["assignment"] != assignment or plan["commit"] != commit or
                any(key in plan for key in ("amendment", "delegation", "delivery"))):
            raise ValueError("Fresh action requires a settled ordinary run at this exact assignment and source revision")
        origin = next((item for item in plan["jobs"] if item["id"] == selected["job"]), None)
        if (origin is None or origin["kind"] != "harness" or origin["seat"] == job["seat"] or
                any(field in origin for field in ("acceptance", "mcp", "observe_jobs", "adaptive_gate", "managed_reply", "fresh_action"))):
            raise ValueError("Choose a different eligible seat and ordinary origin report; descendant actions are unsupported")
        if not set(job["paths"]) <= set(origin["paths"]):
            raise ValueError("Fresh action cannot widen the origin source scope")
        if selected["kind"] == "replicate" and (job["instruction"] != origin["instruction"] or job["paths"] != origin["paths"] or
                job.get("retrieval_query") != origin.get("retrieval_query")):
            raise ValueError("Replication must retain the original explicit task, paths and query")
        attempt, _, carried = journal.job_attempt(db, run, plan, origin)
        state = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, origin["id"])).fetchone()
        if (not attempt or carried or not state or state["state"] != attempt["state"] or
                attempt["state"] not in ("passed", "failed", "blocked")):
            raise ValueError("Fresh action needs an exact current settled origin attempt")
        if selected["kind"] == "reassign-settled" and attempt["state"] not in ("failed", "blocked"):
            raise ValueError("Reassign only a settled unsuccessful job; use replication for a successful report")
        starts = list(journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-started"))
        ends = list(journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-"+attempt["state"]))
        if (len(starts) != 1 or len(ends) != 1 or starts[0]["job"] != origin["id"] or
                starts[0]["details"].get("seat") != origin["seat"] or ends[0]["job"] != origin["id"]):
            raise ValueError("Origin attempt ownership changed")
        refs = journal.evidence_references(json.loads(attempt["result"]))
        if any(ends[0]["details"].get(key) != value for key,value in refs.items()):
            raise ValueError("Origin evidence references changed")
        if attempt["state"] == "passed":
            review.candidate_report_bytes(project, run, attempt["id"], json.loads(attempt["result"])["candidate"])
        return dict(version=1, request=selected, origin_seat=origin["seat"], target=job["seat"], attempt=attempt["id"],
                    state=attempt["state"], terminal_event=ends[0]["id"], revision=journal.revision(db, run),
                    origin_job_sha256=digest(origin), origin_claims=dict(contracts.counts(db,run)),
                    authority="fresh-human-approval-outside-origin-envelope", coverage="metadata-only-no-origin-report")


def require_plan(plan):
    jobs = [job for job in plan["jobs"] if "fresh_action" in job]
    if not jobs:
        return
    contract = plan.get("work_contract", {})
    if (len(plan["jobs"]) != 1 or "review" not in plan or "amendment" in plan or "delegation" in plan or
            "retry_policy" in plan or contract.get("participation") != "exact" or contract.get("max_activations") != 1 or
            contract.get("max_attempts_per_job") != 1 or "architecture" not in plan["assignment"]["team"]):
        raise ValueError("Fresh action requires a separate exact one-activation reviewed plan")
    seat = next(item for item in plan["assignment"]["team"]["nodes"] if item["id"] == jobs[0]["seat"])
    require_job(seat, jobs[0])
    request(jobs[0]["fresh_action"]["request"])


def require_current(project, plan, *, db=None):
    require_plan(plan)
    for job in plan["jobs"]:
        if "fresh_action" in job and snapshot(project, Path(plan["workspace"]), plan["assignment"], plan["commit"], job,
                                               job["fresh_action"]["request"], db=db) != job["fresh_action"]:
            raise ValueError("Fresh action origin changed; preview and approve again")


def propose(project, run, options):
    planner.known_fields(options, ("kind", "job", "target"), ("instruction", "paths", "query"), "fresh action proposal")
    validate(KEY, options["target"], "target seat")
    selected = request(dict(kind=options["kind"], run=run, job=options["job"]))
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
    origin = next((job for job in plan["jobs"] if job["id"] == selected["job"]), None)
    if origin is None or origin["kind"] != "harness":
        raise ValueError("Unknown ordinary origin report")
    replicate = selected["kind"] == "replicate"
    job = dict(id="fresh-action", seat=options["target"], kind="harness", paths=options.get("paths", origin["paths"] if replicate else []),
               instruction=options.get("instruction", origin["instruction"] if replicate else ""), fresh_action=selected)
    query = options.get("query", origin.get("retrieval_query") if replicate else None)
    if query is not None:
        job["retrieval_query"] = query
    spec = dict(jobs=[job], review=dict(authors=[job["id"]], criteria=[dict(id="outcome", requested=plan["assignment"]["criteria"], evidence=[job["id"]])]),
                work_contract=dict(max_activations=1,max_attempts_per_job=1))
    fresh = planner.make_plan(project, plan["assignment"]["id"], spec, allow_unready=True)
    return dict(id=digest(fresh), spec=spec, assignment=plan["assignment"]["id"], revision=plan["assignment"]["revision"],
                origin=fresh["jobs"][0]["fresh_action"], approved=False, started=False)
