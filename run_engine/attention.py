"""Read-only project decisions. A list entry is a navigation target, never a grant."""

import json

from tool_catalog.checks import digest
from . import decisions, journal, review, task_continuity, task_routing, task_schedule, tasks


def page(project, *, after=0, limit=30):
    tasks.page(after, limit)
    configured = tasks.scope(project)
    if not configured:
        return dict(items=[], next_after=None)
    workspace, key = configured
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        if not journal.exists_table(db, "tasks"):
            return dict(items=[], next_after=None)
        recovery_due = ("e.state='interrupted' OR EXISTS (SELECT 1 FROM task_actions a0 "
                        "WHERE a0.run=t.active_run AND a0.phase='uncertain' AND a0.effect='external')")
        checks = [
            recovery_due,
            "a.state!='active' OR t.state='paused' OR e.state IN ('failed','blocked')",
        ]
        if journal.exists_table(db, "continuity_waits"):
            checks.append("EXISTS (SELECT 1 FROM continuity_waits w WHERE w.project=t.project AND w.task=t.id)")
        if journal.exists_table(db, "task_schedules"):
            checks.append("EXISTS (SELECT 1 FROM task_schedules s JOIN task_occurrences o ON o.schedule=s.id "
                          "AND o.version=s.version WHERE s.project=t.project AND s.task=t.id AND s.state='enabled' "
                          "AND o.state IN ('held','approval-needed','missed','calendar-skip'))")
        if journal.exists_table(db, "task_review_runs"):
            checks.append("e.state IN ('completed','satisfied') AND EXISTS "
                          "(SELECT 1 FROM task_review_runs rv WHERE rv.run=t.active_run)")
        if journal.exists_table(db, "inbox_items"):
            checks.append("EXISTS (SELECT 1 FROM inbox_items m WHERE m.project=t.project AND m.task=t.id "
                          "AND m.state IN ('waiting','claimed','included'))")
        checks.append("e.state IN ('approved','paused')")
        priority = "CASE " + " ".join(f"WHEN {predicate} THEN {i}" for i, predicate in enumerate(checks)) + " END"
        rows = db.execute(
            "SELECT t.*,a.alias,a.state AS agent_state,e.state AS run_state," + priority + " AS urgency "
            "FROM tasks t JOIN agents a ON t.project=a.project AND t.agent_id=a.id "
            "LEFT JOIN execution e ON e.id=t.active_run AND e.project=t.project "
            f"WHERE t.project=? AND t.state!='retired' AND (t.state!='stopped' OR {recovery_due}) "
            "AND urgency IS NOT NULL "
            "ORDER BY urgency,t.rowid DESC LIMIT ? OFFSET ?", (key, limit + 1, after)
        ).fetchall()
        items = [item for row in rows[:limit] if (item := describe(db, row)) is not None]
        return dict(items=items, next_after=after+limit if len(rows)>limit else None)


def describe(db, row):
    run, state = row["active_run"], row["run_state"]
    result = dict(task=row["id"], title=row["title"], owner=row["alias"], agent=row["agent_id"],
                  run=run, revision=row["revision"], run_state=state)
    if run:
        doc = db.execute("SELECT plan FROM execution WHERE id=? AND project=?", (run, row["project"])).fetchone()
        if not doc or digest(plan := json.loads(doc[0])) != run:
            return dict(result, run=None, action="task", reason="The approved run needs inspection")
        result.update(assignment=plan["assignment"]["id"], assignment_revision=plan["assignment"]["revision"])
    if state == "interrupted":
        return dict(result, action="recover", reason="Reconcile interrupted work")
    if run and db.execute("SELECT 1 FROM task_actions WHERE run=? AND phase='uncertain' AND effect='external'",
                          (run,)).fetchone():
        return dict(result, action="reconcile", reason="Check an unconfirmed action before retrying")
    if row["agent_state"] != "active" or row["state"] == "paused":
        reason = "The task is paused" if row["state"] == "paused" else "The owner is " + row["agent_state"]
        return dict(result, action="task", reason=reason)
    wait = task_continuity.wait_problem(db, row)
    if wait:
        return dict(result, action="wait", reason=wait)
    if state in ("failed", "blocked"):
        jobs = {job["id"]: dict(state=job["state"]) for job in db.execute(
            "SELECT id,state FROM jobs WHERE run=?", (run,))}
        if set(jobs) == {j["id"] for j in plan["jobs"]}:
            groups = decisions.project(db, run, plan, state, journal.revision(db, run), jobs,
                                       tasks.run_view(db, run), None, None, None)
            if groups:
                first = groups[0]
                count = len(first["jobs"])
                reason = first["target"] + " " + jobs[first["target"]]["state"]
                if count > 1:
                    reason += f" · {count} jobs affected"
                if len(groups) > 1:
                    reason += f" · {len(groups) - 1} more to inspect"
                return dict(result, action="inspect", reason=reason, decision=first["id"])
        return dict(result, action="inspect", reason="Run " + state)
    if state in ("completed", "satisfied") and "review" in plan:
        decision = review.recorded_verdict(db, run)
        if not decision:
            return dict(result, action="review", reason="Independent review due")
        if decision["verdict"] == "changes-requested":
            return dict(result, action="review", reason="Changes requested")
    rule = task_schedule.existing(db, row)
    if rule and rule["state"] == "enabled":
        item = db.execute("SELECT * FROM task_occurrences WHERE schedule=? AND version=? AND "
                          "state IN ('held','approval-needed','missed','calendar-skip') "
                          "ORDER BY CASE state WHEN 'held' THEN 1 WHEN 'approval-needed' THEN 2 ELSE 3 END,due DESC LIMIT 1",
                          (rule["id"], rule["version"])).fetchone()
        if item:
            event = json.loads(item["document"])
            pending = item["state"] == "approval-needed"
            problem = task_schedule.current_problem(db, row, rule, item) if pending else None
            reason = problem or task_schedule.occurrence_blocker(item, event) or item["state"].replace("-", " ")
            return dict(result, action="occurrence" if pending and not problem else "schedule",
                        reason=event["local_due"] + " · " + reason, occurrence=item["id"])
    owed = len(task_routing.owed_answers(db, row))
    if owed:
        return dict(result, action="inbox", reason=f"{owed} unanswered")
    if journal.exists_table(db, "inbox_items") and db.execute(
            "SELECT 1 FROM inbox_items WHERE project=? AND task=? AND state IN ('waiting','claimed','included') LIMIT 1",
            (row["project"], row["id"])).fetchone():
        return dict(result, action="inbox", reason="Review pending messages")
    if state in ("approved", "paused"):
        return dict(result, action="inspect", reason="Run " + state)
