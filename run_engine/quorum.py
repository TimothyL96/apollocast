"""Approved optional report barriers on the ordinary job DAG and journal.

A quorum selects the first N distinct verified passing report attempts in journal
order. The waiting continuation holds no process or claim. Its attempt-started
record pins the exact selection; later results cannot enter its context.
"""
import json
import hashlib
from datetime import datetime, timedelta

from tool_catalog.checks import HASH, KEY, digest, validate
from . import journal

MAX_MEMBERS = 32
MAX_TYPED_REPLY_BYTES = 1024
REPLY_STATUSES = ("available", "unavailable", "denied", "unknown", "stale")


def normalize(raw):
    if not isinstance(raw, dict) or not {"members", "minimum"} <= set(raw) <= {"members", "minimum", "timeout_seconds", "max_parallel", "reply_format", "selection", "required_available"}:
        raise ValueError("Quorum needs explicit members and minimum")
    members, minimum = raw["members"], raw["minimum"]
    if (not isinstance(members, list) or not 1 <= len(members) <= MAX_MEMBERS or
            any(not isinstance(key, str) for key in members) or len(set(members)) != len(members) or
            type(minimum) is not int or not 1 <= minimum <= len(members)):
        raise ValueError("Invalid quorum members or threshold")
    for key in members:
        validate(KEY, key, "quorum member job ID")
    result = dict(members=list(members), minimum=minimum)
    if "timeout_seconds" in raw:
        timeout = raw["timeout_seconds"]
        if type(timeout) is not int or not 1 <= timeout <= 1800:
            raise ValueError("Quorum timeout must be one to 1800 seconds")
        result["timeout_seconds"] = timeout
    if "max_parallel" in raw:
        cap = raw["max_parallel"]
        if type(cap) is not int or not 1 <= cap <= len(members):
            raise ValueError("Quorum parallel limit must be one to the member count")
        result["max_parallel"] = cap
    if "reply_format" in raw:
        if raw["reply_format"] != "status-v1":
            raise ValueError("Unsupported quorum reply format")
        result["reply_format"] = "status-v1"
    if "selection" in raw:
        if raw["selection"] != "reported-available" or result.get("reply_format") != "status-v1":
            raise ValueError("Availability selection requires exact typed responses")
        result["selection"] = raw["selection"]
    if "required_available" in raw:
        named = raw["required_available"]
        if (result.get("selection") != "reported-available" or not isinstance(named, list) or
                not 1 <= len(named) <= minimum or any(key not in members for key in named) or
                len(set(named)) != len(named)):
            raise ValueError("Required available replies must be distinct typed members within the threshold")
        result["required_available"] = list(named)
    return result


def ordinary(job):
    return job["kind"] == "harness" and not any(key in job for key in (
        "acceptance", "mcp", "observe_jobs", "adaptive_gate", "managed_reply", "fresh_action", "restart_context"))


def owners(plan):
    return {key: job["id"] for job in plan["jobs"] for key in job.get("quorum", {}).get("members", [])}


def parallel_wait(plan, states, key):
    """Return the occupied optional slots when the approved group cap is full.

    Uncertain process ownership remains occupied. This is an additional cap,
    never a replacement for workspace, project, run or cumulative limits.
    """
    owner = owners(plan).get(key)
    if owner is None:
        return []
    q = next(job["quorum"] for job in plan["jobs"] if job["id"] == owner)
    cap = q.get("max_parallel")
    if cap is None:
        return []
    active = [member for member in q["members"] if states.get(member) in ("running", "lease-unconfirmed")]
    return active if len(active) >= cap else []


def validate_request_capacity(jobs):
    """Check joint feasibility across continuations with shared requesters.

    Each optional slot carries one unit of capacity from its source to its
    reader. Augmenting paths let a flexible reader yield a scarce source to
    another reader. This is a preview check only. No requests are selected.
    """
    caps = {key: job["max_requests"] for key, job in jobs.items() if "max_requests" in job}
    if not caps:
        return
    from collections import Counter, defaultdict, deque
    residual = defaultdict(Counter)
    reserved = Counter()
    supply, sink = "supply", "sink"
    needed = 0
    for key, reader in jobs.items():
        if "quorum" not in reader:
            continue
        quorum = reader["quorum"]
        # A named reply cannot be replaced by another member, even from
        # the same requester. Allocate it before routing flexible demand.
        named = set(quorum.get("required_available", []))
        reserved.update(jobs[member].get("request_gate") for member in named)
        sources = [jobs[member].get("request_gate") for member in quorum["members"] if member not in named]
        limited = [source for source in sources if source in caps]
        demand = max(0, quorum["minimum"] - len(named) - (len(sources) - len(limited)))
        needed += demand
        residual[("reader", key)][sink] = demand
        for source in limited:
            residual[("source", source)][("reader", key)] += 1
    for key, cap in caps.items():
        node = ("source", key)
        if type(cap) is not int or not 1 <= cap <= reserved[key] + sum(residual[node].values()):
            raise ValueError("Request limit must be between one and the number of approved targets")
        if reserved[key] > cap:
            raise ValueError("Request limit cannot cover all required available replies")
        residual[supply][node] = cap - reserved[key]
    while needed:
        parent = {supply: None}
        queue = deque([supply])
        while queue and sink not in parent:
            node = queue.popleft()
            for target, amount in residual[node].items():
                if amount and target not in parent:
                    parent[target] = node
                    queue.append(target)
        if sink not in parent:
            raise ValueError("Request limit makes the approved reply threshold unreachable")
        node = sink
        while node != supply:
            prior = parent[node]
            residual[prior][node] -= 1
            residual[node][prior] += 1
            node = prior
        needed -= 1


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
    formats = {}
    for job in jobs.values():
        if "request_payload" in job and (job["request_payload"] != "addressed" or "request_gate" not in job):
            raise ValueError("Addressed payload needs an approved request gate")
        if "request_gate" not in job:
            continue
        source = job["request_gate"]
        reader = jobs.get(owner.get(job["id"]))
        route = job.get("graph_routes", {}).get(source, {})
        reply = reader.get("graph_routes", {}).get(job["id"], {}) if reader else {}
        if (job["id"] not in members or source not in required or source not in job["needs"] or
                not ordinary(jobs[source]) or "request_gate" in jobs[source] or
                reader is None or jobs[source]["seat"] != reader["seat"] or
                source not in reader["needs"] or route.get("kind") != "request" or
                reply.get("kind") != "reply" or reply.get("request_job") != source or
                route.get("correlation") != reply.get("correlation")):
            raise ValueError("Request gate needs an optional quorum member, required requester and exact correlated reply to its continuation")
        addressed_format = job.get("request_payload") == "addressed"
        if formats.setdefault(source, addressed_format) != addressed_format:
            raise ValueError("All slots from one requester must use the same request format")
        if addressed_format and (route.get("pass_on") != "full-authorized" or
                                  "retrieval_query" in job):
            raise ValueError("Addressed payload requires an untransformed authorized request route")
    validate_request_capacity(jobs)
    for reader in jobs.values():
        q = reader.get("quorum", {})
        if q.get("reply_format") != "status-v1":
            continue
        selected = set(q["members"])
        if (set(reader.get("disclose", [])) != selected or "retrieval_query" in reader or
                any(jobs[key].get("request_payload") != "addressed" or not jobs[key].get("request_gate") or
                    reader.get("graph_routes", {}).get(key, {}).get("kind") != "reply" or
                    reader["graph_routes"][key].get("pass_on") != "full-authorized" for key in selected)):
            raise ValueError("Typed replies require exclusively disclosed addressed requests and untransformed correlated reply routes")
    return members


def available_only(job):
    return job.get("quorum", {}).get("selection") == "reported-available"


def recorded_wait(job):
    return available_only(job) or job.get("wait_for_requests", False)


def state(job, states, *, db=None, run=None):
    """Ready, waiting, or impossible. Only declared optional edges may fail."""
    if "observer_trigger" in job or "adaptive_gate" in job:
        if any(states[key] not in ("passed", "failed", "blocked", "cancelled", "interrupted", "skipped") for key in job["needs"]):
            return "waiting", "Waiting for scoped terminal observations"
        return "ready", None
    q = job.get("quorum", {})
    members = q.get("members", [])
    hard = [states[key] for key in job["needs"] if key not in members]
    if any(value not in ("pending", "running", "passed") for value in hard):
        return "blocked", "A prerequisite did not pass"
    if members and recorded_wait(job):
        # Availability is an explicit response selection rule, not evidence
        # of truth. Evaluate from the same retained snapshot as readiness.
        if any(value != "passed" for value in hard):
            return "waiting", "Waiting for prerequisites"
        if db is None or run is None:
            raise ValueError("Availability selection needs retained journal evidence")
        try:
            selection = _selection(db, run, job, incomplete=True)
            if selection is None:
                raise ValueError("Missing wait anchor")
            selected = {item["job"] for item in selection["selected"]}
            if any(key not in selected and states[key] not in ("pending", "running")
                   for key in q.get("required_available", [])):
                return "blocked", "A required reply did not report availability in time"
            passed = len(selected)
            possible = passed + sum(states[key] in ("pending", "running") for key in members)
        except (ValueError, KeyError, TypeError):
            return "blocked", "Approved availability selection could not be verified"
        if possible < selection["minimum"]:
            if job.get("wait_for_requests"):
                return "blocked", "Cannot satisfy every generated request"
            return "blocked", "Approved reported-available quorum cannot be reached"
        if passed < selection["minimum"]:
            if job.get("wait_for_requests"):
                return "waiting", "Waiting for every generated request"
            return "waiting", "Waiting for reported-available optional replies"
    elif members:
        passed = sum(states[key] == "passed" for key in members)
        possible = sum(states[key] in ("pending", "running", "passed") for key in members)
        if possible < q["minimum"]:
            return "blocked", "Approved optional quorum cannot be reached"
        if passed < q["minimum"]:
            return "waiting", "Waiting for optional quorum"
    if any(value != "passed" for value in hard):
        return "waiting", "Waiting for prerequisites"
    return "ready", None


def _events_before(db, run, before):
    for event in journal.matching_events(db, run):
        if event["id"] == before:
            return
        yield event
    if before is not None:
        raise ValueError("Missing journal boundary for quorum")


def deadline(db, run, job, *, before=None):
    """Anchor a bounded logical wait to durable prerequisite completion.

    Time is elapsed wall-clock UTC, including pause/recovery. A delayed
    dispatch does not invalidate results that arrived within the window.
    No hard dependency or native process timeout is weakened by this limit.
    """
    q = job["quorum"]
    if "timeout_seconds" not in q:
        return None
    hard = set(job["needs"]) - set(q["members"])
    seen = set()
    anchor = None
    for event in _events_before(db, run, before):
        if event["kind"] == "run-started" and not hard and anchor is None:
            anchor = event
        elif event["kind"] == "attempt-passed" and event["job"] in hard:
            if event["job"] in seen:
                raise ValueError("Duplicate hard prerequisite result for quorum deadline")
            seen.add(event["job"])
            if seen == hard:
                anchor = event
    if anchor is None:
        return None
    opened = datetime.fromisoformat(anchor["at"])
    if opened.utcoffset() != timedelta(0):
        raise ValueError("Invalid quorum wait timestamp")
    return dict(anchor=anchor["id"], opened_at=anchor["at"],
                expires_at=(opened + timedelta(seconds=q["timeout_seconds"])).isoformat(timespec="milliseconds"))


def _selection(db, run, job, *, before=None, incomplete=False):
    """Use journal order, not timestamps, model confidence, or completion guesses."""
    q = normalize(job["quorum"])
    members = set(q["members"])
    starts, passed, seen, considered = {}, [], set(), []
    window = deadline(db, run, job, before=before)
    if "timeout_seconds" in q and window is None:
        if incomplete:
            return None
        raise ValueError("Quorum wait has not opened")
    cutoff = datetime.fromisoformat(window["expires_at"]) if window else None
    requested = None
    for event in _events_before(db, run, before):
        key, attempt = event.get("job"), event.get("attempt")
        if key not in members:
            continue
        if event["kind"] == "attempt-started":
            if attempt in starts:
                raise ValueError("Duplicate quorum member start")
            if job.get("wait_for_requests"):
                # Every recipient of this round must agree on the same
                # demand. The verified report is checked again at release.
                gate = event["details"].get("request_gate")
                count = gate.get("requested_count") if isinstance(gate, dict) else None
                if (type(count) is not int or not q["minimum"] <= count <= len(members) or
                        (requested is not None and count != requested)):
                    raise ValueError("Generated request count changed")
                requested = count
            starts[attempt] = event
        elif event["kind"] == "attempt-passed":
            if key in seen or attempt not in starts or starts[attempt]["job"] != key:
                raise ValueError("Duplicate or unowned quorum member result")
            seen.add(key)
            if cutoff is not None and datetime.fromisoformat(event["at"]) > cutoff:
                continue  # Retained late report, not an eligible reply.
            candidate = event["details"].get("candidate")
            validate(HASH, candidate, "quorum candidate digest")
            row = db.execute("SELECT job,state,result FROM attempts WHERE run=? AND id=?", (run, attempt)).fetchone()
            try:
                if (row is None or row["job"] != key or row["state"] != "passed" or
                        json.loads(row["result"])["candidate"]["sha256"] != candidate):
                    raise ValueError("Quorum result no longer matches its attempt")
            except (KeyError, TypeError, ValueError, RecursionError) as error:
                raise ValueError("Quorum result no longer matches its attempt") from error
            entry = dict(job=key, attempt=attempt, event=event["id"], candidate=candidate)
            if available_only(job):
                typed = event["details"].get("typed_reply")
                if (not isinstance(typed, dict) or typed.get("status") not in REPLY_STATUSES or
                        typed.get("response_sha256") != candidate or json.loads(row["result"]).get("typed_reply") != typed):
                    raise ValueError("Availability selection requires exact retained status evidence")
                considered.append(dict(entry, status=typed["status"], typed_reply_sha256=digest(typed)))
                if typed["status"] != "available":
                    continue
            passed.append(entry)
    if requested is not None:
        q["minimum"] = requested
    named = set(q.get("required_available", []))
    if named:
        # Keep journal order. A missing named reply always leaves an empty
        # slot, including when reconstructing a timeout or an earlier cursor.
        other_slots = q["minimum"] - len(named)
        flexible = [item["job"] for item in passed if item["job"] not in named][:other_slots]
        included = named.union(flexible)
        passed = [item for item in passed if item["job"] in included]
    if len(passed) < q["minimum"] and not incomplete:
        raise ValueError("Approved optional quorum has not been reached")
    result = dict(minimum=q["minimum"], selected=passed[:q["minimum"]], policy="first-passing-journal-order")
    if available_only(job):
        result.update(policy="first-reported-available-journal-order", considered=considered,
                      authority="reported-status-not-verified-fact")
    if named:
        result.update(policy="named-and-first-reported-available", required_available=q["required_available"])
    if window is not None:
        result["deadline"] = window
    return result


def expired(db, run, job, *, before=None, now=None):
    if "timeout_seconds" not in job.get("quorum", {}):
        return None
    selection = _selection(db, run, job, before=before, incomplete=True)
    if selection is None or len(selection["selected"]) >= selection["minimum"]:
        return None
    if datetime.fromisoformat(now or journal.timestamp()) <= datetime.fromisoformat(selection["deadline"]["expires_at"]):
        return None
    return selection


def generation_open(db, run, reader, *, before=None, now=None):
    """A satisfied or expired barrier cannot admit fresh generated work."""
    snapshot = _selection(db, run, reader, before=before, incomplete=True)
    if snapshot is None or len(snapshot["selected"]) >= snapshot["minimum"]:
        return False
    stamp = datetime.fromisoformat(now or journal.timestamp())
    return (datetime.fromisoformat(snapshot["deadline"]["opened_at"]) <= stamp <=
            datetime.fromisoformat(snapshot["deadline"]["expires_at"]))


def timeout_proof(db, run, job, event):
    expected = expired(db, run, job, before=event["id"], now=event["at"])
    if expected is None or event["details"].get("quorum_timeout") != expected:
        raise ValueError("Quorum timeout proof changed")
    return expected


def close_expired(db, run, job, proof):
    """Block the reader and unclaimed optional slots atomically; never kill a
    process or turn an already dispatched late report into a skipped job."""
    reason = "Approved optional quorum deadline expired"
    db.execute("UPDATE jobs SET state='blocked',reason=? WHERE run=? AND id=?", (reason, run, job["id"]))
    event = journal.event(db, run, "job-blocked", job=job["id"], reason=reason, quorum_timeout=proof)
    closed = [job["id"]]
    for key in job["quorum"]["members"]:
        row = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        if row["state"] != "pending":
            continue
        if db.execute("SELECT 1 FROM attempts WHERE run=? AND job=?", (run, key)).fetchone():
            continue  # A prior deferred/uncertain reservation remains charged.
        reason = "Optional quorum expired before this slot was admitted"
        db.execute("UPDATE jobs SET state='blocked',reason=? WHERE run=? AND id=?", (reason, run, key))
        journal.event(db, run, "job-blocked", job=key, reason=reason,
                      quorum_closed=dict(reader=job["id"], timeout_event=event))
        closed.append(key)
    return closed


def closure_proof(db, run, plan, job, event):
    record = event["details"].get("quorum_closed")
    if not isinstance(record, dict) or set(record) != {"reader", "timeout_event"}:
        raise ValueError("Optional slot closure proof changed")
    owner = owners(plan).get(job["id"])
    if owner is None or owner != record["reader"]:
        raise ValueError("Optional slot closure has no approved quorum owner")
    reader = next(item for item in plan["jobs"] if item["id"] == owner)
    matches = [e for e in _events_before(db, run, event["id"]) if e["id"] == record["timeout_event"]]
    if len(matches) != 1 or matches[0]["job"] != owner or matches[0]["kind"] != "job-blocked":
        raise ValueError("Optional slot closure has no preceding timeout")
    timeout_proof(db, run, reader, matches[0])
    if db.execute("SELECT 1 FROM attempts WHERE run=? AND job=?", (run, job["id"])).fetchone():
        raise ValueError("Closed optional slot has an unexpected activation")
    return record


def verify_reports(project, db, run, selection, *, plan=None, verified=None):
    # Verify even metadata-only participants, without disclosing report content.
    from .review import candidate_report_bytes
    if verified is None:
        verified = set()
    for item in selection.get("considered", selection["selected"]):
        row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=? AND state='passed'",
                         (run, item["attempt"], item["job"])).fetchone()
        try:
            candidate = json.loads(row["result"])["candidate"]
            if candidate["sha256"] != item["candidate"]:
                raise ValueError("Selected quorum report changed")
            candidate_report_bytes(project, run, item["attempt"], candidate)
            if plan is not None:
                spec = next(job for job in plan["jobs"] if job["id"] == item["job"])
                if typed_reply(plan, spec):
                    proof = response_proof(project, db, run, plan, spec, item["attempt"], verified=verified)
                    if "considered" in selection and (item["status"] != proof["status"] or
                            item["typed_reply_sha256"] != digest(proof)):
                        raise ValueError("Availability decision status changed")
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
    if "observer_trigger" in job or "adaptive_gate" in job:
        # A conditional observer has scoped metadata waits, not result dependencies.
        return []
    if "quorum" not in job:
        return job["needs"]
    members = set(job["quorum"]["members"])
    selected = {item["job"] for item in proof(db, run, job, attempt)["selected"]} if attempt else set()
    return [key for key in job["needs"] if key not in members or key in selected]


def targets(plan, job):
    return [item["id"] for item in plan["jobs"] if item.get("request_gate") == job["id"]]


def addressed(plan, job):
    return any(item.get("request_gate") == job["id"] and item.get("request_payload") == "addressed"
               for item in plan["jobs"])


def message_digest(message):
    try:
        raw = message.encode("utf-8")
    except UnicodeError as error:
        raise ValueError("Invalid addressed request text") from error
    if not 1 <= len(raw) <= 1024 or not message.strip() or any(ord(c) < 32 and c not in "\n\t" for c in message):
        raise ValueError("Addressed request needs one to 1024 bytes of text")
    return dict(message_sha256=hashlib.sha256(raw).hexdigest(), message_bytes=len(raw))


def typed_reply(plan, job):
    """The approved continuation opts in for every addressed responder."""
    return any(job["id"] in reader.get("quorum", {}).get("members", []) and
               reader["quorum"].get("reply_format") == "status-v1" for reader in plan["jobs"])


def reply_manifest(plan, job, inputs):
    from . import exchange
    if not typed_reply(plan, job):
        return None
    source = job["request_gate"]
    selected = [item for item in inputs if item["job"] == source and
                item.get("selection") == "addressed-request" and not item.get("excerpt")]
    if len(selected) != 1:
        raise ValueError("Typed reply requires the exact untruncated addressed question")
    item = selected[0]
    question = message_digest(item["content"])["message_sha256"]
    correlation = job["graph_routes"][source]["correlation"]
    if exchange.stage_for(plan, source):
        correlation = exchange.work_id(digest(plan), job, item["attempt"], item["candidate"], question)
    return dict(correlation=correlation, request_sha256=question)


def response_document(raw, expected, *, reply_text_bytes=None):
    """A reported status is not a policy grant, fact, or independent check."""
    from .structured_reports import strict_object
    if len(raw) > MAX_TYPED_REPLY_BYTES:
        raise ValueError("Typed response exceeds the exact bounded reply size")
    value = strict_object(raw)
    if (set(value) != {"version", "kind", "correlation", "request_sha256", "status", "text"} or
            type(value["version"]) is not int or value["version"] != 1 or value["kind"] != "request-response" or
            value["correlation"] != expected["correlation"] or value["request_sha256"] != expected["request_sha256"] or
            value["status"] not in REPLY_STATUSES or not isinstance(value["text"], str) or
            not value["text"].strip() or any(ord(char) < 32 and char not in "\n\t" for char in value["text"])):
        raise ValueError("Invalid correlated typed response")
    # Validate decoded text as well, including escaped unpaired surrogates.
    try:
        size = len(value["text"].encode("utf-8"))
        if reply_text_bytes is not None and size > reply_text_bytes:
            raise ValueError("Reply exceeds the approved recipient limit")
    except UnicodeError as error:
        raise ValueError("Invalid typed response text") from error
    return dict(expected, status=value["status"], response_sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw), authority="reported-status-not-verified-fact")


def response_proof(project, db, run, plan, job, attempt, *, verified=None):
    """Bind the exact reply bytes to the actual admitted addressed question."""
    from .review import candidate_report_bytes
    if not typed_reply(plan, job):
        raise ValueError("No approved typed reply format")
    gate = request_proof(project, db, run, plan, job, attempt, verified=verified)
    try:
        from . import exchange
        if "work_id" in gate:
            exchange.require_question_dispatch(db, run, plan, job, attempt, gate)
        row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=? AND state='passed'",
                         (run, attempt, job["id"])).fetchone()
        result = json.loads(row["result"])
        raw = candidate_report_bytes(project, run, attempt, result["candidate"])
        proof = response_document(raw, dict(correlation=gate.get("work_id", gate["correlation"]),
                                            request_sha256=gate["message_sha256"]),
                                  reply_text_bytes=exchange.reply_limit(plan, job))
        terminal, = journal.matching_events(db, run, attempt=attempt, kind="attempt-passed")
        if (terminal["job"] != job["id"] or terminal["details"].get("candidate") != proof["response_sha256"] or
                terminal["details"].get("typed_reply") != proof or result.get("typed_reply") != proof):
            raise ValueError("Typed response proof changed")
        return proof
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError("Typed response proof could not be verified") from error


def request_selection(raw, allowed, *, addressed=False, maximum=None):
    """Only select already approved report slots; never interpret free text as an action."""
    from .structured_reports import strict_object
    value = strict_object(raw)
    selected = value.get("requests")
    if (set(value) != {"version", "requests", "report"} or type(value["version"]) is not int or
            value["version"] != (2 if addressed else 1) or not isinstance(value["report"], str) or
            not value["report"].strip() or not isinstance(selected, list)):
        raise ValueError("Invalid approved request selection report")
    if maximum is not None and len(selected) > maximum:
        raise ValueError("Request selection exceeds the approved limit")
    if addressed:
        requests = {}
        for item in selected:
            if (not isinstance(item, dict) or set(item) != {"job", "message"} or
                    not isinstance(item["job"], str) or item["job"] not in allowed or
                    item["job"] in requests or not isinstance(item["message"], str)):
                raise ValueError("Invalid addressed request target")
            message_digest(item["message"])
            requests[item["job"]] = item["message"]
        return requests
    if (any(not isinstance(key, str) for key in selected) or
            len(set(selected)) != len(selected) or not set(selected) <= set(allowed)):
        raise ValueError("Invalid approved request selection report")
    return selected


def selected_messages(raw, plan, source, *, bases=None):
    from . import exchange
    stage = exchange.stage_for(plan, source["id"])
    if stage:
        return exchange.select(raw, plan, stage, bases=bases)
    return request_selection(raw, targets(plan, source), addressed=addressed(plan, source),
                             maximum=source.get("max_requests"))


def request_decision(project, db, run, plan, job, *, verified=None):
    """Reconstruct an exact, previously passing request report within this run."""
    from .review import candidate_report_bytes
    from . import exchange
    source = job["request_gate"]
    stage = exchange.stage_for(plan, source)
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
        addressed_format = addressed(plan, source_spec)
        bases = {}
        if stage and stage["round"] == 1:
            exchange.dispatch_record(db, run, source_spec, attempt)
        if stage and stage["round"] > 1:
            prior = proof(db, run, source_spec, attempt)
            if verified is None:
                verified = set()
            # A prior selection shared by many siblings needs one recursive
            # check per read transaction. Never cache across claims or reads.
            if attempt not in verified:
                verify_reports(project, db, run, prior, plan=plan, verified=verified)
                verified.add(attempt)
            bases = exchange.prior_exposure(db, run, plan, source_spec, attempt, prior)
        selected = selected_messages(candidate_report_bytes(project, run, attempt, candidate),
                                     plan, source_spec, bases=bases)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, RecursionError) as error:
        raise ValueError("Approved request report could not be verified") from error
    decision = dict(source=source, attempt=attempt, event=finished["id"], report=candidate["sha256"],
                    correlation=job["graph_routes"][source]["correlation"], selected=job["id"] in selected)
    if "max_requests" in source_spec:
        decision.update(max_requests=source_spec["max_requests"], requested_count=len(selected))
    if addressed_format:
        decision["format"] = "addressed-v2"
        if decision["selected"]:
            decision.update(message_digest(selected[job["id"]]))
    if stage:
        decision.update(format="generated-v3", round=stage["round"])
        if decision["selected"]:
            decision["work_id"] = exchange.work_id(run, job, attempt, candidate["sha256"], decision["message_sha256"])
    return decision


def request_proof(project, db, run, plan, job, attempt=None, *, verified=None):
    decision = request_decision(project, db, run, plan, job, verified=verified)
    kind = "attempt-started" if attempt else "job-skipped"
    records = [e for e in journal.matching_events(db, run, attempt=attempt, kind=kind) if e["job"] == job["id"]]
    if len(records) != 1 or decision["selected"] != bool(attempt) or records[0]["details"].get("request_gate") != decision:
        raise ValueError("Approved request decision changed")
    # Even an otherwise valid later report cannot justify an earlier dispatch.
    ordered = [event["id"] for event in journal.matching_events(db, run)]
    if ordered.index(decision["event"]) >= ordered.index(records[0]["id"]):
        raise ValueError("Request decision precedes its source report")
    if "work_id" in decision:
        owner = owners(plan)[job["id"]]
        reader = next(spec for spec in plan["jobs"] if spec["id"] == owner)
        if not generation_open(db, run, reader, before=records[0]["id"], now=records[0]["at"]):
            raise ValueError("Generated work was claimed outside the open wait")
    return decision


def withdraw_pending(project, db, run, plan, key):
    """Withdraw only an unclaimed, approved optional slot. Caller owns the write transaction.

    A gated request must have been selected by the exact passing source. Never
    stop an active process, refund a claim, manufacture a reply or change scope.
    A user may withdraw a necessary optional member; the threshold then blocks.
    """
    owner = owners(plan).get(key)
    row = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
    if (owner is None or row is None or row["state"] != "pending" or
            db.execute("SELECT 1 FROM attempts WHERE run=? AND job=?", (run, key)).fetchone()):
        raise ValueError("Withdraw only an unstarted optional quorum slot")
    job = next(item for item in plan["jobs"] if item["id"] == key)
    pin = dict(reader=owner, policy="operator-withdraw-unclaimed")
    if "request_gate" in job:
        decision = request_decision(project, db, run, plan, job)
        if not decision["selected"]:
            raise ValueError("Only a selected request may be withdrawn")
        pin["request_gate"] = decision
    reason = "Operator withdrew this unstarted optional slot"
    db.execute("UPDATE jobs SET state='cancelled',reason=? WHERE run=? AND id=?", (reason, run, key))
    event = journal.event(db, run, "job-cancelled", job=key, reason=reason, quorum_withdrawal=pin)
    return dict(event=event, **pin)


def withdrawal_proof(project, db, run, plan, job, event):
    """Reconstruct a withdrawal against approval, exact control and request evidence."""
    pin = event["details"].get("quorum_withdrawal")
    owner = owners(plan).get(job["id"])
    expected = dict(reader=owner, policy="operator-withdraw-unclaimed")
    if owner is None or event["job"] != job["id"] or event["kind"] != "job-cancelled":
        raise ValueError("Optional withdrawal has no approved owner")
    if "request_gate" in job:
        decision = request_decision(project, db, run, plan, job)
        if not decision["selected"]:
            raise ValueError("Withdrawn request was not selected")
        expected["request_gate"] = decision
    if pin != expected or db.execute("SELECT 1 FROM attempts WHERE run=? AND job=?", (run, job["id"])).fetchone():
        raise ValueError("Optional withdrawal evidence changed")
    record = dict(event=event["id"], **expected)
    matches = [e for e in journal.matching_events(db, run, kind="control-accepted")
               if e["job"] == job["id"] and e["details"].get("action") == "withdraw" and
               e["details"].get("withdrawal") == record]
    cursors = {row["id"]: row["cursor"] for row in db.execute("SELECT id,cursor FROM events WHERE run=?", (run,))}
    if len(matches) != 1 or cursors[matches[0]["id"]] <= cursors[event["id"]]:
        raise ValueError("Missing exact optional withdrawal control")
    control = matches[0]
    # Revision-bound withdrawal has no intervening mutation or allowed-progress
    # exception. Reconstruct the exact revision before the cancellation event.
    previous = next((row["id"] for row in db.execute(
        "SELECT id,document FROM events WHERE run=? AND cursor<? ORDER BY cursor DESC",
        (run, cursors[event["id"]])) if json.loads(row["document"])["kind"] not in
        ("control-stale", "control-rejected", "attempt-progress")), None)
    if previous != control["details"].get("expected"):
        raise ValueError("Optional withdrawal revision changed")
    replay = db.execute("SELECT response FROM controls WHERE run=? AND action='withdraw' AND expected=? AND job=?",
                        (run, control["details"]["expected"], job["id"])).fetchone()
    if replay is None or json.loads(replay[0]) != dict(action="withdraw", outcome="accepted", reason=None,
                                                       event=control["id"], withdrawal=record):
        raise ValueError("Optional withdrawal control receipt changed")
    return record


def cancellation_request(db, run, key, attempt, *, reconcile=False):
    """Read a durable exact-attempt cancellation receipt; no raw message text."""
    if not journal.exists_table(db, "controls"):
        if reconcile and any(e["job"] == key and e["details"].get("action") == "cancel-slot"
                             for e in journal.matching_events(db, run, kind="control-accepted")):
            raise ValueError("Missing optional slot cancellation receipt")
        return None
    matches = []
    for row in db.execute("SELECT response,expected FROM controls WHERE run=? AND action='cancel-slot' AND job=?", (run, key)):
        response = json.loads(row[0])
        if response.get("outcome") != "accepted":
            continue
        pin = response.get("slot_cancellation")
        if not isinstance(pin, dict) or not isinstance(response.get("event"), str):
            raise ValueError("Invalid optional cancellation receipt")
        if pin.get("attempt") != attempt:
            raise ValueError("Optional cancellation attempt changed")
        stored = db.execute("SELECT document FROM events WHERE run=? AND id=?", (run, response["event"])).fetchone()
        event = json.loads(stored[0]) if stored else {}
        if (event.get("id") != response["event"] or event.get("run") != run or
                event.get("details", {}).get("expected") != row[1] or
                event.get("kind") != "control-accepted" or event.get("job") != key or
                event.get("details", {}).get("action") != "cancel-slot" or
                event["details"].get("slot_cancellation") != pin or
                event["details"].get("observer_proposal") != response.get("observer_proposal")):
            raise ValueError("Optional cancellation receipt does not match the journal")
        matches.append(dict(event=response["event"], **pin))
    if not reconcile and not matches:
        return None
    accepted = [event["id"] for event in journal.matching_events(db, run, kind="control-accepted")
                if event["job"] == key and event["details"].get("action") == "cancel-slot"]
    if len(matches) > 1 or accepted != [record["event"] for record in matches]:
        raise ValueError("Missing or duplicate optional slot cancellation")
    return matches[0] if matches else None


def cancel_active(project, db, run, plan, key):
    """Authorize a cancellation request, not a terminal state or slot refund."""
    owner = owners(plan).get(key)
    job = next((item for item in plan["jobs"] if item["id"] == key), None)
    row = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
    attempts = db.execute("SELECT id,state FROM attempts WHERE run=? AND job=?", (run, key)).fetchall()
    if (owner is None or job is None or not ordinary(job) or row is None or row["state"] != "running" or
            len(attempts) != 1 or attempts[0]["state"] != "running"):
        raise ValueError("Cancel only an active ordinary optional quorum slot")
    attempt = attempts[0]["id"]
    if cancellation_request(db, run, key, attempt) is not None:
        raise ValueError("An exact optional slot cancellation is already pending")
    pin = dict(reader=owner, attempt=attempt, policy="operator-cancel-active")
    if "request_gate" in job:
        pin["request_gate"] = request_proof(project, db, run, plan, job, attempt)
    return pin


def cancellation_proof(project, db, run, plan, job, control):
    """Reconstruct authority and correlation at the control's journal boundary."""
    pin = control["details"].get("slot_cancellation")
    owner = owners(plan).get(job["id"])
    if (owner is None or not ordinary(job) or control["job"] != job["id"] or
            control["kind"] != "control-accepted" or control["details"].get("action") != "cancel-slot" or
            not isinstance(pin, dict)):
        raise ValueError("Optional cancellation has no approved active slot")
    attempt = pin.get("attempt")
    row = db.execute("SELECT id FROM attempts WHERE run=? AND job=? AND id=?", (run, job["id"], attempt)).fetchone()
    expected = dict(reader=owner, attempt=attempt, policy="operator-cancel-active")
    if row is None:
        raise ValueError("Optional cancellation has no matching attempt")
    if "request_gate" in job:
        expected["request_gate"] = request_proof(project, db, run, plan, job, attempt)
    prior = list(_events_before(db, run, control["id"]))
    starts = [e for e in prior if e["attempt"] == attempt and e["job"] == job["id"] and e["kind"] == "attempt-started"]
    ends = [e for e in prior if e["attempt"] == attempt and e["kind"] in (
        "attempt-passed", "attempt-failed", "attempt-blocked", "attempt-cancelled", "attempt-interrupted",
        "attempt-deferred", "attempt-lease-unconfirmed")]
    previous = next((e["id"] for e in reversed(prior) if e["kind"] not in
                     ("control-stale", "control-rejected", "attempt-progress")), None)
    if (pin != expected or len(starts) != 1 or ends or previous != control["details"].get("expected") or
            any(e["job"] == job["id"] and e["kind"] == "control-accepted" and
                e["details"].get("action") == "cancel-slot" for e in prior)):
        raise ValueError("Optional cancellation claim, revision or correlation changed")
    record = dict(event=control["id"], **expected)
    replay = db.execute("SELECT response FROM controls WHERE run=? AND action='cancel-slot' AND expected=? AND job=?",
                        (run, previous, job["id"])).fetchone()
    response = dict(action="cancel-slot", outcome="accepted", reason=None, event=control["id"], slot_cancellation=expected)
    if "observer_proposal" in control["details"]:
        from . import collective
        proposal = control["details"]["observer_proposal"]
        if not isinstance(proposal, dict) or proposal != collective.slot_proposal(
                plan, run, proposal.get("observer"), job, attempt, previous, prior):
            raise ValueError("Optional cancellation observer evidence changed")
        response["observer_proposal"] = proposal
    if replay is None or json.loads(replay[0]) != response:
        raise ValueError("Optional cancellation control receipt changed")
    return record


def cancelled_attempt_proof(project, db, run, plan, job, terminal):
    record = terminal["details"].get("slot_cancellation")
    if terminal["kind"] != "attempt-cancelled" or not isinstance(record, str):
        raise ValueError("Missing optional cancellation terminal proof")
    control, = [e for e in _events_before(db, run, terminal["id"]) if e["id"] == record]
    pin = cancellation_proof(project, db, run, plan, job, control)
    row = db.execute("SELECT state,result FROM attempts WHERE run=? AND job=? AND id=?",
                     (run, job["id"], terminal["attempt"])).fetchone()
    if (pin["attempt"] != terminal["attempt"] or row is None or row["state"] != "cancelled" or
            any(field in json.loads(row["result"] or "{}") or terminal["details"].get(field) is not None
                for field in ("candidate", "typed_reply"))):
        raise ValueError("Optional cancellation terminal attempt changed")
    return pin


def verify_parallel_limits(db, run, plan):
    """Reconstruct group occupancy from the causal claim/terminal sequence."""
    groups = {job["id"]: job["quorum"]["max_parallel"] for job in plan["jobs"]
              if "max_parallel" in job.get("quorum", {})}
    if not groups:
        return
    owner = owners(plan)
    active = {key: set() for key in groups}
    attempts = {}
    terminal = {"attempt-passed", "attempt-failed", "attempt-blocked", "attempt-cancelled",
                "attempt-interrupted", "attempt-deferred"}
    for event in journal.matching_events(db, run):
        reader = owner.get(event["job"])
        if reader not in groups:
            continue
        kind, attempt = event["kind"], event["attempt"]
        if kind == "attempt-started":
            if attempt in attempts or len(active[reader]) >= groups[reader]:
                raise ValueError("Approved optional group concurrency exceeded or claim duplicated")
            attempts[attempt] = event["job"]
            active[reader].add(attempt)
        elif kind in terminal:
            if attempt not in active[reader] or attempts[attempt] != event["job"]:
                raise ValueError("Optional group terminal event has no matching claim")
            active[reader].remove(attempt)
    # A lost terminal event cannot be used as a reliable occupancy proof.
    actual = set()
    for row in db.execute("SELECT id,job,state FROM attempts WHERE run=?", (run,)):
        reader = owner.get(row["job"])
        if reader in groups:
            actual.add(row["id"])
            if (attempts.get(row["id"]) != row["job"] or
                    (row["state"] in ("running", "lease-unconfirmed")) != (row["id"] in active[reader])):
                raise ValueError("Optional group occupancy does not match attempts")
    if actual != set(attempts):
        raise ValueError("Optional group occupancy contains an unknown claim")
