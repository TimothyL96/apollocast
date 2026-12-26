"""Authenticated task operations shared with the headless command."""

from pathlib import Path

from run_engine import planner, tasks


ACTIONS = {"attention", "list", "status", "create", "change", "agents", "agent-change", "context", "note"}
MAX_DOCUMENT = 24 * 1024


def perform(project, action, args):
    if action == "attention":
        from run_engine import attention
        planner.known_fields(args, (), ("after", "limit"), "project attention")
        return attention.page(project, **args)
    if action in ("context", "note"):
        from run_engine import scoped_memory, task_context
        scoped = "scope" in args
        if action == "context":
            required, optional = (("id", "scope"), ("query", "after", "limit")) if scoped else (
                ("id",), ("query", "selected", "approval", "after", "limit"))
            planner.known_fields(args, required, optional, "task context")
            operation = scoped_memory.inspect if scoped else task_context.inspect
        else:
            required = ("id", "revision", "scope") if scoped else ("id", "revision")
            optional = ("note", "version", "text", "forget") + (("folder",) if scoped else ())
            planner.known_fields(args, required, optional, "task note")
            operation = scoped_memory.change_note if scoped else task_context.change_note
        return operation(project, args["id"], **{k: v for k, v in args.items() if k != "id"})
    if action in ("agents", "agent-change"):
        from run_engine import agents
        return agents.perform(project, action, args)
    required, optional = {
        "list": ((), ("after", "limit")),
        "status": (("id",), ("after", "limit")),
        "create": (("title", "assignment", "agent"), ("workspace", "agent_id")),
        "change": (("id", "action", "revision"), ("title", "assignment", "agent", "rationale", "approval", "agent_id")),
    }[action]
    planner.known_fields(args, required, optional, "task request")
    if action == "list":
        return tasks.list_tasks(project, **args)
    if action == "status":
        return tasks.get_task(project, args["id"], **{key: args[key] for key in optional if key in args})
    if action == "create":
        workspace = args.get("workspace")
        if workspace is not None:
            if not isinstance(workspace, str) or Path(workspace) not in (project, *project.parents):
                raise ValueError("Choose this project or a containing local workspace")
            workspace = Path(workspace)
        return tasks.create(project, title=args["title"], agent=args["agent"], workspace=workspace,
                            assignment=args["assignment"], agent_id=args.get("agent_id"),
                            role_version=tasks.assigned_role(project, args["assignment"], args["agent"]))
    operation = args["action"]
    if not isinstance(operation, str) or operation not in tasks.ACTIONS:
        raise ValueError("Choose a supported task action")
    fields = ("assignment", "agent", "rationale") if operation == "transfer" else tasks.ACTIONS[operation]
    planner.known_fields(args, (*required, *fields), ("approval", "agent_id") if operation == "transfer" else (), "task control")
    options = {key: args[key] for key in fields}
    if operation == "transfer":
        if "agent_id" in args:
            options["agent_id"] = args["agent_id"]
        options["role_version"] = tasks.assigned_role(project, options.pop("assignment"), options["agent"])
    return tasks.change(project, args["id"], operation, revision=args["revision"],
                        options=options, approval=args.get("approval"))
