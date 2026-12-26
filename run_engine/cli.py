"""CLI bindings for plan approval, execution, status and run controls."""

import json
import sys
from pathlib import Path

from team_builder import plan_drafts
from team_builder.app import read_document
from team_builder.store import Conflict
from tool_catalog.checks import digest
from . import journal, planner, recovery, registration, scheduler
from .limits import MAX_SLOTS


def configure(parser, command):
    if command == "plan":
        parser.add_argument("assignment", help="saved assignment ID")
        parser.add_argument("--task", help="bind the current task owner to this plan")
        parser.add_argument("--occurrence", help="the exact scheduled occurrence for the selected task")
        inputs = parser.add_mutually_exclusive_group()
        inputs.add_argument("--file", help="execution specification JSON or - for stdin (default: saved plan draft)")
        inputs.add_argument("--workflow", metavar="FILE", help="generate editable starter specification from workflow options JSON; no approval or save")
        parser.add_argument("--workspace", type=Path, help="existing workspace root containing the project")
        parser.add_argument("--workspace-slots", type=int,
                            help=f"initial limit shared by workspace projects (1–{MAX_SLOTS}, default: 2)")
        parser.add_argument("--project-slots", type=int,
                            help=f"initial limit shared by this project's runs (1–{MAX_SLOTS}, default: workspace limit)")
        actions = parser.add_mutually_exclusive_group()
        actions.add_argument("--approve", metavar="DIGEST", help="approve exactly this previewed plan revision")
        actions.add_argument("--prepare-job", metavar="JOB", help="preview or apply a specific local job grant")
        parser.add_argument("--apply-grant", metavar="DIGEST", help="apply an exact preparation preview")
        parser.add_argument("--grant", metavar="SELECTION", help="grant selection from the preparation preview")
        return
    parser.add_argument("id", help="approved plan digest")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--status", action="store_true", help="read the run, jobs, attempts and event history")
    actions.add_argument("--policy", action="store_true", help="inspect the approved bounded retry policy")
    actions.add_argument("--advance-policy", metavar="DIGEST", help="advance one eligible preapproved retry rule")
    actions.add_argument("--run-policy", metavar="DIGEST", help="advance eligible preapproved retry steps in the foreground until blocked or exhausted")
    actions.add_argument("--collective", action="store_true", help="inspect planned collective topology or scoped observer events")
    actions.add_argument("--observer-retry", metavar="SEAT", help="preview a scoped advisory observer retry proposal")
    actions.add_argument("--observer-cancel-slot", nargs=2, metavar=("SEAT", "JOB"),
                         help="preview cancellation of one observed active optional slot")
    parser.add_argument("--observer-approve", metavar="DIGEST", help="apply an exact observer-linked control proposal")
    actions.add_argument("--fresh-action", metavar="FILE", help="prepare an editable separately approved action specification")
    parser.add_argument("--reverse-ballot", action="store_true", help="reverse candidate presentation for --ballot-input")
    actions.add_argument("--ballot-input", action="append", metavar="RUN", help="prepare exact candidate metadata for separately approved report voters")
    actions.add_argument("--candidate-decision", metavar="FILE", help="preview a candidate preference policy JSON document")
    actions.add_argument("--decision-id", metavar="DIGEST", help="revalidate a saved candidate decision")
    parser.add_argument("--save-decision", metavar="DIGEST", help="save the exact candidate decision preview")
    actions.add_argument("--compare-candidate", action="append", metavar="RUN", help="compare approved candidate runs without applying them")
    actions.add_argument("--candidate-checkpoint", metavar="FILE", help="preview capture, prune or restore of an exact candidate checkpoint")
    actions.add_argument("--action-proposal", metavar="FILE", help="preview a typed action with kind and options")
    actions.add_argument("--candidate-history", action="store_true", help="inspect candidate checkpoint history")
    actions.add_argument("--candidate-fork", metavar="CHECKPOINT", help="preview or export a human-reviewed candidate Git bundle")
    actions.add_argument("--candidate-merge", metavar="FILE", help="preview a compatible combined candidate, without approval or export")
    parser.add_argument("--save-checkpoint", metavar="DIGEST", help="save the exact checkpoint preview")
    parser.add_argument("--fork-approve", metavar="DIGEST", help="export the exact reviewed bundle as binary stdout")
    parser.add_argument("--observer", metavar="SEAT", help="inspect a configured metadata observer with --collective")
    actions.add_argument("--progress-receipt", action="store_true", help="recheck evidence and report progress without exporting content")
    actions.add_argument("--foundation", action="store_true", help="inspect G07 identities and resource checkpoint")
    actions.add_argument("--context-map", metavar="JOB", help="inspect a report job's approved source and handoffs")
    actions.add_argument("--preservation-status", metavar="JOB", help="show settled metadata checkpoints and remaining budget")
    actions.add_argument("--verify-preservation", nargs=2, metavar=("JOB", "CHECKPOINT"), help="revalidate one scoped historical checkpoint")
    actions.add_argument("--retire-report", metavar="JOB", help="preview retirement of a settled ordinary report")
    parser.add_argument("--confirm-retirement", metavar="DIGEST", help="delete that exact report and retire run views")
    actions.add_argument("--memory", metavar="JOB", help="inspect or maintain scoped derived evidence views")
    actions.add_argument("--trace-retain", action="store_true", help="save one offline metadata page at --through")
    actions.add_argument("--trace-pages", action="store_true", help="list retained trace pages")
    actions.add_argument("--trace-load", metavar="PAGE", help="recheck and export one retained page")
    actions.add_argument("--trace-remove", metavar="PAGE", help="delete one retained page without changing run evidence")
    actions.add_argument("--trace-otlp", action="store_true", help="print one metadata-only OTLP JSON page offline")
    actions.add_argument("--trace", action="store_true", help="inspect a bounded local run trace")
    actions.add_argument("--pause", action="store_true", help="pause new work and allow dispatched attempts to settle")
    actions.add_argument("--resume", action="store_true", help="continue pending work from a paused run")
    actions.add_argument("--cancel", action="store_true", help="request cancellation of this run")
    actions.add_argument("--retry", metavar="JOB", help="retry a job and its dependent work")
    actions.add_argument("--withdraw", metavar="JOB", help="withdraw one unstarted optional quorum slot at the exact revision")
    actions.add_argument("--cancel-slot", metavar="JOB", help="request cancellation of one active optional quorum slot at the exact revision")
    actions.add_argument("--recover", action="store_true", help="reconcile an interrupted scheduler and its attempts")
    actions.add_argument("--patch", metavar="ATTEMPT", help="write the verified patch bytes from an attempt")
    parser.add_argument("--sha256", metavar="RECEIPT", help="exact patch receipt ID required with --patch")
    parser.add_argument("--after", type=int, default=0, help="return status or trace events after this cursor")
    parser.add_argument("--through", type=int, metavar="CURSOR", help="pin a trace to this historical cursor")
    parser.add_argument("--limit", type=int, help="maximum events in one trace page (default: 50, maximum: 100)")
    parser.add_argument("--timezone", metavar="ZONE", help="IANA timezone for the trace calendar day (default: UTC)")
    parser.add_argument("--utc-offset-minutes", type=int, help="calendar offset for runtimes without IANA timezone data")
    parser.add_argument("--query", help="bounded lexical query for --context-map")
    memory_actions = parser.add_mutually_exclusive_group()
    memory_actions.add_argument("--save-memory", metavar="VIEW_DIGEST", help="save evidence claims against an exact memory view")
    memory_actions.add_argument("--search-memory", metavar="DERIVED_DIGEST", help="find cited lines matching --query")
    memory_actions.add_argument("--load-memory", metavar="DERIVED_DIGEST", help="revalidate a saved evidence view")
    memory_actions.add_argument("--remove-memory", metavar="DERIVED_DIGEST", help="remove only a derived evidence view")
    memory_actions.add_argument("--list-memory", action="store_true", help="list metadata of saved scoped evidence views")
    memory_actions.add_argument("--redact-memory", nargs=2, metavar=("VIEW_DIGEST", "ARTIFACT"),
                                help="withhold one artifact from this job's operator views and delete derived views")
    parser.add_argument("--map-candidate", metavar="CHECKPOINT", help="inspect reviewed edit paths with --context-map EDIT_JOB")
    parser.add_argument("--memory-after", help="digest cursor for --list-memory")
    parser.add_argument("--memory-limit", type=int, help="page size for --list-memory (1-50)")
    parser.add_argument("--claims", help="JSON array file for --save-memory")
    parser.add_argument("--checkpoint", help="expected digest for context, memory or progress receipt")
    parser.add_argument("--revision", help="apply the control to this revision from current status")


def execute(args, project):
    if args.command == "run":
        if args.confirm_retirement is not None and args.retire_report is None:
            raise ValueError("--confirm-retirement requires --retire-report JOB")
        if args.reverse_ballot and args.ballot_input is None:
            raise ValueError("--reverse-ballot requires --ballot-input")
        if args.save_checkpoint is not None and args.candidate_checkpoint is None:
            raise ValueError("--save-checkpoint requires --candidate-checkpoint")
        if args.fork_approve is not None and args.candidate_fork is None:
            raise ValueError("--fork-approve requires --candidate-fork")
        if args.save_decision is not None and args.candidate_decision is None:
            raise ValueError("--save-decision requires --candidate-decision")
        if args.observer_approve is not None and args.observer_retry is None and args.observer_cancel_slot is None:
            raise ValueError("--observer-approve requires --observer-retry or --observer-cancel-slot")
        if args.observer is not None and not args.collective:
            raise ValueError("--observer requires --collective")
        if (args.query is not None or (args.checkpoint is not None and not args.progress_receipt)) and args.context_map is None and args.memory is None:
            raise ValueError("--query and --checkpoint require --context-map or --memory")
        if args.map_candidate is not None and (args.context_map is None or args.checkpoint is not None):
            raise ValueError("Use --map-candidate with --context-map EDIT_JOB and no --checkpoint")
        if args.memory is None and (args.list_memory or args.redact_memory is not None or any(x is not None for x in (args.save_memory, args.load_memory, args.remove_memory, args.search_memory, args.claims, args.memory_after, args.memory_limit))):
            raise ValueError("Memory controls require --memory JOB")
        if not args.list_memory and (args.memory_after is not None or args.memory_limit is not None):
            raise ValueError("Memory pagination requires --list-memory")
    if args.command == "plan":
        if args.workflow is not None:
            from . import workflows
            from team_builder.store import database, get_ticket
            if any(x is not None for x in (args.approve, args.prepare_job, args.apply_grant, args.grant, args.workspace, args.workspace_slots, args.project_slots, args.task, args.occurrence)):
                raise ValueError("Workflow generation is a read-only operation; save or import the returned spec separately")
            with database(project, read_only=True) as db:
                revision = get_ticket(db, args.assignment)["revision"]
            print(json.dumps(workflows.generate(project, args.assignment, revision, read_document(args.workflow)), indent=2))
            return 0
        if ((args.apply_grant is None) != (args.grant is None) or
                (args.apply_grant is not None and args.prepare_job is None)):
            raise ValueError("Use --prepare-job with both --apply-grant and --grant to apply a grant")
        saved = plan_drafts.spec_for_plan(project, args.assignment) if args.file is None else None
        draft_revision = saved["revision"] if saved else None
        spec = saved["spec"] if saved else read_document(args.file)
        plan = planner.make_plan(project, args.assignment, spec, workspace=args.workspace,
                                 workspace_slots=args.workspace_slots, project_slots=args.project_slots,
                                 allow_unready=True, task=args.task, occurrence=args.occurrence)
        if saved and plan["assignment"]["revision"] != saved["assignment_revision"]:
            raise Conflict("The assignment changed. Reload it before continuing.")
        key = digest(plan)
        if args.approve is not None:
            journal.save_approval(project, plan, args.approve, draft_revision=draft_revision)
        prepared = None
        if args.prepare_job is not None:
            from . import preparation

            prepared = preparation.prepare(project, plan, args.prepare_job, approval=args.apply_grant,
                                           selection=args.grant, draft_revision=draft_revision)
        result = dict(id=key, approved=args.approve is not None, draft_revision=draft_revision, plan=plan,
                      readiness=planner.readiness(plan, project),
                      workspace_registry=str(registration.registry_path()))
        from . import advice
        result["advice"] = advice.describe(project, plan, result["readiness"])
        if "task_memory" in plan and args.approve is None:
            from . import task_memory
            result["memory_notes"] = task_memory.preview(plan)
        if prepared is not None:
            result["preparation"] = prepared
    elif args.action_proposal is not None:
        from . import actions
        request = read_document(args.action_proposal, limit=256 * 1024)
        planner.known_fields(request, ("kind", "options"), (), "action proposal")
        print(json.dumps(actions.prepare(project, args.id, **request), indent=2))
        return 0
    elif args.retire_report is not None:
        from . import report_archive
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit,
                                                              args.timezone, args.utc_offset_minutes)):
            raise ValueError("Report retirement takes only a job and optional confirmation")
        result = report_archive.retire(project, args.id, args.retire_report, approval=args.confirm_retirement)
        print(json.dumps(result, indent=2))
        return 0
    elif args.candidate_checkpoint is not None or args.candidate_history or args.candidate_fork is not None or args.candidate_merge is not None:
        from . import candidate_lifecycle as lifecycle
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Candidate lifecycle uses its own exact revision controls")
        if args.candidate_history:
            result = lifecycle.history(project, args.id)
        elif args.candidate_fork is not None:
            if args.fork_approve is not None:
                sys.stdout.buffer.write(lifecycle.fork(project, args.id, args.candidate_fork, approval=args.fork_approve))
                return 0
            result = lifecycle.fork_preview(project, args.id, args.candidate_fork)
        elif args.candidate_merge is not None:
            document = read_document(args.candidate_merge, limit=256 * 1024)
            planner.known_fields(document, ("checkpoints",), ("recheck", "rollback_from", "recovery_decision"), "candidate merge or recheck request")
            pool = document["checkpoints"]
            rollback = document.get("rollback_from")
            if (rollback != args.id if rollback is not None else
                    not isinstance(pool, list) or not pool or not isinstance(pool[0], dict) or pool[0].get("run") != args.id):
                raise ValueError("The selected run must be the recovery origin or first checkpoint")
            result = lifecycle.merge_preview(project, pool, recheck=document.get("recheck", False), rollback_from=rollback,
                                           recovery_decision=document.get("recovery_decision"))
        else:
            document = read_document(args.candidate_checkpoint, limit=256 * 1024)
            planner.known_fields(document, ("action",), ("parent",), "candidate checkpoint request")
            if args.save_checkpoint is None:
                result = lifecycle.preview(project, args.id, document["action"], parent=document.get("parent"))
            else:
                result = lifecycle.save(project, args.id, document["action"], parent=document.get("parent"), approval=args.save_checkpoint)
        print(json.dumps(result, indent=2))
        return 0
    elif args.fresh_action is not None:
        from . import fresh_actions
        print(json.dumps(fresh_actions.propose(project, args.id, read_document(args.fresh_action)), indent=2))
        return 0
    elif args.ballot_input is not None:
        from . import ballots
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Ballot preparation does not take run controls or pagination")
        print(json.dumps(ballots.prepare(project, [args.id, *args.ballot_input], reverse=args.reverse_ballot), indent=2))
        return 0
    elif args.candidate_decision is not None or args.decision_id is not None:
        from . import selection
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Candidate decisions do not take run controls or trace pagination")
        if args.decision_id is not None:
            result = selection.load(project, args.id, args.decision_id)
        else:
            document = read_document(args.candidate_decision, limit=256 * 1024)
            planner.known_fields(document, ("alternatives", "policy"), ("parent",), "candidate decision request")
            if not isinstance(document["alternatives"], list):
                raise ValueError("Candidate alternatives must be a list")
            runs = [args.id, *document["alternatives"]]
            if args.save_decision is None:
                result = selection.preview(project, runs, document["policy"], parent=document.get("parent"))
            else:
                result = selection.save(project, runs, document["policy"], approval=args.save_decision, parent=document.get("parent"))
        print(json.dumps(result, indent=2))
        return 0
    elif args.policy or args.advance_policy is not None or args.run_policy is not None:
        from . import policy
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Policy controls use their own exact proposal digest")
        if args.run_policy is not None:
            result = policy.drive(project, args.id, args.run_policy)
            print(json.dumps(result, indent=2))
            return 0 if result["steps"] and all(step["outcome"] == "accepted" for step in result["steps"]) else 1
        result = policy.inspect(project, args.id) if args.policy else policy.advance(project, args.id, args.advance_policy)
        print(json.dumps(result, indent=2))
        return 0 if args.policy or result["control"]["outcome"] == "accepted" else 1
    elif args.observer_retry is not None or args.observer_cancel_slot is not None:
        from . import collective
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Observer control uses its exact proposal digest")
        if args.observer_cancel_slot is not None:
            observer, job = args.observer_cancel_slot
            result = (collective.cancel_proposal(project, args.id, observer, job) if args.observer_approve is None else
                      collective.cancel_observed(project, args.id, observer, job, args.observer_approve))
        elif args.observer_approve is None:
            result = collective.retry_proposal(project, args.id, args.observer_retry)
        else:
            result = collective.retry_observed(project, args.id, args.observer_retry, args.observer_approve)
        print(json.dumps(result, indent=2))
        return 0 if args.observer_approve is None or result["control"]["outcome"] == "accepted" else 1
    elif args.collective or args.compare_candidate is not None:
        from . import collective
        if any(value is not None for value in (args.sha256, args.revision, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Collective inspection does not take run controls")
        if args.compare_candidate is not None:
            if args.after or args.through is not None or args.limit is not None:
                raise ValueError("Candidate comparison does not take trace pagination")
            result = collective.compare(project, [args.id, *args.compare_candidate])
        else:
            result = collective.inspect(project, args.id, observer=args.observer, after=args.after,
                                        through=args.through, limit=args.limit if args.limit is not None else 50)
        print(json.dumps(result, indent=2))
        return 0
    elif args.preservation_status is not None or args.verify_preservation is not None:
        from . import memory
        if args.after or any(value is not None for value in (args.sha256, args.revision, args.through, args.limit,
                                                              args.timezone, args.utc_offset_minutes, args.query, args.checkpoint)):
            raise ValueError("Preservation inspection does not take run controls, filters or trace pagination")
        result = (memory.preservation_status(project, args.id, args.preservation_status) if args.preservation_status is not None
                  else memory.verify_preservation(project, args.id, *args.verify_preservation))
        print(json.dumps(result, indent=2))
        return 0
    elif args.memory is not None:
        from . import memory
        if any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)) or args.after:
            raise ValueError("Memory inspection does not take run controls or trace pagination")
        if (args.save_memory is None) != (args.claims is None):
            raise ValueError("Use --save-memory with --claims")
        if (args.list_memory or any(x is not None for x in (args.load_memory, args.remove_memory, args.redact_memory))) and (args.query is not None or args.checkpoint is not None):
            raise ValueError("Saved view controls use their own pinned checkpoint")
        if args.save_memory is not None:
            if args.checkpoint is not None:
                raise ValueError("Save memory uses the approved view digest")
            result = memory.save(project, args.id, args.memory, approval=args.save_memory,
                                 claims=read_document(args.claims, limit=256 * 1024), query=args.query)
        elif args.search_memory is not None:
            if args.query is None or args.checkpoint is not None:
                raise ValueError("Search the saved view with --query and no --checkpoint")
            result = memory.search(project, args.id, args.memory, args.search_memory, args.query)
        elif args.load_memory is not None:
            result = memory.load(project, args.id, args.memory, args.load_memory)
        elif args.redact_memory is not None:
            approval, artifact = args.redact_memory
            result = memory.redact(project, args.id, args.memory, approval=approval, artifact=artifact)
        elif args.remove_memory is not None:
            result = memory.remove(project, args.id, args.memory, args.remove_memory)
        elif args.list_memory:
            result = memory.catalog(project, args.id, args.memory, after=args.memory_after,
                                    limit=args.memory_limit if args.memory_limit is not None else 20)
        else:
            result = memory.inspect(project, args.id, args.memory, query=args.query, checkpoint=args.checkpoint)
        print(json.dumps(result, indent=2))
        return 0
    elif args.foundation or args.progress_receipt or args.context_map is not None:
        if any(value is not None for value in (args.sha256, args.revision, args.through, args.limit, args.timezone, args.utc_offset_minutes)) or args.after:
            raise ValueError("Foundation inspection does not take run controls or trace pagination")
        from . import foundation

        if args.progress_receipt:
            from . import review
            result = review.progress_receipt(project, args.id, expected=args.checkpoint)
        elif args.map_candidate is not None:
            from . import repository_map
            result = repository_map.reviewed_candidate(project, args.id, args.context_map, args.map_candidate,
                                                       query=args.query)
        else:
            result = foundation.read(project, args.id) if args.foundation else foundation.scoped(
                project, args.id, args.context_map, query=args.query, checkpoint=args.checkpoint)
        print(json.dumps(result, indent=2))
        return 0
    elif args.trace_retain or args.trace_pages or args.trace_load is not None or args.trace_remove is not None:
        from . import trace_archive
        if any(value is not None for value in (args.sha256, args.revision, args.timezone, args.utc_offset_minutes)):
            raise ValueError("Retained trace pages only use cursor bounds")
        if args.trace_retain:
            result = trace_archive.retain(project, args.id, args.through, after=args.after,
                                          limit=args.limit if args.limit is not None else 50)
        else:
            if args.after or args.through is not None or args.limit is not None:
                raise ValueError("Only --trace-retain takes page bounds")
            result = trace_archive.access(project, args.id, args.trace_load if args.trace_load is not None else args.trace_remove,
                                          remove=args.trace_remove is not None)
        print(json.dumps(result, indent=2))
        return 0
    elif args.trace or args.trace_otlp:
        if args.sha256 is not None or args.revision is not None:
            raise ValueError("--trace does not take --sha256 or --revision")
        from . import trace

        inspect = trace.otlp if args.trace_otlp else trace.read
        result = inspect(project, args.id, after=args.after, through=args.through,
                            limit=args.limit if args.limit is not None else 50,
                            timezone_name=args.timezone if args.timezone is not None else "UTC",
                            utc_offset_minutes=args.utc_offset_minutes)
        print(json.dumps(result, indent=2))
        return 0
    elif any(value is not None for value in (args.through, args.limit, args.timezone, args.utc_offset_minutes)):
        raise ValueError("--through, --limit, --timezone and --utc-offset-minutes need --trace")
    elif args.patch is not None:
        if not args.sha256 or args.after or args.revision is not None:
            raise ValueError("Exporting a patch requires an exact receipt ID with --sha256")
        from team_builder.runs import evidence

        raw = evidence(project, dict(id=args.id, kind="patch", attempt=args.patch, sha256=args.sha256), raw_patch=True)
        sys.stdout.buffer.write(raw)
        return 0
    elif args.sha256 is not None:
        raise ValueError("--sha256 requires --patch")
    elif args.after and (not args.status or args.after < 0):
        raise ValueError("--after needs --status and a nonnegative event cursor")
    elif args.status:
        if args.revision is not None:
            raise ValueError("--revision is used when starting or controlling a run")
        result = journal.status(project, args.id, after=args.after)
    else:
        action = next((action for action in recovery.ACTIONS if getattr(args, action.replace("-", "_"), False)), None)
        if action is None and args.revision is not None:
            action = "start"
        if action:
            result = recovery.control(project, args.id, action, revision=args.revision, job=args.retry or args.withdraw or args.cancel_slot)
        else:
            result = scheduler.execute(project, args.id, expected=args.revision)
    print(json.dumps(result, indent=2))
    if args.command == "run" and not args.status:
        if action and result["control"]["outcome"] != "accepted":
            return 1
        if action not in ("pause", "cancel", "recover", "withdraw", "cancel-slot"):
            return {"completed": 0, "satisfied": 0, "cancelled": 130}.get(result["state"], 1)
    return 0
