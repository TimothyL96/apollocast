"""Operator-only collective projections and evidence-directed candidate comparison.

No observer output grants authority, dispatches a model, or bypasses review.
The same project journal and verified candidate reconstruction remain authoritative.
"""
import hashlib
import json

from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from tool_catalog.registry import stored
from . import graph, journal, review, trace


ADVICE = {"attempt-failed": "inspect-failed-attempt", "attempt-interrupted": "reconcile-ownership",
          "attempt-lease-unconfirmed": "reconcile-ownership", "job-blocked": "inspect-blocker"}
FINAL = {"completed", "satisfied", "failed", "blocked", "cancelled"}


def input_scope(job):
    """Operator projection of frozen authority. Keep content out of topology."""
    context = job.get("context", {})
    return dict(context=context.get("effective", []), mode=context.get("mode"),
                lookup=job["kind"] == "harness" and "acceptance" not in job,
                writes=len(job.get("write_paths", [])) + len(job.get("new_paths", [])),
                tool=job.get("tool"), native_csv="mcp" in job,
                candidate=bool(job.get("candidate")), protected="acceptance" in job,
                request_from=job.get("request_gate"), max_requests=job.get("max_requests"),
                quorum=job.get("quorum", {}).get("minimum"),
                observer_subjects=job.get("observe_jobs", []),
                adaptive_sources=graph.adaptive_sources(job["adaptive_gate"]) if "adaptive_gate" in job else [])


def planned_views(plan, limit=256):
    """Derive bounded operator views from the frozen plan, never native claims."""
    from . import context

    sections = ("assignment", "organization", "membership", "channels", "authority", "context", "repository", "observation",
                "candidate", "evidence", "communication", "dependency")
    views = {name: dict(edges=[], total=0, coverage="complete") for name in sections}

    def edge(section, source, target, relation):
        view = views[section]
        view["total"] += 1
        if view["total"] > limit:
            view["coverage"] = "partial"
        else:
            view["edges"].append(dict(source=source, target=target, relation=relation))

    team = plan["assignment"]["team"]
    seats = {item["id"]: item for item in team["nodes"]}
    for seat in seats.values():
        if seat.get("parent"):
            edge("organization", "seat:" + seat["parent"], "seat:" + seat["id"], "supervises")
    architecture = team.get("architecture", {})
    for group in architecture.get("groups", []):
        key = "group:" + group["id"]
        if group.get("parent"):
            edge("membership", "group:" + group["parent"], key, "subgroup")
        for member in group["members"]:
            edge("membership", key, "seat:" + member, "member")
    for channel in architecture.get("edges", []):
        def endpoint(name):
            return ("seat:" if name in seats else "group:") + name
        edge("channels", endpoint(channel["source"]), endpoint(channel["target"]),
             channel["kind"] + "/" + channel["pass_on"])
    for job in plan["jobs"]:
        key = "job:" + job["id"]
        seat = seats.get(job["seat"], {})
        binding = seat.get("custom_role", {}).get("binding")
        edge("assignment", "seat:" + job["seat"], key, binding or job["kind"])
        action = ("local-reconstruction" if "merge" in job else "observer-metadata" if "observe_jobs" in job
                  else "source-blind-acceptance" if "acceptance" in job else
                  {"tool": "deterministic-check", "harness": "report", "edit": "scoped-edit"}[job["kind"]])
        edge("authority", key, "action:" + action, "approved-scope")
        for field, capability in (("mcp", "native-csv"), ("max_requests", "bounded-requests"),
                                  ("retrieval_query", "targeted-retrieval")):
            if field in job:
                edge("authority", key, "action:" + capability, "approved-scope")
        for name in job.get("context", {}).get("effective", []):
            edge("context", "input:" + name, key, "approved-input")
        # Stable only within an approved baseline. Never return path or blob text.
        def path_id(path):
            return "file:" + digest([plan["commit"], path])
        for item in job.get("files", []):
            edge("repository", path_id(item["path"]), key, "source")
        for field, operation in (("write_paths", "replace"), ("new_paths", "create")):
            for path in job.get(field, []):
                edge("repository", key, path_id(path), operation)
        for upstream in job["needs"]:
            edge("dependency", "job:" + upstream, key, "prerequisite")
        if job["kind"] != "tool":
            for upstream in context.content_dependencies(job):
                route = job.get("graph_routes", {}).get(upstream, {})
                edge("communication", "job:" + upstream, key, route.get("kind", "legacy-disclosure"))
        for subject in job.get("observe_jobs", []):
            edge("observation", "job:" + subject, key, "lifecycle-metadata")
        for subject in input_scope(job)["adaptive_sources"]:
            edge("observation", "job:" + subject, key, "activation-metadata")
        if job["kind"] == "edit":
            edge("candidate", key, "candidate:combined", "propose")
        for parent in job.get("merge", {}).get("parents", []):
            edge("candidate", "checkpoint:" + parent["checkpoint"], key, "reconstruct")
        if job.get("candidate"):
            edge("candidate", "candidate:combined", key, "check")
        for evidence in job.get("acceptance", {}):
            edge("evidence", "job:" + evidence, key, "selected-fields")
    for criterion in plan.get("review", {}).get("criteria", []):
        for evidence in criterion["evidence"]:
            edge("evidence", "job:" + evidence, "criterion:" + criterion["id"], "required")
    return views


def session_coverage(plan, view, complete):
    """Count reported openings across a run and nested groups, never concurrency."""
    from collections import Counter
    team = plan["assignment"]["team"]
    groups = graph.group_seats({item["id"]: item for item in team.get("architecture", {}).get("groups", [])})
    records = [(view.specs[item["job"]]["seat"], item.get("session_ref"))
               for item in view.attempts.values() if item["dispatch_cursor"] is not None
               and view.specs[item["job"]]["kind"] == "harness"]
    counts = Counter(ref for _, ref in records if ref)

    def summarize(entries):
        known = [ref for _, ref in entries if ref]
        return dict(dispatches=len(entries), distinct=len(set(known)), unknown=len(entries)-len(known),
                    repeated_in_run=sum(counts[ref] > 1 for ref in known))

    return dict(coverage="complete" if complete and view.clean else "partial", run=summarize(records),
                groups={key: summarize([item for item in records if item[0] in seats]) for key, seats in groups.items()},
                authority="reported-openings-only")


def execution_graph(project, db, run, plan):
    """Separate frozen scheduling/disclosure edges from bounded observed exchanges.

    Projection of validated trace metadata, never an inspection of native host
    access, hidden agent state, or underlying message text.
    """
    from . import context
    through = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
    records, complete = trace.trace_window(db, run, through)
    view = trace.Projection(db, run, plan, complete, project)
    exchanges, outputs, total, output_total = [], [], 0, 0
    stages, interventions, exposures = {}, {}, {}
    limit = 256
    recorded = {key: dict(edges=[], total=0, coverage="complete")
                for key in ("dispatch", "disclosure", "observation", "decision", "settlement")}

    def record_edge(key, source, target, relation, event):
        layer = recorded[key]
        layer["total"] += 1
        if layer["total"] <= limit:
            layer["edges"].append(dict(source=source, target=target, relation=relation,
                                       event=event["id"], cursor=event["cursor"]))
        else:
            layer["coverage"] = "partial"
    for record in records:
        visible = view.observe(trace.decode(record, run, view.specs))
        if not visible:
            continue
        for field in ("observer_trigger", "adaptive_gate"):
            decision = visible.get(field)
            if decision:
                council = decision.get("council")
                summary = dict(event=visible["id"], attempt=visible["attempt"], selected=decision["selected"],
                               sources=[item["event"] for item in decision["sources"]],
                               matched=decision["matched"], vetoed=decision.get("vetoed", []),
                               trigger=decision["trigger"], dispatch=None, authority="approved-conditional-task")
                if council:
                    summary["council"] = {key: council[key] for key in ("support", "minimum_support", "reason")}
                if "resource" in decision:
                    summary["resource"] = resource_summary(decision["resource"])
                interventions[visible["job"]] = summary
                for origin in summary["sources"]:
                    record_edge("decision", "event:" + origin, "job:" + visible["job"],
                                "selected" if summary["selected"] else "held", visible)
            if decision and "series" in decision:
                stages[visible["job"]] = dict(**decision["series"], selected=decision["selected"],
                                              event=visible["id"], matched=decision["matched"])
        if visible["kind"] == "attempt-dispatched":
            record_edge("dispatch", "job:" + visible["job"], "attempt:" + visible["attempt"],
                        "dispatched", visible)
            decision = interventions.get(visible["job"])
            if decision and decision["attempt"] == visible["attempt"]:
                decision["dispatch"] = visible["id"]
            if "observer_metadata" in visible:
                exposures[visible["job"]] = dict(event=visible["id"], **visible["observer_metadata"])
                record_edge("observation", "snapshot:" + visible["observer_metadata"]["sha256"],
                            "attempt:" + visible["attempt"], "metadata", visible)
        elif visible.get("attempt") and visible["kind"] in OBSERVED_TERMINAL:
            record_edge("settlement", "attempt:" + visible["attempt"], "job:" + visible["job"],
                        OBSERVED_TERMINAL[visible["kind"]], visible)
        for item in visible.get("handoffs", []):
            if item["phase"] == "dispatched":
                record_edge("disclosure", "attempt:" + item["origin"]["attempt"],
                            "attempt:" + visible["attempt"], item["kind"], visible)
            total += 1
            if len(exchanges) < limit:
                exchanges.append(dict(cursor=visible["cursor"], event=visible["id"], **item))
        if visible["kind"].startswith("attempt-") and visible.get("references") and visible["kind"] != "attempt-dispatched":
            for item in visible["references"]:
                output_total += 1
                if len(outputs) < limit:
                    outputs.append(dict(cursor=visible["cursor"], event=visible["id"], reference=item))
    if not complete or not view.clean:
        for layer in recorded.values():
            layer["coverage"] = "partial"
    if not view.handoff_coverage:
        recorded["disclosure"]["coverage"] = "partial"
    for record in interventions.values():
        attempt = view.attempts.get(record["attempt"])
        record["coverage"] = "complete" if complete and view.clean else "partial"
        if attempt:
            record["state"] = attempt["state"]
            record["elapsed_ms"] = trace.elapsed(attempt["claimed_at"], attempt["ended_at"])
            record["usage"] = attempt["usage"]
            record["terminal"] = attempt.get("terminal_event")
    nodes = [dict(job=job["id"], seat=job["seat"], kind=job["kind"],
                  **({"intervention": interventions[job["id"]]} if job["id"] in interventions else {}),
                  **({"exposure": exposures[job["id"]]} if job["id"] in exposures else {}),
                  **({"series": stages[job["id"]]} if job["id"] in stages else {}),
                  scope=input_scope(job), state=view.jobs[job["id"]]["state"], source_files=len(job.get("files", []))) for job in plan["jobs"]]
    edges = []
    edge_total = 0
    for job in plan["jobs"]:
        disclosed = set(context.content_dependencies(job))
        optional = set(job.get("quorum", {}).get("members", []))
        for source in job["needs"]:
            edge_total += 1
            if len(edges) < limit:
                edges.append(dict(source=source, target=job["id"], ordering="optional-quorum" if source in optional else
                                  "settled-metadata" if "observer_trigger" in job or "adaptive_gate" in job else "required-pass",
                                  disclosure="approved-content" if source in disclosed else "order-only",
                                  route=job.get("graph_routes", {}).get(source)))
    return dict(through=through, authority="operator-only-no-native-access-claim", nodes=nodes, views=planned_views(plan, limit),
                recorded_views=recorded, sessions=session_coverage(plan, view, complete),
                planned=dict(edges=edges, total=edge_total, coverage="complete" if edge_total <= limit else "partial"),
                observed=dict(exchanges=exchanges, references=outputs, exchange_total=total, reference_total=output_total,
                              coverage="complete" if complete and view.clean and view.handoff_coverage and
                              total <= limit and output_total <= limit else "partial"))


def inspect(project, run, *, observer=None, after=0, through=None, limit=50):
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        team = plan["assignment"]["team"]
        graph.require_plan(plan)
        if observer is None:
            if after or through is not None or limit != 50:
                raise ValueError("Select an observer to page observed events")
            return dict(run=run, graph=graph.projection(team), execution=execution_graph(project, db, run, plan), authority="operator-only")
    policies = {item["seat"]: item for item in graph.observers(team)}
    if not isinstance(observer, str) or observer not in policies:
        raise ValueError("No configured metadata observer with that ID")
    policy = policies[observer]
    trace.number(limit, "limit", 1, trace.PAGE_LIMIT)
    view = trace.read(project, run, after=after, through=through, limit=min(limit, policy["limit"]))
    visible, effects, activations, votes = [], [], [], []
    owners = {item["id"]: item["seat"] for item in plan["jobs"]}
    seat = next(item for item in team["nodes"] if item["id"] == observer)
    observer_jobs = {job["id"]: job for job in plan["jobs"] if job["seat"] == observer and "observe_jobs" in job}
    placement = dict(runtime={key: value for key, value in seat.get("effective", {}).items()
                              if key in ("harness", "model", "reasoning")},
                     context=seat.get("effective_context", {}).get("inputs", []),
                     actions=graph.observer_actions(policy),
                     jobs=[dict(job=key, trigger=job.get("observer_trigger"), subjects=job["observe_jobs"],
                                timeout_seconds=job.get("timeout_seconds"), council=bool(advice_target(plan, job)))
                           for key, job in observer_jobs.items()])
    ready = policy["cadence"] == "live" or view["summary"]["state"] in FINAL
    if ready:
        for event in view["events"]:
            subject = owners.get(event["job"])
            gate = event.get("adaptive_gate", {})
            for vote in gate.get("council", {}).get("votes", []):
                if vote["seat"] == observer:
                    votes.append(dict(event=event["id"], job=event["job"], proposal=vote.get("proposal"),
                                      recommendation=vote["recommendation"], selected=gate["selected"]))
            proposal = event.get("observer_proposal")
            if proposal and proposal["observer"] == observer:
                effects.append(dict(approval=event["id"], proposal=proposal["id"], action=event["action"],
                                    observation=proposal["observation"], job=event["job"]))
            if event["job"] in observer_jobs and event["kind"].startswith("attempt-"):
                activations.append(dict(job=event["job"], kind=event["kind"], event=event["id"],
                                        elapsed_ms=event.get("timing", {}).get("elapsed_ms"),
                                        exposure=event.get("observer_metadata")))
            if subject not in policy["subjects"] or event["kind"] not in policy["events"]:
                continue
            item = {key: event[key] for key in ("cursor", "id", "at", "kind", "job", "attempt", "state")}
            item["subject"] = subject
            if policy.get("decisions") and event["kind"] in ("attempt-started", "job-skipped"):
                for field in ("observer_trigger", "adaptive_gate"):
                    if field in event:
                        item["decision"] = dict(kind=field, selected=event[field]["selected"])
            if policy["mode"] == "advisory" and event["kind"] in ADVICE:
                item["advice"] = dict(action=ADVICE[event["kind"]], authority="operator-proposal-only")
            visible.append(item)
    return dict(run=run, observer=policy, through=view["through"], cursor=view["cursor"],
                placement=placement, effects=effects, activations=activations, votes=votes,
                next_after=view["next_after"] if ready else None,
                status="observed-metadata" if ready else "waiting-for-final-state",
                coverage=view["summary"]["coverage"], observations=visible, authority="operator-only",
                native_exposure="not-performed")


def require_intervention(policy, action, events):
    if action not in graph.observer_actions(policy):
        raise ValueError("Observer subscription excludes this intervention")
    if "controls" not in policy:
        return
    used = sum(event["kind"] == "control-accepted" and
               event["details"].get("observer_proposal", {}).get("observer") == policy["seat"] for event in events)
    if used >= policy["controls"]["max_interventions"]:
        raise ValueError("Observer intervention limit reached")


def slot_proposal(plan, run, observer, job, attempt, revision, prior):
    """Reconstruct the exact optional slot proposal from the approved scope and prior events."""
    policy = next((p for p in graph.observers(plan["assignment"]["team"]) if p["seat"] == observer), None)
    if (not policy or job["seat"] not in policy["subjects"] or policy["cadence"] != "live" or
            "attempt-started" not in policy["events"]):
        raise ValueError("Observer has no eligible scoped start observation")
    require_intervention(policy, "cancel-slot", prior)
    starts = [e["id"] for e in prior if e["kind"] == "attempt-started" and e["job"] == job["id"]
              and e["attempt"] == attempt]
    if len(starts) != 1:
        raise ValueError("Observer start evidence changed")
    action = dict(action="cancel-slot", job=job["id"], attempt=attempt, revision=revision, trigger_event=starts[0])
    doc = dict(version=1, run=run, observer=observer, observation=starts[0], subject=job["seat"],
               subscription=digest(policy), action=action, authority="operator-confirmation-required-no-observer-grant")
    return dict(id=digest(doc), **doc)


def cancel_proposal(project, run, observer, job):
    from . import quorum
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        graph.require_plan(plan)
        selected = next((j for j in plan["jobs"] if j["id"] == job), None)
        if row["state"] != "running" or not selected or journal.superseded_by(db, run):
            raise ValueError("Choose an active optional slot in a current run")
        pin = quorum.cancel_active(project, db, run, plan, job)
        return slot_proposal(plan, run, observer, selected, pin["attempt"], journal.revision(db, run),
                             list(journal.matching_events(db, run)))


def cancel_observed(project, run, observer, job, approval):
    from . import recovery
    validate(HASH, approval, "observer cancellation proposal digest")
    proposed = cancel_proposal(project, run, observer, job)
    if proposed["id"] != approval:
        raise ValueError("Observer cancellation proposal changed")
    return recovery.control(project, run, "cancel-slot", revision=proposed["action"]["revision"], job=job,
                            observer_proposal=proposed)


def retry_proposal(project, run, observer):
    """Bind one observed failure to the already approved retry policy.

    The observer never authorizes the retry. The operator must select the exact
    proposal, and ordinary revision/capacity admission still governs execution.
    """
    from . import policy
    selected = policy.inspect(project, run)
    action = selected["action"]
    if action is None or selected["policy"]["mode"] != "rule":
        raise ValueError("No eligible preapproved retry rule for observer intervention")
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        graph.require_plan(plan)
        configured = next((p for p in graph.observers(plan["assignment"]["team"]) if p["seat"] == observer), None)
        job = next((j for j in plan["jobs"] if j["id"] == action["job"]), None)
        if (not configured or configured["mode"] != "advisory" or not job or job["seat"] not in configured["subjects"] or
                "attempt-failed" not in configured["events"] or journal.revision(db, run) != action["revision"] or
                (configured["cadence"] == "final" and row["state"] not in FINAL)):
            raise ValueError("Observer has no eligible scoped failure observation at this revision")
        require_intervention(configured, "retry", journal.matching_events(db, run, kind="control-accepted"))
        events = list(journal.matching_events(db, run, attempt=action["attempt"], kind="attempt-failed"))
        if len(events) != 1 or events[0]["id"] != action["trigger_event"] or events[0]["job"] != job["id"]:
            raise ValueError("Observer failure evidence changed")
    doc = dict(version=1, run=run, observer=observer, observation=action["trigger_event"], subject=job["seat"],
               subscription=digest(configured), policy_proposal=selected["digest"], action=action,
               authority="operator-confirmation-required-no-observer-grant")
    return dict(id=digest(doc), **doc)


def retry_admission(project, run, observer, approval):
    validate(HASH, approval, "observer retry proposal digest")
    proposed = retry_proposal(project, run, observer)
    if proposed["id"] != approval:
        raise ValueError("Observer intervention proposal changed")
    return proposed


def retry_observed(project, run, observer, approval):
    from . import recovery
    proposed = retry_admission(project, run, observer, approval)
    action = proposed["action"]
    return recovery.control(project, run, "retry", revision=action["revision"], job=action["job"],
                            policy_proposal=proposed["policy_proposal"], observer_proposal=proposed)


OBSERVED_TERMINAL = {"attempt-" + state: state for state in ("passed", "failed", "blocked", "cancelled", "interrupted")}
OBSERVED_TERMINAL.update({"job-" + state: state for state in ("blocked", "skipped", "cancelled", "interrupted")})


def conditional_field(job):
    return "observer_trigger" if "observer_trigger" in job else "adaptive_gate" if "adaptive_gate" in job else None


def conditional_spec(job):
    if "observer_trigger" in job:
        return job["observer_trigger"], job["observe_jobs"]
    raw = job["adaptive_gate"]
    trigger = dict(events=raw["events"], minimum=raw.get("minimum", 1))
    if "veto_events" in raw:
        trigger["veto_events"] = raw["veto_events"]
    if "resource_gate" in raw:
        trigger["resource_gate"] = raw["resource_gate"]
    if "event_window" in raw:
        trigger["event_window"] = raw["event_window"]
    return trigger, graph.adaptive_waits(raw)


def advice_target(plan, observer):
    """One exact approved proposal, without its task text or source files."""
    targets = [job for job in plan["jobs"] if observer["id"] in
               job.get("adaptive_gate", {}).get("council", {}).get("advisors", [])]
    if not targets:
        return None
    if len(targets) != 1:
        raise ValueError("Advisor may address only one approved action")
    target, = targets
    return dict(action=target["id"], proposal=digest(target), kind=target["adaptive_gate"]["kind"])


def council_decision(project, db, run, plan, job, terminal):
    """Read exact recorded observer advice, not private subject report text.

    All advisors settle first. An invalid/unavailable response or any explicit
    opposition holds the action. Abstention is not support. Distinct seats
    and attempts do not establish statistical independence or factual truth.
    """
    from . import context, scheduler, structured_reports
    gate = job["adaptive_gate"]
    council = gate["council"]
    if project is None or plan is None:
        raise ValueError("Council evidence requires the approved project and plan")
    jobs = {item["id"]: item for item in plan["jobs"]}
    votes = []
    for key in council["advisors"]:
        origin = terminal[key]
        record = dict(origin, seat=jobs[key]["seat"], recommendation="unavailable")
        if origin["state"] == "passed":
            row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=? AND state='passed'",
                             (run, origin["attempt"], key)).fetchone()
            result = json.loads(row["result"])
            candidate = result["candidate"]
            events = list(journal.matching_events(db, run, attempt=origin["attempt"], kind="attempt-passed"))
            if len(events) != 1 or events[0]["id"] != origin["event"] or events[0]["details"].get("candidate") != candidate["sha256"]:
                raise ValueError("Advisory report lifecycle changed")
            raw = review.candidate_report_bytes(project, run, origin["attempt"], candidate)
            observation = observation_snapshot(db, run, plan, jobs[key], origin["attempt"], project=project)
            dispatch = list(journal.matching_events(db, run, attempt=origin["attempt"], kind="attempt-dispatched"))
            expected = dict(sha256=digest(observation), events=len(observation["events"]),
                            total=observation["total"], jobs=observation["jobs"])
            if len(dispatch) != 1 or dispatch[0]["details"].get("observer_metadata") != expected:
                raise ValueError("Advisory observation exposure changed")
            # The council must bind the complete approved advisory prompt, not
            # merely a report containing the expected proposal identifier.
            advisor = jobs[key]
            seat = next(item for item in plan["assignment"]["team"]["nodes"] if item["id"] == advisor["seat"])
            context.require_manifest(seat, advisor)
            prompt = scheduler.instruction(project, plan, advisor, seat, [], observation=observation)
            proof = context.proof(run, advisor, origin["attempt"], hashlib.sha256(prompt.encode("utf-8")).hexdigest())
            if (dispatch[0]["details"].get("context_proof") != proof or result.get("context_proof") != proof or
                    events[0]["details"].get("context_proof") != proof["id"]):
                raise ValueError("Advisory prompt exposure changed")
            record["report_sha256"] = candidate["sha256"]
            record["proposal"] = advice_target(plan, jobs[key])["proposal"]
            try:
                value = structured_reports.strict_object(raw)
                if (set(value) != {"version", "kind", "action", "proposal", "recommendation"} or
                        type(value["version"]) is not int or value["version"] != 1 or
                        value["kind"] != "adaptive-advice" or value["action"] != job["id"] or
                        value["proposal"] != record["proposal"] or
                        value["recommendation"] not in ("support", "oppose", "abstain")):
                    raise ValueError("Advisory response does not bind the approved action")
                record["recommendation"] = value["recommendation"]
            except (ValueError, TypeError, KeyError):
                record["recommendation"] = "invalid"
        votes.append(record)
    support = sum(item["recommendation"] == "support" for item in votes)
    opposing = sum(item["recommendation"] == "oppose" for item in votes)
    unavailable = sum(item["recommendation"] in ("invalid", "unavailable") for item in votes)
    if unavailable:
        reason = "missing-or-invalid-advice"
    elif opposing:
        reason = "opposing-advice"
    elif support < council["minimum_support"]:
        reason = "insufficient-support"
    else:
        reason = "support-threshold-reached"
    return dict(votes=votes, support=support, opposing=opposing, unavailable=unavailable,
                minimum_support=council["minimum_support"], selected=reason == "support-threshold-reached",
                reason=reason, authority="preapproved-action-only; advice-not-independent-verification")


def measured_prompt_bytes(project, db, run, plan, subject, dispatch, terminal):
    """Count a reproducible ordinary report prompt without forwarding it to an observer."""
    from . import review
    if project is None or plan is None:
        return None
    job = next(item for item in plan["jobs"] if item["id"] == subject["job"])
    # Reconstructing conditional reports here would recursively replay other
    # observer decisions. Unsupported or incomplete routes supply no measurement.
    if (job["kind"] != "harness" or "context" not in job or
            any(field in job for field in ("observe_jobs", "adaptive_gate", "acceptance", "mcp"))):
        return None
    attempt = subject["attempt"]
    row = db.execute("SELECT result FROM attempts WHERE run=? AND job=? AND id=?",
                     (run, job["id"], attempt)).fetchone()
    if not row or not row["result"]:
        return None
    try:
        result = json.loads(row["result"])
        if not isinstance(result, dict):
            return None
        pin, size = review.context_measurement(project, db, plan, run, job, attempt, None)
        if (dispatch["details"].get("seat") == job["seat"] and dispatch["details"].get("context_proof") == pin and
                terminal["details"].get("context_proof") == pin["id"] and
                result.get("context_proof") == pin):
            return size
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def resource_decision(db, run, policy, subjects, events, *, project=None, plan=None):
    """Replay pressure over exact settled subject attempts, never other seats.

    Wall duration is observed dispatch-to-settlement, not provider compute.
    Tokens require a nonprovisional completed-turn record and matching retained
    attempt usage. Unknown or absent observations cannot satisfy the predicate.
    The proof is operator-side; workers get only the aggregate decision.
    """
    from . import diagnostics
    metric = policy["metric"]
    entries = []
    for subject in subjects:
        attempt = subject["attempt"]
        record = dict(job=subject["job"], attempt=attempt, terminal=subject["event"], value=None)
        entries.append(record)
        if attempt is None:
            continue
        relevant = [e for e in events if e["attempt"] == attempt]
        if any(e["job"] != subject["job"] for e in relevant):
            raise ValueError("Resource observation attempt ownership changed")
        starts = [e for e in relevant if e["kind"] == "attempt-started"]
        dispatches = [e for e in relevant if e["kind"] == "attempt-dispatched"]
        terminals = [e for e in relevant if e["id"] == subject["event"]]
        if len(starts) != 1 or len(terminals) != 1 or len(dispatches) > 1:
            raise ValueError("Resource observation lifecycle changed")
        if not dispatches:
            continue
        start, dispatch, terminal = starts[0], dispatches[0], terminals[0]
        times = [trace.at(e["at"]) for e in (start, dispatch, terminal)]
        positions = [relevant.index(e) for e in (start, dispatch, terminal)]
        if any(t is None for t in times) or times != sorted(times) or positions != sorted(set(positions)):
            raise ValueError("Resource observation order or timestamp changed")
        record.update(dispatch=dispatch["id"], lifecycle_sha256=digest([start, dispatch, terminal]))
        if metric == "prompt_bytes":
            record["value"] = measured_prompt_bytes(project, db, run, plan, subject, dispatch, terminal)
            continue
        if metric == "dispatch_elapsed_ms":
            record["value"] = trace.elapsed(dispatch["at"], terminal["at"])
            continue
        # A terminal result alone is not evidence of provider-reported usage.
        # Require one retained completed-turn usage record and compare the
        # reported field with the stored attempt. This is not total native usage.
        completed = [e for e in relevant[positions[1]+1:positions[2]] if e["kind"] == "attempt-progress" and
                     e["details"].get("stage") == "turn-completed" and e["details"].get("provisional", False) is False]
        if len(completed) != 1 or subject["state"] != "passed":
            continue
        usage = diagnostics.safe_usage(completed[0]["details"].get("usage")) or {}
        row = db.execute("SELECT result FROM attempts WHERE run=? AND id=? AND job=?", (run, attempt, subject["job"])).fetchone()
        retained = diagnostics.safe_usage(json.loads(row["result"] or "{}").get("usage")) if row else None
        field = metric[len("reported_"):]
        value = (usage.get("tokens") or {}).get(field)
        if type(value) is not int or not retained or (retained.get("tokens") or {}).get(field) != value:
            continue
        record.update(value=value, observation=completed[0]["id"], observation_sha256=digest(completed[0]))
    if "window" in policy:
        return window_decision(policy, entries, events)
    complete = all(item["value"] is not None for item in entries)
    total = sum(item["value"] for item in entries) if complete else None
    return dict(policy=policy, observations=entries, value=total, coverage="complete" if complete else "unknown",
                selected=complete and total >= policy["minimum"] and
                ("maximum" not in policy or total <= policy["maximum"]),
                authority="reported-pressure-not-enforced-usage-limit")


def window_decision(policy, entries, events):
    """Use journal order, never wall clock or the order of the draft's watch list."""
    graph.require_window({"resource_gate": policy}, len(entries))
    positions = {event["id"]: i for i, event in enumerate(events)}
    if (len(positions) != len(events) or any(item["terminal"] not in positions for item in entries) or
            len({item["terminal"] for item in entries}) != len(entries)):
        raise ValueError("Measurement window needs distinct retained settlements")
    size = policy["window"]
    ordered = sorted(entries, key=lambda item: positions[item["terminal"]])
    recent = ordered[-size:]
    previous = ordered[-2 * size:-size] if "minimum_drop" in policy else []

    def total(items):
        if items and all(item["value"] is not None for item in items):
            return sum(item["value"] for item in items)

    value, baseline = total(recent), total(previous)
    complete = value is not None and (not previous or baseline is not None)
    if not complete:
        reason = "missing-measurement"
    elif value < policy["minimum"] or value > policy.get("maximum", value):
        reason = "outside-range"
    elif previous and baseline - value < policy["minimum_drop"]:
        reason = "insufficient-reduction"
    else:
        reason = "within-range"
    return dict(policy=policy, observations=previous + recent, value=value, previous=baseline,
                coverage="complete" if complete else "unknown", selected=reason == "within-range",
                reason=reason, authority="reported-pressure-not-enforced-usage-limit")


def resource_summary(proof):
    return {key: proof[key] for key in ("policy", "value", "coverage", "selected", "authority", "previous", "reason")
            if key in proof}


def observer_decision(db, run, job, *, before=None, project=None, plan=None):
    from . import controller
    proof = stage_decision(db, run, job, before=before, project=project, plan=plan)
    return controller.evaluate(db, run, plan or {}, job, proof, before, project)


def stage_decision(db, run, job, *, before=None, project=None, plan=None):
    """Pin a metadata-only decision over distinct settled, immutable subjects.

    No report text, provider status or new permissions are inferred. The frozen
    one-claim contract prevents retries from changing the selected observations.
    """
    trigger, subjects = conditional_spec(job)
    selected = set(subjects)
    terminal, starts = {}, {}
    resource_events = []
    boundary = before is None
    for event in journal.matching_events(db, run):
        if event["id"] == before:
            boundary = True
            break
        key, kind, attempt = event["job"], event["kind"], event["attempt"]
        if ("resource_gate" in trigger and (key in selected or attempt in starts.values()) and
                (kind in ("attempt-started", "attempt-dispatched") or kind in OBSERVED_TERMINAL or
                 (kind == "attempt-progress" and event["details"].get("stage") == "turn-completed"))):
            # One-claim scoped lifecycles need only a bounded subset, not a
            # copy of the whole (potentially large) run journal.
            if len(resource_events) >= 256:
                raise ValueError("Resource observation exceeds its retained evidence bound")
            resource_events.append(event)
        if key not in selected:
            continue
        if kind == "attempt-started":
            if key in starts or not attempt:
                raise ValueError("Observer subject has duplicate or invalid claims")
            starts[key] = attempt
            terminal.pop(key, None)
        elif kind in ("job-pending", "attempt-deferred", "attempt-lease-unconfirmed"):
            terminal.pop(key, None)
        elif kind in OBSERVED_TERMINAL:
            if key in terminal or (kind.startswith("attempt-") and starts.get(key) != attempt):
                raise ValueError("Observer subject terminal evidence changed")
            terminal[key] = dict(job=key, event=event["id"], kind=kind, attempt=attempt,
                                 state=OBSERVED_TERMINAL[kind])
    if not boundary or set(terminal) != selected:
        raise ValueError("Observer subjects have not all settled at the decision boundary")
    for key, record in terminal.items():
        row = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        if row is None or row["state"] != record["state"]:
            raise ValueError("Observer subject state changed")
        if record["attempt"] is not None:
            row = db.execute("SELECT job,state FROM attempts WHERE run=? AND id=?", (run, record["attempt"])).fetchone()
            if row is None or row["job"] != key or row["state"] != record["state"]:
                raise ValueError("Observer subject attempt changed")
    gate = job.get("adaptive_gate")
    origins = graph.adaptive_sources(gate) if gate else subjects
    considered = origins
    if "event_window" in trigger:
        graph.require_window(trigger, len(origins))
        scoped = set(origins)
        considered = [key for key in terminal if key in scoped][-trigger["event_window"]:]
    matched = [key for key in considered if terminal[key]["kind"] in trigger["events"]]
    selected = len(matched) >= trigger["minimum"] and (not gate or terminal[gate["source"]]["kind"] in trigger["events"])
    proof = dict(trigger=trigger, sources=[terminal[key] for key in origins], matched=matched, selected=selected)
    if "event_window" in trigger:
        proof["considered"] = considered
    if "veto_events" in trigger:
        vetoed = [key for key in origins if terminal[key]["kind"] in trigger["veto_events"]]
        proof.update(vetoed=vetoed, selected=selected and not vetoed)
    if "resource_gate" in trigger:
        resource = resource_decision(db, run, trigger["resource_gate"], proof["sources"], resource_events,
                                     project=project, plan=plan)
        proof.update(resource=resource, selected=proof["selected"] and resource["selected"])
    if gate and "council" in gate:
        council = council_decision(project, db, run, plan, job, terminal)
        proof.update(council=council, selected=proof["selected"] and council["selected"])
    return proof


def observer_proof(db, run, job, attempt=None, *, project=None, plan=None):
    events = [e for e in journal.matching_events(db, run, kind="attempt-started" if attempt else "job-skipped")
              if e["job"] == job["id"] and e["attempt"] == attempt]
    if len(events) != 1:
        raise ValueError("Missing or duplicate conditional observer decision")
    proof = observer_decision(db, run, job, before=events[0]["id"], project=project, plan=plan)
    if proof["selected"] != bool(attempt) or digest(events[0]["details"].get(conditional_field(job))) != digest(proof):
        raise ValueError("Conditional observer decision changed")
    return proof


def adaptive_snapshot(db, run, plan, job, attempt, *, project=None):
    graph.require_adaptive_gate(plan["assignment"]["team"], plan["jobs"], job)
    proof = observer_proof(db, run, job, attempt, project=project, plan=plan)
    result = dict(kind=job["adaptive_gate"]["kind"], origin=proof["sources"][0],
                  scope="approved-metadata-only-no-origin-report", authority="frozen-optional-action")
    if "watch" in job["adaptive_gate"]:
        result.update(watched=proof["sources"][1:], matched=proof["matched"], minimum=proof["trigger"]["minimum"])
    if "resource" in proof:
        result["resource"] = resource_summary(proof["resource"])
    # Do not forward private advice or its individual votes to the worker.
    if "council" in proof:
        result["council"] = dict(support=proof["council"]["support"], minimum_support=proof["council"]["minimum_support"],
                                 authority="advice-threshold-only")
    return result


def observation_snapshot(db, run, plan, job, attempt=None, *, project=None):
    """Materialize only the selected passing attempts' bounded lifecycle metadata."""
    expected = graph.observer_inputs(plan["assignment"]["team"], plan["jobs"], job)
    if expected is None or expected != job.get("observer_input"):
        raise ValueError("Observer input changed")
    owners = {item["id"]: item["seat"] for item in plan["jobs"]}
    if "observer_trigger" in job:
        if attempt is None:
            raise ValueError("Conditional observer needs an exact claim")
        proof = observer_proof(db, run, job, attempt, plan=plan, project=project)
        sources = {item["job"]: item for item in proof["sources"]}
        visible, count = [], 0
        for event in journal.matching_events(db, run):
            if event["kind"] == "attempt-started" and event["attempt"] == attempt:
                break
            key = event["job"]
            if key not in sources or event["kind"] not in expected["events"]:
                continue
            source = sources[key]
            if (source["attempt"] is not None and event["attempt"] == source["attempt"]) or event["id"] == source["event"]:
                count += 1
                if len(visible) < expected["limit"]:
                    visible.append(dict(id=event["id"], at=event["at"], kind=event["kind"], job=key,
                                        attempt=event["attempt"], subject=owners[key]))
        return dict(run=run, jobs=expected["jobs"], events=visible, total=count, truncated=count > len(visible),
                    coverage="selected-settled-subject-metadata-only", authority=expected["authority"],
                    trigger={key: proof[key] for key in ("trigger", "matched", "selected")},
                    **({"resource": resource_summary(proof["resource"])} if "resource" in proof else {}))
    attempts = {}
    for key in expected["jobs"]:
        state = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        attempt = db.execute("SELECT id,state FROM attempts WHERE run=? AND job=? ORDER BY rowid DESC LIMIT 1", (run, key)).fetchone()
        if state is None or state["state"] != "passed" or attempt is None or attempt["state"] != "passed":
            raise ValueError("Observed prerequisite must have a current local passing attempt")
        events = list(journal.matching_events(db, run, attempt=attempt["id"], kind="attempt-passed"))
        if len(events) != 1 or events[0]["job"] != key:
            raise ValueError("Observed prerequisite lifecycle evidence changed")
        attempts[key] = attempt["id"]
    visible = []
    count = 0
    for event in journal.matching_events(db, run):
        key = event["job"]
        if key not in attempts or event["attempt"] != attempts[key] or event["kind"] not in expected["events"]:
            continue
        count += 1
        if len(visible) < expected["limit"]:
            visible.append(dict(id=event["id"], at=event["at"], kind=event["kind"], job=key,
                                attempt=event["attempt"], subject=owners[key]))
    return dict(run=run, jobs=expected["jobs"], events=visible, total=count, truncated=count > len(visible),
                coverage="selected-current-passing-attempt-metadata-only", authority=expected["authority"])


def check_identity(job):
    return digest({k: job[k] for k in ("tool", "tool_sha256", "input_sha256", "check")})


def evaluator_contract(plan):
    """Comparable only for the same protected deterministic candidate checks.

    Include check source/tool identity and exact requested criteria, not provider
    or author identity. Additional report judgments never substitute for checks.
    """
    if not plan.get("delivery") or not plan.get("review", {}).get("delivery"):
        raise ValueError("Comparison requires approved combined-candidate review plans")
    jobs = {job["id"]: job for job in plan["jobs"]}
    criteria = []
    for criterion in plan["review"]["criteria"]:
        checks = []
        for key in criterion["evidence"]:
            job = jobs[key]
            if job.get("candidate") and job.get("tool_sha256") and job.get("check"):
                checks.append(check_identity(job))
        if not checks:
            raise ValueError("Every comparison criterion needs a pinned candidate evaluator")
        criteria.append(dict(id=criterion["id"], requested=criterion["requested"], checks=sorted(set(checks))))
    return dict(base=plan["commit"], goal={key: plan["assignment"][key] for key in ("title", "criteria")},
                criteria=sorted(criteria, key=lambda item: item["id"]))


def evaluator(plan):
    return digest(evaluator_contract(plan))


def protected_observations(project_db, run, plan, report, *, fresh_only=False):
    """Read only current, independently reconstructed, completed check receipts.

    Failed checks may block downstream review jobs; those missing jobs do not
    erase a verified counterexample. Unavailable processes and stale inputs
    are not experimental counterexamples. Do not expose tool output text.
    """
    handoff = report["handoff"]
    candidate = handoff.get("delivery")
    if (candidate is None or report.get("superseded_by") or
            handoff["state"] not in ("completed", "failed", "blocked", "satisfied") or
            any(issue in handoff["issues"] for issue in ("stale project HEAD", "stale assignment revision",
                                                        "The current project inputs could not be verified"))):
        return
    protected = {key for criterion in plan["review"]["criteria"] for key in criterion["evidence"]}
    for job in plan["jobs"]:
        key = job["id"]
        if key not in protected or not (job.get("candidate") and job.get("tool_sha256") and job.get("check")):
            continue
        item = handoff["jobs"][key]
        if fresh_only and item.get("origin") is not None:
            continue
        observation = item.get("observation") or {}
        receipt = observation.get("receipt")
        if (receipt is None or observation.get("delivery") != candidate["id"] or
                any(issue.startswith(key + ":") and issue not in (key + ": job failed", key + ": criterion failed") for issue in handoff["issues"])):
            continue
        pinned = stored(project_db, "tool_receipts", receipt["id"])
        if not pinned or digest(pinned) != receipt["id"] or pinned.get("target") != candidate["target"]:
            continue
        outputs = pinned["outputs"]
        if outputs["state"] != "exit" or type(outputs["exit_status"]) is not int:
            continue
        # Retained/carry-forward evidence is deduplicated by receipt identity,
        # not given extra weight for every run in which it appears.
        yield (candidate["target"], check_identity(job)), dict(run=run, job=key,
                attempt=item["attempt"], receipt=receipt["id"], disposition=pinned["disposition"])


def protected_conflicts(observations):
    result = []
    for (tree, check), records in sorted(observations.items()):
        if {record["disposition"] for record in records.values()} == {"pass", "fail"}:
            result.append(dict(tree=tree, check=check, observations=[records[key] for key in sorted(records)]))
    return result


def compare(project, runs, *, include_checks=False):
    """Inspect independent run candidates; never apply, merge or approve a result."""
    if not isinstance(runs, list) or not 2 <= len(runs) <= 8:
        raise ValueError("Compare two to eight distinct approved runs")
    for run in runs:
        validate(HASH, run, "candidate run")
    if len(set(runs)) != len(runs):
        raise ValueError("Candidate runs must be distinct")
    workspace = journal.location(project)
    records, expected, observations = [], None, {}
    required_checks, fresh_observations = set(), {}
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        for run in runs:
            row = journal.get_run(db, project, workspace, run)
            plan = json.loads(row["plan"])
            identity = evaluator(plan)
            if expected is not None and identity != expected:
                raise ValueError("Candidates do not have the same protected evaluation contract")
            expected = identity
            if include_checks:
                protected = {key for criterion in plan["review"]["criteria"] for key in criterion["evidence"]}
                required_checks.update(check_identity(job) for job in plan["jobs"] if job["id"] in protected and
                                       job.get("candidate") and job.get("tool_sha256") and job.get("check"))
            report = review.build_handoff(project, db, project_db, run, row)
            handoff = report["handoff"]
            criteria = {item["id"]: item["state"] for item in handoff["criteria"]}
            candidate = handoff.get("delivery")
            eligible = (candidate is not None and not handoff["issues"] and not report.get("superseded_by") and
                        handoff["state"] in ("completed", "satisfied") and all(state == "passed" for state in criteria.values()) and
                        (not report["verdict"] or report["verdict"]["verdict"] == "approved"))
            for slot, receipt in protected_observations(project_db, run, plan, report):
                observations.setdefault(slot, {}).setdefault(receipt["receipt"], receipt)
            if include_checks:
                for slot, receipt in protected_observations(project_db, run, plan, report, fresh_only=True):
                    fresh_observations.setdefault(slot, {}).setdefault(receipt["receipt"], receipt)
            records.append(dict(run=run, handoff=report["handoff_id"],
                                candidate=({k: candidate[k] for k in ("id", "base", "target", "sha256")} if candidate else None),
                                criteria=criteria, issues=handoff["issues"], eligible=eligible,
                                superseded=bool(report.get("superseded_by")),
                                human_verdict=report["verdict"]["verdict"] if report["verdict"] else None))
    conflicts = protected_conflicts(observations)
    disputed = {item["tree"] for item in conflicts}
    for item in records:
        if item["candidate"] and item["candidate"]["target"] in disputed:
            item["eligible"] = False
            item["issues"] = sorted(set(item["issues"] + ["Conflicting verified protected check results for this tree in the selected pool"]))
    eligible = [item for item in records if item["eligible"]]
    distinct = {item["candidate"]["target"] for item in eligible}
    # No scoring of confidence or count of duplicate copies. Abstain on distinct
    # passing trees; any final delivery still needs its normal human approval.
    recommendation = ("none-eligible" if not eligible else "one-eligible-tree" if len(distinct) == 1 else
                      "abstain-multiple-eligible-trees")
    result = dict(evaluator=expected, candidates=records, eligible_runs=[item["run"] for item in eligible],
                  distinct_eligible_trees=len(distinct), recommendation=recommendation,
                  authority="inspection-only-human-review-required")
    if conflicts:
        result["protected_conflicts"] = conflicts
    if include_checks:
        result["evaluation_contract"] = evaluator_contract(plan)
        result["required_checks"] = sorted(required_checks)
        result["verified_checks"] = [dict(tree=tree, check=check, observations=[records[key] for key in sorted(records)])
                                     for (tree, check), records in sorted(fresh_observations.items())]
    return result
