"""Compile a bounded exchange template and bind each generated question to its origin."""

from tool_catalog.checks import KEY, digest, validate

from . import journal, quorum
from .limits import MAX_JOBS
from .structured_reports import strict_object


def policy(raw):
    if not isinstance(raw, dict) or set(raw) - {"rules", "wait", "selection", "limits"} != {"requester", "continuation", "rounds", "kinds"}:
        raise ValueError("Exchange needs a requester, continuation, rounds and task kinds")
    for field in ("requester", "continuation"):
        validate(KEY, raw[field], "exchange job")
    kinds = raw["kinds"]
    if (raw["requester"] == raw["continuation"] or type(raw["rounds"]) is not int or
            not 1 <= raw["rounds"] <= 4 or not isinstance(kinds, list) or
            not 1 <= len(kinds) <= 3 or any(k not in ("clarify", "investigate", "challenge") for k in kinds)
            or len(set(kinds)) != len(kinds)):
        raise ValueError("Choose distinct exchange jobs, one to four rounds and approved work kinds")
    result = dict(raw, kinds=list(kinds))
    if "limits" in raw:
        limits = raw["limits"]
        if not isinstance(limits, dict) or not limits or len(limits) > MAX_JOBS:
            raise ValueError("Choose exchange limits for approved recipients")
        for member, bounds in limits.items():
            validate(KEY, member, "exchange recipient")
            if (not isinstance(bounds, dict) or set(bounds) != {"question_bytes", "reply_text_bytes"} or
                    any(type(n) is not int or not 1 <= n <= 1024 for n in bounds.values())):
                raise ValueError("Exchange text limits must be one to 1024 bytes")
        result["limits"] = {key: dict(bounds) for key, bounds in limits.items()}
    if "wait" in raw and raw["wait"] != "all-requested":
        raise ValueError("Unsupported generated work wait")
    if "selection" in raw and (raw["selection"] != "rule-order" or "rules" not in raw):
        raise ValueError("Rule-order selection needs approved question rules")
    if "rules" in raw:
        rules = raw["rules"]
        if not isinstance(rules, list) or not 1 <= len(rules) <= 64:
            raise ValueError("Choose one to 64 exchange rules")
        for item in rules:
            if (not isinstance(item, dict) or set(item) - {"from_member", "minimum_replies"} != {"when", "member", "kind", "message"} or
                    item["when"] not in ("initial", *quorum.REPLY_STATUSES) or item["kind"] not in kinds or
                    not isinstance(item["message"], str)):
                raise ValueError("Invalid exchange question rule")
            validate(KEY, item["member"], "exchange question recipient")
            if "minimum_replies" in item and (
                    type(item["minimum_replies"]) is not int or not 1 <= item["minimum_replies"] <= 64 or
                    item["when"] == "initial" or "from_member" in item):
                raise ValueError("Reply thresholds require a follow-up across distinct respondents")
            if "from_member" in item:
                validate(KEY, item["from_member"], "prior exchange respondent")
                if item["when"] == "initial":
                    raise ValueError("An initial question cannot cite a prior respondent")
            check_question(item["message"], result.get("limits", {}).get(item["member"]))
            quorum.message_digest(journal.encoded(dict(kind=item["kind"], message=item["message"])))
        result["rules"] = [dict(item) for item in rules]
    return result


def stages(rule, members):
    source, reader = rule["requester"], rule["continuation"]
    result = []
    for n in range(1, rule["rounds"] + 1):
        keys = [f"{key}-r{n}" if n > 1 else key for key in members]
        target = reader if n == rule["rounds"] else f"{reader}-r{n}"
        result.append(dict(round=n, requester=source, continuation=target, members=keys))
        source = target
    return result


def expand(spec):
    """Materialize capacity before graph validation. Never increase a limit."""
    rule = policy(spec["exchange"])
    reader, sender = rule["continuation"], rule["requester"]
    jobs = spec["jobs"]
    if any(not isinstance(job, dict) or not isinstance(job.get("id"), str) for job in jobs):
        raise ValueError("Missing exchange job ID")
    index = {job["id"]: job for job in jobs}
    source, template = index.get(sender, {}), index.get(reader, {})
    q = quorum.normalize(template.get("quorum"))
    members = q["members"]
    contract = spec.get("work_contract")
    required = contract.get("required_jobs") if isinstance(contract, dict) else None
    if (len(index) != len(jobs) or not isinstance(required, list) or reader not in required or sender not in required
            or "max_requests" not in source or "quorum" in source or "max_requests" in template
            or "timeout_seconds" not in q or q.get("reply_format") != "status-v1"
            or sender in members or reader in members or not set(members) <= index.keys()
            or len(jobs) + (rule["rounds"] - 1) * (len(members) + 1) > MAX_JOBS):
        raise ValueError("Exchange needs a bounded requester and a required typed continuation with a timeout")
    # Preserve the original routes exactly, including any invalid choices,
    # until checked. Never turn a missing permission into an inferred grant.
    def exact(keys, expected):
        return isinstance(keys, list) and len(keys) == len(expected) and all(k in keys for k in expected)

    if (not exact(template.get("needs"), [sender, *members]) or not exact(template.get("disclose"), members)
            or template.get("routes") != {k: dict(kind="reply", request=sender) for k in members}):
        raise ValueError("Exchange continuation needs only the requester and its exact reply routes")
    for key in members:
        slot = index[key]
        if (slot.get("needs") != [sender] or slot.get("disclose") != [sender] or
                slot.get("routes") != {sender: dict(kind="request")} or slot.get("request_gate") != sender or
                slot.get("request_payload") != "addressed"):
            raise ValueError("Exchange members require one exclusive addressed route")
    schedule = stages(rule, members)
    reserved = [j for j in jobs if j["id"] != reader]
    mandatory = list(required)
    for stage in schedule:
        start, end = stage["requester"], stage["continuation"]
        keys = dict(zip(members, stage["members"]))
        if start != sender:
            for key in members:
                reserved.append(dict(index[key], id=keys[key], needs=[start], disclose=[start],
                                     routes={start: dict(kind="request")}, request_gate=start))
        barrier = dict(q, members=stage["members"])
        if "required_available" in q:
            barrier["required_available"] = [keys[key] for key in q["required_available"]]
        current = dict(template, id=end, needs=[start if k == sender else keys[k] for k in template["needs"]],
                       disclose=[keys[k] for k in template["disclose"]], quorum=barrier,
                       routes={k: dict(kind="reply", request=start) for k in stage["members"]})
        if end != reader:
            mandatory.append(end)
            current["max_requests"] = source["max_requests"]
        reserved.append(current)
    return dict(spec, jobs=reserved, work_contract=dict(contract, required_jobs=mandatory),
                exchange=dict(rule, stages=schedule))


def require(plan):
    """Recheck frozen membership, routes and bounds alongside normal quorum validation."""
    exchange = plan["exchange"]
    if not isinstance(exchange, dict) or not isinstance(exchange.get("stages"), list) or not exchange["stages"]:
        raise ValueError("Missing approved exchange stages")
    rule = policy({k: v for k, v in exchange.items() if k != "stages"})
    index = {job["id"]: job for job in plan["jobs"]}
    first = exchange["stages"][0]
    if not isinstance(first, dict) or not isinstance(first.get("members"), list):
        raise ValueError("Invalid exchange schedule")
    schedule = stages(rule, first["members"])
    if digest(schedule) != digest(exchange["stages"]):
        raise ValueError("Exchange schedule changed")
    waits = {stage["continuation"] for stage in schedule} if "wait" in rule else set()
    if any(job.get("wait_for_requests", False) is not (job["id"] in waits) for job in index.values()):
        raise ValueError("Generated work wait policy changed")
    cap = index.get(rule["requester"], {}).get("max_requests")
    if "rules" in rule and any(r["member"] not in first["members"] or
                               r.get("from_member", r["member"]) not in first["members"] for r in rule["rules"]):
        raise ValueError("Exchange question rule targets an unapproved member")
    if any(key not in first["members"] for key in rule.get("limits", {})):
        raise ValueError("Exchange limits require approved recipients")
    members = first["members"]
    if not members or any(not isinstance(key, str) or key not in index for key in members):
        raise ValueError("Missing exchange members")
    initial = index.get(first["continuation"], {})
    for stage in schedule:
        source = index.get(stage["requester"], {})
        target = index.get(stage["continuation"], {})
        q = target.get("quorum", {})
        # Later rounds may choose different recipients, but cannot rebind a
        # template slot to another seat or weaken its continuation policy.
        remap = dict(zip(members, stage["members"]))
        expected = dict(initial.get("quorum", {}), members=stage["members"])
        if "required_available" in expected:
            expected["required_available"] = [remap[key] for key in expected["required_available"]]
        if (any(index.get(key, {}).get("seat") != index[base]["seat"] for base, key in remap.items()) or
                target.get("seat") != initial.get("seat") or digest(q) != digest(expected)):
            raise ValueError("Exchange recipient membership or continuation policy changed")
        if (cap is None or source.get("max_requests") != cap or
                q.get("members") != stage["members"] or "timeout_seconds" not in q or
                q.get("reply_format") != "status-v1" or set(target["needs"]) != {source["id"], *stage["members"]} or
                set(quorum.targets(plan, source)) != set(stage["members"]) or
                any(index[key]["needs"] != [source["id"]] or index[key].get("disclose") != [source["id"]]
                    for key in stage["members"])):
            raise ValueError("Exchange stage no longer matches its approved request and reply boundaries")
        if "rules" in rule:
            # A previous availability-only stage never supplies denied,
            # unknown, stale or unavailable replies as evidence.
            statuses = {"available"} if quorum.available_only(source) else quorum.REPLY_STATUSES
            possible = {f"{s}-{key}": (s, key) for s in statuses for key in source.get("quorum", {}).get("members", [])}
            if stage["round"] > 1 and any(
                    r.get("minimum_replies", 1) > min(len(source["quorum"]["members"]), cap)
                    for r in rule["rules"]):
                raise ValueError("Reply threshold exceeds the available respondent slots")
            eligible = {item["job"] for item in questions(plan, stage, possible)}
            if len(eligible) < q["minimum"] or not set(q.get("required_available", [])) <= eligible:
                raise ValueError("Exchange question rules cannot meet the approved threshold")
        # Reports may contain other recipients' private questions. Never expose
        # that envelope via an ordinary disclosure route, even to another reader.
        for job in index.values():
            if job["id"] not in stage["members"] and source["id"] in job.get("disclose", []):
                raise ValueError("An exchange request report cannot be forwarded")


def stage_for(plan, source):
    return next((s for s in plan.get("exchange", {}).get("stages", []) if s["requester"] == source), None)


def stage_limits(plan, stage):
    rule = plan["exchange"]
    limits = rule.get("limits", {})
    return {key: limits[base] for base, key in zip(rule["stages"][0]["members"], stage["members"])
            if base in limits}


def reply_limit(plan, job):
    for stage in plan.get("exchange", {}).get("stages", []):
        if job["id"] in stage["members"]:
            return stage_limits(plan, stage).get(job["id"], {}).get("reply_text_bytes")
    return None


def check_question(message, bounds):
    size = quorum.message_digest(message)["message_bytes"]
    if bounds and size > bounds["question_bytes"]:
        raise ValueError("Question exceeds the approved recipient limit")


def questions(plan, stage, bases=None):
    """Render the allowed questions without passing evidence on to a responder."""
    exchange = plan["exchange"]
    targets = dict(zip(exchange["stages"][0]["members"], stage["members"]))
    previous = dict(zip(targets, exchange["stages"][stage["round"] - 2]["members"])) if stage["round"] > 1 else {}
    options = []
    for rule in exchange["rules"]:
        if (stage["round"] == 1) != (rule["when"] == "initial"):
            continue
        if bases is None or stage["round"] == 1:
            matching = [None]
        else:
            matching = [key for key, (status, respondent) in bases.items() if status == rule["when"]
                        and ("from_member" not in rule or respondent == previous[rule["from_member"]])]
            if len({bases[key][1] for key in matching}) < rule.get("minimum_replies", 1):
                continue
            if exchange.get("selection") == "rule-order":
                # Deterministic even if the dispatch and journal enumerate replies differently.
                matching = sorted(matching)[:1]
        for basis in matching:
            options.append(dict(job=targets[rule["member"]], kind=rule["kind"], message=rule["message"], basis=basis))
    if exchange.get("selection") == "rule-order" and bases is not None:
        index = {job["id"]: job for job in plan["jobs"]}
        required = set(index[stage["continuation"]]["quorum"].get("required_available", []))
        chosen = {}
        for item in sorted(options, key=lambda item: item["job"] not in required):
            chosen.setdefault(item["job"], item)
        return list(chosen.values())[:index[stage["requester"]]["max_requests"]]
    return options


def evidence(inputs):
    return {item["candidate"]: (strict_object(item["content"].encode("utf-8"))["status"], item["job"])
            for item in inputs}


def select(raw, plan, stage, *, bases=None):
    """Accept a typed work item for each selected recipient, with no authority fields."""
    document = strict_object(raw)
    tasks = document.get("requests")
    index = {job["id"]: job for job in plan["jobs"]}
    limit = index[stage["requester"]]["max_requests"]
    q = index[stage["continuation"]]["quorum"]
    if (set(document) != {"version", "requests", "report"} or type(document["version"]) is not int or
            document["version"] != 3 or not isinstance(document["report"], str) or not document["report"].strip()
            or not isinstance(tasks, list) or not q["minimum"] <= len(tasks) <= limit):
        raise ValueError("Generated work needs a bounded version 3 request report")
    selected = {}
    allowed = questions(plan, stage, bases) if "rules" in plan["exchange"] else None
    if bases is not None and plan["exchange"].get("selection") == "rule-order" and tasks != allowed:
        raise ValueError("Requests must match the ordered approved questions for the supplied evidence")
    limits = stage_limits(plan, stage)
    for task in tasks:
        if (not isinstance(task, dict) or set(task) != {"job", "kind", "message", "basis"} or
                task["job"] not in stage["members"] or task["job"] in selected or
                task["kind"] not in plan["exchange"]["kinds"] or not isinstance(task["message"], str)):
            raise ValueError("Invalid generated work recipient or kind")
        if stage["round"] == 1:
            if task["basis"] is not None:
                raise ValueError("First round has no prior evidence")
        elif not isinstance(task["basis"], str) or (bases is not None and task["basis"] not in bases):
            raise ValueError("A follow-up needs a selected prior reply digest")
        if allowed is not None and dict(task, basis=task["basis"] if bases is not None else None) not in allowed:
            raise ValueError("Question is outside the approved rules for this evidence")
        check_question(task["message"], limits.get(task["job"]))
        # No other recipient, private rationale or prior evidence identifier is released.
        message = journal.encoded(dict(kind=task["kind"], message=task["message"]))
        quorum.message_digest(message)
        selected[task["job"]] = message
    if not set(q.get("required_available", [])) <= selected.keys():
        raise ValueError("A required participant was omitted from generated work")
    return selected


def dispatch_record(db, run, job, attempt):
    """Resolve one dispatch inside the actual owner's successful activation."""
    events = list(journal.matching_events(db, run, attempt=attempt))
    dispatched, = [event for event in events if event["kind"] == "attempt-dispatched"]
    if (any(event["run"] != run or event["job"] != job["id"] for event in events) or
            events[0]["kind"] != "attempt-started" or events[-1]["kind"] != "attempt-passed" or
            events[0]["details"]["seat"] != job["seat"] or dispatched["details"]["seat"] != job["seat"]):
        raise ValueError("Exchange dispatch ownership changed")
    return dispatched


def prior_exposure(db, run, plan, source, attempt, selection):
    """Require a matching dispatch for each selected reply before it can justify work."""
    dispatched = dispatch_record(db, run, source, attempt)
    owners = {job["id"]: job["seat"] for job in plan["jobs"]}
    expected, bases = [], {}
    for entry in selection["selected"]:
        terminal, = journal.matching_events(db, run, attempt=entry["attempt"], kind="attempt-passed")
        typed = terminal["details"]["typed_reply"]
        expected.append(dict(kind="candidate-report", bytes=typed["bytes"], sha256=entry["candidate"],
                             origin=dict(run=run, job=entry["job"], attempt=entry["attempt"], seat=owners[entry["job"]]),
                             truncated=False, references=dict(candidate=entry["candidate"])))
        bases[entry["candidate"]] = (typed["status"], entry["job"])
    seen = dispatched["details"]["communications"]
    if not isinstance(seen, list) or sorted(map(digest, seen)) != sorted(map(digest, expected)):
        raise ValueError("Exchange requester did not receive the selected evidence")
    return bases


def require_question_dispatch(db, run, plan, job, attempt, gate):
    source = next(spec for spec in plan["jobs"] if spec["id"] == gate["source"])
    expected = dict(kind="addressed-request", sha256=gate["message_sha256"], bytes=gate["message_bytes"],
                    truncated=False, references=dict(candidate=gate["report"]),
                    origin=dict(run=run, job=source["id"], attempt=gate["attempt"], seat=source["seat"]))
    dispatched = dispatch_record(db, run, job, attempt)
    if digest(dispatched["details"]["communications"]) != digest([expected]):
        raise ValueError("Generated task dispatch does not match the addressed work")


def work_id(run, job, attempt, report, message_sha256):
    """Bind the response to this immutable plan, sender activation, task and owner."""
    return digest(dict(run=run, source=job["request_gate"], attempt=attempt, report=report,
                       recipient=job["seat"], job=job["id"], message_sha256=message_sha256))
