"""Operator CLI and bounded stdio MCP for G05 (no browser-token reuse)."""

import json
import os
import sqlite3
import sys
import time
from contextlib import suppress
from pathlib import Path

from tool_catalog.checks import HASH, KEY, obj, text_schema, validate
from tool_catalog.mcp import VERSION, error, tool_result
from . import delegation, evidence_exchange, structured_reports

TOKEN_ENV = "APOLLO_MCP_TOKEN"
CLIENTS = ("codex", "claude", "copilot", "cline", "opencode", "other")
MAX_MESSAGE = 32 * 1024
MAX_MESSAGES = 2048
CALL_RATE = 10
BURST = 20
TOOLS = {
    "apollo_list_team": ("Read the explicitly scoped target and draft identity, not private team context.", obj()),
    "apollo_propose_task": ("Request the fixed saved task. Requires human approval and separate start.", obj(correlation=KEY)),
    "apollo_request_review": ("Request human-approved review of the fixed saved task.", obj(correlation=KEY)),
    "apollo_get_status": ("Inspect the correlated proposal or admitted run state.", obj(proposal=HASH)),
    "apollo_get_result": ("Obtain current human-reviewed evidence references only, if the recipient is authorized.", obj(proposal=HASH)),
}
QUERY_TOOLS = {"apollo_request_evidence", "apollo_get_evidence"}
TOOLS.update({
    "apollo_request_evidence": ("Request a bounded lexical excerpt of the one approved report; operator release required.",
                                obj(proposal=HASH, correlation=KEY, query=text_schema(length=128))),
    "apollo_get_evidence": ("Fetch one exact operator-released excerpt, revalidated against the current report.", obj(query=HASH)),
})
PROPOSAL_TOOLS = {"apollo_propose_task", "apollo_request_review", "apollo_request_evidence"}


def allowed_tools(grant, actor):
    return {name: entry for name, entry in TOOLS.items()
            if (name not in PROPOSAL_TOOLS or actor == grant["requester"])
            and ("managed_source" not in grant or name not in {"apollo_propose_task", "apollo_request_review"})
            and (name != "apollo_get_result" or actor == grant["recipient"])
            and (name not in QUERY_TOOLS or (grant.get("evidence_queries") is True and actor == grant["recipient"]))}


class Session:
    def __init__(self, connection):
        self.connection = connection
        self.phase = "new"
        self.remaining = float(BURST)
        self.last = time.monotonic()

    def tools(self, grant):
        return allowed_tools(grant, self.connection.actor)

    def call(self, name, args, grant):
        if not isinstance(name, str) or name not in self.tools(grant):
            raise ValueError("Unknown or unauthorized delegation tool")
        validate(TOOLS[name][1], args, "tool arguments")
        if name == "apollo_list_team":
            return dict(actor=self.connection.actor, grant=grant["id"], assignment=grant["assignment"],
                        assignment_revision=grant["assignment_revision"], draft_revision=grant["draft_revision"],
                        commit=grant["commit"], targets=[dict(id=grant["target"], job=grant["job"], kind=grant["kind"])],
                        recipient=grant["recipient"], expires=grant["expires"], max_proposals=grant["max_proposals"],
                        authority="proposal-only", native_identity="not-attested")
        if name == "apollo_request_evidence":
            return evidence_exchange.request(self.connection, args["proposal"], args["correlation"], args["query"])
        if name == "apollo_get_evidence":
            return evidence_exchange.fetch(self.connection, args["query"])
        if name in PROPOSAL_TOOLS:
            proposal = self.connection.propose(args["correlation"], "task" if name == "apollo_propose_task" else "review")
            return dict(proposal=proposal, requires_human_approval=True, execution_started=False)
        if name == "apollo_get_status":
            return self.connection.status(args["proposal"])
        return self.connection.result(args["proposal"])

    def reply(self, message):
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or
                not isinstance(message.get("method"), str)):
            return error(None, -32600, "Invalid JSON-RPC message")
        method = message["method"]
        if "id" not in message:
            if method == "notifications/initialized" and self.phase == "negotiated":
                self.phase = "ready"
            return None  # Notifications never perform work.
        key = message["id"]
        if type(key) not in (str, int) or len(str(key)) > 128:
            return error(None, -32600, "Invalid request ID")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return error(key, -32602, "Expected object parameters")
        now = time.monotonic()
        self.remaining = min(BURST, self.remaining + (now - self.last) * CALL_RATE)
        self.last = now
        if self.remaining < 1:
            return error(key, -32000, "Delegation request rate limit")
        self.remaining -= 1
        try:
            grant = self.connection.inspect()
        except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, RecursionError):
            return error(key, -32001, "Delegation session unavailable, stale, expired or revoked")
        if method == "initialize" and self.phase == "new":
            if (not isinstance(params.get("protocolVersion"), str) or
                    not isinstance(params.get("capabilities"), dict) or not isinstance(params.get("clientInfo"), dict)):
                return error(key, -32602, "Missing initialization parameters")
            self.phase = "negotiated"
            result = dict(protocolVersion=VERSION, capabilities={"tools": {}},
                          serverInfo=dict(name="apollo-cast-delegation", version="1.0.0"))
        elif self.phase != "ready":
            return error(key, -32600, "Complete MCP initialization first")
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            if set(params) - {"_meta"}:
                return error(key, -32602, "Tool catalogue has no pagination")
            result = dict(tools=[dict(name=name, description=description, inputSchema=schema,
                                      annotations=dict(readOnlyHint=name not in PROPOSAL_TOOLS,
                                                       destructiveHint=False, idempotentHint=True, openWorldHint=False))
                                 for name, (description, schema) in self.tools(grant).items()])
        elif method == "tools/call":
            if set(params) - {"name", "arguments", "_meta"} or "name" not in params:
                return error(key, -32602, "Invalid tool call parameters")
            try:
                result = tool_result(self.call(params["name"], params.get("arguments", {}), grant))
            except (OSError, ValueError, sqlite3.Error, KeyError, TypeError, RecursionError):
                # Never echo internal paths, input values, credentials or DB errors to a native client.
                result = tool_result(dict(denied="Request not authorized, unavailable or outside the frozen scope"), failed=True)
        else:
            return error(key, -32601, "Method not found")
        return dict(jsonrpc="2.0", id=key, result=result)


def serve(project, *, binding=None, client=None):
    # Remove the credential from our environment before any subprocess (Git).
    token = os.environ.pop(TOKEN_ENV, None)
    try:
        connection = delegation.Connection(project, token, binding=binding, client=client)
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError, RecursionError):
        print("Delegation connection denied; inspect the local grant and project.", file=sys.stderr)
        return 1
    token = None
    try:
        session = Session(connection)
        for _ in range(MAX_MESSAGES):
            line = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
            if not line:
                return 0
            if len(line) > MAX_MESSAGE or not line.endswith(b"\n"):
                print("Delegation message exceeds framing limit.", file=sys.stderr)
                return 1
            try:
                reply = session.reply(structured_reports.strict_object(line, max_bytes=MAX_MESSAGE))
            except (UnicodeError, ValueError, RecursionError):
                reply = error(None, -32700, "Invalid JSON")
            if reply is not None:
                wire = json.dumps(reply, ensure_ascii=True)
                if len(wire) > MAX_MESSAGE:
                    wire = json.dumps(error(reply.get("id"), -32000, "Delegation output limit"))
                print(wire, flush=True)
        print("Delegation session message limit reached.", file=sys.stderr)
        return 1
    except (BrokenPipeError, OSError):
        return 1
    finally:
        with suppress(OSError, ValueError, sqlite3.Error):
            connection.close()


REGISTRATION_GUIDES = {
    "codex": "https://developers.openai.com/codex/mcp/",
    "claude": "https://code.claude.com/docs/en/mcp",
    "copilot": "https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers",
    "cline": "https://github.com/cline/cline/tree/main/docs/cli",
    "opencode": "https://opencode.ai/docs/mcp-servers",
}


def registration_preview(project, harness, *, grant=None, actor=None):
    if harness not in CLIENTS or (grant is None) != (actor is None):
        raise ValueError("Choose a supported client and supply both grant and actor for scoped registration")
    args = ["-I", "-B", str(Path(__file__).resolve().parents[1] / "orchestrate.py"),
            "mcp", "--project", str(project), "serve"]
    result = dict(harness=harness, status="manual-unqualified", transport="stdio",
                  command=sys.executable, args=args, required_environment=[TOKEN_ENV],
                  guide=REGISTRATION_GUIDES.get(harness),
                  note="Use local stdio with private per-process environment injection. Never store the token in project settings.")
    if grant is not None:
        scope, binding, leased = delegation.registration_scope(project, grant, actor, harness)
        args.extend(["--client", harness, "--binding", binding])
        result.update(grant=grant, actor=actor, expires=scope["expires"], lease_recorded=leased,
                      tools=sorted(allowed_tools(scope, actor)), client_identity="operator-selected-unverified",
                      instructions="Close the existing session or rotate its credential before reconnecting."
                      if leased else "Supply only this actor's credential to the selected client subprocess.")
    return result


def configure(parser, _command):
    actions = parser.add_subparsers(dest="mcp_action", required=True)
    grant = actions.add_parser("grant", help="preview or explicitly issue one scoped external session grant", allow_abbrev=False)
    grant.add_argument("assignment")
    grant.add_argument("--requester", required=True)
    grant.add_argument("--target", required=True)
    grant.add_argument("--recipient", required=True)
    grant.add_argument("--ttl", type=int, default=3600)
    grant.add_argument("--approve", metavar="DIGEST")
    grant.add_argument("--request-kind", choices=("delegate", "request"), default="delegate", help="managed peer report request or delegation")
    grant.add_argument("--addressed-request", action="store_true", help="permit one reviewed bounded question on a directed content request; never changes the approved child scope")
    grant.add_argument("--request-template", help="explicit bounded child job JSON file for a v3 multi-target managed report (requires addressed request)")
    grant.add_argument("--admit-on-collect", action="store_true", help="allow one exact operator collect-and-approve preview within a root child allowance; never starts execution")
    grant.add_argument("--source-run", help="bind collection to an exact managed source run")
    grant.add_argument("--source-job", help="bind collection to an exact managed report job")
    grant.add_argument("--evidence-queries", action="store_true", help="allow bounded operator-reviewed report excerpt requests")
    server = actions.add_parser("serve", help="serve the scoped stdio session (credential from environment)", allow_abbrev=False)
    server.add_argument("--binding")
    server.add_argument("--client", choices=CLIENTS)
    actions.add_parser("list", help="operator-only list of grants and proposals", allow_abbrev=False)
    revoke = actions.add_parser("revoke", help="revoke a grant and all associated MCP access", allow_abbrev=False)
    revoke.add_argument("grant")
    revoke_actor = actions.add_parser("revoke-actor", help="preview or revoke one actor credential without cancelling approved work", allow_abbrev=False)
    revoke_actor.add_argument("grant")
    revoke_actor.add_argument("--actor", required=True)
    revoke_actor.add_argument("--approve", metavar="DIGEST")
    rotate = actions.add_parser("rotate", help="preview or rotate one actor credential without changing its grant", allow_abbrev=False)
    rotate.add_argument("grant")
    rotate.add_argument("--actor", required=True)
    rotate.add_argument("--approve", metavar="DIGEST")
    queue = actions.add_parser("queue", help="page through operator grant/proposal metadata", allow_abbrev=False)
    queue.add_argument("--before", type=int, default=delegation.MAX_CURSOR)
    queue.add_argument("--limit", type=int, default=delegation.MAX_QUEUE_PAGE)
    proposal = actions.add_parser("proposal", help="operator preview or approve the exact proposed plan", allow_abbrev=False)
    proposal.add_argument("proposal")
    proposal.add_argument("--approve", metavar="DIGEST")
    queries = actions.add_parser("evidence-queries", help="list pending or released report queries for a proposal", allow_abbrev=False)
    queries.add_argument("proposal")
    release = actions.add_parser("evidence-release", help="preview or approve the exact redacted excerpt", allow_abbrev=False)
    release.add_argument("query")
    release.add_argument("--approve", metavar="DIGEST")
    collect = actions.add_parser("collect-managed", help="preview/collect an exact reviewed managed request", allow_abbrev=False)
    collect.add_argument("grant")
    collect.add_argument("--approve", metavar="DIGEST")
    registration = actions.add_parser("registration", help="print local stdio registration preview; no changes", allow_abbrev=False)
    registration.add_argument("--harness", required=True, choices=CLIENTS)
    registration.add_argument("--grant")
    registration.add_argument("--actor")


def execute(args, project):
    if args.mcp_action == "serve":
        return serve(project, binding=args.binding, client=args.client)
    if args.mcp_action == "grant":
        if (args.source_run is None) != (args.source_job is None):
            raise ValueError("Use both --source-run and --source-job")
        managed_source = dict(run=args.source_run, job=args.source_job) if args.source_run else None
        from team_builder.app import read_document
        from .limits import MAX_PLAN_SPEC_BYTES
        template = read_document(args.request_template, limit=MAX_PLAN_SPEC_BYTES) if args.request_template else None
        result = delegation.issue(project, args.assignment, requester=args.requester, target=args.target,
                                  recipient=args.recipient, ttl=args.ttl, approval=args.approve, evidence_queries=args.evidence_queries, managed_source=managed_source, request_kind=args.request_kind, admit_on_collect=args.admit_on_collect, addressed_request=args.addressed_request, request_template=template)
    elif args.mcp_action == "collect-managed":
        from . import managed_requests
        result = managed_requests.collect(project, args.grant, approval=args.approve)
    elif args.mcp_action == "list":
        result = delegation.list_proposals(project)
    elif args.mcp_action == "revoke":
        result = delegation.revoke(project, args.grant)
    elif args.mcp_action == "rotate":
        result = delegation.rotate(project, args.grant, args.actor, approval=args.approve)
    elif args.mcp_action == "revoke-actor":
        result = delegation.revoke_actor(project, args.grant, args.actor, approval=args.approve)
    elif args.mcp_action == "queue":
        result = delegation.operator_queue(project, before=args.before, limit=args.limit)
    elif args.mcp_action == "proposal":
        result = delegation.preview(project, args.proposal, approval=args.approve)
    elif args.mcp_action == "evidence-queries":
        result = evidence_exchange.list_requests(project, args.proposal)
    elif args.mcp_action == "evidence-release":
        result = evidence_exchange.preview(project, args.query, approval=args.approve)
    else:
        result = registration_preview(project, args.harness, grant=args.grant, actor=args.actor)
    print(json.dumps(result, indent=2))
    return 0
