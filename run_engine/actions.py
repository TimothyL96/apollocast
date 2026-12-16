"""Typed, read-only action proposals. Execution remains with the owning admission path."""

import json

from tool_catalog.checks import KEY, digest, validate
from . import candidate_lifecycle as candidates
from . import contracts, fresh_actions, journal, planner, recovery, scheduler

REPORTS = {"investigate": "investigate", "retrieve": "investigate", "replicate": "replicate",
           "reassign": "reassign-settled", "escalate": "escalate-fresh"}
CONTROLS = {"continue": "resume", "restart": "retry", "stop": "cancel"}


def control(project, db, row, run, plan, action, options):
    planner.known_fields(options, ("job",) if action == "retry" else (), (), "control proposal")
    if action == "cancel":
        if row["state"] not in ("approved", "running", "paused", "pausing"):
            raise ValueError("This run cannot be stopped")
    elif row["state"] not in recovery.DISPATCH[action] or row["owner"] is not None:
        raise ValueError("Wait for an eligible settled run")
    result = dict(action=action, **options)
    if action == "retry":
        validate(KEY, options["job"], "restart job")
        outcome, reason, details = recovery.retry_plan(db, run, plan, options["job"], project=project)
        if outcome != "accepted":
            raise ValueError(reason)
        result["requeued"] = details["requeued"]
        result["structured"] = "structured_restart" in details
    return result


def prepare(project, run, kind, options):
    """Return the exact operation to review. A proposal digest never grants execution."""
    if not isinstance(kind, str) or not isinstance(options, dict):
        raise ValueError("Choose an action and its options")
    with candidates.read_scope(project, run) as (db, project_db, row, _):
        plan = json.loads(row["plan"])
        contracts.require(plan)
        revision = journal.revision(db, run)
        reserve = contracts.reservation(plan, contracts.counts(db, run))
        if kind in CONTROLS:
            if journal.superseded_by(db, run):
                raise ValueError("The run has been superseded")
            if kind != "stop":
                if journal.dispatch_intent(db, run, row["state"], revision):
                    raise ValueError(journal.PENDING_DISPATCH)
                scheduler.current_inputs(project, plan, project_db, workspace_db=db)
                window = contracts.claim_window(db, run, plan)
                if window and not window["open"]:
                    raise ValueError("Claim deadline reached")
            preview = control(project, db, row, run, plan, CONTROLS[kind], options)
            route = "control"
        elif kind in REPORTS:
            planner.known_fields(options, ("job", "target"), ("instruction", "paths", "query"), "report action")
            if kind == "retrieve" and not options.get("query"):
                raise ValueError("Retrieval requires an approved query")
            preview = fresh_actions.propose(project, run, dict(options, kind=REPORTS[kind]))
            route = "plan"
        elif kind in ("prune", "restore", "capture"):
            planner.known_fields(options, (), ("parent",), "checkpoint")
            preview = candidates.preview(project, run, kind, **options)
            route = "candidate-checkpoint"
        elif kind in ("fork", "promote"):
            planner.known_fields(options, ("checkpoint",), (), "reviewed candidate")
            preview = candidates.fork_preview(project, run, options["checkpoint"])
            if kind == "promote":
                preview = dict(checkpoint=preview["checkpoint"], handoff=preview["snapshot"]["handoff"],
                               candidate=preview["snapshot"]["candidate"], checks=preview["checks"])
            route = "candidate-fork" if kind == "fork" else "export-patch"
        elif kind in ("verify", "merge"):
            planner.known_fields(options, ("checkpoints",), (), "candidate pool")
            pool = options["checkpoints"]
            if (not isinstance(pool, list) or not pool or not isinstance(pool[0], dict)
                    or pool[0].get("run") != run or (kind == "verify") != (len(pool) == 1)):
                raise ValueError("Choose this run first and the correct number of checkpoints")
            preview = candidates.merge_preview(project, pool, recheck=kind == "verify")
            route = "plan"
        elif kind == "rollback":
            planner.known_fields(options, (), (), "retained rollback")
            preview = candidates.rollback_preview(project, run)
            route = "plan"
        elif kind == "delegate":
            from . import managed_requests
            planner.known_fields(options, ("grant",), (), "managed child")
            preview = managed_requests.operator(project, run, options["grant"], child=True)
            route = "managed-child"
        elif kind == "disclose":
            from . import evidence_exchange
            planner.known_fields(options, ("query",), (), "evidence release")
            preview = evidence_exchange.preview(project, options["query"])
            if preview["release"]["run"] != run:
                raise ValueError("Evidence is outside the selected run")
            route = "delegation-evidence-release"
        else:
            raise ValueError("Unsupported action proposal")
    with journal.connection(journal.location(project)) as db:
        if revision != journal.revision(db, run):
            raise ValueError("Run changed while preparing the proposal")
    doc = dict(run=run, revision=revision, kind=kind, route=route, reserve=reserve, preview=preview,
               authority="preview-only", requires_new_plan=route == "plan")
    return dict(id=digest(doc), **doc)
