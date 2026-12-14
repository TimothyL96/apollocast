"""Bounded structured restart of an ordinary report, not native session resume.

The existing retry control is the authority. Only immutable attempt metadata and
already selected prerequisite references enter the fresh user turn. Failed raw
native output is not retained or recovered. Never reset cumulative claims.
"""
import json

from tool_catalog.checks import digest
from . import context, contracts, journal, trace

VERSION = 3
MAX_HISTORY = 64


def enabled(job):
    return job.get("restart_context") == "structured"


def history(project, db, run, job, *, before=None, historical=False):
    rows = db.execute("SELECT id,state,result FROM attempts WHERE run=? AND job=? ORDER BY rowid", (run, job["id"])).fetchall()
    if len(rows) > MAX_HISTORY:
        raise ValueError("Structured restart history exceeds its bounded coverage")
    if before is not None:
        indices = [i for i, row in enumerate(rows) if row["id"] == before]
        expected_states = ("passed", "failed") if historical else ("running",)
        if len(indices) != 1 or rows[indices[0]]["state"] not in expected_states:
            raise ValueError("Structured restart needs the current admitted attempt")
        rows = rows[:indices[0]]
    result = []
    for row in rows:
        key, state = row["id"], row["state"]
        if state not in ("failed", "blocked", "interrupted", "deferred", "passed", "cancelled"):
            raise ValueError("Structured restart requires settled prior attempts")
        events = list(journal.matching_events(db, run, attempt=key))
        start = [e for e in events if e["kind"] == "attempt-started"]
        end = [e for e in events if e["kind"] == "attempt-" + state]
        # Recovery without matching terminal attempt evidence is not a verified restart.
        if (len(start) != 1 or len(end) != 1 or start[0]["job"] != job["id"] or
                start[0]["details"].get("seat") != job["seat"] or end[0]["job"] != job["id"]):
            raise ValueError("Prior attempt lifecycle evidence is incomplete")
        output = json.loads(row["result"])
        refs = journal.evidence_references(output)
        if state == "passed":
            from . import review
            review.candidate_report_bytes(project, run, key, output.get("candidate"))
        if any(end[0]["details"].get(name) != value for name, value in refs.items()):
            raise ValueError("Prior attempt evidence references changed")
        result.append(dict(attempt=key, state=state, start=start[0]["id"], end=end[0]["id"], references=refs))
    return result


def dependencies(project, db, run, plan, job):
    from . import foundation, scheduler
    keys = context.content_dependencies(job)
    if not keys:
        return []
    owners = {item["id"]: item for item in plan["jobs"]}
    if any(owners[key].get("candidate") or owners[key]["kind"] == "edit" or "mcp" in owners[key] for key in keys):
        raise ValueError("Structured restart does not yet support candidate or native-tool handoffs")
    items = scheduler.read_dependency_results(db, run, plan, dict(job, needs=keys), candidate_checks=())
    for item in items:
        foundation.verify_origin(db, run, owners[item["job"]], item)
    scheduler.dependency_content(project, plan, run, items, request_target=job)
    return [dict(job=item["job"], attempt=item["attempt"], origin_run=item.get("origin_run", run),
                 references=journal.evidence_references(item)) for item in items]


def journal_pin(db, run, plan, *, through=None):
    """Pin the exact bounded retained prefix, not just the latest control ID.

    No transcript or provider reasoning is copied into the continuation.
    The existing journal remains the canonical event source.
    """
    if through is None:
        through = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
    if type(through) is not int or through <= 0:
        raise ValueError("Structured restart has no valid journal watermark")
    rows, complete = trace.trace_window(db, run, through)
    specs = {item["id"]: item for item in plan["jobs"]}
    if (not complete or not rows or rows[-1]["cursor"] != through or
            any(trace.decode(row, run, specs) is None for row in rows)):
        raise ValueError("Structured restart journal prefix is incomplete")
    return dict(through=through, count=len(rows), sha256=digest([
        [row["cursor"], row["id"], row["document"]] for row in rows]))


def capture(project, db, run, plan, job, *, revision, requeued):
    prior = history(project, db, run, job)
    if not prior or prior[-1]["state"] not in ("failed", "blocked", "interrupted", "passed"):
        raise ValueError("Structured restart needs retained, settled prior attempt evidence")
    contracts.verify_group_limits(db, run, plan)
    used = contracts.counts(db, run)
    manifest = dict(version=VERSION, run=run, job=job["id"], input_sha256=digest(job),
                    source_revision=plan["commit"], revision=revision, previous=prior,
                    identity=contracts.bound_identities(plan, run)[job["id"]],
                    journal=journal_pin(db, run, plan),
                    dependencies=dependencies(project, db, run, plan, job), claims=dict(used),
                    requeued=sorted(requeued), contract_sha256=digest(plan.get("work_contract")),
                    goal_sha256=digest({k: plan["assignment"][k] for k in ("title", "criteria")}))
    return dict(id=digest(manifest), manifest=manifest)


def require_checkpoint(project, db, run, plan, job, record, *, attempt=None, historical=False):
    manifest = record["manifest"]
    if (record.get("id") != digest(manifest) or digest(plan) != run or type(manifest.get("version")) is not int or
            manifest["version"] not in (1, 2, VERSION) or manifest["run"] != run or
            manifest["job"] != job["id"] or manifest["input_sha256"] != digest(job) or
            manifest["source_revision"] != plan["commit"] or
            manifest["contract_sha256"] != digest(plan.get("work_contract")) or
            manifest["goal_sha256"] != digest({k: plan["assignment"][k] for k in ("title", "criteria")})):
        raise ValueError("Structured restart checkpoint changed")
    if manifest["version"] == VERSION:
        if manifest.get("identity") != contracts.bound_identities(plan, run)[job["id"]]:
            raise ValueError("Structured restart identity changed")
    elif "identity" in manifest:
        raise ValueError("Legacy structured restart identity changed")
    if manifest["version"] == 1 and not historical:
        raise ValueError("Legacy structured restart lacks a verified journal watermark; a new approved continuation is required")
    observed = history(project, db, run, job, before=attempt, historical=historical)
    prior = manifest["previous"]
    if observed[:len(prior)] != prior or any(item["state"] != "deferred" for item in observed[len(prior):]):
        raise ValueError("Structured restart attempt history changed")
    if dependencies(project, db, run, plan, job) != manifest["dependencies"]:
        raise ValueError("Structured restart prerequisite evidence changed")
    if manifest["version"] >= 2:
        pin = manifest.get("journal", {})
        if journal_pin(db, run, plan, through=pin.get("through")) != pin:
            raise ValueError("Structured restart journal prefix changed")
        if attempt is None:
            for row in db.execute("SELECT document FROM events WHERE run=? AND cursor>? ORDER BY cursor", (run, pin["through"])):
                event = json.loads(row[0])
                details = event["details"]
                if event["kind"] in ("control-stale", "control-rejected"):
                    continue
                if (event["kind"] != "control-accepted" or event["job"] != job["id"] or
                        details.get("action") != "retry" or details.get("structured_restart") != record or
                        details.get("expected") != manifest["revision"]):
                    raise ValueError("Structured restart journal changed before admission")
    contracts.verify_group_limits(db, run, plan)
    used = contracts.counts(db, run)
    if any(used.get(key, 0) < count for key, count in manifest["claims"].items()):
        raise ValueError("Structured restart cumulative claims regressed")
    if attempt is None and (dict(used) != manifest["claims"] or observed != prior):
        raise ValueError("Structured restart changed before admission")


def for_attempt(project, db, run, plan, job, attempt, *, historical=False):
    if not enabled(job):
        return None
    # Find the last actually admitted retry for this job. An initial activation
    # stays cold. A pause/resume after a deferred retry retains its checkpoint.
    # Reconstruct only the admission preceding this attempt, never a later
    # retry control. For review the current attempt is already settled.
    events = []
    for event in journal.matching_events(db, run):
        if event["kind"] == "attempt-started" and event["attempt"] == attempt:
            break
        events.append(event)
    else:
        raise ValueError("Structured restart attempt start is unavailable")
    controls = {event["id"]: event for event in events if event["kind"] == "control-accepted"
                and event["details"].get("action") == "retry" and job["id"] in event["details"].get("requeued", [])}
    admitted = [controls[e["details"]["intent"]] for e in events if e["kind"] == "run-started"
                and e["details"].get("intent") in controls]
    if not admitted:
        return None
    control = admitted[-1]
    record = control["details"].get("structured_restart")
    # Descendant jobs are ordinary cold activations; never give them a root's checkpoint.
    if control["job"] != job["id"]:
        return None
    if not record:
        raise ValueError("The admitted structured restart lacks its checkpoint")
    if (record["manifest"]["revision"] != control["details"]["expected"] or
            record["manifest"]["requeued"] != control["details"]["requeued"]):
        raise ValueError("Structured restart approval changed")
    require_checkpoint(project, db, run, plan, job, record, attempt=attempt, historical=historical)
    manifest = record["manifest"]
    return dict(checkpoint=record["id"], previous=manifest["previous"],
                source_revision=manifest["source_revision"],
                lifecycle="fresh-activation-not-native-resume")
