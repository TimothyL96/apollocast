"""Command line and loopback browser interfaces to the same local drafts."""

import hmac
import json
import math
import secrets
import sqlite3
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer

from run_engine.limits import MAX_TEAM_DOCUMENT_BYTES
from . import issue_workflow
from .projects import Projects, recall
from .store import Conflict, Missing, editable_ticket, perform


ASSETS = Path(__file__).with_name("web")
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/office": ("office.html", "text/html; charset=utf-8"),
         "/research": ("research.html", "text/html; charset=utf-8"),
         "/research.js": ("research.js", "text/javascript; charset=utf-8"),
         "/research-view.js": ("research-view.js", "text/javascript; charset=utf-8"),
         "/research.css": ("research.css", "text/css; charset=utf-8"),
         "/office.js": ("office.js", "text/javascript; charset=utf-8"),
         "/office-room.js": ("office-room.js", "text/javascript; charset=utf-8"),
         "/office-trace.js": ("office-trace.js", "text/javascript; charset=utf-8"),
         "/office.css": ("office.css", "text/css; charset=utf-8"),
         "/journey.js": ("journey.js", "text/javascript; charset=utf-8"),
         "/task-continuity.js": ("task-continuity.js", "text/javascript; charset=utf-8"),
         "/inbox.js": ("inbox.js", "text/javascript; charset=utf-8"),
         "/tasks.js": ("tasks.js", "text/javascript; charset=utf-8"),
         "/workspace.css": ("workspace.css", "text/css; charset=utf-8"),
         "/journey.css": ("journey.css", "text/css; charset=utf-8"),
         "/cast.js": ("cast.js", "text/javascript; charset=utf-8"),
         "/cast.css": ("cast.css", "text/css; charset=utf-8"),
         "/projects.js": ("projects.js", "text/javascript; charset=utf-8"),
         "/projects.css": ("projects.css", "text/css; charset=utf-8"),
         "/setup.js": ("setup.js", "text/javascript; charset=utf-8"),
         "/catalog.js": ("catalog.js", "text/javascript; charset=utf-8"),
         "/plan-editor.js": ("plan-editor.js", "text/javascript; charset=utf-8"),
         "/readiness.js": ("readiness.js", "text/javascript; charset=utf-8"),
         "/readiness.css": ("readiness.css", "text/css; charset=utf-8"),
         "/issue-workflow.js": ("issue-workflow.js", "text/javascript; charset=utf-8"),
         "/issue-workflow.css": ("issue-workflow.css", "text/css; charset=utf-8"),
         "/graph-editor.js": ("graph-editor.js", "text/javascript; charset=utf-8"),
         "/graph-editor.css": ("graph-editor.css", "text/css; charset=utf-8"),
         "/builder.js": ("builder.js", "text/javascript; charset=utf-8"),
         "/builder.css": ("builder.css", "text/css; charset=utf-8")}
LIMIT = 32 * 1024 * 1024
ACTIONS = {"projects", "list", "get", "create", "update", "preview", "save-profile", "export", "import",
           "profile-library", "profile-pin", "profile-version", "profile-put", "profile-restore",
           "profile-versions", "profile-default", "profile-retire", "profile-compose"}
CATALOG_ACTIONS = {"project-base", "prepare-project", "list", "show", "test", "propose", "prepare", "candidate", "approve"}
PLAN_DRAFT_ACTIONS = {"plan-draft", "plan-draft-save", "plan-draft-workflow", "plan-draft-profile-workflow"}


class LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # The editor advertises the numeric loopback address, so skip reverse DNS.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, status, content, kind="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        try:
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # Browsers can cancel polls while a loopback response is being written.
            pass

    def local_request(self):
        return self.headers.get("Host") == self.server.authority

    def do_GET(self):
        path, query, _ = self.path.partition("?")
        if not self.local_request() or path not in FILES or (query and path not in ("/", "/office", "/research")):
            self.respond(404, b"{}")
            return
        name, kind = FILES[path]
        self.respond(200, (ASSETS / name).read_bytes(), kind)

    def do_POST(self):
        origin = self.headers.get("Origin")
        token = self.headers.get("X-Builder-Token", "").encode()
        if (not self.local_request() or origin not in (None, "http://" + self.server.authority)
                or not hmac.compare_digest(token, self.server.token.encode())):
            self.respond(403, b'{"error":"Open the local URL printed by the CLI."}')
            return
        action = self.path[5:] if self.path.startswith("/api/") else ""
        if action.startswith("providers-"):
            self.provider_request(action[len("providers-"):], origin)
            return
        catalog_action = action[6:] if action.startswith("tools-") else None
        issue_action = action[6:] if action.startswith("issue-") else None
        run_action = action[5:] if action.startswith("runs-") else None
        research_action = action[9:] if action.startswith("research-") else None
        task_action = action[6:] if action.startswith("tasks-") else None
        if research_action is not None:
            from run_engine import research
            if research_action not in research.ACTIONS:
                self.respond(404, b"{}")
                return
        elif run_action is not None:
            from . import runs as run_api

            if run_action not in run_api.ACTIONS:
                self.respond(404, b"{}")
                return
        elif task_action is not None:
            from . import inbox_routes, task_routes

            if task_action not in task_routes.ACTIONS and task_action not in inbox_routes.ROUTES:
                self.respond(404, b"{}")
                return
        elif (action not in ACTIONS | PLAN_DRAFT_ACTIONS and catalog_action not in CATALOG_ACTIONS and
              issue_action not in issue_workflow.ACTIONS):
            self.respond(404, b"{}")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = MAX_TEAM_DOCUMENT_BYTES if action in ("update", "preview", "import") else LIMIT
            if not 0 < length <= limit or self.headers.get_content_type() != "application/json":
                raise ValueError(f"Expected a JSON request of at most {limit // (1024 * 1024)} MiB")
            if research_action and length > research.MAX_DOCUMENT:
                raise ValueError("Research requests are limited to 192 KiB")
            if issue_action and length > issue_workflow.MAX_REQUEST:
                raise ValueError("Issue JSON exceeds 512 KiB")
            if task_action and length > inbox_routes.MAX_DOCUMENT:
                raise ValueError("Task requests are limited to 64 KiB")
            if run_action and run_action.startswith("shared-guidance") and length > 192 * 1024:
                raise ValueError("Shared guidance requests are limited to 192 KiB")
            if run_action and (run_action.startswith(("mcp-", "native-catalog", "delegation-")) or run_action in ("integrations", "integration-inventory", "integration-preflight", "integration-version", "integration-capabilities", "integration-runtime", "integration-credential")) and length > 4096:
                raise ValueError("Integration and MCP inventory requests are limited to 4 KiB")
            args = decode_document(self.rfile.read(length), request=True)
            projects = self.server.projects
            selected = projects.locate(self.headers.get("X-Builder-Project"), listing=action == "projects")
            project = projects.root(selected)
            if action == "projects":
                if args != {}:
                    raise ValueError("The project list takes no arguments")
                result = projects.listing(selected)
            elif research_action is not None:
                roots = tuple(projects.root(key) for key in projects.entries if key != selected)
                scope = research.project_set(project, roots)
                result = research.perform(project, scope, research_action, args)
                if research_action == "catalogue":
                    for item in result["projects"]:
                        item["office_project"] = next(key for key in projects.entries
                            if research.project_id(projects.root(key)) == item["id"])
            elif run_action is not None:
                result = run_api.perform(project, run_action, args, expected_identity=projects.selected_identity(selected))
            elif task_action is not None:
                surface = inbox_routes if task_action in inbox_routes.ROUTES else task_routes
                result = surface.perform(project, task_action, args)
            elif action in PLAN_DRAFT_ACTIONS:
                from . import plan_drafts
                result = plan_drafts.perform(project, action, args)
            elif issue_action:
                result = issue_workflow.perform(project, issue_action, args)
            elif catalog_action:
                from tool_catalog.registry import manage
                result = manage(project, catalog_action, args)
            else:
                result = perform(project, action, args)
        except (ValueError, RecursionError, sqlite3.Error, OSError) as error:
            code = 409 if isinstance(error, Conflict) else 404 if isinstance(error, Missing) else 400
            self.respond(code, json.dumps({"error": str(error)}).encode())
        else:
            self.respond(200, json.dumps(result).encode())

    def provider_request(self, action, origin):
        from . import provider_access
        from run_engine import provider_keys

        if action not in ("status", "save", "forget"):
            self.respond(404, b"{}")
            return
        if not self.headers.get("X-Builder-Project") or (action != "status" and origin != "http://" + self.server.authority):
            self.respond(403, b'{"error":"Open Provider access for the selected project in the local editor."}')
            return
        try:
            projects = self.server.projects
            selected = projects.locate(self.headers["X-Builder-Project"])
            project = projects.root(selected)
            lengths = self.headers.get_all("Content-Length", [])
            if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                    or len(lengths[0]) > 5 or not 0 < int(lengths[0]) <= 16 * 1024
                    or self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json"):
                raise provider_access.InvalidRequest("Expected a bounded JSON request.")
            args = provider_access.decode_request(self.rfile.read(int(lengths[0])))
            result = provider_access.perform(project, action, args, expected_identity=projects.selected_identity(selected))
            result["project"] = projects.display_name(selected)
        except (Conflict, provider_keys.ProviderKeyConflict):
            self.respond(409, b'{"error":"The project or saved key changed. Reload Provider access."}')
        except provider_access.InvalidRequest as error:
            self.respond(400, json.dumps({"error": str(error)}).encode())
        except Exception:
            # This boundary receives a credential. Never log or return a parser, store or OS exception.
            self.respond(400, b'{"error":"Provider settings could not be accessed. Check the input and refresh."}')
        else:
            self.respond(200, json.dumps(result).encode())


def serve(project, port, launch, *, included=(), workspace=None, save_workspace=None):
    projects = recall(workspace) if workspace is not None else Projects(project, included)
    perform(projects.root(projects.default), "list", {})
    with LoopbackHTTPServer(("127.0.0.1", port), Handler) as server:
        if save_workspace is not None:
            projects.remember(save_workspace)
        server.projects = projects
        server.authority = f"{server.server_name}:{server.server_port}"
        server.token = secrets.token_urlsafe(32)
        url = f"http://{server.authority}/?project={projects.default}#{server.token}"
        print(url, flush=True)
        if launch:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def configure(parser, command):
    if command == "ui":
        parser.add_argument("--open", action="store_true", help="open the local editor in your browser")
        parser.add_argument("--port", type=int, default=0, help="loopback port (default: auto)")
        parser.add_argument("--include-project", type=Path, action="append", default=[],
                            help="include another prepared project in the picker (repeatable)")
        roster = parser.add_mutually_exclusive_group()
        roster.add_argument("--workspace", help="open the prepared projects from a saved editor workspace")
        roster.add_argument("--save-workspace", help="save or replace an editor workspace with these projects")
        return
    subs = parser.add_subparsers(dest="operation", required=True)
    subs.add_parser("list")
    if command == "ticket":
        new = subs.add_parser("create")
        new.add_argument("--title", required=True)
        new.add_argument("--criteria", default="")
        new.add_argument("--profile", help="named profile; otherwise use the explicit project default or focused solo")
        subs.add_parser("show").add_argument("id")
        update = subs.add_parser("update", help="save a draft exported by assignment show")
        update.add_argument("id")
        update.add_argument("--file", required=True, help="JSON file or - for stdin")
    else:
        save = subs.add_parser("save", help="save the reusable settings of an assignment revision")
        save.add_argument("id")
        save.add_argument("--revision", required=True, type=int)
        save.add_argument("--name", required=True)
        subs.add_parser("export").add_argument("name")
        load = subs.add_parser("import")
        load.add_argument("--name", required=True)
        load.add_argument("--file", required=True)
        subs.add_parser("pin", help="pin immutable grant-free reusable configuration components").add_argument("name")
        subs.add_parser("version", help="read a pinned configuration component").add_argument("version_id")
        put = subs.add_parser("put", help="save a typed immutable configuration component")
        put.add_argument("--file", required=True)
        compose = subs.add_parser("compose", help="preview or pin independent reusable graph populations")
        compose.add_argument("versions", nargs="+")
        compose.add_argument("--slots", type=int, required=True)
        compose.add_argument("--approval")
        compose.add_argument("--include-workflows", action="store_true", help="compose compatible explicit one-claim report workflows")
        workflow = subs.add_parser("workflow", help="preview an exact saved report workflow against an assignment")
        workflow.add_argument("version_id")
        workflow.add_argument("--assignment", required=True)
        workflow.add_argument("--revision", type=int, required=True)
        restore = subs.add_parser("restore", help="materialize a pinned profile as a new reusable template")
        restore.add_argument("version_id")
        restore.add_argument("--name", required=True)
        versions = subs.add_parser("versions", help="list immutable configuration versions")
        versions.add_argument("--after")
        versions.add_argument("--limit", type=int, default=50)
        default = subs.add_parser("default", help="read, select or clear a pinned profile default")
        choice = default.add_mutually_exclusive_group()
        choice.add_argument("--version-id")
        choice.add_argument("--clear", action="store_true")
        subs.add_parser("retire", help="retire a version for new selection, preserving historical references").add_argument("version_id")


def decode_document(data, *, request=False):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = value
        return result

    def finite_number(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    try:
        value = json.loads(data.decode("utf-8" if request else "utf-8-sig"),
                           object_pairs_hook=unique_object, parse_constant=finite_number, parse_float=finite_number)
    except (ValueError, RecursionError) as error:
        raise ValueError("Expected valid JSON with unique fields and finite numbers.") from error
    if request and not isinstance(value, dict):
        raise ValueError("Expected a JSON request object.")
    return value


def read_document(filename, *, limit=LIMIT):
    if filename == "-":
        data = sys.stdin.buffer.read(limit + 1)
    else:
        with open(filename, "rb") as source:
            data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Draft exceeds {limit // (1024 * 1024)} MiB")
    return decode_document(data)


def execute(args, project):
    if args.command == "ui":
        if not 0 <= args.port <= 65535:
            raise ValueError("Port must be between 0 and 65535")
        if args.workspace is not None and (args.project is not None or args.include_project):
            raise ValueError("Open a saved editor workspace without --project or --include-project")
        serve(project, args.port, args.open, included=args.include_project,
              workspace=args.workspace, save_workspace=args.save_workspace)
        return
    payload = vars(args).copy()
    action = {"show": "get", "save": "save-profile"}.get(args.operation, args.operation)
    if args.command == "profile" and action in ("pin", "version", "put", "restore", "versions", "default", "retire", "compose"):
        action = "profile-" + action
    if action == "update":
        payload = read_document(args.file, limit=MAX_TEAM_DOCUMENT_BYTES)
        if not isinstance(payload, dict) or payload.get("id") != args.id:
            raise ValueError("Draft ID must match the selected assignment")
    elif action == "import":
        payload["profile"] = read_document(args.file, limit=MAX_TEAM_DOCUMENT_BYTES)
    if action == "profile-default" and not args.clear and args.version_id is None:
        payload.pop("version_id", None)
    if action == "profile-put":
        payload["definition"] = read_document(args.file, limit=MAX_TEAM_DOCUMENT_BYTES)
    if args.command == "profile" and action == "workflow":
        from .configurations import workflow_preview
        result = workflow_preview(project, args.assignment, args.revision, args.version_id)
    else:
        result = perform(project, action, payload)
    if action == "list":
        result = result["tickets" if args.command == "ticket" else "profiles"]
    if args.command == "ticket" and action in ("create", "get", "update"):
        result = editable_ticket(result)
    document = json.dumps(result, indent=2) + "\n"
    if len(document) > LIMIT:
        # Long Unicode fields can fit the draft limit as UTF-8 even when their ASCII escapes do not.
        document = json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    sys.stdout.buffer.write(document.encode("utf-8", errors="backslashreplace"))
