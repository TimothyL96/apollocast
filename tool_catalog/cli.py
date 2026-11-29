"""Human-facing catalog commands. MCP has no registration or approval methods."""

import json

from team_builder.app import read_document
from .checks import digest
from .mcp import serve
from .registry import invoke, manage


def configure(parser, _command):
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("list")
    for action in ("show", "test", "run"):
        cmd = commands.add_parser(action)
        cmd.add_argument("ref", help="pinned name@version")
        if action == "run":
            cmd.add_argument("--input", required=True, help="JSON file or - for stdin")
            cmd.add_argument("--session", help="use the specified assignment and seat grants")
    commands.add_parser("mcp", help="serve only the local operator's saved grants on stdio").add_argument(
        "--session", required=True)
    for name in ("propose", "prepare"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--instruction", required=True)
        cmd.add_argument("--version", default="1.0.0")
        cmd.add_argument("--fixtures", help="reviewed JSON examples for the generated check")
    commands.add_parser("prepare-project", help="pin a reviewed, committed Python check").add_argument(
        "--definition", required=True, help="JSON file or - for stdin")
    for name in ("candidate", "approve"):
        commands.add_parser(name).add_argument("digest", help="exact prepared candidate digest")
    commands.add_parser("receipt").add_argument("id")
    commands.add_parser("digest", help="hash exact JSON inputs for an expected receipt").add_argument("--input", required=True)


def execute(args, project):
    action = args.operation
    if action in ("run", "mcp"):
        if args.session == "-" and (action == "mcp" or args.input == "-"):
            raise ValueError("Use a named session file when standard input is already in use")
        session = read_document(args.session) if args.session is not None else None
        if args.session is not None and not isinstance(session, dict):
            raise ValueError("Session must be an operator-supplied JSON object")
        if action == "mcp":
            serve(project, session)
            return 0
        result = invoke(project, args.ref, read_document(args.input), session)
    elif action == "digest":
        result = {"input_sha256": digest(read_document(args.input))}
    else:
        payload = vars(args).copy()
        if payload.get("fixtures"):
            payload["fixtures"] = read_document(args.fixtures)
        if action == "prepare-project":
            payload["definition"] = read_document(args.definition)
        result = manage(project, action, payload)
    print(json.dumps(result, indent=2))
    if action == "run" and result["disposition"] == "fail" or action == "test" and not result["passed"]:
        return 2
    return 0
