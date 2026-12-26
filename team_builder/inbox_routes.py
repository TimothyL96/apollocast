"""HTTP and CLI bindings for the task inbox."""

from run_engine import message_groups, note_exchange, planner, task_attachments, task_continuity, task_inbox, task_routing, task_schedule


ROUTES = {
    "use-together": (message_groups.use_together, ("approval",), ()),
    "inbox": (task_inbox.read_inbox, (), ("after", "limit", "waiting")),
    "send": (task_inbox.send, ("conversation", "client_request", "mode", "text"),
             ("targets", "reply_to", "clauses", "references", "collect")),
    "stop": (task_inbox.stop, ("conversation", "client_request"), ()),
    "inbox-edit": (task_inbox.change_waiting, ("message", "version", "action"),
                   ("text", "queue_revision", "clauses", "references")),
    "inbox-reorder": (task_inbox.reorder, ("messages", "queue_revision"), ()),
    "inbox-detach": (task_attachments.detach, ("message", "version"), ()),
    "route-message": (task_routing.route_saved, ("message",), ("version",)),
    "requirements": (task_routing.requirements, (), ("after", "limit")),
    "answer": (task_routing.publish_answer, ("client_request", "revision", "steering_revision", "text", "parts"), ("partial",)),
    "verify-work": (task_routing.verify_work,
                    ("requirement", "version", "run", "handoff", "criterion", "revision", "steering_revision"), ()),
    "brief": (task_continuity.brief, (), ("recipient",)),
    "decision": (task_continuity.save_decision, ("revision", "summary", "rationale"), ("visibility", "decision", "version")),
    "wait": (task_continuity.wait_control, ("revision", "operation"), ("reason", "next_action", "target")),
    "reconcile-effect": (task_continuity.reconcile, ("revision", "action"), ("approval",)),
    "schedule": (task_schedule.status, (), ()),
    "schedule-configure": (task_schedule.configure, ("revision", "rule"), ("approval",)),
    "schedule-control": (task_schedule.control, ("revision", "operation"), ()),
    "schedule-tick": (task_schedule.tick, (), ()),
    "note-exchange": (note_exchange.status, (), ("after", "limit")),
    "note-export": (note_exchange.export_notes, ("revision", "selected"), ()),
    "note-import": (note_exchange.import_notes, ("revision", "markdown"), ("approval",)),
}
MAX_DOCUMENT = 64 * 1024


def perform(project, action, args):
    operation, required, optional = ROUTES[action]
    planner.known_fields(args, ("id", *required), optional, "inbox request")
    return operation(project, args["id"], **{key: value for key, value in args.items() if key != "id"})
