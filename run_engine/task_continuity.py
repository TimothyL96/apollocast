"""Recipient briefs, explicit waits and evidence-based task reconciliation."""

import hashlib
import json
import re
from collections import deque

from team_builder.model import string
from team_builder.store import Conflict, Missing
from tool_catalog.checks import HASH, digest, validate
from . import journal, registration, source, task_inbox, task_routing, tasks


PAGE = 20
MAX_REVIEWS = 5
ACTION = re.compile(r"action-[a-f0-9]{32}")


def initialize(db):
    if journal.exists_table(db, "continuity_decisions"):
        return
    schema = journal.execution_schema(db)
    for statement in (
        "CREATE TABLE IF NOT EXISTS {schema}.continuity_decisions (project TEXT NOT NULL, task TEXT NOT NULL, "
        "id TEXT NOT NULL, version INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(project,task,id,version), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.continuity_waits (project TEXT NOT NULL, task TEXT NOT NULL, "
        "target TEXT, reviews INTEGER NOT NULL, revision TEXT NOT NULL, document TEXT NOT NULL, PRIMARY KEY(project,task), "
        "FOREIGN KEY(project,task) REFERENCES tasks(project,id), FOREIGN KEY(project,target) REFERENCES tasks(project,id))",
        "CREATE TABLE IF NOT EXISTS {schema}.continuity_effects (action TEXT PRIMARY KEY REFERENCES task_actions(id), "
        "document TEXT NOT NULL)",
    ):
        db.execute(statement.format(schema=schema))


def workspace_for(project):
    configured = tasks.scope(project)
    if configured is None:
        raise Missing("No task exists in this project")
    return configured


def observe_revision(row, revision):
    if row["revision"] != revision:
        raise Conflict("The task changed. Review its current revision.")


def change_revision(db, row, kind, **details):
    revision = journal.unique_id("task-rev")
    db.execute("UPDATE tasks SET revision=? WHERE project=? AND id=?", (revision, row["project"], row["id"]))
    tasks.event(db, row, kind, revision=revision, **details)
    return revision


def published_decisions(db, row):
    if not journal.exists_table(db, "continuity_decisions"):
        return []
    return [json.loads(item["document"]) for item in db.execute(
        "SELECT d.document FROM continuity_decisions d WHERE d.project=? AND d.task=? AND d.version=("
        "SELECT max(other.version) FROM continuity_decisions other WHERE other.project=d.project "
        "AND other.task=d.task AND other.id=d.id) ORDER BY d.rowid DESC LIMIT ?",
        (row["project"], row["id"], PAGE))]


def save_decision(project, task, *, revision, summary, rationale, visibility="author", decision=None, version=None):
    summary = string(summary, "decision", required=True, limit=600)
    rationale = string(rationale, "decision rationale", required=True, limit=2200)
    if (visibility not in ("author", "current-owner") or (decision is None) != (version is None) or
            version is not None and (type(version) is not int or version < 1)):
        raise ValueError("Use a supported decision scope and the exact prior decision version")
    with task_inbox.write(project, task) as (db, row, admissions):
        initialize(db)
        observe_revision(row, revision)
        if row["state"] == "retired":
            raise Conflict("The task is retired")
        key = (row["project"], task)
        previous = None
        if decision is not None:
            if not isinstance(decision, str):
                raise ValueError("Invalid decision ID")
            stored = db.execute("SELECT document FROM continuity_decisions WHERE project=? AND task=? AND id=? "
                                "ORDER BY version DESC LIMIT 1", (*key, decision)).fetchone()
            previous = json.loads(stored[0]) if stored else None
            if not previous or previous["version"] != version:
                raise Conflict("The decision changed. Reconcile both contributions before editing it.")
        action = decision or journal.unique_id("decision")
        now = journal.timestamp()
        commit = source.head(project)
        entry = dict(id=action, version=(version or 0) + 1, summary=summary, rationale=rationale,
                     author=task_inbox.SENDER, owner=tasks.ownership(row), visibility=visibility,
                     commit=commit, run=row["active_run"], effective_at=now, recorded_at=now)
        task_inbox.retain(db, row["project"], len(journal.encoded(entry).encode("utf-8")))
        db.execute("INSERT INTO continuity_decisions VALUES (?,?,?,?,?)",
                   (*key, action, entry["version"], journal.encoded(entry)))
        change_revision(db, row, "decision-saved", decision=action, version=entry["version"])
        task_inbox.fence_run(db, row, admissions)
        return entry


def source_commit(db, row):
    run = row["active_run"]
    if run is None:
        return None
    stored = db.execute("SELECT plan FROM execution WHERE id=? AND project=?", (run, row["project"])).fetchone()
    if stored is None or digest(json.loads(stored[0])) != run:
        raise Conflict("The task source approval could not be verified")
    return json.loads(stored[0])["commit"]


def recorded_wait(db, row):
    if not journal.exists_table(db, "continuity_waits"):
        return None
    item = db.execute("SELECT * FROM continuity_waits WHERE project=? AND task=?",
                      (row["project"], row["id"])).fetchone()
    return dict(json.loads(item["document"]), reviews=item["reviews"], version=item["revision"]) if item else None


def wait_chain(db, row, target):
    """Traverse only the project-local recorded dependency edges."""
    path = [row["id"]]
    seen = set(path)
    if target is None:
        return path, False
    remaining = deque([target])
    while remaining:
        node = remaining.popleft()
        path.append(node)
        if node in seen or len(path) > 256:
            return path, True
        seen.add(node)
        edge = recorded_wait(db, tasks.read(db, row["project"], node))
        if edge and edge["target"] is not None:
            remaining.append(edge["target"])
    return path, False


def wait_problem(db, row):
    wait = recorded_wait(db, row)
    if wait is None:
        return None
    if wait["reviews"] >= MAX_REVIEWS:
        return "The task wait reached its independent review limit"
    _, cycle = wait_chain(db, row, wait["target"])
    return "The task has a cyclic wait requiring a human decision" if cycle else wait["reason"]


def wait_control(project, task, *, revision, operation, reason=None, next_action=None, target=None):
    if operation not in ("set", "escalate", "clear"):
        raise ValueError("Choose set, escalate or clear for the task wait")
    if operation == "set":
        reason = string(reason, "wait reason", required=True, limit=1000)
        next_action = string(next_action, "next action", required=True, limit=1000)
    elif any(value is not None for value in (reason, next_action, target)):
        raise ValueError("Only a new task wait accepts a target and description")
    with task_inbox.write(project, task) as (db, row, admissions):
        initialize(db)
        observe_revision(row, revision)
        if row["state"] == "retired":
            raise Conflict("The task is retired")
        previous = recorded_wait(db, row)
        if operation == "clear":
            if previous is None:
                raise Conflict("There is no task wait to clear")
            db.execute("DELETE FROM continuity_waits WHERE project=? AND task=?", (row["project"], task))
            new_revision = change_revision(db, row, "wait-cleared", previous=previous)
            if row["active_run"]:
                journal.event(db, row["active_run"], "task-wait-cleared", task=task)
            return dict(task=task, revision=new_revision, blocker=None)
        if operation == "escalate":
            if previous is None or previous["reviews"] >= MAX_REVIEWS:
                raise Conflict("There is no eligible task wait to escalate")
            entry = {key: previous[key] for key in ("reason", "next_action", "target", "author", "recorded_at")}
            reviews = previous["reviews"] + 1
        else:
            if target is not None:
                tasks.read(db, row["project"], target)
            entry = dict(target=target, reason=reason, next_action=next_action, author=task_inbox.SENDER,
                         recorded_at=journal.timestamp())
            reviews = (previous["reviews"] if previous and
                       all(previous[key] == entry[key] for key in ("target", "reason", "next_action")) else 0)
        path, cycle = wait_chain(db, row, entry["target"])
        new_revision = change_revision(db, row, "wait-" + operation, dependency_path=path, cycle=cycle,
                                       entry=entry, reviews=reviews)
        db.execute("DELETE FROM continuity_waits WHERE project=? AND task=?", (row["project"], task))
        db.execute("INSERT INTO continuity_waits VALUES (?,?,?,?,?,?)",
                   (row["project"], task, entry["target"], reviews, new_revision, journal.encoded(entry)))
        task_inbox.fence_run(db, row, admissions)
        return dict(entry, task=task, revision=new_revision, dependency_path=path, cycle=cycle, reviews=reviews)


def exact_local_read(project, db, workspace, action, plan, spec):
    """An independent retained native MCP audit can prove only its pinned local call."""
    from . import native_mcp, scheduler

    run, attempt = action["run"], action["attempt"]
    approved = spec.get("mcp")
    if not approved:
        return None
    dispatches = list(journal.matching_events(db, run, kind="attempt-dispatched", attempt=attempt))
    if len(dispatches) != 1:
        return None
    dispatch = dispatches[0]
    if (dispatch["job"] != spec["id"] or dispatch["details"].get("harness") != "codex" or
            dispatch["details"].get("task_action") != action["id"] or plan["workspace"] != str(workspace)):
        return None
    root = scheduler.attempt_path(project, run, attempt)
    audit_path = root / "mcp" / native_mcp.AUDIT_FILE
    if audit_path.is_symlink() or audit_path.resolve() != audit_path:
        return None
    try:
        raw = native_mcp.read_bounded(audit_path, native_mcp.AUDIT_LIMIT)
        observed = native_mcp.Observations(project, plan, run, spec, attempt).receipt
        outcomes = [json.loads(line) for line in raw.splitlines()]
    except (OSError, ValueError):
        return None
    exact = dict(receipt=observed["id"])
    completed = [item for item in outcomes if isinstance(item, dict) and "receipt" in item]
    if completed != [exact] or any(item != exact and item not in (
            {"denied": "grant-already-used"}, {"denied": "inputs-outside-grant"}) for item in outcomes):
        return None
    if {"denied": "grant-already-used"} in outcomes[:outcomes.index(exact)]:
        return None
    return dict(kind="verified-local-read", receipt=observed["id"], audit_sha256=hashlib.sha256(raw).hexdigest(),
                tool=approved["tool"], arguments_sha256=approved["input_sha256"])


def reconcile(project, task, *, action, revision, approval=None):
    if not isinstance(action, str) or not ACTION.fullmatch(action):
        raise ValueError("Supply the stable dispatched action ID")
    if approval is not None:
        validate(HASH, approval, "exact action reconciliation approval")
    workspace, key = workspace_for(project)
    with journal.transaction(workspace) if approval is not None else journal.connection(workspace) as db:
        if approval is None:
            db.execute("BEGIN")
        row = tasks.read(db, key, task)
        resolved = (db.execute("SELECT document FROM continuity_effects WHERE action=?", (action,)).fetchone()
                    if journal.exists_table(db, "continuity_effects") else None)
        stored = db.execute("SELECT a.*,l.project,l.task FROM task_actions a JOIN task_runs l ON l.run=a.run "
                            "WHERE a.id=? AND l.project=? AND l.task=?", (action, key, task)).fetchone()
        if stored is None:
            raise Missing("No action with that ID in this task")
        if resolved is not None:
            record = json.loads(resolved[0])
            if approval is not None and record["digest"] != approval:
                raise Conflict("A different reconciliation was already recorded for this action")
            return record
        observe_revision(row, revision)
        execution = journal.get_run(db, project, workspace, stored["run"])
        if execution["owner"] is not None or stored["phase"] != "uncertain":
            raise Conflict("Reconcile process exit before inspecting the unresolved effect")
        plan = json.loads(execution["plan"])
        recorded = json.loads(stored["document"])
        spec = next(item for item in plan["jobs"] if item["id"] == recorded["job"])
        if ((recorded["run"], recorded["attempt"], recorded["approval"], recorded["inputs"], recorded["commit"]) !=
                (stored["run"], stored["attempt"], stored["run"], digest(spec), plan["commit"])):
            raise Conflict("The action approval or arguments changed")
        proof = exact_local_read(project, db, workspace, stored, plan, spec)
        proposal = dict(task=task, action=action, revision=revision, run=stored["run"], attempt=stored["attempt"],
                        expected=recorded, outcome="effect-verified" if proof else "outcome-unknown",
                        proof=proof, next_action="Review the verified retained result" if proof else
                        "Escalate for independently authorized evidence of the original target")
        checksum = digest(proposal)
        if approval is None:
            return dict(proposal, digest=checksum, applied=False)
        if proof is None or checksum != approval:
            raise Conflict("No matching verified effect is available. Preserve the action and escalate.")
        _, _, admissions = registration.inspect(db, workspace, stored["run"])
        if any(item.run == stored["run"] for item in admissions):
            raise Conflict("The action still owns an unreconciled process admission")
        initialize(db)
        record = dict(proposal, digest=checksum, applied=True, recorded_at=journal.timestamp())
        db.execute("INSERT INTO continuity_effects VALUES (?,?)", (action, journal.encoded(record)))
        db.execute("UPDATE task_actions SET phase='settled' WHERE id=? AND phase='uncertain'", (action,))
        change_revision(db, row, "action-reconciled", action=action, outcome=record["outcome"], proof=proof)
        journal.event(db, stored["run"], "task-effect-reconciled", attempt=stored["attempt"], action=action,
                      outcome=record["outcome"], receipt=proof["receipt"])
        return record


def decisions_for(db, row, commit):
    pin = tasks.ownership(row)
    return [item for item in reversed(published_decisions(db, row)) if item["commit"] == commit and
            (item["owner"]["agent_id"] == pin["agent_id"] or item["visibility"] == "current-owner")]


def plan_material(project, workspace, pin, commit):
    key = journal.project_key(project, workspace)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, pin["id"])
        if tasks.ownership(row) != pin:
            raise Conflict("The authorized task recipient changed")
        return decisions_for(db, row, commit)


def dispatch_problem(db, row, plan):
    problem = wait_problem(db, row)
    if problem:
        return problem
    if plan.get("task") and decisions_for(db, row, plan["commit"]) != plan.get("task_decisions", []):
        return "The recipient's reviewed decisions changed. Preview a fresh task plan."
    return None


def render(plan, job):
    selected = plan.get("task_decisions", [])
    if (not selected or job["kind"] not in ("harness", "edit") or
            job["seat"] != plan["task"]["agent"] or "acceptance" in job or "merge" in job):
        return ""
    return "\n\nReviewed task decisions for this recipient and committed revision.\n" + journal.encoded(selected)


def brief(project, task, *, recipient="owner"):
    if recipient not in ("owner", "independent-review"):
        raise ValueError("Choose the current owner or independent-review recipient")
    workspace, key = workspace_for(project)
    commit = source.head(project)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, task)
        run = row["active_run"]
        current = source_commit(db, row)
        response = dict(task=task, revision=row["revision"], recipient=recipient, goal=row["title"],
                        current_commit=commit, prior_commit=current, same_commit=current == commit if current else None,
                        run=run, state=row["state"])
        if recipient == "independent-review":
            return response
        wait = recorded_wait(db, row)
        if wait:
            wait["path"], wait["cycle"] = wait_chain(db, row, wait["target"])
        decisions = decisions_for(db, row, commit)
        runs = [dict(id=item["id"], state=item["state"], same_owner=item["pin"] == journal.encoded(tasks.ownership(row)))
                for item in db.execute("SELECT r.id,r.state,l.pin FROM task_runs l JOIN execution r ON r.id=l.run "
                                       "WHERE l.project=? AND l.task=? ORDER BY l.rowid DESC LIMIT ?",
                                       (key, task, PAGE))]
        effects = [dict(json.loads(item["document"]), phase=item["phase"]) for item in db.execute(
            "SELECT a.phase,a.document FROM task_actions a JOIN task_runs l ON a.run=l.run "
            "WHERE l.project=? AND l.task=? AND a.effect='external' AND a.phase IN ('intent','uncertain') "
            "ORDER BY a.rowid LIMIT ?", (key, task, PAGE))]
        blockers = [reason for reason in (tasks.unsettled(db, row), wait_problem(db, row)) if reason]
        from . import agents

        person = agents.read(db, key, row["agent_id"])
        if person["state"] != "active":
            blockers.append("The selected task owner is " + person["state"])
        if task_routing.unsettled(db, row):
            blockers.append("Saved steering still needs a routing decision")
        answers = sorted(task_routing.owed_answers(db, row))
        response.update(owner=tasks.ownership(row), decisions=decisions, prior_runs=runs, unresolved_effects=effects,
                        wait=wait, blockers=blockers, answers_owed=answers, **task_inbox.revisions(db, row),
                        withheld_decisions=len(published_decisions(db, row)) - len(decisions),
                        next_action=wait["next_action"] if wait else
                        "Resolve the recorded blockers before starting work" if blockers else
                        "Review current inputs and approve a plan before starting new work")
        return response
