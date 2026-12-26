"""Pin declared execution modes and audit evidence without granting any work."""

import json
from collections import Counter

from tool_catalog.checks import digest
from . import journal, tasks


MODES = ("single-agent", "selective-delegation", "parallel-independent", "competing-solutions")


def design(variants, kind):
    declared = [item.get("mode") for item in variants]
    if any(value is not None for value in declared) and (kind != "multi-arm" or tuple(declared) != MODES):
        raise ValueError("An execution-mode comparison needs the solo baseline followed by delegation, parallel and competition")


def retained_choice(path, item, decision):
    """Bind a saved preference to all competing attempts, including rejected alternatives."""
    from . import research_candidates as candidates, selection
    saved = selection.load(path, item["run"], decision)
    if not saved["current"] or saved["comparison"]["evaluator"] != item["evaluator_pin"]["protected_sha256"]:
        raise ValueError("The retained choice or protected evaluator changed")
    members = []
    for run in saved["runs"]:
        pin = candidates.pin(path, run, candidates.EVALUATOR)
        if pin["revision"] != item["revision"] or pin["evaluator_pin"] != item["evaluator_pin"]:
            raise ValueError("A competing run has a different base or evaluator")
        members.append(dict(run=run, cap=pin["work_contract"]["max_activations"],
                            policy=digest([pin["job_spec_sha256"], pin["work_contract"], pin["runtime"]])))
    return dict(decision=decision, members=members, selected=saved["outcome"]["selected_runs"],
                scope="retained-preference-only", method=saved["outcome"]["request"]["method"])


def choice_outcome(path, item, anchor):
    """Keep the chosen result separate from the best observed check and from delivery."""
    from . import research_candidates as candidates
    pin = item["choice"]
    reports = [anchor]
    for member in pin["members"][1:]:
        ref = candidates.pin(path, member["run"], candidates.EVALUATOR)
        reports.append(candidates.observation(path, dict(ref, repeat=item["repeat"], variant=item["variant"])))
    if retained_choice(path, item, pin["decision"]) != pin:
        raise ValueError("The retained candidate choice changed during inspection")
    chosen = [report for report in reports if report["run"] in pin["selected"]]
    states = {report["task_outcome"] for report in chosen}
    selected = next(iter(states)) if len(states) == 1 else "unknown"
    outcomes = {report["task_outcome"] for report in reports}
    best = "pass" if "pass" in outcomes else "fail" if outcomes == {"fail"} else "unknown"
    complete = all(r["coverage"] == "complete" and not r["outstanding"] and
                   r["state"] in ("completed", "failed", "blocked", "satisfied", "cancelled") for r in reports)
    mechanism = {r["mechanism_outcome"] for r in reports}
    return dict(decision=pin["decision"], selected=selected, best_observed=best, abstained=not chosen,
                pool_size=len(reports), claims=sum(r["claimed"] for r in reports) if complete else None,
                mechanism="fail" if "fail" in mechanism else "pass" if complete and mechanism == {"pass"} else "unknown",
                members=[dict(run=r["run"], revision=r["run_revision"], selected=r in chosen,
                              task=r["task_outcome"], mechanism=r["mechanism_outcome"]) for r in reports],
                authority="saved-preference-only", elapsed_ms=None, spend=None)


def choice_row(path, item, anchor, measure):
    # No anchor-only costs, verifier decisions or candidate tree may stand in for a pool.
    result = choice_outcome(path, item, anchor)
    covered = result["claims"] is not None
    row = dict(run=item["run"], repeat=item["repeat"], variant=item["variant"], choice_result=result,
               state="completed" if covered else "unknown", claimed=result["claims"],
               coverage="complete" if covered else "unknown", outstanding=0 if covered else None,
               run_revision=anchor["run_revision"], task_outcome=result["selected"],
               mechanism_outcome=result["mechanism"], claim_duration_ms=None,
               usage=dict(tokens=dict(coverage="unknown"), cost=dict(coverage="unknown")),
               failure_class="abstained" if result["abstained"] else
               "none" if result["selected"] == result["mechanism"] == "pass" else "see-candidate-outcomes")
    if measure:
        row["mechanism_observation"] = dict(mode="competing-solutions", selection_events=1,
            assessment="recorded-abstention" if result["abstained"] else "retained-preference",
            attempts=result["claims"], dependency_handoffs=None, included_input_versions=None,
            causal_attribution="unestablished")
    return row


def plan_evidence(path, reference, intended):
    workspace = journal.location(path)
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        plan = json.loads(journal.get_run(db, path, workspace, reference["run"])["plan"])
        link = tasks.linked(db, reference["run"])
        owner = json.loads(link["pin"])["agent"] if link is not None else None
    team = {seat["id"]: seat["effective"] for seat in plan["assignment"]["team"]["nodes"]}
    cases = [job for job in plan["jobs"] if job["id"] != reference["evaluator"] and
             not job.get("candidate") and "acceptance" not in job]
    if not cases and reference["route"] == "local-catalog":
        cases = list(plan["jobs"])
    workers = {job["seat"] for job in cases}
    nodes = {job["id"]: job for job in cases}
    cross = [(need, job["id"]) for job in cases for need in job["needs"]
             if need in nodes and nodes[need]["seat"] != job["seat"]]
    owner_consumes = [edge for edge in cross if nodes[edge[1]]["seat"] == owner]
    if intended == "single-agent" and (len(workers) != 1 or owner not in workers):
        raise ValueError("The single-agent baseline needs one working owner and no worker-to-worker handoff")
    if intended == "selective-delegation" and (len(workers) < 2 or not owner_consumes):
        raise ValueError("Selective delegation needs a helper result feeding the owning worker")
    if (intended in ("parallel-independent", "competing-solutions") and len(workers) < 2
            and not (intended == "competing-solutions" and reference.get("choice"))):
        raise ValueError("Independent and competing arms need at least two distinct workers")
    if intended == "parallel-independent" and cross:
        raise ValueError("Parallel-independent work cannot depend on another production worker's output")
    if intended == "parallel-independent":
        scopes = [(job["seat"], candidate) for job in cases
                  for candidate in (*job.get("write_paths", ()), *job.get("new_paths", ()))]
        for index, (seat, left) in enumerate(scopes):
            if any(other != seat and (right == left or right.startswith(left + "/") or left.startswith(right + "/"))
                   for other, right in scopes[index + 1:]):
                raise ValueError("Parallel-independent edit workers must have non-overlapping approved write paths")
    return dict(mode=intended, owner_settings_sha256=digest(team.get(owner, {})), worker_count=len(workers),
                stage_edges=len(cross), owner_handoffs=len(owner_consumes),
                control="deterministic-structure-fixture" if reference["route"] == "local-catalog" else
                        "retained-protected-engineering", planned_graph_sha256=digest(cases),
                concurrency_precondition=min(plan["run_slots"], plan["project_slots"], plan["workspace_slots"]),
                selection_authority="requires-retained-choice-evidence" if intended == "competing-solutions" else
                                    "not-required")


def check_matching(cells):
    grouped = {}
    for item in cells:
        key = (item["task"], item["repeat"])
        grouped.setdefault(key, set()).add(item["mode_evidence"]["owner_settings_sha256"])
    if any(len(values) != 1 for values in grouped.values()):
        raise ValueError("The primary owner settings must match the solo baseline in every task block")


def observation(path, cell, row):
    """Report recorded mechanism exposure independently from evaluator outcomes."""
    workspace = journal.location(path)
    run = cell["run"]
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        record = journal.get_run(db, path, workspace, run)
        plan = json.loads(record["plan"])
        if journal.revision(db, run) != row["run_revision"]:
            raise ValueError("The experimental mechanism evidence changed during inspection")
        known = (row["coverage"] == "complete" and row["outstanding"] == 0 and
                 row["state"] in ("completed", "failed", "blocked", "cancelled", "satisfied"))
        events = list(journal.matching_events(db, run))
        counts = Counter(event["kind"] for event in events)
        pairs = [event["id"] for event in events if event["kind"] == "dependency-handoff"]
        input_messages = plan.get("task_inputs", {}).get("messages", ())
        expected = {(message["id"], message["version"]) for message in input_messages}
        included = set()
        if expected and journal.exists_table(db, "inbox_delivery_items"):
            for row_ in db.execute("SELECT i.message,i.version FROM inbox_delivery_items i "
                                   "JOIN inbox_deliveries d ON i.delivery=d.id JOIN attempts a ON a.id=d.attempt "
                                   "WHERE a.run=? AND d.state='included'", (run,)):
                included.add(tuple(row_))
        seats = {job["id"]: job["seat"] for job in plan["jobs"] if job["id"] != cell["evaluator"]
                 and not job.get("candidate") and not job.get("acceptance")}
        active = {}
        overlap = False
        for event in events:
            attempt = event["attempt"]
            if event["kind"] == "attempt-started" and event["job"] in seats:
                seat = seats[event["job"]]
                overlap = overlap or any(owner != seat for owner in active.values())
                active[attempt] = seat
            elif event["kind"] in ("attempt-passed", "attempt-failed", "attempt-blocked", "attempt-interrupted",
                                   "attempt-deferred", "attempt-cancelled", "attempt-lease-unconfirmed"):
                active.pop(attempt, None)
    intended = cell.get("mode_evidence")
    mode = intended["mode"] if intended is not None else None
    assessment = "unknown"
    if known and row["mechanism_outcome"] == "pass":
        if mode == "single-agent":
            assessment = "single-owner-participation-recorded"
        elif mode == "selective-delegation" and pairs:
            assessment = "handoff-recorded"
        elif mode == "parallel-independent":
            assessment = "distinct-worker-claim-overlap" if overlap else "independent-plan; overlap-unverified"
    return dict(mode=mode, assessment=assessment, dependency_handoffs=len(pairs) if known else None,
                selection_events=None, attempts=counts["attempt-started"] if known else None,
                distinct_worker_claim_overlap=overlap if known else None,
                approved_input_versions=len(expected),
                included_input_versions=len(expected & included) if known else None,
                coverage="journal-verified" if known else "unknown",
                causal_attribution="unestablished", reviewer_minutes=None, monetary_cost=None)
