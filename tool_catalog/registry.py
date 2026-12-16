"""Project-scoped tool lifecycle, permission checks and immutable result receipts."""

import json
import re

from team_builder.model import seat_context
from team_builder.store import database, get_ticket
from . import project_checks
from .checks import (BUILTINS, CSV_ROWS, HASH, JOIN, KEY, REF, SCOPE, WORD, candidate_entry,
                     check_csv_rows, check_evidence, check_scope, digest, git_changes, removed_items,
                     test_fixtures, validate)


def initialize(db):
    for table in ("tool_candidates", "tool_registry", "tool_receipts"):
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} (key TEXT PRIMARY KEY, document TEXT NOT NULL)")


def stored(db, table, key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return None
    row = db.execute(f"SELECT document FROM {table} WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def verified_receipt(db, key):
    receipt = stored(db, "tool_receipts", key)
    if receipt is None:
        return None
    if not isinstance(receipt, dict) or digest(receipt) != key:
        raise ValueError("Stored receipt does not match its content digest")
    return receipt


def publish(db, table, key, document):
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"))
    db.execute(f"INSERT OR IGNORE INTO {table} VALUES (?, ?)", (key, encoded))
    if stored(db, table, key) != document:
        raise ValueError("This version is already pinned to different contents")


def tools(db):
    custom = []
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tool_registry'").fetchone():
        custom = [json.loads(row[0]) for row in db.execute("SELECT document FROM tool_registry ORDER BY key")]
    return list(BUILTINS.values()) + custom


def lookup(db, ref):
    validate(REF, ref, "pinned tool reference")
    tool = BUILTINS.get(ref) or stored(db, "tool_registry", ref)
    if not tool:
        raise ValueError("Tool version is not registered: " + ref)
    return tool


def proposal(db, args):
    instruction = args.get("instruction")
    validate(WORD, instruction, "instruction")
    phrase = " ".join(instruction.casefold().strip(" .").split())
    version = args.get("version", "1.0.0")
    aliases = {"check changed files": SCOPE, "check review evidence": JOIN}
    for tool in tools(db):
        if phrase == tool["ref"]:
            return dict(status="existing", tool=tool)
        if (phrase in (tool["ref"].split("@")[0], tool["description"].casefold().rstrip("."))
                or aliases.get(phrase) == tool["ref"]):
            if tool["recipe"] != "removed-items" or tool["ref"].endswith("@" + str(version)):
                return dict(status="existing", tool=tool)
    match = re.fullmatch(r"list removed ([a-z0-9]+(?:[ -][a-z0-9]+)*)", phrase)
    if not match:
        raise ValueError("No registered match or supported recipe. Try 'list removed CLI options'.")
    ref = "removed-" + match[1].replace(" ", "-") + "@" + str(version)
    validate(REF, ref, "candidate reference")
    registered = stored(db, "tool_registry", ref)
    if registered is not None:
        return dict(status="existing", tool=registered)
    tool = candidate_entry(ref, instruction.strip(), args.get("fixtures"))
    return dict(status="candidate", digest=digest(tool), tool=tool, verification=test_fixtures(tool))


def candidate(db, key):
    validate(HASH, key, "candidate digest")
    tool = stored(db, "tool_candidates", key)
    if tool is None or digest(tool) != key:
        raise ValueError("Unknown or changed candidate")
    return tool


def manage(project, action, args):
    if action == "project-base":
        from run_engine import source
        return dict(commit=source.head(project), runtime=project_checks.default_runtime())
    writes = action in ("prepare", "prepare-project", "approve")
    with database(project, read_only=not writes) as db:
        if writes:
            initialize(db)
        if action == "list":
            return [{k: tool[k] for k in ("ref", "description", "permissions", "recipe")
                     if k != "recipe" or project_checks.recipe(tool)} for tool in tools(db)]
        if action in ("show", "test"):
            tool = lookup(db, args.get("ref"))
            if action == "show":
                return tool
            if project_checks.recipe(tool):
                project_checks.verify_definition(project, tool)
                return dict(passed=True, verification="definition", check_sha256=digest(tool),
                            next="Run the approved check against a committed candidate to observe behavior.")
            return test_fixtures(tool)
        if action == "prepare-project":
            tool = project_checks.prepare(project, args.get("definition"))
            key = digest(tool)
            if tool["ref"] in BUILTINS or stored(db, "tool_registry", tool["ref"]) not in (None, tool):
                raise ValueError("This version is already pinned to different contents")
            publish(db, "tool_candidates", key, tool)
            return dict(status="candidate", digest=key, tool=tool, verification="definition")
        if action in ("propose", "prepare"):
            info = proposal(db, args)
            if action == "prepare" and info["status"] == "candidate":
                publish(db, "tool_candidates", info["digest"], info["tool"])
            return info
        if action in ("candidate", "approve"):
            tool = candidate(db, args.get("digest"))
            if project_checks.recipe(tool):
                project_checks.verify_definition(project, tool)
                verification = dict(passed=True, verification="definition")
            else:
                verification = test_fixtures(tool)
            if action == "candidate":
                return dict(tool=tool, digest=args["digest"], verification=verification)
            if not verification["passed"]:
                raise ValueError("Approval requires matching pass and fail fixtures")
            publish(db, "tool_registry", tool["ref"], tool)
            return dict(registered=tool["ref"], digest=args["digest"])
        if action == "receipt":
            validate(HASH, args["id"], "receipt ID")
            receipt = verified_receipt(db, args["id"])
            if receipt is None:
                raise ValueError("Unknown receipt")
            return receipt
        raise ValueError("Unknown catalog operation")


def authorize(db, session):
    keys = {"assignment", "plan_revision", "seat", "attempt", "revision", "grants"}
    if not isinstance(session, dict) or set(session) != keys:
        raise ValueError("Session requires assignment, plan_revision, seat, attempt, revision and grants")
    for key in ("assignment", "seat", "attempt"):
        validate(KEY, session[key], key)
    validate(WORD, session["revision"], "revision")
    plan = get_ticket(db, session["assignment"])
    if type(session["plan_revision"]) is not int or plan["revision"] != session["plan_revision"]:
        raise ValueError("Session plan revision is stale")
    seat = next((s for s in plan["team"]["nodes"] if s["id"] == session["seat"]), None)
    grants = session["grants"]
    if seat is None or not isinstance(grants, dict) or not set(grants).issubset(seat["tools"]):
        raise ValueError("Session requests a tool outside the saved seat permissions")
    if grants and "native_tool" not in seat_context(seat)["inputs"]:
        raise ValueError("The saved seat context excludes tool sessions")
    permitted = {}
    for ref, locked in grants.items():
        tool = lookup(db, ref)
        if project_checks.recipe(tool):
            raise ValueError("Project Python checks require a local operator or approved candidate job")
        required = {SCOPE: {"base", "allowed"}, JOIN: {"expected"},
                    CSV_ROWS: set(tool["inputs"]["required"])}.get(ref, set())
        if not isinstance(locked, dict) or not required.issubset(locked):
            raise ValueError("Session must bind the approved inputs for " + ref)
        for field, value in locked.items():
            schema = tool["inputs"]["properties"].get(field)
            if schema is None:
                raise ValueError("Unknown bound field: " + field)
            validate(schema, value, field)
        permitted[ref] = tool
    return permitted


def permitted_tools(project, session):
    with database(project, read_only=True) as db:
        return authorize(db, session)


def evaluate(project, db, tool, args, context):
    """Evaluate a pinned catalog contract after the caller authorizes its inputs."""
    ref = tool["ref"]
    validate(tool["inputs"], args)
    if ref == SCOPE:
        outcome = check_scope(args, git_changes(project, args["base"], args["head"]))
    elif ref == JOIN:
        outcome = check_evidence(args, lambda key: verified_receipt(db, key), context)
    elif ref == CSV_ROWS:
        from run_engine import source

        if args["commit"] != context["revision"]:
            raise ValueError("CSV commit differs from the approved revision")
        source.require_commit(project, args["commit"])
        entry = source.file_entry(project, source.tree(project, args["commit"]), args["path"], source.MAX_CONTEXT)
        outcome = check_csv_rows(args, source.contents(project, entry))
    elif project_checks.recipe(tool):
        if args["commit"] != context["revision"]:
            raise ValueError("Project check commit differs from the approved revision")
        outcome = project_checks.evaluate(project, tool, args["commit"])
    elif tool["recipe"] == "removed-items":
        outcome = removed_items(args)
    else:
        raise ValueError("Unsupported tool recipe")
    validate(tool["outputs"], outcome["outputs"], "output")
    receipt = dict(context, tool=ref, input_sha256=digest(args), **outcome)
    if ref == SCOPE:
        receipt.update(base=args["base"], head=args["head"])
    elif ref == JOIN:
        receipt["received"] = args["received"]
    elif project_checks.recipe(tool):
        receipt.update(commit=args["commit"], check_sha256=digest(tool))
    return receipt


def invoke(project, ref, args, session=None):
    with database(project) as db:
        initialize(db)
    with database(project, read_only=True) as db:
        tool = lookup(db, ref)
        validate(tool["inputs"], args)
        revision = (args["head"] if ref == SCOPE else
                    args["commit"] if ref == CSV_ROWS or project_checks.recipe(tool) else digest(args))
        context = dict(assignment=None, plan_revision=None, seat="local", attempt="manual", revision=revision)
        if session is not None:
            permitted = authorize(db, session)
            if ref not in permitted:
                raise ValueError("Tool is not granted to this session")
            if any(args[k] != v for k, v in session["grants"][ref].items()):
                raise ValueError("Call differs from the approved inputs")
            context = {k: session[k] for k in context}
            if ref == SCOPE and args["head"] != context["revision"]:
                raise ValueError("Commit differs from the approved revision")
        receipt = evaluate(project, db, tool, args, context)
    key = digest(receipt)
    # Scope inspection can take seconds. Reserve the writer only to recheck
    # the plan revision and publish an immutable receipt.
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        if session is not None:
            authorize(db, session)
        publish(db, "tool_receipts", key, receipt)
        return dict(id=key, **receipt)
