"""Local MCP tools over newline-delimited JSON-RPC, revision 2025-11-25."""

import hashlib
import json
import sqlite3
import sys

from .checks import BUILTINS, CSV_ROWS, check_csv_rows, digest, validate
from .registry import invoke, permitted_tools


VERSION = "2025-11-25"
MAX_MESSAGE = 4 * 1024 * 1024
MAX_ATTEMPT_CALLS = 16
DENIED = "Apollo Cast MCP denial: "


def wire_name(ref):
    return ref.replace("@", "__").replace(".", "_")


def error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class Session:
    def __init__(self, project, grants):
        self.tools = lambda: permitted_tools(project, grants)
        self.call = lambda ref, args: invoke(project, ref, args, grants)
        self.reject = lambda: None
        self.phase = "new"
        self.tools()

    def reply(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return error(None, -32600, "Expected a JSON-RPC 2.0 message")
        method = message.get("method")
        if not isinstance(method, str):
            return error(None, -32600, "Missing method")
        if "id" not in message:
            if method == "notifications/initialized" and self.phase == "negotiated":
                self.phase = "ready"
            return None
        key = message["id"]
        if type(key) not in (str, int):
            return error(None, -32600, "Invalid request ID")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return error(key, -32602, "Expected object parameters")
        try:
            if method == "initialize" and self.phase == "new":
                if (not isinstance(params.get("protocolVersion"), str)
                        or not isinstance(params.get("capabilities"), dict)
                        or not isinstance(params.get("clientInfo"), dict)):
                    return error(key, -32602, "Missing initialization parameters")
                result = dict(protocolVersion=VERSION, capabilities={"tools": {}},
                              serverInfo=dict(name="apollo-cast-tools", version="1.0.0"))
                self.phase = "negotiated"
            elif method == "ping":
                result = {}
            elif self.phase != "ready":
                return error(key, -32600, "Complete MCP initialization first")
            elif method == "tools/list":
                entries = self.tools()
                result = {"tools": [self.describe(t) for t in entries.values()]}
            elif method == "tools/call":
                entries = self.tools()
                ref = next((pin for pin in entries if wire_name(pin) == params.get("name")), None)
                if ref is None:
                    self.reject()
                    return error(key, -32602, "Unknown or ungranted tool")
                try:
                    result = self.call_result(ref, params.get("arguments", {}))
                except (ValueError, OSError, sqlite3.Error) as exc:
                    result = dict(content=[{"type":"text", "text":str(exc)}], isError=True)
            else:
                return error(key, -32601, "Method not found")
        except (ValueError, OSError, sqlite3.Error) as exc:
            return error(key, -32602, str(exc))
        return {"jsonrpc":"2.0", "id":key, "result":result}

    def call_result(self, ref, args):
        receipt = self.call(ref, args)
        return tool_result(receipt, failed=receipt["disposition"] != "pass")

    def describe(self, tool):
        return dict(name=wire_name(tool["ref"]), title=tool["ref"], description=tool["description"],
                    inputSchema=tool["inputs"])


def tool_result(document, *, failed=False):
    return dict(content=[{"type": "text", "text": json.dumps(document)}],
                structuredContent=document, isError=failed)


def csv_receipt(grant, raw):
    tool = BUILTINS[CSV_ROWS]
    if (grant["tool"] != CSV_ROWS or grant["tool_sha256"] != digest(tool)
            or grant["input_sha256"] != digest(grant["inputs"])
            or grant["source_sha256"] != hashlib.sha256(raw).hexdigest()):
        raise ValueError("Stale native MCP grant")
    validate(tool["inputs"], grant["inputs"])
    outcome = check_csv_rows(grant["inputs"], raw)
    validate(tool["outputs"], outcome["outputs"], "native MCP result")
    receipt = dict(grant["context"], tool=CSV_ROWS, input_sha256=grant["input_sha256"], **outcome)
    return dict(id=digest(receipt), **receipt)


class AttemptSession(Session):
    """Serve one frozen CSV check with no project or catalog connection."""

    def __init__(self, grant, raw, audit):
        self.phase = "new"
        self.grant = grant
        self.raw = raw
        self.audit = audit
        self.calls = 0
        self.completed = False

    def tools(self):
        return {CSV_ROWS: BUILTINS[CSV_ROWS]}

    def describe(self, tool):
        return dict(super().describe(tool), annotations=dict(readOnlyHint=True, openWorldHint=False))

    def record(self, event):
        if self.calls >= MAX_ATTEMPT_CALLS:
            # Refuse further checks without growing the transcript.
            raise OSError("Native MCP call limit")
        self.calls += 1
        self.audit.write(json.dumps(event, sort_keys=True) + "\n")
        self.audit.flush()

    def reject(self):
        self.record(dict(denied="tool-not-granted"))

    def call_result(self, ref, args):
        if args != self.grant["inputs"]:
            reason = "inputs-outside-grant"
        elif self.completed:
            reason = "grant-already-used"
        else:
            receipt = csv_receipt(self.grant, self.raw)
            self.record(dict(receipt=receipt["id"]))
            self.completed = True
            return tool_result(receipt)
        self.record(dict(denied=reason))
        # The server refuses before running the check. Present the denial as an MCP tool error.
        return dict(content=[{"type": "text", "text": DENIED + reason}],
                    structuredContent=dict(denied=reason), isError=True)


def serve(project, grants):
    serve_stdio(Session(project, grants))


def serve_stdio(session):
    while True:
        line = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
        if not line:
            return
        if len(line) > MAX_MESSAGE:
            raise ValueError("MCP message exceeds 4 MiB")
        try:
            reply = session.reply(json.loads(line.decode("utf-8")))
        except (UnicodeError, ValueError, RecursionError):
            reply = error(None, -32700, "Invalid JSON")
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=True), flush=True)
