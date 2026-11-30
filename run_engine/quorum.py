"""Approved optional report barriers on the ordinary job DAG and journal.

A quorum selects the first N distinct verified passing report attempts in journal
order. The waiting continuation holds no process or claim. Its attempt-started
record pins the exact selection; later results cannot enter its context.
"""
import json

from tool_catalog.checks import HASH, KEY, validate
from . import journal

MAX_MEMBERS = 32


def normalize(raw):
    if not isinstance(raw, dict) or set(raw) != {"members", "minimum"}:
        raise ValueError("Quorum needs explicit members and minimum")
    members, minimum = raw["members"], raw["minimum"]
    if (not isinstance(members, list) or not 1 <= len(members) <= MAX_MEMBERS or
            any(not isinstance(key, str) for key in members) or len(set(members)) != len(members) or
            type(minimum) is not int or not 1 <= minimum <= len(members)):
        raise ValueError("Invalid quorum members or threshold")
    for key in members:
        validate(KEY, key, "quorum member job ID")
    return dict(members=list(members), minimum=minimum)


def ordinary(job):
    return job["kind"] == "harness" and not any(key in job for key in (
        "acceptance", "mcp", "observe_jobs", "managed_reply", "fresh_action", "restart_context"))


def owners(plan):
    return {key: job["id"] for job in plan["jobs"] for key in job.get("quorum", {}).get("members", [])}


def validate_plan(plan, required):
    """Every member is explicitly optional, and no hard dependency is weakened."""
    jobs = {job["id"]: job for job in plan["jobs"]}
    members = set()
    for job in jobs.values():
        if "quorum" not in job:
            continue
        q = normalize(job["quorum"])
        selected = set(q["members"])
        if (q != job["quorum"] or not ordinary(job) or job["id"] not in required or
                "architecture" not in plan["assignment"]["team"] or
                not selected <= set(job["needs"]) or not selected <= jobs.keys() or
                selected & required or selected & members):
            raise ValueError("Quorum requires an ordinary required graph report with distinct explicitly optional members")
        seats = {jobs[key]["seat"] for key in selected}
        if len(seats) != len(selected) or job["seat"] in seats:
            raise ValueError("Quorum members require distinct seats, separate from the continuation")
        for key in selected:
            member = jobs[key]
            if not ordinary(member) or "quorum" in member or not set(member["needs"]) <= required:
                raise ValueError("Quorum members must be ordinary optional reports with required prerequisites only")
            if any(key in other["needs"] for other in jobs.values() if other["id"] != job["id"]):
                raise ValueError("A quorum member cannot also be a hard dependency or another quorum member")
        members.update(selected)
    owner = owners(plan)
    for job in jobs.values():
        if "request_gate" not in job:
            continue
        source = job["request_gate"]
        reader = jobs.get(owner.get(job["id"]))
        route = job.get("graph_routes", {}).get(source, {})
        reply = reader.get("graph_routes", {}).get(job["id"], {}) if reader else {}
        if (job["id"] not in members or source not in required or source not in job["needs"] or
                not ordinary(jobs[source]) or "quorum" in jobs[source] or "request_gate" in jobs[source] or
                reader is None or jobs[source]["seat"] != reader["seat"] or
                source not in reader["needs"] or route.get("kind") != "request" or
                reply.get("kind") != "reply" or reply.get("request_job") != source or
                route.get("correlation") != reply.get("correlation")):
            raise ValueError("Request gate needs an optional quorum member, required requester and exact correlated reply to its continuation")
    return members


def state(job, states):
    """Ready, waiting, or impossible. Only declared optional edges may fail."""
    q = job.get("quorum", {})
    members = q.get("members", [])
    hard = [states[key] for key in job["needs"] if key not in members]
    if any(value not in ("pending", "running", "passed") for value in hard):
        return "blocked", "A prerequisite did not pass"
    if members:
        passed = sum(states[key] == "passed" for key in members)
        possible = sum(states[key] in ("pending", "running", "passed") for key in members)
        if possible < q["minimum"]:
            return "blocked", "Approved optional quorum cannot be reached"
        if passed < q["minimum"]:
            return "waiting", "Waiting for optional quorum"
    if any(value != "passed" for value in hard):
        return "waiting", "Waiting for prerequisites"
    return "ready", None


def _selection(db, run, job, *, before=None):
    """Use journal order, not timestamps, model confidence, or completion guesses."""
    q = normalize(job["quorum"])
    members = set(q["members"])
    starts, passed, seen = {}, [], set()
    for event in journal.matching_events(db, run):
        if event["id"] == before:
            break
        key, attempt = event.get("job"), event.get("attempt")
        if key not in members:
            continue
        if event["kind"] == "attempt-started":
            if attempt in starts:
                raise ValueError("Duplicate quorum member start")
            starts[attempt] = event
        elif event["kind"] == "attempt-passed":
            if key in seen or attempt not in starts or starts[attempt]["job"] != key:
                raise ValueError("Duplicate or unowned quorum member result")
            candidate = event["details"].get("candidate")
            validate(HASH, candidate, "quorum candidate digest")
            row = db.execute("SELECT job,state,result FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
            try:
                if (row is None or row["job"] != key or row["state"] != "passed" or
                        json.loads(row["result"])["candidate"]["sha256"] != candidate):
                    raise ValueError("Quorum result no longer matches its attempt")
            except (KeyError, TypeError, ValueError, RecursionError) as error:
                raise ValueError("Quorum result no longer matches its attempt") from error
            seen.add(key)
            passed.append(dict(job=key, attempt=attempt, event=event["id"], candidate=candidate))
    if len(passed) < q["minimum"]:
        raise ValueError("Approved optional quorum has not been reached")
    return dict(minimum=q["minimum"], selected=passed[:q["minimum"]], policy="first-passing-journal-order")


def verify_reports(project, db, run, selection):
    # Verify even metadata-only participants, without disclosing report content.
    from .review import candidate_report_bytes
    for item in selection["selected"]:
        row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=? AND state='passed'",
                         (run, item["attempt"], item["job"])).fetchone()
        try:
            candidate = json.loads(row["result"])["candidate"]
            if candidate["sha256"] != item["candidate"]:
                raise ValueError("Selected quorum report changed")
            candidate_report_bytes(project, run, item["attempt"], candidate)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
            raise ValueError("Selected quorum report could not be verified") from error


def claim(db, run, job):
    return _selection(db, run, job) if "quorum" in job else None


def proof(db, run, job, attempt):
    if "quorum" not in job:
        return None
    events = list(journal.matching_events(db, run, attempt=attempt, kind="attempt-started"))
    if len(events) != 1 or events[0]["job"] != job["id"] or events[0]["details"].get("seat") != job["seat"]:
        raise ValueError("Missing or duplicate quorum continuation claim")
    selection = _selection(db, run, job, before=events[0]["id"])
    if events[0]["details"].get("quorum") != selection:
        raise ValueError("Quorum selection changed after claim")
    return selection


def dependencies(db, run, job, attempt):
    if "quorum" not in job:
        return job["needs"]
    members = set(job["quorum"]["members"])
    selected = {item["job"] for item in proof(db, run, job, attempt)["selected"]} if attempt else set()
    return [key for key in job["needs"] if key not in members or key in selected]


def targets(plan, job):
    return [item["id"] for item in plan["jobs"] if item.get("request_gate") == job["id"]]


def request_selection(raw, allowed):
    """Only select already approved report slots; never interpret free text as an action."""
    from .structured_reports import strict_object
    value = strict_object(raw)
    selected = value.get("requests")
    if (set(value) != {"version", "requests", "report"} or type(value["version"]) is not int or
            value["version"] != 1 or not isinstance(value["report"], str) or not value["report"].strip() or
            not isinstance(selected, list) or any(not isinstance(key, str) for key in selected) or
            len(set(selected)) != len(selected) or not set(selected) <= set(allowed)):
        raise ValueError("Invalid approved request selection report")
    return selected


def request_decision(project, db, run, plan, job):
    """Reconstruct an exact, previously passing request report within this run."""
    from .review import candidate_report_bytes
    source = job["request_gate"]
    row = db.execute("SELECT id,job,state,result FROM attempts WHERE run=? AND job=?", (run, source)).fetchall()
    try:
        item, = row
        candidate = json.loads(item["result"])["candidate"]
        attempt = item["id"]
        started, = journal.matching_events(db, run, attempt=attempt, kind="attempt-started")
        finished, = journal.matching_events(db, run, attempt=attempt, kind="attempt-passed")
        source_spec = next(entry for entry in plan["jobs"] if entry["id"] == source)
        if (item["state"] != "passed" or started["job"] != source or finished["job"] != source or
                started["details"]["seat"] != source_spec["seat"] or
                finished["details"]["candidate"] != candidate["sha256"]):
            raise ValueError("Request report ownership changed")
        selected = request_selection(candidate_report_bytes(project, run, attempt, candidate), targets(plan, source_spec))
    except (OSError, ValueError, KeyError, TypeError, StopIteration, RecursionError) as error:
        raise ValueError("Approved request report could not be verified") from error
    return dict(source=source, attempt=attempt, event=finished["id"], report=candidate["sha256"],
                correlation=job["graph_routes"][source]["correlation"], selected=job["id"] in selected)


def request_proof(project, db, run, plan, job, attempt=None):
    decision = request_decision(project, db, run, plan, job)
    kind = "attempt-started" if attempt else "job-skipped"
    records = [e for e in journal.matching_events(db, run, attempt=attempt, kind=kind) if e["job"] == job["id"]]
    if len(records) != 1 or decision["selected"] != bool(attempt) or records[0]["details"].get("request_gate") != decision:
        raise ValueError("Approved request decision changed")
    # Even an otherwise valid later report cannot justify an earlier dispatch.
    ordered = [event["id"] for event in journal.matching_events(db, run)]
    if ordered.index(decision["event"]) >= ordered.index(records[0]["id"]):
        raise ValueError("Request decision precedes its source report")
    return decision
