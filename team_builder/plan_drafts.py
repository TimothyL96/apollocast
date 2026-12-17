"""Assignment-scoped execution specifications before plan approval."""

import json

from run_engine.limits import MAX_JOBS, MAX_PLAN_SPEC_BYTES
from tool_catalog.checks import KEY, validate
from .store import Conflict, Missing, database


def assignment_revision(db, assignment):
    validate(KEY, assignment, "assignment ID")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone():
        row = db.execute("SELECT revision FROM tickets WHERE id=?", (assignment,)).fetchone()
        if row:
            return row[0]
    raise Missing("Unknown assignment")


def stored_draft(db, assignment):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_drafts'").fetchone():
        return None
    row = db.execute("SELECT revision,assignment_revision,spec FROM plan_drafts WHERE assignment=?",
                     (assignment,)).fetchone()
    if row:
        return dict(revision=row[0], assignment_revision=row[1], spec=json.loads(row[2]))
    return None


def draft_view(project, assignment):
    with database(project, read_only=True) as db, db:
        db.execute("BEGIN")
        current = assignment_revision(db, assignment)
        return dict(assignment=assignment, assignment_revision=current, draft=stored_draft(db, assignment))


def spec_for_plan(project, assignment, expected_draft=None):
    view = draft_view(project, assignment)
    saved = view["draft"]
    if saved is None:
        raise Missing("Save a plan draft in Crew Portrait or provide an execution specification.")
    if expected_draft is not None and saved["revision"] != expected_draft:
        raise Conflict("The plan draft changed. Reload it before continuing.")
    if saved["assignment_revision"] != view["assignment_revision"]:
        raise Conflict("Review and save the plan draft against the current assignment revision.")
    return saved


def save(project, assignment, expected_assignment, expected_draft, spec):
    if type(expected_assignment) is not int or expected_assignment < 1:
        raise ValueError("Expected a saved assignment revision")
    if type(expected_draft) is not int or expected_draft < 0:
        raise ValueError("Expected a plan draft revision")
    if (not isinstance(spec, dict) or set(spec) - {"jobs", "review", "satisfaction", "work_contract", "configuration_version", "retry_policy", "preservation", "exchange", "series", "navigation"}
            or not isinstance(spec.get("jobs"), list) or len(spec["jobs"]) > MAX_JOBS):
        raise ValueError(f"A plan draft needs a jobs array of up to {MAX_JOBS} jobs")
    encoded = json.dumps(spec, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
        "utf-8", errors="backslashreplace")
    if len(encoded) > MAX_PLAN_SPEC_BYTES:
        raise ValueError(f"Plan draft exceeds {MAX_PLAN_SPEC_BYTES // (1024 * 1024)} MiB")
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        if assignment_revision(db, assignment) != expected_assignment:
            raise Conflict("The assignment changed. Reload it before saving your plan draft.")
        db.execute("CREATE TABLE IF NOT EXISTS plan_drafts (assignment TEXT PRIMARY KEY, revision INTEGER NOT NULL, "
                   "assignment_revision INTEGER NOT NULL, spec TEXT NOT NULL)")
        existing = stored_draft(db, assignment)
        if (existing["revision"] if existing else 0) != expected_draft:
            raise Conflict("The plan draft changed. Reload it before saving again.")
        if existing and existing["assignment_revision"] == expected_assignment and existing["spec"] == spec:
            return existing
        version = expected_draft + 1
        db.execute("INSERT INTO plan_drafts VALUES (?, ?, ?, ?) ON CONFLICT(assignment) DO UPDATE SET "
                   "revision=excluded.revision, assignment_revision=excluded.assignment_revision, spec=excluded.spec",
                   (assignment, version, expected_assignment, encoded.decode("utf-8")))
        return dict(revision=version, assignment_revision=expected_assignment, spec=spec)


def perform(project, action, args):
    from run_engine import planner, review, source

    if project.resolve(strict=True) != project:
        raise ValueError("The selected project path now points to a different directory")
    if action == "plan-draft-profile-workflow":
        from .configurations import workflow_preview
        planner.known_fields(args, ("assignment", "revision", "version_id"), (), "profile workflow request")
        return workflow_preview(project, args["assignment"], args["revision"], args["version_id"])
    if action == "plan-draft-workflow":
        from run_engine import workflows
        planner.known_fields(args, ("assignment", "revision", "options"), (), "workflow request")
        return workflows.generate(project, args["assignment"], args["revision"], args["options"])
    if action == "plan-draft-save":
        planner.known_fields(args, ("assignment", "revision", "draft_revision", "spec"), (), "plan draft request")
        return save(project, args["assignment"], args["revision"], args["draft_revision"], args["spec"])
    planner.known_fields(args, ("assignment",), (), "plan draft request")
    result = draft_view(project, args["assignment"])
    result["review_job_kinds"] = review.CHECKPOINT_JOB_KINDS
    try:
        result["commit"] = source.head(project)
    except (ValueError, OSError):
        result["commit"] = None
    return result
