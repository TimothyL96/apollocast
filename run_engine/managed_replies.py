"""Fresh managed continuation over one exact reviewed delegated reply.

Only the original requester/recipient can consume a managed reply.  By default
it carries references; an optional lexical selection must have its own saved
operator release.  No native session, bearer token or raw report is restored.
"""
import json
from contextlib import ExitStack
from pathlib import Path

from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import delegation, evidence_exchange, journal, managed_requests, retrieval, review


def request(value):
    if not isinstance(value, dict) or set(value) - {"proposal", "query"} or "proposal" not in value:
        raise ValueError("Select an exact managed proposal and optional released query")
    validate(HASH, value["proposal"], "managed reply proposal")
    if "query" in value:
        validate(HASH, value["query"], "managed reply query")
    return dict(value)


def snapshot(project, workspace, assignment, commit, seat, requested, *, db=None, project_db=None):
    selected = request(requested)
    with ExitStack() as stack:
        if db is None:
            db = stack.enter_context(journal.connection(workspace))
            db.execute("BEGIN")
        if project_db is None:
            project_db = stack.enter_context(database(project, read_only=True))
            project_db.execute("BEGIN")
        grant, revoked, proposal = delegation.load_proposal(project_db, selected["proposal"])
        # This is an operator-approved *new* activation, not a bearer lookup.
        # After child admission the exact child plan is the immutable draft
        # proof; replacing the editor's single mutable draft need not destroy
        # that reviewed evidence. Existing MCP access still requires its live draft.
        delegation.require_live(grant, revoked, project)
        if ("managed_source" not in grant or grant["workspace"] != str(workspace) or
                grant["requester"] != seat or grant["recipient"] != seat or
                grant["assignment"] != assignment["id"] or grant["assignment_revision"] != assignment["revision"] or
                grant["commit"] != commit or not grant["graph_route"].get("result") or
                digest(assignment["team"].get("architecture")) != grant["graph_route"]["architecture_sha256"]):
            raise ValueError("Managed reply is outside the original requester, assignment or authorized return channel")
        managed_requests.require_origin(project, grant, proposal, db=db, project_db=project_db)
        admitted = db.execute("SELECT run FROM delegation_admissions WHERE proposal=?", (proposal["id"],)).fetchone() if journal.exists_table(db, "delegation_admissions") else None
        if admitted is None:
            raise ValueError("Managed reply awaits an approved child run")
        run = admitted[0]
        row = journal.get_run(db, project, workspace, run)
        child_plan = json.loads(row["plan"])
        if (child_plan.get("delegation") != proposal or
                digest({key: value for key, value in child_plan.items() if key != "delegation"}) != grant["plan_sha256"]):
            raise ValueError("Managed reply child admission changed")
        report = review.build_handoff(project, db, project_db, run, row)
        handoff, verdict = report["handoff"], report["verdict"]
        if (report.get("superseded_by") or handoff["issues"] or not verdict or verdict["verdict"] != "approved" or
                verdict["handoff"] != report["handoff_id"]):
            raise ValueError("Managed reply awaits the current human-reviewed result")
        job = handoff["jobs"][grant["job"]]
        evidence = job["observation"] or {}
        if job["state"] != "passed":
            raise ValueError("Managed reply requires a currently passing child job")
        refs = dict(attempt=job["attempt"])
        for field, key in (("receipt", "id"), ("report", "sha256")):
            if field in evidence:
                refs[field] = evidence[field][key]
        if len(refs) == 1:
            raise ValueError("Managed reply has no verified result reference")
        result = dict(version=1, request=selected, proposal=proposal["id"], correlation=proposal["correlation"],
                      requester=seat, target=grant["target"], source=proposal["origin"],
                      route=grant["graph_route"], run=run, handoff=report["handoff_id"],
                      evidence_revision=handoff["evidence_revision"], job=grant["job"], references=refs,
                      criteria=[dict(id=item["id"], state=item["state"]) for item in handoff["criteria"]],
                      coverage="reviewed-references-only", lifecycle="fresh-activation-not-native-resume")
        if "query" in selected:
            doc, actual, _, _ = evidence_exchange.require_request(project_db, selected["query"], grant["id"])
            if actual != grant or doc["proposal"] != proposal["id"] or "report" not in evidence:
                raise ValueError("Managed reply query is outside the reviewed report")
            raw = review.candidate_report_bytes(project, run, job["attempt"], evidence["report"])
            excerpt = retrieval.select(raw.decode("utf-8"), doc["query"], retrieval.MAX_PER_ARTIFACT)
            expected = evidence_exchange.release_document(selected["query"], doc,
                dict(run=run, handoff=report["handoff_id"], attempt=job["attempt"],
                     report_sha256=evidence["report"]["sha256"], selection=excerpt))
            released = project_db.execute(f"SELECT document FROM {evidence_exchange.RELEASES} WHERE query_id=?",
                                          (selected["query"],)).fetchone()
            if released is None or json.loads(released[0]) != expected:
                raise ValueError("Managed reply evidence selection is not released or has changed")
            result.update(coverage="reviewed-references-and-exact-redacted-release", release=digest(expected), selection=excerpt)
        return result


def require_job(seat, job):
    if (job["kind"] != "harness" or seat.get("effective", {}).get("harness") != "codex" or
            set(seat["effective_context"]["inputs"]) - {"role_instructions"} or job.get("paths") or
            job.get("files") or job["needs"] or job.get("disclose") or
            any(key in job for key in ("mcp", "acceptance", "guidance", "observe_jobs", "retrieval_query", "restart_context", "fresh_action"))):
        raise ValueError("Managed reply requires the isolated ordinary report route, no source/dependencies/tools and a fresh activation")


def require_plan(plan):
    jobs = [job for job in plan["jobs"] if "managed_reply" in job]
    if not jobs:
        return
    contract = plan.get("work_contract", {})
    if (len(plan["jobs"]) != 1 or "review" not in plan or "delegation" in plan or "amendment" in plan or
            contract.get("participation") != "exact" or contract.get("max_activations") != 1 or
            contract.get("max_attempts_per_job") != 1 or "retry_policy" in plan or
            "architecture" not in plan["assignment"]["team"]):
        raise ValueError("Managed reply needs one separately approved report, review and exact single-activation contract")
    seat = next(item for item in plan["assignment"]["team"]["nodes"] if item["id"] == jobs[0]["seat"])
    require_job(seat, jobs[0])
    request(jobs[0]["managed_reply"]["request"])


def require_current(project, plan, *, db=None, project_db=None):
    require_plan(plan)
    for job in plan["jobs"]:
        if "managed_reply" in job:
            value = snapshot(project, Path(plan["workspace"]), plan["assignment"], plan["commit"], job["seat"],
                             job["managed_reply"]["request"], db=db, project_db=project_db)
            if job["managed_reply"] != value:
                raise ValueError("Frozen managed reply changed; preview and approve again")
