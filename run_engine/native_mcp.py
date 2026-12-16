"""Prepare one report attempt's native grant and verify its recorded call."""

import hashlib
import json
import re
from contextlib import contextmanager

from team_builder.store import database
from tool_catalog.checks import digest
from tool_catalog.mcp import MAX_ATTEMPT_CALLS, csv_receipt, wire_name
from tool_catalog.registry import initialize, publish
from . import adapters, journal, preparation, process, source


GRANT_FILE = "mcp-grant.json"
SOURCE_FILE = "mcp-source.csv"
AUDIT_FILE = "mcp-audit.jsonl"
AUDIT_LIMIT = MAX_ATTEMPT_CALLS * 128
_ITEM_ID = re.compile(r"item_(?:0|[1-9][0-9]{0,8})")
_DENIALS = ("grant-already-used", "inputs-outside-grant")


def public_evidence(evidence):
    # The exact old ID still binds the receipt and historical handoff internally.
    if "telemetry_sha256" in evidence and not _known_item_id(evidence.get("call")):
        return {key: value for key, value in evidence.items() if key != "call"}
    return evidence


def _known_item_id(key):
    return isinstance(key, str) and _ITEM_ID.fullmatch(key) is not None


def grant_data(project, plan, run, job, attempt):
    approved = job["mcp"]
    raw = source.contents(project, approved["observed_file"])
    context = dict(assignment=plan["assignment"]["id"], plan_revision=run, seat=job["seat"],
                   attempt=attempt, revision=plan["commit"])
    grant = {key: approved[key] for key in ("tool", "tool_sha256", "inputs", "input_sha256")}
    return dict(grant, context=context, source_sha256=hashlib.sha256(raw).hexdigest()), raw


@contextmanager
def staged(project, plan, run, job, attempt, seat, root):
    if "mcp" not in job:
        yield {}
        return
    with database(project, read_only=True) as db:
        preparation.require_current(db, plan)
        preparation.pinned_mcp(db, plan, job, seat)
    grant, raw = grant_data(project, plan, run, job, attempt)
    mcp_root = root / "mcp"
    mcp_root.mkdir(mode=0o700)
    containment_lost = False
    try:
        for name, data in ((GRANT_FILE, journal.encoded(grant).encode("ascii")), (SOURCE_FILE, raw)):
            with (mcp_root / name).open("xb") as stream:
                stream.write(data)
        yield {"mcp_root": mcp_root}
    except process.ContainmentLost:
        containment_lost = True
        raise
    finally:
        for name in (GRANT_FILE, SOURCE_FILE):
            try:
                (mcp_root / name).unlink(missing_ok=True)
            except OSError:
                if not containment_lost:
                    raise


def read_bounded(path, limit):
    size = process.file_size(path)
    if not 0 < size <= limit:
        raise ValueError("Missing or oversized native MCP evidence")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) != size:
        raise ValueError("Native MCP evidence changed while reading")
    return raw


class Observations:
    """Match Codex replies to the exact approved grant before retaining call facts."""

    def __init__(self, project, plan, run, job, attempt):
        self.grant, raw = grant_data(project, plan, run, job, attempt)
        self.receipt = csv_receipt(self.grant, raw)
        self.calls = []
        self.invalid = False

    def observe(self, event, *, legacy=False):
        if self.invalid:
            return
        try:
            call = self._match(event, legacy=legacy)
        except ValueError:
            self.invalid = True
            return
        if call is not None:
            self.calls.append(call)

    def _match(self, event, *, legacy):
        if not isinstance(event, dict):
            raise ValueError("Invalid native MCP stream event")
        if event.get("type") != "item.completed":
            return None
        item = event.get("item")
        if not isinstance(item, dict) or item.get("type") != "mcp_tool_call":
            return None
        call_id = item.get("id")
        if (item.get("server") != adapters.MCP_SERVER or item.get("tool") != wire_name(self.grant["tool"])
                or not isinstance(call_id, str) or (not legacy and not _known_item_id(call_id))
                or any(call["id"] == call_id for call in self.calls) or len(self.calls) >= MAX_ATTEMPT_CALLS):
            raise ValueError("Unexpected or duplicate native MCP event")
        payload = item.get("result") or {}
        if not isinstance(payload, dict):
            raise ValueError("Invalid native MCP tool result")
        structured = payload.get("structured_content")
        exact = item.get("arguments") == self.grant["inputs"]
        if exact and item.get("status") == "completed" and structured == self.receipt:
            event_result = dict(receipt=self.receipt["id"])
        else:
            reason = "grant-already-used" if exact else "inputs-outside-grant"
            if item.get("status") != "failed" or structured != {"denied": reason}:
                raise ValueError("Native MCP tool result differs from the approved call or refusal")
            event_result = dict(denied=reason)
        return dict(id=call_id, **event_result)


def call_results(calls, receipt):
    """Validate the bounded proof replay uses alongside the local MCP audit."""
    if not isinstance(calls, list) or not 0 < len(calls) <= MAX_ATTEMPT_CALLS:
        raise ValueError("Invalid native MCP call facts")
    verified, completed = [], set()
    for call in calls:
        key = call.get("id") if isinstance(call, dict) else None
        if not _known_item_id(key) or key in completed:
            raise ValueError("Unexpected or duplicate native MCP event")
        completed.add(key)
        result = {field: value for field, value in call.items() if field != "id"}
        if result != {"receipt": receipt["id"]} and (set(result) != {"denied"} or result["denied"] not in _DENIALS):
            raise ValueError("Invalid native MCP call result")
        verified.append(result)
    return verified


def verified_evidence(root, observed, recorded):
    if not isinstance(recorded, dict):
        raise ValueError("Invalid native MCP proof")
    mcp_root = root / "mcp"
    if mcp_root.is_symlink() or mcp_root.resolve() != mcp_root:
        raise ValueError("Native MCP evidence must be inside its attempt directory")
    audit = read_bounded(mcp_root / AUDIT_FILE, AUDIT_LIMIT)
    records = [json.loads(line) for line in audit.splitlines()]
    if (len(records) > MAX_ATTEMPT_CALLS or any(not isinstance(item, dict) for item in records)
            or sum("receipt" in item for item in records) != 1):
        raise ValueError("Native MCP evidence requires one completed approved call")
    # A single-use grant cannot have been consumed before its only receipt.
    # Check the independent audit even if telemetry repeats the same sequence.
    completed = next(index for index, item in enumerate(records) if "receipt" in item)
    if any(item.get("denied") == "grant-already-used" for item in records[:completed]):
        raise ValueError("Native MCP retry denial precedes the approved call")
    receipt = observed.receipt
    proof = {}
    if "telemetry_sha256" in recorded:
        # Previously recorded receipts remain verifiable without exposing their traces.
        telemetry = read_bounded(root / "telemetry.jsonl", process.TELEMETRY_LIMIT)
        for line in telemetry.splitlines():
            observed.observe(json.loads(line), legacy=True)
        if observed.invalid:
            raise ValueError("Invalid legacy native MCP telemetry")
        calls = observed.calls
        results = [{key: value for key, value in call.items() if key != "id"} for call in calls]
        proof["telemetry_sha256"] = hashlib.sha256(telemetry).hexdigest()
    else:
        calls = recorded.get("calls")
        results = call_results(calls, receipt)
        proof["calls"] = calls
    if results != records:
        raise ValueError("Native MCP audit and Codex telemetry disagree")
    call = next(item["id"] for item in calls if "receipt" in item)
    evidence = dict(call=call, denials=[item["denied"] for item in records if "denied" in item],
                    audit_sha256=hashlib.sha256(audit).hexdigest(), **proof)
    return receipt, evidence


def inspect(project, root, plan, run, job, attempt, recorded):
    return verified_evidence(root, Observations(project, plan, run, job, attempt), recorded)


def record(project, root, plan, run, job, attempt, seat, observations):
    if observations.invalid:
        raise ValueError("Invalid native MCP stream evidence")
    receipt, evidence = verified_evidence(root, observations, {"calls": observations.calls})
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        preparation.require_current(db, plan)
        preparation.pinned_mcp(db, plan, job, seat)
        initialize(db)
        publish(db, "tool_receipts", receipt["id"], {key: value for key, value in receipt.items() if key != "id"})
    return receipt, evidence
