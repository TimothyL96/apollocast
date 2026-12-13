"""Read a small, exact structured result from an already reviewed report.

This is operator-side ingestion, never an execution or native tool grant.  The
canonical attempt remains in the existing journal; only explicit typed fields
are used.  Do not mistake a passing report or its author for independent truth.
"""
import json
import math
from contextlib import ExitStack

from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import journal, review

MAX_BYTES = 8192


def load_plan(project, run, job, db, workspace, *, managed=False):
    validate(HASH, run, "source run ID")
    validate(KEY, job, "source job ID")
    row = journal.get_run(db, project, workspace, run)
    plan = json.loads(row["plan"])
    selected = next((item for item in plan["jobs"] if item["id"] == job), None)
    if (selected is None or selected["kind"] != "harness" or
            any(key in selected for key in ("mcp", "acceptance", "observe_jobs", "adaptive_gate", "managed_reply", "fresh_action")) or
            ("delegation" in plan and not managed) or "delivery" in plan or "review" not in plan or
            job not in plan["review"]["authors"] or
            not any(job in criterion["evidence"] for criterion in plan["review"]["criteria"])):
        raise ValueError("Structured output requires an ordinary, independently reviewable report author, not a delegated or candidate run")
    if "delegation" in plan:
        from . import contracts
        root, parent, depth = contracts.managed_root(db, run, plan)
        usage = contracts.managed_children(db, root, parent)
        if (usage is None or depth >= parent["work_contract"].get("managed_child_max_depth", 1) or
                not any(item["run"] == run for item in usage["children"])):
            raise ValueError("Delegated source needs a verified root allowance and remaining depth")
    return row, plan, selected


def strict_object(raw, *, max_bytes=MAX_BYTES):
    if not 0 < len(raw) <= max_bytes:
        raise ValueError("Structured report exceeds its bounded size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate structured report field")
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError("Unsupported structured report constant")

    def finite_float(value):
        result = float(value)
        if not math.isfinite(result):
            return invalid_constant(value)
        return result

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_constant, parse_float=finite_float)
    except (UnicodeError, RecursionError, ValueError) as error:
        raise ValueError("Expected a bounded, strict JSON report") from error
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON report object")
    return value


def read(project, run, job, *, workspace=None, db=None, project_db=None, managed=False):
    """Verify the exact current approved handoff using existing transaction(s).

    A caller already holding the journal/project locks can supply their handles
    to avoid lock inversion or a second snapshot during admission.
    """
    if workspace is None:
        workspace = journal.location(project)
    with ExitStack() as stack:
        if db is None:
            db = stack.enter_context(journal.connection(workspace))
            db.execute("BEGIN")
        if project_db is None:
            project_db = stack.enter_context(database(project, read_only=True))
            project_db.execute("BEGIN")
        row, plan, selected = load_plan(project, run, job, db, workspace, managed=managed)
        report = review.build_handoff(project, db, project_db, run, row)
        handoff, verdict = report["handoff"], report["verdict"]
        if (handoff["issues"] or report.get("superseded_by") or verdict is None or
                verdict["verdict"] != "approved" or verdict["handoff"] != report["handoff_id"]):
            raise ValueError("Structured output requires the current human-approved report")
        observed = handoff["jobs"][job]
        evidence = observed["observation"] or {}
        if observed["state"] != "passed" or "report" not in evidence or "mcp" in evidence:
            raise ValueError("Structured output requires a current passing ordinary report")
        if evidence["report"]["bytes"] > MAX_BYTES:
            raise ValueError("Structured report exceeds its bounded size")
        raw = review.candidate_report_bytes(project, run, observed["attempt"], evidence["report"])
        result = strict_object(raw)
        proof = dict(run=run, job=job, seat=selected["seat"], attempt=observed["attempt"],
                     handoff=report["handoff_id"], report_sha256=evidence["report"]["sha256"],
                     input_sha256=digest(selected), output_sha256=digest(result))
        return plan, selected, result, proof
