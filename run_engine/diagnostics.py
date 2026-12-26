"""Project vendor JSONL into bounded attempt facts before persistence."""

import hashlib
import json
import math
import re


STAGES = frozenset({"session-opened", "turn-started", "response-received", "tool-observed",
                    "provider-warning", "provider-failed", "turn-completed"})
REASONS = {
    "authentication": "The provider could not authenticate. Check the configured sign-in or credential before retrying.",
    "billing": "Check provider billing before retrying.",
    "model": "Check that the approved model is available to this account.",
    "rate-limit": "Check provider usage limits before retrying.",
    "input-limit": "Reduce the approved input in a new plan before retrying.",
    "connection": "Check provider connectivity before retrying.",
}
TOKEN_FIELDS = ("input_tokens", "output_tokens", "cached_input_tokens", "cache_write_input_tokens",
                "reasoning_output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
CODEX_TOKENS = TOKEN_FIELDS[:5]
CLAUDE_TOKENS = (*TOKEN_FIELDS[:2], *TOKEN_FIELDS[5:])
MAX_TOKENS = 1_000_000_000
MAX_REPORTED_USD = 1_000_000
MAX_OBSERVED_TOOL_CALLS = 32
_CODEX_TOOL_KINDS = {
    "mcp_tool_call": "native-mcp", "command_execution": "command", "web_search": "web-search",
    "collab_tool_call": "collaboration", "file_change": "file-change",
}
_CODEX_ITEM_EVENTS = ("item.started", "item.updated", "item.completed")
_CLAUDE_PASSIVE_BLOCKS = ("text", "thinking", "redacted_thinking")
_TOOL_KINDS = (*_CODEX_TOOL_KINDS.values(), "provider-tool", "acp-tool", "acp-permission")
_TOOL_STATES = ("permitted", "retry-denied", "rejected", "unclassified", "pending", "refused")
_COVERAGE = ("complete", "partial", "unknown")
_SHA256 = re.compile(r"[0-9a-f]{64}")

_CLAUDE_ERRORS = {"authentication_failed": "authentication", "billing_error": "billing",
                  "model_not_found": "model", "rate_limit": "rate-limit"}
# Codex's pinned JSON schema exposes only a message on error events. Match known
# prefixes at the start and record the category, never any substring of the message.
_CODEX_ERRORS = (
    ("unexpected status 401 unauthorized", "authentication"),
    ("unexpected status 429 too many requests", "rate-limit"),
    ("rate limit exceeded:", "rate-limit"),
    ("codex ran out of room in the model's context window.", "input-limit"),
    ("stream disconnected before completion:", "connection"),
    ("reconnecting...", "connection"),
)
_CODEX_DISABLED_HOST_WARNING = (
    "Code Mode is unavailable because code-mode host is disabled. Code mode will fail closed; "
    "enable `features.code_mode_host` and install `codex-code-mode-host`."
)


def observed_usage(counts, *, fields=TOKEN_FIELDS, reported_usd=None):
    tokens = {key: counts[key] for key in fields if isinstance(counts, dict) and
              type(counts.get(key)) is int and 0 <= counts[key] <= MAX_TOKENS}
    result = dict(tokens=tokens or None, cost=None)
    if (type(reported_usd) in (int, float) and 0 <= reported_usd <= MAX_REPORTED_USD and
            math.isfinite(reported_usd)):
        result["reported_cost_usd"] = reported_usd
    return result


def safe_usage(usage):
    value = usage if isinstance(usage, dict) else {}
    return observed_usage(value.get("tokens"), reported_usd=value.get("reported_cost_usd"))


def claude_usage(event):
    return observed_usage(event.get("usage"), fields=CLAUDE_TOKENS, reported_usd=event.get("total_cost_usd"))


def codex_update(event):
    kind = event.get("type")
    if kind == "thread.started":
        return dict(stage="session-opened")
    if kind == "turn.started":
        return dict(stage="turn-started")
    if kind == "turn.completed":
        return dict(stage="turn-completed", usage=observed_usage(event.get("usage"), fields=CODEX_TOKENS))
    if kind in ("error", "turn.failed"):
        error = event.get("error") if kind == "turn.failed" else event
        message = error.get("message") if isinstance(error, dict) else None
        prefix = message[:100].lower() if isinstance(message, str) else ""
        reason = next((name for start, name in _CODEX_ERRORS if prefix.startswith(start)), None)
        return dict(stage="provider-failed" if kind == "turn.failed" else "provider-warning", reason=reason)
    item = event.get("item")
    if kind in ("item.started", "item.completed") and isinstance(item, dict):
        if item.get("type") in ("mcp_tool_call", "command_execution", "web_search", "collab_tool_call", "file_change"):
            return dict(stage="tool-observed")
        if kind == "item.completed" and item.get("type") == "agent_message":
            return dict(stage="response-received")
    return None


def claude_update(event):
    kind, subtype, error = (event.get(name) for name in ("type", "subtype", "error"))
    reason = _CLAUDE_ERRORS.get(error) if isinstance(error, str) else None
    if kind == "result" and event.get("is_error") is True:
        return dict(stage="provider-failed", reason=reason, usage=claude_usage(event))
    if kind == "assistant" and reason:
        return dict(stage="provider-failed", reason=reason)
    if kind == "system" and subtype == "init":
        return dict(stage="session-opened")
    if kind == "assistant" and isinstance(event.get("message"), dict):
        content = event["message"].get("content")
        if isinstance(content, list) and any(isinstance(block, dict) and block.get("type") == "tool_use"
                                            for block in content):
            return dict(stage="tool-observed")
        return dict(stage="response-received")
    if kind == "rate_limit_event":
        limit = event.get("rate_limit_info")
        if isinstance(limit, dict) and limit.get("status") in ("allowed_warning", "rejected"):
            return dict(stage="provider-warning", reason="rate-limit")
    if kind == "result" and subtype == "success" and event.get("is_error") is False:
        return dict(stage="turn-completed", usage=claude_usage(event))
    return None


def safe_progress(progress):
    """Whitelist the replay wire format, including data loaded from the journal."""
    if not isinstance(progress, dict):
        return None
    stage = progress.get("stage")
    if stage == "tool-observations":
        summary = safe_tool_observations(progress.get("tool_calls"))
        return dict(stage=stage, tool_calls=summary) if summary is not None else None
    if not isinstance(stage, str) or stage not in STAGES:
        return None
    result = dict(stage=stage)
    request = progress.get("request_ref")
    if (stage in ("turn-completed", "provider-failed") and isinstance(request, str)
            and re.fullmatch("[0-9a-f]{64}", request)):
        result["request_ref"] = request
    session = progress.get("session_ref")
    if stage == "session-opened" and isinstance(session, str) and re.fullmatch("[0-9a-f]{64}", session):
        result["session_ref"] = session
    if progress.get("provisional") is True:
        result["provisional"] = True
    reason = progress.get("reason")
    if isinstance(reason, str) and reason in REASONS:
        result["reason"] = reason
    if "usage" in progress:
        result["usage"] = safe_usage(progress["usage"])
    return result


def safe_tool_observations(summary):
    if not isinstance(summary, dict) or summary.get("coverage") not in _COVERAGE:
        return None
    coverage, calls = summary["coverage"], summary.get("calls")
    if not isinstance(calls, list) or len(calls) > MAX_OBSERVED_TOOL_CALLS or (coverage == "unknown" and calls):
        return None
    safe = []
    for call in calls:
        if not isinstance(call, dict) or call.get("kind") not in _TOOL_KINDS or call.get("state") not in _TOOL_STATES:
            return None
        entry = {key: call[key] for key in ("kind", "state")}
        if entry["state"] in ("permitted", "retry-denied", "rejected") and entry["kind"] != "native-mcp":
            return None
        if entry["kind"] == "acp-permission" and entry["state"] != "refused":
            return None
        if entry["state"] == "refused" and entry["kind"] != "acp-permission":
            return None
        if entry["kind"].startswith("acp-") and coverage != "partial":
            return None
        if entry["state"] == "permitted":
            receipt = call.get("receipt")
            if not isinstance(receipt, str) or not _SHA256.fullmatch(receipt):
                return None
            entry["receipt"] = receipt
        if coverage == "complete" and entry["state"] == "pending":
            return None
        safe.append(entry)
    return dict(coverage=coverage, calls=safe)


class ToolCalls:
    """Count bounded, unique tool observations without retaining provider identifiers in the journal."""

    def __init__(self, provider):
        self.provider = provider
        self.calls = {}
        self.opened = self.active = self.terminal = self.incomplete = False
        self.session = None
        self.saw_response = False

    def observe(self, event, stage):
        if not isinstance(event, dict):
            self.incomplete = True
            return
        if self.provider == "codex":
            self._codex(event)
        else:
            self._claude(event, stage)

    def _codex(self, event):
        kind = event.get("type")
        if kind == "thread.started":
            thread = event.get("thread_id")
            if self.opened or not isinstance(thread, str) or not 0 < len(thread) <= 128 or not thread.strip():
                self.incomplete = True
            self.opened = True
        elif kind == "turn.started":
            if not self.opened or self.active or self.terminal:
                self.incomplete = True
            self.active = self.opened
        elif kind in ("turn.completed", "turn.failed"):
            if kind == "turn.failed" or not isinstance(event.get("usage"), dict):
                self.incomplete = True
            self._finish()
        elif kind in _CODEX_ITEM_EVENTS:
            self._codex_item(kind, event.get("item"))
        else:
            self.incomplete = True

    def _codex_item(self, kind, item):
        if isinstance(item, dict):
            item_type = item.get("type")
            if isinstance(item_type, str) and item_type in _CODEX_TOOL_KINDS:
                self._call(item.get("id"), _CODEX_TOOL_KINDS[item_type], finished=kind == "item.completed")
                return
            if self.active and not self.terminal and item_type in ("agent_message", "reasoning"):
                if isinstance(item.get("text"), str):
                    return
            if (self.opened and not self.active and not self.terminal and kind == "item.completed" and item == {
                "id": "item_0", "type": "error", "message": _CODEX_DISABLED_HOST_WARNING,
            }):
                return
        self.incomplete = True

    def _claude(self, event, stage):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            session = event.get("session_id")
            if self.opened or not isinstance(session, str) or not 0 < len(session) <= 128:
                self.incomplete = True
            else:
                self.session = session
            self.incomplete |= any(event.get(field) for field in ("tools", "mcp_servers", "agents", "plugins"))
            self.opened = self.active = True
            return
        if not self.active or self.terminal or self.session is None or event.get("session_id") != self.session:
            self.incomplete = True
        if kind == "result":
            # Denials and deferred requests can be reported without a tool-use block.
            if (stage != "turn-completed" or not self.saw_response or event.get("permission_denials") != [] or
                    event.get("deferred_tool_use") or type(event.get("num_turns")) is not int or
                    event["num_turns"] != 1 or event.get("stop_reason") != "end_turn"):
                self.incomplete = True
            self._finish()
        elif kind in ("assistant", "user"):
            self._claude_blocks(kind, event)
        elif kind != "rate_limit_event":
            self.incomplete = True

    def _claude_blocks(self, kind, event):
        if any(event.get(field) for field in ("parent_tool_use_id", "agent_id", "error", "aborted")):
            self.incomplete = True
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list) or not content:
            self.incomplete = True
            return
        self.saw_response |= kind == "assistant"
        for block in content:
            block_type = block.get("type") if isinstance(block, dict) else None
            if kind == "assistant" and block_type == "tool_use":
                self._call(block.get("id"), "provider-tool", finished=False)
            elif kind == "user" and block_type == "tool_result":
                key = block.get("tool_use_id")
                if not isinstance(key, str) or key not in self.calls:
                    self.incomplete = True
                self._call(key, "provider-tool", finished=True)
            elif kind != "assistant" or block_type not in _CLAUDE_PASSIVE_BLOCKS:
                self.incomplete = True

    def _finish(self):
        if not self.active or self.terminal:
            self.incomplete = True
        self.terminal = True

    def _call(self, key, kind, *, finished):
        if not self.active or self.terminal:
            self.incomplete = True
        if not isinstance(key, str) or not 0 < len(key) <= 128:
            self.incomplete = True
            return
        previous = self.calls.get(key)
        if previous is not None:
            if previous[0] != kind:
                self.incomplete = True
            elif finished:
                self.calls[key] = kind, True
        elif len(self.calls) < MAX_OBSERVED_TOOL_CALLS:
            self.calls[key] = kind, finished
        else:
            self.incomplete = True

    def snapshot(self, scoped_calls=(), *, incomplete=False):
        scoped = {call["id"]: call for call in scoped_calls}
        calls = []
        for key, (kind, finished) in self.calls.items():
            call = dict(kind=kind, state="unclassified" if finished else "pending")
            grant = scoped.get(key, {}) if kind == "native-mcp" else {}
            if "receipt" in grant:
                call.update(state="permitted", receipt=grant["receipt"])
            elif grant.get("denied") == "grant-already-used":
                call["state"] = "retry-denied"
            elif grant.get("denied") == "inputs-outside-grant":
                call["state"] = "rejected"
            calls.append(call)
        if (self.opened and self.terminal and not (incomplete or self.incomplete)
                and all(finished for _, finished in self.calls.values())):
            coverage = "complete"
        elif self.opened or self.terminal or calls or incomplete or self.incomplete:
            coverage = "partial"
        else:
            coverage = "unknown"
        return dict(coverage=coverage, calls=calls)


def _unique_fields(pairs):
    event = dict(pairs)
    if len(pairs) != len(event):
        raise ValueError("Duplicate diagnostic fields")
    return event


class CodexAcceptance:
    """Require a complete, ordered tool-free turn from the pinned Codex stream."""

    def __init__(self):
        self.phase = "thread"
        self.items = 0
        self.last_response = None

    @property
    def report_sha256(self):
        return self.last_response if self.phase == "complete" else None

    @property
    def verified(self):
        return self.report_sha256 is not None

    def observe(self, event):
        if not isinstance(event, dict):
            self.phase = "invalid"
            return
        kind = event.get("type")
        if self.phase == "thread" and kind == "thread.started" and set(event) == {"type", "thread_id"}:
            if isinstance(event["thread_id"], str) and event["thread_id"].strip():
                self.phase = "turn"
                return
        elif self.phase == "turn" and self.items == 0 and event == {
            "type": "item.completed",
            "item": {"id": "item_0", "type": "error", "message": _CODEX_DISABLED_HOST_WARNING},
        }:
            # The pinned route reports this warning when Code Mode is disabled.
            self.items += 1
            return
        elif self.phase == "turn" and event == {"type": "turn.started"}:
            self.phase = "items"
            return
        elif self.phase == "items" and kind == "item.completed" and set(event) == {"type", "item"}:
            if self._item(event["item"]):
                return
        elif self.phase == "items" and kind == "turn.completed" and set(event) == {"type", "usage"}:
            counts = observed_usage(event["usage"], fields=CODEX_TOKENS)["tokens"]
            if self.last_response and counts and {"input_tokens", "output_tokens"} <= counts.keys():
                self.phase = "complete"
                return
        self.phase = "invalid"

    def _item(self, item):
        if not isinstance(item, dict) or set(item) != {"id", "type", "text"}:
            return False
        kind, text = item["type"], item["text"]
        if item["id"] != f"item_{self.items}" or kind not in ("agent_message", "reasoning"):
            return False
        if not isinstance(text, str) or not text.strip():
            return False
        try:
            body = text.encode("utf-8")
        except UnicodeError:
            return False
        if kind == "agent_message":
            self.last_response = hashlib.sha256(body).hexdigest()
        self.items += 1
        return True


class Stream:
    """Deduplicate milestones and retain the first terminal usage observation."""

    def __init__(self, kind, *, byte_limit, publish, observe_event=None, session_scope=None):
        self.session_scope = session_scope
        self.project_event = {"codex": codex_update, "claude": claude_update}[kind]
        self.report = bytearray() if kind == "claude" else None
        self.byte_limit = byte_limit
        self.publish = publish
        self.observe_event = observe_event
        self.line = bytearray()
        self.discarding = False
        self.seen = set()
        self.usage = observed_usage(None)
        self.reason = None
        self.tool_calls = ToolCalls(kind)

    def feed(self, chunk):
        if self.report is not None:
            available = self.byte_limit - len(self.report)
            self.report.extend(chunk[:available])
        for rest in self._lines(chunk):
            if self.discarding or len(self.line) + len(rest) > self.byte_limit:
                self.discarding = True
                self.line.clear()
            else:
                self.line.extend(rest)
            if rest.endswith(b"\n"):
                self.flush()

    @staticmethod
    def _lines(chunk):
        start = 0
        while start < len(chunk):
            end = chunk.find(b"\n", start) + 1 or len(chunk)
            yield chunk[start:end]
            start = end

    def flush(self):
        if not self.line and not self.discarding:
            return
        try:
            event = json.loads(self.line.decode("utf-8"), object_pairs_hook=_unique_fields) if self.line else None
        except (ValueError, RecursionError):
            event = None
        finally:
            self.line.clear()
            self.discarding = False
        if self.observe_event is not None:
            self.observe_event(event)
        self._observe(event)

    def _observe(self, event):
        progress = self.project_event(event) if isinstance(event, dict) else None
        self.tool_calls.observe(event, progress["stage"] if progress else None)
        if not progress:
            return
        stage = progress["stage"]
        # Only an explicit terminal request ID can join two usage observations.
        # Session, turn, message and transport IDs have different lifetimes.
        if stage in ("turn-completed", "provider-failed") and self.session_scope:
            raw = event.get("request_id")
            if isinstance(raw, str) and 0 < len(raw) <= 128 and raw.strip():
                token = json.dumps(["request-v1", self.session_scope, self.tool_calls.provider, raw])
                progress["request_ref"] = hashlib.sha256(token.encode()).hexdigest()
        if stage == "session-opened" and self.session_scope:
            # One bounded conflict marker lets replay withdraw the reference.
            # Never publish the identifier from a second opening.
            if stage in self.seen:
                if "ambiguous-opening" not in self.seen:
                    self.seen.add("ambiguous-opening")
                    self.publish(dict(stage=stage))
                return
            name = "thread_id" if self.tool_calls.provider == "codex" else "session_id"
            raw = event.get(name)
            if isinstance(raw, str) and 0 < len(raw) <= 128 and raw.strip():
                token = json.dumps(["session-v1", self.session_scope, self.tool_calls.provider, raw])
                progress["session_ref"] = hashlib.sha256(token.encode()).hexdigest()
        if stage == "provider-failed" and progress.get("reason") and not self.reason:
            self.reason = progress["reason"]
        usage = progress.pop("usage", None)
        if usage and (usage["tokens"] is not None or "reported_cost_usd" in usage) and "usage" not in self.seen:
            self.usage = usage
            self.seen.add("usage")
            progress["usage"] = usage
        elif stage in self.seen:
            return
        self.seen.add(stage)
        self.publish(safe_progress(progress))


class NativeChildren:
    """Observe typed child state from the current managed Codex JSONL stream."""

    OPERATIONS = ("spawn_agent", "send_input", "wait", "close_agent")
    STATES = ("pending_init", "running", "interrupted", "completed", "errored", "shutdown", "not_found")

    def __init__(self, run, attempt, publish):
        self.run, self.attempt, self.publish = run, attempt, publish
        self.parent = None
        self.activity = False
        self.invalid = False
        self.children = {}
        self.transitions = 0

    @staticmethod
    def identifier(value):
        return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value)

    def observe(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        if kind == "thread.started":
            if self.invalid:
                return
            key = event.get("thread_id")
            if self.parent and self.parent != key or not self.identifier(key):
                self.invalid = True
            else:
                self.parent = key
            return
        item = event.get("item")
        if (kind not in ("item.started", "item.updated", "item.completed") or
                not isinstance(item, dict) or item.get("type") != "collab_tool_call"):
            return
        self.activity = True
        if self.invalid:
            return
        operation = item.get("tool")
        receivers, states = item.get("receiver_thread_ids"), item.get("agents_states")
        if (not self.parent or item.get("sender_thread_id") != self.parent or operation not in self.OPERATIONS or
                not isinstance(receivers, list) or len(receivers) > 16 or
                any(not self.identifier(key) or key == self.parent for key in receivers) or
                not isinstance(states, dict) or not states.keys() <= set(receivers) or
                any(not isinstance(value, dict) or value.get("status") not in self.STATES for value in states.values())):
            self.invalid = True
            return
        for child, value in states.items():
            ref = hashlib.sha256(json.dumps(["native-child-v1", self.run, self.attempt, child]).encode()).hexdigest()
            status = value["status"]
            if self.children.get(ref) == status:
                continue
            if self.transitions >= 128 or (len(self.children) >= 32 and ref not in self.children):
                self.invalid = True
                return
            self.children[ref] = status
            self.transitions += 1
            self.publish(dict(child_ref=ref, operation=operation, status=status, coverage="reported-only"))
