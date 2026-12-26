"""Headless task lifecycle commands."""

import json
import sys

from team_builder.task_routes import perform
from team_builder import inbox_routes
from . import tasks


def configure(parser, _command):
    parser.add_argument("operation", choices=("attention", "list", "status", "create", *tasks.ACTIONS, *inbox_routes.ROUTES))
    parser.add_argument("id", nargs="?", help="task ID")
    parser.add_argument("--title", help="title for a new or renamed task")
    parser.add_argument("--assignment", help="assignment supplying the selected owner role")
    parser.add_argument("--agent-id", help="existing project agent to assign to this role")
    parser.add_argument("--agent", help="owner seat ID (local-check for assignments without seats)")
    parser.add_argument("--workspace", help="existing workspace root containing the project")
    parser.add_argument("--revision", help="task revision reported by status")
    parser.add_argument("--rationale", help="reason for the reviewed owner transfer")
    parser.add_argument("--approve", help="exact reviewed transfer digest")
    parser.add_argument("--after", type=int, help="list or event cursor")
    parser.add_argument("--limit", type=int, help="page size")
    parser.add_argument("--conversation", help="current task conversation ID")
    parser.add_argument("--client-request", help="unique request ID, kept unchanged when retrying")
    parser.add_argument("--mode", choices=("steer", "queue"), help="timing intent for a message")
    parser.add_argument("--text", help="exact message text")
    parser.add_argument("--targets", nargs="+", help="additional task IDs explicitly affected by a message")
    parser.add_argument("--reply-to", help="message ID addressed by a correction")
    parser.add_argument("--message", help="message ID to edit, withdraw or promote")
    parser.add_argument("--version", type=int, help="expected message version")
    parser.add_argument("--action", choices=("edit", "withdraw", "promote", "defer"), help="waiting message action")
    parser.add_argument("--queue-revision", type=int, help="expected current queue revision")
    parser.add_argument("--messages", nargs="+", help="complete order of the displayed waiting queue")
    parser.add_argument("--waiting", action="store_true", help="show only waiting messages in lane order")
    parser.add_argument("--collect", help="shared collection ID for one burst of queued messages")
    parser.add_argument("--clauses", help="JSON file containing exact source clauses")
    parser.add_argument("--references", help="JSON file containing scoped routing references")
    parser.add_argument("--parts", help="JSON file mapping answer requirements to reply spans")
    parser.add_argument("--partial", action="store_true", help="publish only the exact outstanding answers cited")
    parser.add_argument("--steering-revision", type=int, help="expected revision of current steering input")
    parser.add_argument("--requirement", help="exact work requirement ID")
    parser.add_argument("--run", help="current evidence run ID")
    parser.add_argument("--handoff", help="independently approved evidence handoff digest")
    parser.add_argument("--criterion", help="verified criterion ID in the handoff")
    parser.add_argument("--recipient", choices=("owner", "independent-review"), help="brief audience")
    parser.add_argument("--summary", help="portable project decision")
    parser.add_argument("--visibility", choices=("author", "current-owner"), help="permitted decision recipients")
    parser.add_argument("--decision", help="decision ID to revise")
    parser.add_argument("--wait-operation", choices=("set", "clear", "escalate"), help="task wait action")
    parser.add_argument("--reason", help="current wait blocker")
    parser.add_argument("--next-action", help="proposed recovery step")
    parser.add_argument("--target", help="explicit project task dependency")
    parser.add_argument("--effect", help="uncertain action ID to reconcile")
    parser.add_argument("--rule", help="JSON file containing the recurrence rule")
    parser.add_argument("--schedule-operation", choices=("pause", "resume", "cancel"), help="recurrence control")
    parser.add_argument("--selected", help="JSON file containing exact note IDs and versions for export")
    parser.add_argument("--markdown", help="Apollo project-note Markdown bundle or - for stdin")


def execute(args, project):
    fields = ("id", "title", "assignment", "agent", "agent_id", "workspace", "revision", "rationale", "after", "limit",
              "conversation", "client_request", "mode", "text", "collect", "targets", "reply_to", "message", "version",
              "action", "queue_revision", "messages", "steering_revision", "requirement", "run", "handoff", "criterion",
              "recipient", "summary", "visibility", "decision", "reason", "next_action", "target")
    request = {key: getattr(args, key) for key in fields if getattr(args, key) is not None}
    if args.waiting:
        request["waiting"] = True
    if args.partial:
        request["partial"] = True
    for key in ("clauses", "references", "parts", "rule", "selected"):
        if getattr(args, key) is not None:
            from team_builder.app import read_document

            request[key] = read_document(getattr(args, key))
    if args.markdown is not None:
        from .note_exchange import MAX_MARKDOWN_BYTES

        if args.markdown == "-":
            raw = sys.stdin.buffer.read(MAX_MARKDOWN_BYTES + 1)
        else:
            with open(args.markdown, "rb") as stream:
                raw = stream.read(MAX_MARKDOWN_BYTES + 1)
        if len(raw) > MAX_MARKDOWN_BYTES:
            raise ValueError("The Markdown note bundle exceeds 24 KiB")
        request["markdown"] = raw.decode("utf-8")
    if args.approve is not None:
        request["approval"] = args.approve
    action = args.operation
    if args.wait_operation is not None:
        request["operation"] = args.wait_operation
    if args.effect is not None:
        request["action"] = args.effect
    if args.schedule_operation is not None:
        request["operation"] = args.schedule_operation
    if action in tasks.ACTIONS:
        request["action"], action = action, "change"
    route = inbox_routes.perform if action in inbox_routes.ROUTES else perform
    result = route(project, action, request)
    if action == "note-export":
        sys.stdout.buffer.write(result["markdown"].encode("utf-8"))
    else:
        print(json.dumps(result, indent=2))
    return 0
