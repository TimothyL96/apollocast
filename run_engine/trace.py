"""Read a bounded, project-scoped projection of the durable run journal."""

import json
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from team_builder.run_evidence import display
from team_builder.store import Missing
from tool_catalog.checks import HASH, digest, validate
from . import contracts, context, diagnostics, journal, process, quorum
from .limits import MAX_JOBS, MAX_SLOTS


MAX_CURSOR = (1 << 63) - 1
PAGE_LIMIT = 100
ROUTE_LIMIT = 100
LOOKBACK = 4096
DOCUMENT_LIMIT = 256 * 1024
LOOKBACK_BYTES = 16 * 1024 * 1024
HANDOFF_BYTES = 32 * 1024
ID = re.compile(r"[ae]-[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
ZONE_NAME = re.compile(r"[A-Za-z0-9_+.-]{1,32}(?:/[A-Za-z0-9_+.-]{1,32}){0,4}")
RUN_TERMINAL = frozenset({"completed", "satisfied", "failed", "blocked", "cancelled", "paused", "interrupted"})
JOB_TERMINAL = frozenset({"passed", "failed", "blocked", "cancelled", "skipped", "interrupted"})
ATTEMPT_TERMINAL = JOB_TERMINAL | {"lease-unconfirmed", "deferred"}
CONTROL_ACTIONS = frozenset({"start", "pause", "resume", "cancel", "retry", "recover", "withdraw", "cancel-slot"})
RECOMMENDATIONS = {
    "approved": "Start the approved run.",
    "pausing": "Wait for dispatched attempts to settle.",
    "paused": "Resume the run when ready.",
    "cancelling": "Wait for cancellation to settle.",
    "interrupted": "Review ownership and reconcile the interrupted run.",
    "failed": "Inspect the failed attempt and retry an eligible job.",
    "blocked": "Inspect the blocker before retrying an eligible job.",
    "lease-unconfirmed": "Reconcile process ownership before continuing.",
}
TASK_NOTICES = frozenset({"task-paused", "task-resumed", "task-wait-cleared", "task-inbox-held",
                          "task-stop-requested", "task-steering-saved"})
ATTEMPT_NOTICES = frozenset({"usage-overlap", "usage-held", "native-child-observed", "native-resume-requested",
                             "native-steer-requested", "native-steer-acknowledged", "direct-call-intent",
                             "direct-call-settled", "direct-stream", "direct-tool-intent", "direct-tool"})
OUTPUT_KEYS = {"candidate": "sha256", "receipt": "id", "patch": "id"}
COMMUNICATION_KEYS = {
    "candidate-report": {"candidate"}, "native-mcp-report": {"candidate", "mcp", "receipt"},
    "tool-receipt": {"receipt"}, "patch-receipt": {"patch"}, "approved-observations": {"receipt"},
    "targeted-report": {"candidate"}, "targeted-receipt": {"receipt"}, "addressed-request": {"candidate"},
}


def number(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return value


def calendar_zone(name, offset):
    if not isinstance(name, str) or not ZONE_NAME.fullmatch(name) or any(
            part in (".", "..") for part in name.split("/")):
        raise ValueError("Choose an IANA timezone name")
    if offset is not None:
        number(offset, "utc_offset_minutes", -14 * 60, 14 * 60)
    if name == "UTC":
        return timezone.utc, "timezone"
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name), "timezone"
    except (ImportError, KeyError, ValueError) as error:
        if offset is None:
            raise ValueError("This runtime needs a UTC offset in minutes for the selected timezone") from error
        return timezone(timedelta(minutes=offset)), "fixed-offset"


def at(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if 1 < result.year < 9999 and result.utcoffset() == timedelta(0) else None


def bounded_id(value, pattern=ID):
    return isinstance(value, str) and len(value) <= 64 and pattern.fullmatch(value) is not None


def object_value(value):
    return value if isinstance(value, dict) else {}


def unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate journal fields")
    return value


def decode(row, run, jobs):
    try:
        event = json.loads(row["document"], object_pairs_hook=unique_fields)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(event, dict):
        return None
    key, job, attempt, kind = (event.get(field) for field in ("id", "job", "attempt", "kind"))
    details = event.get("details")
    if (key != row["id"] or not bounded_id(key) or not key.startswith("e-") or event.get("run") != run or
            not isinstance(kind, str) or len(kind) > 64 or at(event.get("at")) is None or
            not isinstance(details, dict) or
            (job is not None and (not isinstance(job, str) or job not in jobs)) or
            (attempt is not None and (not bounded_id(attempt) or not attempt.startswith("a-"))) or
            ((kind.startswith(("attempt-", "job-")) or kind == "dependency-handoff") and job is None) or
            ((kind.startswith("attempt-") or kind == "dependency-handoff") and attempt is None)):
        return None
    return dict(cursor=row["cursor"], id=key, at=event["at"], job=job, attempt=attempt, kind=kind, details=details)


def rows(db, run, lower, upper, limit, *, newest=False):
    order = "DESC" if newest else "ASC"
    # Bound the bytes pulled into Python even if a row has been changed on disk.
    return db.execute(
        "SELECT cursor,id,CASE WHEN length(CAST(document AS BLOB))<=? THEN document END AS document,"
        "length(CAST(document AS BLOB)) AS bytes "
        f"FROM events WHERE run=? AND cursor>? AND cursor<=? ORDER BY cursor {order} LIMIT ?",
        (DOCUMENT_LIMIT, run, lower, upper, limit))


def trace_window(db, run, through):
    used, retained = 0, []
    for row in rows(db, run, 0, through, LOOKBACK + 1, newest=True):
        used += row["bytes"] if row["document"] is not None else 0
        if len(retained) == LOOKBACK or used > LOOKBACK_BYTES:
            return list(reversed(retained)), False
        retained.append(row)
    return list(reversed(retained)), True


def actor(kind, *, run=None, seat=None, job=None, attempt=None):
    return dict(kind=kind, run=run, seat=seat, job=job, attempt=attempt)


def elapsed(start, end):
    began, finished = at(start), at(end)
    return round((finished - began).total_seconds() * 1000) if began and finished and began <= finished else None


def relationship(run, job, attempt):
    return actor("seat", run=run, seat=job["seat"], job=job["id"], attempt=attempt)


def reference(run, job, attempt, kind, value):
    return dict(id=run, job=job, attempt=attempt, kind=kind, sha256=value)


class Projection:
    def __init__(self, db, run, plan, complete, project=None):
        self.db, self.run, self.plan, self.project = db, run, plan, project
        self.specs = {job["id"]: job for job in plan["jobs"]}
        self.seats = {seat["id"]: seat for seat in plan["assignment"].get("team", {}).get("nodes", [])}
        self.jobs = {key: dict(state=None, reason=None) for key in self.specs}
        self.attempts, self.ordinals, self.requests, self.carried = {}, {}, {}, {}
        self.origins = {}
        self.state = self.reason = self.started = self.ended = self.last_at = None
        self.launch = None
        self.launch_failed = False
        self.superseded_by = None
        self.recovery_blocker = None
        self.recovery_jobs = set()
        self.complete, self.clean = complete, True
        self.day_events = []
        self.route_counts = Counter()
        self.handoff_coverage = complete
        self.admission_id = None
        self.intent_ids = set()
        self.rejected = Counter()
        self.stage_counts = Counter()
        self.policy = digest(dict(version=1, plan=run, contract=plan.get("work_contract"),
                                  review=plan.get("review"), series=plan.get("series"),
                                  exchange=plan.get("exchange"), retry=plan.get("retry_policy")))

    def change_job(self, key, state, reason, event):
        self.jobs[key] = dict(state=state, reason=reason)
        if state in JOB_TERMINAL:
            self.day_events.append((event["at"], "job", key, state))

    def open_attempt(self, event, spec):
        key, job = event["attempt"], event["job"]
        try:
            contracts.verify_window(contracts.claim_deadline(self.db, self.run, self.plan), event)
        except (KeyError, TypeError, ValueError):
            return None
        if key in self.attempts or event["details"].get("seat") != spec["seat"]:
            return None
        item = self.db.execute("SELECT job FROM attempts WHERE id=? AND run=?", (key, self.run)).fetchone()
        if item is None or item["job"] != job:
            return None
        if quorum.parallel_wait(self.plan, {name: info["state"] for name, info in self.jobs.items()}, job):
            return None
        self.ordinals[job] = self.ordinals.get(job, 0) + 1
        self.change_job(job, "running", None, event)
        self.day_events.extend(((event["at"], "attempt", key, "started"), (event["at"], "job", job, "started")))
        if self.ordinals[job] > 1:
            self.day_events.append((event["at"], "attempt", key, "retried"))
        return dict(job=job, claimed_at=event["at"], dispatched_at=None, ended_at=None,
                    state="running", ordinal=self.ordinals[job] if self.complete and self.clean else None,
                    dispatch_cursor=None, usage=None, tool_calls=None, generation_observed=False, references={})

    def attempt_output(self, key, spec, kind, details):
        if not any(bounded_id(details.get(field), SHA256) for field in (*OUTPUT_KEYS, "mcp")):
            return {}
        row = self.db.execute("SELECT state,CASE WHEN length(CAST(result AS BLOB))<=? THEN result END AS result "
                              "FROM attempts WHERE id=? AND run=?", (DOCUMENT_LIMIT, key, self.run)).fetchone()
        if row is None or row["state"] != kind or not row["result"]:
            return {}
        try:
            output = object_value(json.loads(row["result"]))
            refs = {}
            allowed = {"tool": ("receipt",), "edit": ("patch",), "harness": ("candidate",)}[spec["kind"]]
            if "mcp" in spec:
                allowed = (*allowed, "receipt", "mcp")
            for field in allowed:
                data = object_value(output.get(field))
                expected = details.get(field)
                if not bounded_id(expected, SHA256) or not data:
                    continue
                if field == "mcp":
                    valid = digest(data) == expected
                elif field == "receipt":
                    grant = spec.get("mcp", spec)
                    valid = (data.get("id") == expected and digest({k: v for k, v in data.items() if k != "id"}) == expected
                             and data.get("attempt") == key and data.get("plan_revision") == self.run
                             and data.get("assignment") == self.plan["assignment"]["id"]
                             and data.get("seat") == spec["seat"] and data.get("tool") == grant["tool"])
                elif field == "patch":
                    valid = (kind == "passed" and data.get("id") == expected and
                             digest({k: v for k, v in data.items() if k != "id"}) == expected and
                             (data.get("run"), data.get("job"), data.get("owner"), data.get("attempt")) ==
                             (self.run, spec["id"], spec["seat"], key))
                else:
                    valid = data.get("sha256") == expected and type(data.get("bytes")) is int and data["bytes"] >= 0
                if valid:
                    refs[field] = expected
            if "mcp" in spec and not {"candidate", "mcp", "receipt"} <= refs.keys():
                refs.pop("receipt", None)
                refs.pop("mcp", None)
            return refs
        except (ValueError, TypeError, RecursionError):
            return {}

    def events_for(self, refs, origin, job, attempt):
        return [reference(origin, job, attempt, field, refs[field]) for field in OUTPUT_KEYS if field in refs]

    def dependency(self, target, origin_run, source, attempt, refs):
        if (not isinstance(source, str) or source not in context.content_dependencies(target) or
                not bounded_id(attempt) or not isinstance(refs, dict)):
            return None
        spec = self.specs[source]
        if origin_run == self.run:
            before = self.attempts.get(attempt)
            if (before is None or before["job"] != source or before["state"] != "passed" or
                    any(before["references"].get(field) != value for field, value in refs.items())):
                return None
        else:
            carry = self.carried.get(source)
            if (carry is None or carry["run"] != origin_run or carry["attempt"] != attempt or
                    any(carry["evidence"].get(field) != value for field, value in refs.items())):
                return None
        return relationship(origin_run, spec, attempt)

    def communications(self, event, spec, recipient, dispatched):
        details = event["details"]
        items = details.get("communications" if dispatched else "inputs")
        if not isinstance(items, list) or len(items) > MAX_JOBS:
            return []
        entries = []
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            if dispatched:
                origin = object_value(item.get("origin"))
                kind = item.get("kind")
                declared = COMMUNICATION_KEYS.get(kind) if isinstance(kind, str) else None
                refs = item.get("references")
                if (declared is None or not isinstance(refs, dict) or refs.keys() != declared or
                        not bounded_id(item.get("sha256"), SHA256) or type(item.get("bytes")) is not int or
                        not 1 <= item["bytes"] <= HANDOFF_BYTES or type(item.get("truncated")) is not bool):
                    continue
                if kind in ("targeted-report", "targeted-receipt") and ("retrieval_query" not in spec or not item["truncated"]):
                    continue
                if kind == "candidate-report" and not item["truncated"] and item["sha256"] != refs["candidate"]:
                    continue
                source, attempt, origin_run = (origin.get(key) for key in ("job", "attempt", "run"))
            else:
                source, attempt = item.get("job"), item.get("attempt")
                origin_run = self.carried.get(source, {}).get("run", self.run) if isinstance(source, str) else self.run
                refs = {key: item[key] for key in (*OUTPUT_KEYS, "mcp") if key in item}
                kind = "dependency-evidence"
            if dispatched and (kind == "addressed-request" or
                               (spec.get("request_payload") == "addressed" and source == spec.get("request_gate"))):
                gate = self.attempts.get(recipient["attempt"], {}).get("request_gate", {})
                if (kind != "addressed-request" or spec.get("request_payload") != "addressed" or
                        source != spec.get("request_gate") or origin_run != self.run or
                        attempt != gate.get("attempt") or refs.get("candidate") != gate.get("report") or
                        item["sha256"] != gate.get("message_sha256") or item["bytes"] != gate.get("message_bytes") or
                        item["truncated"]):
                    self.handoff_coverage = False
                    continue
            if not refs or not all(bounded_id(value, SHA256) for value in refs.values()):
                continue
            if "quorum" in spec and source in spec["quorum"]["members"]:
                selection = self.attempts.get(recipient["attempt"], {}).get("quorum", {})
                if not any(item["job"] == source and item["attempt"] == attempt and
                           item["candidate"] == refs.get("candidate") and origin_run == self.run
                           for item in selection.get("selected", [])):
                    self.handoff_coverage = False
                    continue
            if dispatched and spec.get("quorum", {}).get("reply_format") == "status-v1":
                try:
                    proof = quorum.response_proof(self.project, self.db, self.run, self.plan, self.specs[source], attempt)
                    if (kind != "candidate-report" or item["truncated"] or item["bytes"] != proof["bytes"] or
                            item["sha256"] != proof["response_sha256"]):
                        raise ValueError("Typed reply exposure changed")
                except (OSError, ValueError, TypeError, KeyError):
                    self.handoff_coverage = False
                    continue
            sender = self.dependency(spec, origin_run, source, attempt, refs)
            if (sender is None or source in seen or
                    (dispatched and sender["seat"] != origin.get("seat"))):
                continue
            seen.add(source)
            entry = dict(phase="dispatched" if dispatched else "prepared", kind=kind, origin=sender,
                         recipient=recipient, references=self.events_for(refs, origin_run, source, attempt))
            if dispatched:
                entry.update({key: item[key] for key in ("bytes", "sha256", "truncated")})
                if kind == "approved-observations":
                    allowed = spec.get("acceptance", {}).get(source)
                    if allowed is None or item.get("observation_keys") != sorted(allowed):
                        continue
                    entry["observation_keys"] = allowed
            if "graph_routes" in spec:
                route = spec["graph_routes"].get(source)
                if route is None:
                    continue
                entry["approved_route"] = route
            entries.append(entry)
        return entries

    def source_attempts(self, origin, before):
        row = self.db.execute("SELECT plan FROM execution WHERE id=? AND project=?",
                              (origin, self.plan["project"])).fetchone()
        if row is None:
            return {}
        try:
            plan = json.loads(row["plan"])
            if digest(plan) != origin:
                return {}
        except (ValueError, TypeError, RecursionError):
            return {}
        previous = Projection(self.db, origin, plan, False, self.project)
        identified = {carry["attempt"]: key for key, carry in self.plan["amendment"]["carried"].items()
                      if carry["run"] == origin}
        retained, _ = trace_window(self.db, origin, before - 1)
        for entry in retained:
            event = decode(entry, origin, previous.specs)
            if (event and event["attempt"] in identified and event["job"] == identified[event["attempt"]] and
                    event["kind"] in ("attempt-started", "attempt-passed")):
                previous.observe(event)
        return {key: facts["references"] for key, facts in previous.attempts.items() if facts["state"] == "passed"
                and journal.same_execution_inputs(plan, self.plan, previous.specs[facts["job"]], self.specs[facts["job"]])}

    def record_carry(self, event, spec):
        key = event["job"]
        carry = self.plan.get("amendment", {}).get("carried", {}).get(key)
        if not carry or carry["attempt"] != event["attempt"] or carry != event["details"].get("origin"):
            return None
        origin = carry["run"]
        if origin not in self.origins:
            self.origins[origin] = self.source_attempts(origin, event["cursor"])
        refs = self.origins[origin].get(carry["attempt"])
        if refs is None or any(carry["evidence"].get(field) != value for field, value in refs.items()) or any(
                refs.get(field) != value for field, value in carry["evidence"].items() if field in (*OUTPUT_KEYS, "mcp")):
            return None
        self.carried[key] = carry
        self.change_job(key, "passed", None, event)
        return dict(origin=relationship(carry["run"], spec, carry["attempt"]),
                    references=self.events_for(carry["evidence"], carry["run"], key, carry["attempt"]))

    def request_gate(self, event, spec, selected):
        proof = event["details"].get("request_gate")
        source = spec.get("request_gate")
        if not source or not isinstance(proof, dict) or not bounded_id(proof.get("attempt")):
            return None
        facts = self.attempts.get(proof["attempt"])
        if not facts or facts["job"] != source or facts["state"] != "passed":
            return None
        expected = dict(source=source, attempt=proof["attempt"], event=facts.get("terminal_event"),
                        report=facts["references"].get("candidate"),
                        correlation=spec["graph_routes"][source]["correlation"], selected=selected)
        limit = self.specs[source].get("max_requests")
        if limit is not None:
            count = proof.get("requested_count")
            if (type(proof.get("max_requests")) is not int or type(count) is not int or
                    not int(selected) <= count <= limit):
                return None
            expected.update(max_requests=limit, requested_count=count)
        if spec.get("request_payload") == "addressed":
            expected["format"] = "addressed-v2"
            if selected:
                if (not bounded_id(proof.get("message_sha256"), SHA256) or
                        type(proof.get("message_bytes")) is not int or not 1 <= proof["message_bytes"] <= 1024):
                    return None
                expected.update(message_sha256=proof["message_sha256"], message_bytes=proof["message_bytes"])
        from . import exchange
        stage = exchange.stage_for(self.plan, source)
        if stage:
            if type(proof.get("round")) is not int:
                return None
            expected.update(format="generated-v3", round=stage["round"])
            if selected:
                expected["work_id"] = exchange.work_id(self.run, spec, proof["attempt"], expected["report"],
                                                       expected["message_sha256"])
        if (not bounded_id(expected["event"]) or not bounded_id(expected["report"], SHA256) or
                proof != expected or type(proof.get("selected")) is not bool):
            return None
        return dict(expected, coverage="recorded-metadata-review-verifies-report")

    def attempt_event(self, event, spec, visible):
        kind, details, key = (event[field] for field in ("kind", "details", "attempt"))
        seat = relationship(self.run, spec, key)
        facts = self.attempts.get(key)
        if kind == "attempt-started":
            facts = self.open_attempt(event, spec)
            if facts is None:
                return False
            self.attempts[key] = facts
            if "claim_window" in details:
                visible["claim_window"] = details["claim_window"]
            visible["recipient"], visible["state"] = seat, "running"
            if self.plan.get("delegation", {}).get("origin") is not None:
                try:
                    root, parent, _ = contracts.managed_root(self.db, self.run, self.plan)
                    if "managed_child_max_parallel" in parent.get("work_contract", {}):
                        contracts.managed_children(self.db, root, parent)
                        facts["managed_capacity"] = visible["managed_capacity"] = details["managed_capacity"]
                except (ValueError, KeyError, TypeError):
                    self.clean = False
                    return False
            if "request_gate" in spec:
                gate = self.request_gate(event, spec, True)
                if gate is None:
                    self.clean = False
                    return False
                facts["request_gate"] = visible["request_gate"] = gate
            if "observer_trigger" in spec or "adaptive_gate" in spec:
                from . import collective
                try:
                    facts[collective.conditional_field(spec)] = visible[collective.conditional_field(spec)] = collective.observer_proof(self.db, self.run, spec, key, project=self.project, plan=self.plan)
                except (ValueError, KeyError, TypeError, OSError):
                    self.clean = False
                    return False
            if "quorum" in spec:
                try:
                    selection = quorum.proof(self.db, self.run, spec, key)
                    if quorum.available_only(spec):
                        quorum.verify_reports(self.project, self.db, self.run, selection, plan=self.plan)
                    facts["quorum"] = visible["quorum"] = selection
                except (ValueError, KeyError, TypeError):
                    self.clean = False
                    return False
        elif facts is None or facts["job"] != event["job"]:
            return False
        elif kind == "attempt-dispatched":
            if (facts["state"] != "running" or facts["dispatched_at"] is not None or facts.get("slot_cancellation") or
                    details.get("seat") != spec["seat"] or
                    (spec["kind"] == "tool" and details.get("tool") != spec.get("tool"))):
                return False
            if "lifecycle" in details:
                recorded = self.db.execute("SELECT evidence FROM attempts WHERE run=? AND id=? AND job=?",
                                           (self.run, key, spec["id"])).fetchone()
                if (not recorded or not process.valid_attempt_evidence(key, recorded["evidence"]) or
                        details["lifecycle"] != process.evidence_pin(key, recorded["evidence"])):
                    self.clean = False
                    return False
                visible["lifecycle"] = dict(backend=details["lifecycle"]["backend"], coverage="recorded-dispatch-bound")
            facts["dispatched_at"], facts["dispatch_cursor"] = event["at"], event["cursor"]
            visible["recipient"] = seat
            harness = details.get("harness")
            if harness in ("codex", "claude", "copilot", "cline", "opencode", "direct") and harness == self.seats.get(spec["seat"], {}).get("effective", {}).get("harness"):
                visible["harness"] = harness
            if "observer_input" in spec:
                observed = details.get("observer_metadata")
                from . import collective
                try:
                    snapshot = collective.observation_snapshot(self.db, self.run, self.plan, spec, key, project=self.project)
                    expected = dict(sha256=digest(snapshot), jobs=snapshot["jobs"],
                                    events=len(snapshot["events"]), total=snapshot["total"])
                except (ValueError, KeyError, TypeError, OSError):
                    self.clean = False
                    return False
                if isinstance(observed, dict) and digest(observed) == digest(expected):
                    visible["observer_metadata"] = dict(sha256=observed["sha256"], jobs=observed["jobs"],
                                                        events=observed["events"], total=observed["total"],
                                                        authority="metadata-only-dispatched")
                else:
                    self.clean = False
                    return False
            question = self.plan.get("delegation", {}).get("question")
            if question is not None:
                proposal = self.plan["delegation"]
                if (details.get("managed_question") != digest(question) or spec["id"] != proposal["job"] or spec["seat"] != proposal["target"]):
                    self.clean = False
                    return False
                visible["managed_question"] = dict(proposal=proposal["id"], correlation=proposal["correlation"],
                    message_sha256=question["message_sha256"], message_bytes=question["message_bytes"],
                    coverage="reviewed-addressed-data-no-authority-transfer")
            if "managed_reply" in spec:
                reply = spec["managed_reply"]
                if details.get("managed_reply") == digest(reply):
                    visible["managed_reply"] = dict(proposal=reply["proposal"], correlation=reply["correlation"],
                        run=reply["run"], attempt=reply["references"]["attempt"], handoff=reply["handoff"],
                        sha256=details["managed_reply"], coverage=reply["coverage"], state="dispatch-input-bound")
                else:
                    self.clean = False
            if "adaptive_gate" in spec:
                from . import collective
                try:
                    origin = collective.adaptive_snapshot(self.db, self.run, self.plan, spec, key, project=self.project)
                    if details.get("adaptive_metadata") != digest(origin):
                        raise ValueError("Adaptive metadata proof changed")
                    visible["adaptive_metadata"] = origin
                except (ValueError, KeyError, TypeError, OSError):
                    self.clean = False
                    return False
            if "fresh_action" in spec:
                origin = spec["fresh_action"]
                if details.get("fresh_action") == digest(origin):
                    visible["fresh_action"] = dict(origin["request"], attempt=origin["attempt"], target=origin["target"], coverage=origin["coverage"], sha256=details["fresh_action"])
                else:
                    self.clean = False
            if spec.get("restart_context") == "structured" and "structured_restart" in details:
                if bounded_id(details["structured_restart"], SHA256):
                    visible["structured_restart"] = dict(checkpoint=details["structured_restart"], lifecycle="fresh-activation")
                else:
                    self.clean = False
            if "navigation" in spec:
                from . import navigation
                expected = navigation.receipt(spec)
                if details.get("navigation") == expected:
                    visible["navigation"] = expected
                else:
                    self.clean = False
            if spec.get("guidance"):
                from team_builder.shared_guidance import projection
                selected = projection(spec["guidance"])
                if details.get("guidance_delivery") == digest(selected):
                    visible["guidance_delivery"] = dict(delivery=selected["delivery"],
                        resources=len(selected["resources"]),
                        files=sum(len(item["files"]) for item in selected["resources"]),
                        sha256=details["guidance_delivery"], state="dispatch-input-bound")
                else:
                    self.clean = False
            self.route_counts["dispatch", None, spec["seat"]] += 1
            if "communications" in details and spec["kind"] != "tool":
                handoffs = self.communications(event, spec, seat, True)
                visible["handoffs"] = handoffs
                if not isinstance(details["communications"], list) or len(handoffs) != len(details["communications"]):
                    self.clean = False
                for entry in handoffs:
                    self.route_counts["handoff-item", entry["origin"]["seat"], spec["seat"]] += 1
            elif spec["kind"] != "tool" and context.content_dependencies(spec):
                self.handoff_coverage = False
        elif kind == "dependency-handoff":
            if facts["state"] != "running" or facts["dispatched_at"] is not None:
                return False
            visible.update(recipient=seat, handoffs=self.communications(event, spec, seat, False))
        elif kind == "attempt-progress":
            progress = diagnostics.safe_progress(details)
            if progress is None or facts["dispatched_at"] is None or facts["state"] != "running":
                return False
            if progress["stage"] == "session-opened":
                if "session_ref" in facts:
                    facts["session_ref"] = None
                    self.clean = False
                    return False
                facts["session_ref"] = progress.get("session_ref")
            progress["advice"] = diagnostics.REASONS.get(progress.pop("reason", None))
            visible.update(origin=seat, recipient=actor("scheduler"), progress=progress)
            if "usage" in progress:
                # The adapter emits at most one usage record per attempt.
                # Keep the raw journal for audit, never choose a later total
                # or count a repeated observation as another request.
                if facts["usage"] is not None or facts.get("usage_conflict"):
                    facts["usage_conflict"] = True
                    facts["usage"] = None
                    self.clean = False
                    return False
                facts["usage"] = progress["usage"]
                if "request_ref" in progress:
                    facts["request_ref"] = progress["request_ref"]
            facts["generation_observed"] |= progress["stage"] == "turn-completed" and not progress.get("provisional", False)
            if "tool_calls" in progress:
                if facts["tool_calls"] is not None:
                    return False
                summary = progress.pop("tool_calls")
                calls = []
                permitted = sum(call["state"] == "permitted" for call in summary["calls"])
                inconsistent = permitted > 1  # The exact CSV attempt grant is single-use.
                for call in summary["calls"]:
                    state = call["state"]
                    if call["kind"] == "native-mcp" and ("mcp" not in spec or permitted > 1):
                        if state in ("permitted", "retry-denied", "rejected"):
                            inconsistent = True
                        state = "pending" if state == "pending" else "unclassified"
                    entry = dict(kind=call["kind"], state=state)
                    if call["kind"] == "native-mcp" and state in ("permitted", "retry-denied", "rejected"):
                        entry["tool"] = spec["mcp"]["tool"]
                    if state == "permitted":
                        entry["receipt"] = call["receipt"]
                    calls.append(entry)
                if inconsistent:
                    self.clean = False
                facts["tool_calls"] = visible["tool_calls"] = dict(
                    coverage="partial" if inconsistent else summary["coverage"], calls=calls)
        elif kind[8:] in ATTEMPT_TERMINAL:
            state = kind[8:]
            if facts["state"] != "running" and not (facts["state"] == "lease-unconfirmed" and
                                                     state in ("cancelled", "interrupted")):
                return False
            if facts.get("slot_cancellation") and state != "lease-unconfirmed" and (
                    state != "cancelled" or details.get("slot_cancellation") != facts["slot_cancellation"]["event"]):
                return False
            if "slot_cancellation" in details:
                try:
                    visible["slot_cancellation"] = quorum.cancelled_attempt_proof(
                        self.project, self.db, self.run, self.plan, spec, event)
                except (ValueError, KeyError, TypeError, OSError):
                    return False
            if state != "lease-unconfirmed":
                self.day_events.append((event["at"], "attempt", key, "ended"))
            facts.update(ended_at=event["at"] if state != "lease-unconfirmed" else None, state=state, terminal_event=event["id"],
                         references=self.attempt_output(key, spec, state, details))
            summary = facts.get("tool_calls")
            if state != "lease-unconfirmed" and summary and any(
                    call.get("state") == "permitted" and call.get("receipt") != facts["references"].get("receipt")
                    for call in summary["calls"]):
                # A reported permitted call remains an observation, not a
                # verified use, if its settled attempt lacks a matching receipt.
                summary["coverage"] = "partial"
                if state == "passed":
                    self.clean = False
            self.change_job(event["job"], "pending" if state == "deferred" else state, visible["reason"], event)
            visible.update(state=state, next_action=RECOMMENDATIONS.get(state),
                           references=self.events_for(facts["references"], self.run, event["job"], key))
            if state == "passed" and quorum.typed_reply(self.plan, spec):
                try:
                    visible["typed_reply"] = quorum.response_proof(self.project, self.db, self.run, self.plan, spec, key)
                    facts["typed_reply"] = visible["typed_reply"]
                except (ValueError, KeyError, TypeError, OSError):
                    return False
            if "merge" in spec and state == "passed":
                frozen = spec["merge"]
                proof = dict(preview=frozen["id"], target=frozen["target"], patch=facts["references"].get("patch"),
                             parents=[item["checkpoint"] for item in frozen["parents"]], authority="local-reconstruction-no-native-dispatch")
                if facts["dispatched_at"] is None and proof["patch"] and details.get("merge") == digest(proof):
                    visible["merge"] = dict(proof, coverage="recorded-local-reconstruction")
                else:
                    self.clean = False
            if visible["references"]:
                origin = (dict(actor("tool", run=self.run, job=spec["id"], attempt=key), tool=spec["tool"])
                          if spec["kind"] == "tool" else seat)
                visible.update(origin=origin, recipient=actor("scheduler"))
        elif kind != "attempt-scratch-retained":
            return False
        visible.update(attempt_number=facts["ordinal"],
                       timing=dict(claimed_at=facts["claimed_at"], dispatched_at=facts["dispatched_at"],
                                   ended_at=facts["ended_at"],
                                   preparation_ms=elapsed(facts["claimed_at"], facts["dispatched_at"]),
                                   execution_ms=elapsed(facts["dispatched_at"], facts["ended_at"]),
                                   elapsed_ms=elapsed(facts["claimed_at"], facts["ended_at"])))
        if spec["kind"] == "tool" and (facts["dispatched_at"] or "receipt" in facts["references"]):
            visible["tool"] = spec["tool"]
        return True

    def admission(self, event, visible):
        kind, details = event["kind"], event["details"]
        if kind == "run-started":
            self.started, self.ended = self.started or event["at"], None
            self.state, self.reason = "running", None
            self.launch_failed = False
            self.recovery_blocker = None
            self.recovery_jobs.clear()
            trial = details.get("trial_dispatch")
            if bounded_id(trial, SHA256):
                visible["trial_dispatch"] = trial
            intent = details.get("intent")
            if bounded_id(intent) and intent in self.requests:
                requested = self.requests[intent]
                visible.update(action=requested[0], control_event=intent)
                if requested[0] == "retry":
                    for key in requested[1]:
                        self.change_job(key, "pending", None, event)
            self.launch = None
        elif kind == "run-interrupted" and self.state == "cancelling":
            # The scheduler retains admission and durable cancelling state
            # when it cannot confirm process-tree exit.
            self.reason = self.recovery_blocker = visible["reason"]
            visible["next_action"] = "Reconcile the unfinished cancellation."
        elif kind[4:] in RUN_TERMINAL:
            self.state, self.reason, self.ended = kind[4:], visible["reason"], event["at"]
            self.launch = None
            self.launch_failed = False
            self.recovery_blocker = None
            self.recovery_jobs.clear()
        elif kind == "run-launch-failed":
            self.reason = visible["reason"]
            self.launch = None
            self.launch_failed = True
            visible["next_action"] = "Inspect the launch failure before trying again."
        elif kind == "run-cancel-requested":
            self.state, self.reason = "cancelling", visible["reason"]
        elif kind == "run-superseded" and details.get("successor") == self.approved_successor():
            if not bounded_id(details.get("successor"), SHA256):
                return False
            self.superseded_by = visible["successor"] = details["successor"]
            visible["next_action"] = "Open the approved successor run."
            self.launch = None
        else:
            return False
        visible["state"] = self.state
        return True

    def approved_successor(self):
        successor = journal.superseded_by(self.db, self.run)
        if bounded_id(successor, SHA256) and self.db.execute(
                "SELECT 1 FROM execution WHERE id=? AND project=?", (successor, self.plan["project"])).fetchone():
            return successor
        return None

    def control(self, event, visible):
        kind, details = event["kind"], event["details"]
        action = details.get("action")
        if not isinstance(action, str) or action not in CONTROL_ACTIONS:
            return False
        visible.update(origin=actor("operator"), recipient=actor("scheduler"), action=action)
        if "policy_proposal" in details:
            if action != "retry" or not bounded_id(details["policy_proposal"], SHA256):
                return False
            visible["policy_proposal"] = details["policy_proposal"]
        if "automatic_policy" in details:
            action_pin = details["automatic_policy"]
            rule = self.plan.get("retry_policy", {})
            if (kind != "control-accepted" or action != "retry" or rule.get("mode") != "automatic" or
                    not isinstance(action_pin, dict) or digest(action_pin) != details.get("policy_proposal") or
                    action_pin.get("policy_sha256") != digest(rule) or action_pin.get("run") != self.run or
                    action_pin.get("job") != event["job"] or action_pin.get("revision") != details.get("expected") or
                    action_pin.get("action") != "retry" or "observer_proposal" in details):
                return False
            visible.update(origin=actor("scheduler"), automatic_policy=action_pin)
        if "observer_proposal" in details:
            proposal = details["observer_proposal"]
            if (kind != "control-accepted" or not isinstance(proposal, dict) or
                    digest({k: v for k, v in proposal.items() if k != "id"}) != proposal.get("id") or
                    proposal.get("run") != self.run or proposal.get("policy_proposal") != details.get("policy_proposal") or
                    not bounded_id(proposal.get("observation")) or
                    proposal.get("observer") not in {item["id"] for item in self.plan["assignment"]["team"]["nodes"]}):
                return False
            pinned = proposal.get("action")
            if (action not in ("retry", "cancel-slot") or not isinstance(pinned, dict) or
                    (action == "retry" and digest(pinned) != proposal.get("policy_proposal")) or
                    pinned.get("trigger_event") != proposal["observation"] or pinned.get("job") != event["job"] or
                    pinned.get("revision") != details.get("expected") or
                    proposal.get("subject") != self.specs.get(event["job"], {}).get("seat")):
                return False
            visible["observer_proposal"] = {key: proposal[key] for key in
                                            ("id", "observer", "observation", "subject", "policy_proposal") if key in proposal}
        if event["job"] is not None:
            visible["affected_seat"] = self.specs[event["job"]]["seat"]
        if kind == "control-accepted":
            if action == "withdraw":
                pin = details.get("withdrawal")
                if not isinstance(pin, dict) or not bounded_id(pin.get("event")) or not event["job"]:
                    return False
                origins = [e for e in journal.matching_events(self.db, self.run, kind="job-cancelled") if e["id"] == pin["event"]]
                try:
                    origin, = origins
                    if quorum.withdrawal_proof(self.project, self.db, self.run, self.plan,
                                               self.specs[event["job"]], origin) != pin:
                        return False
                except (ValueError, KeyError, TypeError, OSError):
                    return False
                visible["withdrawal"] = pin
            if action == "cancel-slot":
                try:
                    pin = quorum.cancellation_proof(self.project, self.db, self.run, self.plan,
                                                    self.specs[event["job"]], event)
                    facts = self.attempts.get(pin["attempt"], {})
                    if self.state != "running" or facts.get("state") != "running" or facts.get("slot_cancellation"):
                        return False
                    facts["slot_cancellation"] = pin
                except (ValueError, KeyError, TypeError, OSError):
                    return False
                visible["slot_cancellation"] = pin
            requeued = details.get("requeued", [])
            if (not isinstance(requeued, list) or len(requeued) > MAX_JOBS or
                    any(not isinstance(job, str) or job not in self.specs for job in requeued)):
                return False
            self.requests[event["id"]] = action, requeued
            if action in journal.DISPATCH_STATES:
                self.launch = action
            if action == "pause":
                if self.state == "running":
                    self.state = "pausing"
                elif self.state == "approved":
                    self.state, self.reason, self.ended = "paused", "Paused before dispatch", event["at"]
                self.launch = None
            if action == "cancel" and self.state in ("running", "pausing"):
                self.state = "cancelling"
                self.launch = None
        else:
            visible["next_action"] = "Refresh run status before issuing another control."
            if kind == "control-blocked" and action == "recover":
                visible["next_action"] = "Follow the scheduler’s current progress."
            if kind == "control-unknown" and action == "recover":
                unresolved = details.get("attempts")
                visible["next_action"] = "Inspect the recorded ownership before trying recovery again."
                if unresolved is not None:
                    if (not isinstance(unresolved, list) or not 0 < len(unresolved) <= MAX_SLOTS or
                            not all(bounded_id(key) and self.attempts.get(key, {}).get("state") in
                                    ("running", "lease-unconfirmed") for key in unresolved)):
                        return False
                    visible["unresolved_attempts"] = unresolved
                    self.recovery_jobs = {self.attempts[key]["job"] for key in unresolved}
                    if self.state != "cancelling":
                        self.state = "interrupted"
                    visible["next_action"] = ("Reconcile the unfinished cancellation." if self.state == "cancelling"
                                              else RECOMMENDATIONS["interrupted"])
                    self.ended = None
                self.recovery_blocker = visible["reason"]
        visible["state"] = self.state
        return True

    def observations(self):
        """Summarize the retained prefix only. An absent milestone is unknown."""
        models, _ = self.calls()
        opened = sum(bool(item.get("session_ref")) for item in models)
        completed = sum(item["generation_observed"] for item in models)
        conflicts = any(item.get("request_conflict") for item in models)
        return dict(version=1, policy_sha256=self.policy, admitted_attempts=len(self.attempts),
                    model_dispatches=sum(item["dispatch_cursor"] is not None for item in models),
                    request_refs=len({m["request_ref"] for m in models if m.get("request_ref")}),
                    requests_unknown=sum(not m.get("request_ref") for m in models),
                    repeated_requests=sum(m.get("repeat_request", False) for m in models),
                    conflicting_attempts=sum(m.get("request_conflict", False) for m in models),
                    reported_sessions=opened, unknown_sessions=len(models) - opened,
                    observed_generations=completed, unknown_generations=len(models) - completed,
                    rejected=dict(self.rejected), stages=dict(self.stage_counts),
                    coverage="complete" if self.complete and self.clean and not conflicts else "partial",
                    basis="retained-journal-only")

    def notice(self, event, spec):
        """Recognize scoped notices without projecting payloads, grants or a second charge."""
        from . import direct, tasks
        kind, data, key = event["kind"], event["details"], event["attempt"]
        if kind in TASK_NOTICES:
            link = tasks.linked(self.db, self.run)
            return spec is None and key is None and link is not None and link["task"] == data.get("task")
        facts = self.attempts.get(key)
        if kind == "task-effect-reconciled":
            if spec is not None or not facts or data.get("outcome") != "effect-verified" or not journal.exists_table(self.db, "task_actions"):
                return False
            action = data.get("action")
            return isinstance(action, str) and self.db.execute(
                "SELECT 1 FROM task_actions WHERE id=? AND run=? AND attempt=? AND phase='settled'",
                (action, self.run, key)).fetchone() is not None
        if not spec or not facts or facts["job"] != spec["id"] or facts["state"] != "running":
            return False
        harness = self.seats.get(spec["seat"], {}).get("effective", {}).get("harness")
        if kind in ("usage-overlap", "usage-held"):
            route = direct.ROUTE if harness == "direct" else "native/" + str(harness)
            return bool(harness) and data.get("route") == route and isinstance(data.get("reason"), str)
        if kind == "native-child-observed":
            return (harness == "codex" and spec.get("observe_native_children") is True and
                    bounded_id(data.get("child_ref"), SHA256) and data.get("coverage") == "reported-only" and
                    data.get("status") in diagnostics.NativeChildren.STATES and
                    data.get("operation") in diagnostics.NativeChildren.OPERATIONS)
        if kind.startswith("native-"):
            pin = spec.get("native_session", {})
            if kind == "native-resume-requested":
                return "resume" in pin and data.get("receipt") == pin["resume"]["receipt"]
            return ("steer" in pin and data.get("input") == pin["steer"]["id"] and
                    data.get("proof") == digest(pin["steer"]["text"]))
        call = data.get("call")
        if harness != "direct" or not bounded_id(call, SHA256):
            return False
        calls = facts.setdefault("direct_calls", {})
        if kind == "direct-call-intent":
            index = data.get("index")
            if (data.get("route") != direct.ROUTE or type(index) is not int or index != len(calls) or
                    call != digest([key, direct.PROFILE, index]) or not bounded_id(data.get("request_sha256"), SHA256)):
                return False
            calls[call] = "active"
            return True
        if kind == "direct-call-settled":
            if calls.get(call) != "active" or type(data.get("uncertain")) is not bool:
                return False
            calls[call] = "uncertain" if data["uncertain"] else "settled"
            return True
        if kind == "direct-stream":
            return calls.get(call) == "active" and data.get("stage") in ("opened", "text") and data.get("provisional") is True
        return (calls.get(call) == "settled" and bounded_id(data.get("tool"), SHA256) and
                bounded_id(data.get("arguments"), SHA256) and isinstance(data.get("tool_call"), str))

    def observe(self, event):
        if event is None:
            self.rejected["invalid-record"] += 1
            self.clean = False
            return None
        kind, key = event["kind"], event["attempt"]
        facts = self.attempts.get(key)
        if kind == "attempt-progress" and facts and facts["job"] == event["job"]:
            if facts["state"] != "running" or facts["dispatched_at"] is None:
                self.rejected["late-progress" if facts["state"] != "running" else "before-dispatch"] += 1
                self.clean = False
                return None
            progress = diagnostics.safe_progress(event["details"])
            if progress:
                stage = progress["stage"]
                # Duplicate usage and session openings must go through the
                # withdrawal logic. Other repeats have no new evidence.
                if ((stage, progress.get("provisional", False)) in facts.get("stages", ()) and "usage" not in progress
                        and stage != "session-opened" and "tool_calls" not in progress):
                    self.rejected["duplicate-progress"] += 1
                    self.clean = False
                    return None
        visible = self._observe(event)
        if visible is None:
            self.rejected["unverified-progress" if kind == "attempt-progress" else "unverified-event"] += 1
            return None
        parent = None
        if kind == "control-accepted":
            self.intent_ids.add(event["id"])
        elif kind == "run-started":
            intent = event["details"].get("intent")
            if isinstance(intent, str) and intent in self.intent_ids:
                parent = intent
            self.admission_id = event["id"]
        elif kind.startswith("run-"):
            parent = self.admission_id
            if kind[4:] in RUN_TERMINAL:
                self.admission_id = None
        elif kind == "attempt-started":
            parent = self.admission_id
            self.attempts[key]["claim_event"] = event["id"]
        elif facts and facts["job"] == event["job"] and (kind.startswith("attempt-") or kind == "dependency-handoff" or
                                                         kind in ATTEMPT_NOTICES):
            parent = facts.get("dispatch_event") or facts.get("claim_event")
            if kind == "attempt-dispatched":
                facts["dispatch_event"] = event["id"]
            elif kind == "attempt-progress":
                stage = visible["progress"]["stage"]
                facts.setdefault("stages", []).append((stage, visible["progress"].get("provisional", False)))
                self.stage_counts[stage] += 1
        visible["causal"] = dict(version=1, parent=parent, policy_sha256=self.policy)
        return visible

    def _observe(self, event):
        self.last_at = event["at"]
        kind, key, details = event["kind"], event["job"], event["details"]
        spec = self.specs.get(key)
        visible = {field: event[field] for field in ("cursor", "id", "at", "kind", "job", "attempt")}
        visible.update(origin=actor("scheduler"), recipient=None, reason=display(details.get("reason")),
                       action=None, state=None)
        if kind in ATTEMPT_NOTICES or kind in TASK_NOTICES or kind == "task-effect-reconciled":
            if not self.notice(event, spec):
                self.clean = False
                return None
            # Details can include provisional text, raw provider IDs or local account labels.
            visible.update(reason=None, authority="metadata-only")
        elif kind in ("plan-approved", "amendment-approved"):
            self.state = "approved"
            for job in self.jobs.values():
                job["state"] = "pending"
        elif kind == "job-carried":
            carried = self.record_carry(event, spec)
            if carried is None:
                self.clean = False
                return None
            visible.update(carried, state="passed")
        elif kind.startswith("job-") and (kind[4:] in JOB_TERMINAL or kind == "job-pending"):
            self.change_job(key, kind[4:], visible["reason"], event)
            visible.update(state=kind[4:], next_action=RECOMMENDATIONS.get(kind[4:]))
            if kind == "job-blocked" and "quorum_timeout" in details:
                try:
                    visible["quorum_timeout"] = quorum.timeout_proof(self.db, self.run, spec, event)
                    if quorum.available_only(spec):
                        quorum.verify_reports(self.project, self.db, self.run, visible["quorum_timeout"], plan=self.plan)
                except (ValueError, KeyError, TypeError):
                    self.clean = False
                    return None
            if kind == "job-blocked" and "quorum_closed" in details:
                try:
                    visible["quorum_closed"] = quorum.closure_proof(self.db, self.run, self.plan, spec, event)
                except (ValueError, KeyError, TypeError):
                    self.clean = False
                    return None
            if kind == "job-cancelled" and "quorum_withdrawal" in details:
                try:
                    visible["quorum_withdrawal"] = quorum.withdrawal_proof(self.project, self.db, self.run, self.plan, spec, event)
                except (ValueError, KeyError, TypeError, OSError):
                    self.clean = False
                    return None
            if kind == "job-skipped" and ("observer_trigger" in spec or "adaptive_gate" in spec):
                from . import collective
                try:
                    visible[collective.conditional_field(spec)] = collective.observer_proof(self.db, self.run, spec, project=self.project, plan=self.plan)
                except (ValueError, KeyError, TypeError, OSError):
                    self.clean = False
                    return None
            if kind == "job-skipped" and "request_gate" in spec:
                gate = self.request_gate(event, spec, False)
                if gate is None:
                    self.clean = False
                    return None
                visible["request_gate"] = gate
        elif kind.startswith("attempt-") or kind == "dependency-handoff":
            if not self.attempt_event(event, spec, visible):
                self.clean = False
                return None
        elif kind.startswith("run-"):
            if not self.admission(event, visible):
                self.clean = False
                return None
        elif kind in ("control-accepted", "control-rejected", "control-stale", "control-blocked", "control-unknown"):
            if not self.control(event, visible):
                self.clean = False
                return None
        elif kind == "review-verdict" and details.get("verdict") in ("approved", "changes-requested"):
            visible.update(origin=actor("operator"), recipient=actor("scheduler"), verdict=details["verdict"])
            self.day_events.append((event["at"], "review", event["id"], details["verdict"]))
        elif kind == "delivery-integrated":
            return visible
        else:
            self.clean = False
            return None
        return visible

    def summary(self, clock):
        waiting = []
        gates = [job for job in self.plan["satisfaction"] if self.jobs[job]["state"] in ("pending", "running")]
        leases = [key for key, job in self.jobs.items() if job["state"] == "lease-unconfirmed" or key in self.recovery_jobs]
        scope = min(("run", "project", "workspace"), key=lambda kind: self.plan[kind + "_slots"])
        active_seats = {}
        active = 0
        for key, job in self.jobs.items():
            if job["state"] == "running":
                active += 1
                active_seats.setdefault(self.specs[key]["seat"], []).append(key)
        for key, job in self.jobs.items():
            spec = self.specs[key]
            if job["state"] not in ("pending", "blocked", "lease-unconfirmed"):
                continue
            states = {name: info["state"] for name, info in self.jobs.items()}
            members = spec.get("quorum", {}).get("members", [])
            threshold = spec.get("quorum", {}).get("minimum", 0)
            if spec.get("wait_for_requests"):
                for item in self.attempts.values():
                    if item["job"] in members and "request_gate" in item:
                        threshold = max(threshold, item["request_gate"]["requested_count"])
            needs = [item for item in spec["needs"] if item not in members and (states[item] not in JOB_TERMINAL if "observer_trigger" in spec or "adaptive_gate" in spec else states[item] != "passed")]
            if quorum.available_only(spec):
                # Only facts already observed at this cursor count, not future
                # attempt state from the live database.
                passing = {item["job"] for item in self.attempts.values() if item["state"] == "passed" and
                           item.get("typed_reply", {}).get("status") == "available"}
                available = {item for item in members if states[item] == "passed" and item in passing}
                named = set(spec["quorum"].get("required_available", []))
                # Additional interchangeable replies cannot fill a named slot.
                need_others = len(available - named) < threshold - len(named)
                needs.extend(item for item in members if (item in named and item not in available)
                             or (need_others and item not in named and states[item] in ("pending", "running", None)))
            elif members and sum(states[item] == "passed" for item in members) < threshold:
                needs.extend(item for item in members if states[item] in ("pending", "running", None))
            reason = job["reason"]
            if job["state"] == "pending":
                same_seat = active_seats.get(spec["seat"])
                if leases and self.state in ("running", "interrupted", "cancelling"):
                    reason, needs = "Waiting for process ownership to be reconciled", leases
                elif self.state != "running":
                    reason = {"approved": "Waiting for run admission", "paused": "Run paused",
                              "pausing": "Run pausing", "cancelling": "Cancellation requested"}.get(self.state)
                    needs = []
                elif gates and key not in self.plan["satisfaction"]:
                    reason, needs = "Waiting for the satisfaction checks", gates
                elif needs:
                    reason = "Waiting for optional quorum or hard prerequisites" if members else "Waiting for prerequisites"
                elif same_seat:
                    reason, needs = "Seat is busy", same_seat
                elif quorum.parallel_wait(self.plan, states, key):
                    reason, needs = "Optional group capacity is in use", quorum.parallel_wait(self.plan, states, key)
                elif contracts.group_parallel_wait(self.plan, states, key):
                    group = contracts.group_parallel_wait(self.plan, states, key)
                    reason = "Native capacity is in use" if group == "runtime/native" else "Organizational subtree capacity is in use"
                    needs = [group]
                elif active >= self.plan[scope + "_slots"]:
                    # This run's own attempts can prove the cap was full at the trace cursor.
                    reason = scope.capitalize() + " capacity is in use"
                else:
                    reason = "Waiting for dispatch"
            waiting.append(dict(job=key, seat=spec["seat"], reason=reason, waiting_for=needs))
        end = self.ended or (clock if self.state in ("running", "pausing", "cancelling") else None)
        blocker = None
        if self.state in ("failed", "blocked", "interrupted", "running"):
            for state in ("lease-unconfirmed", "failed", "blocked", "interrupted"):
                item = next(((key, job) for key, job in self.jobs.items() if job["state"] == state and job["reason"]), None)
                if item:
                    key, job = item
                    blocker = dict(job=key, seat=self.specs[key]["seat"], reason=job["reason"])
                    break
        action = "Wait for the scheduler to admit the requested launch." if self.launch else RECOMMENDATIONS.get(self.state)
        if self.state == "running" and action is None:
            action = "Wait for the active attempts to settle." if active else "Follow the scheduler’s next recorded update."
        if self.recovery_blocker:
            action = ("Reconcile the unfinished cancellation." if self.state == "cancelling"
                      else "Inspect the recorded ownership before trying recovery again.")
        if self.launch_failed:
            action = "Inspect the launch failure before trying again."
        if self.superseded_by:
            action = "Open the approved successor run."
        return dict(state=self.state, reason=self.reason or self.recovery_blocker or (blocker and blocker["reason"]),
                    action=action, blocker=blocker, launch_pending=None if self.superseded_by else self.launch,
                    superseded_by=self.superseded_by,
                    started_at=self.started, ended_at=self.ended, elapsed_ms=elapsed(self.started, end),
                    waiting=waiting, coverage="complete" if self.complete and self.clean else "partial")

    def today(self, date, zone, name, basis):
        events = [item for item in self.day_events if at(item[0]).astimezone(zone).date() == date]
        job_states = {}
        for _, group, key, state in events:
            if group == "job" and state in JOB_TERMINAL:
                job_states[key] = state
        return dict(date=date.isoformat() if date else None, timezone=name, timezone_basis=basis, summary_scope="selected-run",
                    jobs=dict(started=len({key for _, group, key, state in events if (group, state) == ("job", "started")}),
                              **{state: sum(observed == state for observed in job_states.values())
                                 for state in ("passed", "failed", "blocked")}, ended=len(job_states)),
                    attempts={state: sum((group, observed) == ("attempt", state) for _, group, _, observed in events)
                              for state in ("started", "ended", "retried")},
                    review={key: sum((group, observed) == ("review", state) for _, group, _, observed in events)
                            for key, state in (("approved", "approved"), ("changes_requested", "changes-requested"))},
                    coverage="complete" if self.complete and self.clean else "partial")

    def calls(self):
        models, tools = [], []
        for attempt in self.attempts.values():
            if self.specs[attempt["job"]]["kind"] == "tool":
                if attempt["dispatch_cursor"] is not None or "receipt" in attempt["references"]:
                    tools.append(attempt)
            elif attempt["dispatch_cursor"] is not None or attempt["state"] == "lease-unconfirmed":
                models.append(attempt)
        # Keep every dispatch and tool receipt. Collapse only the generation
        # and reported usage of an explicitly repeated request in this run.
        # Copies keep the replay prefix independent of subsequent observations.
        indexed = {}
        conflicts = set()
        for index, call in enumerate(models):
            ref = call.get("request_ref")
            if not ref:
                continue
            first = indexed.setdefault(ref, index)
            if first == index:
                continue
            original = models[first]
            if call["usage"] != original["usage"] or call["generation_observed"] != original["generation_observed"]:
                conflicts.add(ref)
            models[index] = dict(call, usage=None, generation_observed=False, repeat_request=True)
        if conflicts:
            models = [dict(call, usage=None, generation_observed=False, request_conflict=True)
                      if call.get("request_ref") in conflicts else call for call in models]
        return models, tools

    def unknown_tool_attempts(self):
        return any(self.specs[attempt["job"]]["kind"] == "tool" and not attempt["dispatch_cursor"]
                   and "receipt" not in attempt["references"] and attempt["state"] not in ("deferred", "cancelled", "blocked")
                   for attempt in self.attempts.values())

    def routes(self, models, tools):
        counts = self.route_counts.copy()
        for attempt in tools:
            spec = self.specs[attempt["job"]]
            counts["tool-call", spec["seat"], spec["tool"]] += 1
        for attempt in models:
            spec = self.specs[attempt["job"]]
            if "mcp" not in spec:
                continue
            summary = attempt["tool_calls"]
            count = sum(call["state"] in ("permitted", "retry-denied", "rejected") for call in summary["calls"]) if (
                summary is not None) else int("receipt" in attempt["references"])
            if count:
                counts["tool-call", spec["seat"], spec["mcp"]["tool"]] += count
        stable = self.complete and self.clean
        coverage = dict(dispatch=stable, **{"handoff-item": stable and self.handoff_coverage,
                         "tool-call": stable and not self.unknown_tool_attempts() and
                         all(attempt["tool_calls"] and attempt["tool_calls"]["coverage"] == "complete"
                             for attempt in models if "mcp" in self.specs[attempt["job"]])})
        items = []
        for (kind, sender, target), count in counts.most_common(ROUTE_LIMIT):
            origin = actor("seat" if sender else "scheduler", seat=sender)
            recipient = dict(actor("tool"), tool=target) if kind == "tool-call" else actor("seat", seat=target)
            items.append(dict(kind=kind, origin=origin, recipient=recipient, observed=count,
                              coverage="complete" if coverage[kind] else "partial"))
        return dict(coverage="complete" if all(coverage.values()) and len(counts) <= ROUTE_LIMIT else "partial",
                    items=items)

    def usage(self, models, tools):
        stable = self.complete and self.clean
        generations = sum(a["generation_observed"] for a in models)
        model_coverage = ("partial" if generations else "unknown") if models or not stable else "complete"
        observed_tools = len(tools)
        tool_complete = stable and not self.unknown_tool_attempts()
        tokens, token_count, costs = {}, 0, []
        for call in models:
            summary = call["tool_calls"]
            coverage = summary.get("coverage") if isinstance(summary, dict) else None
            if coverage != "complete":
                tool_complete = False
            if isinstance(summary, dict):
                # Refusing a permission request does not establish an actual tool call.
                observed_tools += sum(item["kind"] != "acp-permission" for item in summary.get("calls", ()))
            elif "receipt" in call["references"]:
                observed_tools += 1
            usage = call["usage"] or {}
            if usage.get("tokens"):
                token_count += 1
                for key, value in usage["tokens"].items():
                    tokens[key] = tokens.get(key, 0) + value
            if "reported_cost_usd" in usage:
                costs.append(usage["reported_cost_usd"])
        tool_coverage = "complete" if tool_complete else "partial" if observed_tools else "unknown"

        def coverage(reported):
            if stable and reported == len(models):
                return "complete"
            return "partial" if reported else "unknown"

        return dict(model_requests=dict(observed=generations if model_coverage != "unknown" else None,
                                        coverage=model_coverage, basis="observed-completed-generations"),
                    tool_calls=dict(observed=observed_tools if tool_coverage != "unknown" else None,
                                    coverage=tool_coverage),
                    tokens=dict(reported=tokens, attempts_reported=token_count, attempts_unknown=len(models) - token_count,
                                coverage=coverage(token_count)),
                    cost=dict(reported_usd=math.fsum(costs) if costs else None, attempts_reported=len(costs),
                              attempts_unknown=len(models) - len(costs), coverage=coverage(len(costs))))

    def call_references(self, events):
        for event in events.values():
            calls = event.get("tool_calls")
            if not calls:
                continue
            # The attempted call's digest is observed at the progress cursor.
            # Its link is available only if this frame includes the verified finish.
            attempt = self.attempts.get(event["attempt"])
            verified = attempt and attempt["references"].get("receipt")
            for call in calls["calls"]:
                if "receipt" not in call:
                    continue
                if verified and call["receipt"] == verified:
                    call["reference"] = reference(self.run, event["job"], event["attempt"], "receipt", verified)
                    call["receipt_state"] = "receipt-linked"
                else:
                    call["receipt_state"] = ("unverified-terminal" if attempt and attempt.get("ended_at") is not None
                                             else "awaiting-terminal-evidence")


def read(project, run, *, after=0, through=None, limit=50, timezone_name="UTC", utc_offset_minutes=None):
    """Inspect one run, using only recorded events at or before the requested cursor."""
    validate(HASH, run, "run ID")
    number(after, "after", 0, MAX_CURSOR)
    number(limit, "limit", 1, PAGE_LIMIT)
    if through is not None:
        number(through, "through", after, MAX_CURSOR)
    zone, basis = calendar_zone(timezone_name, utc_offset_minutes)
    bound = journal.binding(project)
    if bound is None:
        raise Missing("No approved run with that ID in this project")
    workspace = bound[0]
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        if not journal.exists_table(db, "execution") or not db.execute(
                "SELECT 1 FROM execution WHERE id=? AND project=?", (run, journal.project_key(project, workspace))
        ).fetchone():
            raise Missing("No approved run with that ID in this project")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        historical = through is not None
        latest = db.execute("SELECT max(cursor) FROM events WHERE run=?", (run,)).fetchone()[0] or 0
        frame = min(through, latest) if historical else latest
        page = list(rows(db, run, after, frame, limit + 1))
        selected = {entry["cursor"] for entry in page[:limit]}
        cursor = page[min(len(page), limit) - 1]["cursor"] if page else min(after, frame)
        retained, complete = trace_window(db, run, frame)
        view = Projection(db, run, plan, complete, project)
        events = {}
        for entry in retained:
            visible = view.observe(decode(entry, run, view.specs))
            if entry["cursor"] in selected and visible:
                events[entry["cursor"]] = visible
        # An older page can fall outside the summary's bounded lookback. Give it
        # its own prefix so later state still cannot leak into individual rows.
        if selected and retained and min(selected) < retained[0]["cursor"]:
            older, whole = trace_window(db, run, cursor)
            prefix = Projection(db, run, plan, whole, project)
            for entry in older:
                visible = prefix.observe(decode(entry, run, prefix.specs))
                if entry["cursor"] in selected and visible:
                    events[entry["cursor"]] = visible
        now = journal.timestamp()
        clock = view.last_at if historical else now
        if not historical:
            view.state = row["state"]
            if "reason" in row.keys():
                view.reason = display(row["reason"])
            if view.superseded_by is None:
                view.superseded_by = view.approved_successor()
        date = at(clock).astimezone(zone).date() if clock else None
        has_approval = view.state is not None
        models, tools = view.calls()
        view.call_references(events)
        return dict(id=run, cursor=cursor, through=frame, next_after=cursor if len(page) > limit else None,
                    captured_at=clock, historical=historical, events=[events[key] for key in sorted(events)],
                    ordering=[dict(job=key, seat=job["seat"],
                                   requires=[dict(job=source, seat=view.specs[source]["seat"]) for source in job["needs"]])
                              for key, job in view.specs.items()] if has_approval else [],
                    observations=view.observations(), summary=view.summary(clock), today=view.today(date, zone, timezone_name, basis),
                    usage=view.usage(models, tools), routes=view.routes(models, tools))


# Closed vocabulary only. Journal details, authored names, paths, arbitrary
# event types and provider messages must never enter portable telemetry.
PORTABLE_EVENTS = ({"plan-approved", "amendment-approved", "run-started", "attempt-started",
                    "attempt-dispatched", "attempt-progress", "job-pending", "job-carried",
                    "dependency-handoff", "control-accepted", "control-rejected", "control-stale"} |
                   {"attempt-" + state for state in ATTEMPT_TERMINAL} |
                   {"job-" + state for state in JOB_TERMINAL} |
                   {"run-" + state for state in RUN_TERMINAL})


def otlp(project, run, **bounds):
    """Offline OTLP JSON. One point span per observed event, no inferred durations."""
    page = read(project, run, **bounds)
    trace_id = digest(["apollo.trace.v1", run])[:32]
    spans = []
    for event in page["events"]:
        when = at(event["at"]) - datetime(1970, 1, 1, tzinfo=timezone.utc)
        nanos = ((when.days * 86400 + when.seconds) * 1000000 + when.microseconds) * 1000
        if not 0 < nanos < 1 << 64:
            raise ValueError("Trace event outside OTLP timestamp range")
        attrs = [dict(key="apollo.cursor", value=dict(intValue=str(event["cursor"])))]
        for key in ("job", "attempt"):
            if event[key] is not None:
                attrs.append(dict(key="apollo." + key, value=dict(stringValue=digest([run, key, event[key]]))))
        kind = event["kind"] if event["kind"] in PORTABLE_EVENTS else "other"
        cause = event["causal"]
        attrs.append(dict(key="apollo.policy", value=dict(stringValue=cause["policy_sha256"])))
        spans.append(dict(traceId=trace_id, spanId=digest([run, event["id"]])[:16],
                          name="apollo." + kind, kind=1, startTimeUnixNano=str(nanos),
                          endTimeUnixNano=str(nanos), attributes=attrs))
        if cause["parent"]:
            spans[-1]["parentSpanId"] = digest([run, cause["parent"]])[:16]
    after = bounds.get("after", 0)
    complete = after == 0 and page["next_after"] is None and page["summary"]["coverage"] == "complete"
    attributes = [dict(key="apollo.after", value=dict(intValue=str(after))),
                  dict(key="apollo.cursor", value=dict(intValue=str(page["cursor"]))),
                  dict(key="apollo.summary_coverage", value=dict(stringValue=page["summary"]["coverage"])),
                  dict(key="service.name", value=dict(stringValue="apollo-cast")),
                  dict(key="apollo.through", value=dict(intValue=str(page["through"]))),
                  dict(key="apollo.coverage", value=dict(stringValue="complete" if complete else "partial"))]
    if page["next_after"] is not None:
        attributes.append(dict(key="apollo.next_after", value=dict(intValue=str(page["next_after"]))))
    scope = dict(name="apollo.journal", version="1")
    return dict(resourceSpans=[dict(resource=dict(attributes=attributes),
                                    scopeSpans=[dict(scope=scope, spans=spans)])])
