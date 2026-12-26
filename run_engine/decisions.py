"""Typed operator choices over one authorized run snapshot. Never grants access."""

from collections import defaultdict
from tool_catalog.checks import digest
from . import review


def groups(observations):
    """One edge per authorized job and typed question. Unrelated grants never merge."""
    index = {}
    for item in observations:
        if not item.get("visible"):
            continue
        key = item["scope"]
        if not all(
            key.get(name)
            for name in (
                "project",
                "run",
                "owner",
                "revision",
                "audience",
                "question",
                "action",
                "effect",
                "payer",
            )
        ):
            continue
        identity = digest(key)
        if identity not in index:
            index[identity] = dict(
                id=identity,
                action=key["action"],
                target=key["question"],
                jobs=set(),
                priority=item["priority"],
                ordinal=len(index),
            )
        index[identity]["jobs"].update(item["jobs"])
    result = sorted(index.values(), key=lambda entry: (entry["priority"], -len(entry["jobs"]), entry["ordinal"]))
    return [
        dict(id=item["id"], action=item["action"], target=item["target"], jobs=sorted(item["jobs"]))
        for item in result
    ]


def project(db, run, plan, state, revision, jobs, task, blocker, pending, successor):
    if pending or successor or not task or task["active_run"] != run:
        return []
    owner = task["current"]
    base = dict(
        project=plan["project"],
        run=run,
        owner=owner,
        revision=revision,
        audience="local-operator",
        payer=digest([run, "approved-routes"]),
    )
    waiting = [j for j, v in jobs.items() if v["state"] in ("pending", "blocked", "failed")]

    def question(action, target, affected, priority=2):
        return dict(
            scope=dict(base, question=target, action=action, effect=action),
            jobs=affected,
            visible=True,
            priority=priority,
        )

    if state == "interrupted":
        return groups([question("recover", run, list(jobs), 0)])
    if blocker:
        if task["state"] in ("retired", "stopped"):
            return []
        return groups([question("task", owner["id"], waiting, 1)])
    if state in ("approved", "paused"):
        return groups([question("start" if state == "approved" else "resume", run, waiting)])
    if state in ("completed", "satisfied") and "review" in plan:
        verdict = review.recorded_verdict(db, run)
        if not verdict:
            return groups([question("review", run, list(jobs))])
        if verdict["verdict"] == "changes-requested":
            return groups([question("returned", run, verdict["jobs"], 1)])
    if state not in ("blocked", "failed"):
        return []
    children = defaultdict(list)
    for spec in plan["jobs"]:
        for parent in spec["needs"]:
            children[parent].append(spec["id"])
    result = []
    for spec in plan["jobs"]:
        key = spec["id"]
        if jobs[key]["state"] not in ("blocked", "failed"):
            continue
        if jobs[key]["state"] == "blocked" and any(
            jobs[p]["state"] in ("blocked", "failed") for p in spec["needs"]
        ):
            continue
        affected, stack = set(), [key]
        while stack:
            node = stack.pop()
            if node not in affected and jobs[node]["state"] not in ("passed", "skipped", "cancelled"):
                affected.add(node)
                stack.extend(children[node])
        result.append(question("inspect", key, affected))
    return groups(result)
