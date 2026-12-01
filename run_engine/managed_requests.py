"""Deferred managed requests via a reviewed typed report and existing grant.

An ordinary managed activation can produce a request and exit. No suspended
native process, arbitrary task text, automatic execution, or recursive grant
is introduced. One source job can be collected once, even across revoked grants.
"""
from pathlib import Path

from team_builder.store import Conflict, database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, delegation, journal, structured_reports

TABLE = "managed_request_origins"


def source_scope(project, source, scope):
    if not isinstance(source, dict) or set(source) != {"run", "job"}:
        raise ValueError("Select one exact managed source run and report job")
    if not scope.get("graph_route"):
        raise ValueError("Managed requests require explicit directed graph delegation")
    workspace = journal.location(project)
    if workspace != Path(scope["workspace"]):
        raise ValueError("Managed request workspace changed")
    with journal.connection(workspace) as db:
        _, plan, job = structured_reports.load_plan(project, source["run"], source["job"], db, workspace, managed=True)
        if scope.get("admit_on_collect"):
            root, root_plan, depth = contracts.managed_root(db, source["run"], plan)
            usage = contracts.managed_children(db, root, root_plan)
            if (usage is None or not usage["remaining"] or
                    depth >= root_plan["work_contract"].get("managed_child_max_depth", 1)):
                raise ValueError("Combined admission requires available root child allowance and depth")
    require_source(plan, job, scope)
    return dict(source)


def require_source(plan, job, grant):
    if (job["seat"] != grant["requester"] or plan["commit"] != grant["commit"] or
            plan["project"] != grant["project"] or plan["assignment"]["id"] != grant["assignment"] or
            plan["assignment"]["revision"] != grant["assignment_revision"] or
            digest(plan["assignment"]["team"].get("architecture")) != grant["graph_route"]["architecture_sha256"]):
        raise ValueError("Managed request source actor, assignment, architecture or revision changed")


def report_request(grant):
    """Public exact shape for an already selected target; no free-form payload."""
    return dict(version=1, kind="task", correlation="request-1", assignment=grant["assignment"],
                target=grant["target"], recipient=grant["recipient"], job=grant["job"])


def from_report(project, grant, *, db=None, project_db=None):
    source = grant.get("managed_source")
    if source is None:
        raise ValueError("Grant is not bound to a managed report")
    plan, job, value, proof = structured_reports.read(project, source["run"], source["job"],
        workspace=Path(grant["workspace"]), db=db, project_db=project_db, managed=True)
    require_source(plan, job, grant)
    if set(value) != set(report_request(grant)) or type(value.get("version")) is not int or value["version"] != 1:
        raise ValueError("Unsupported managed request report fields")
    if value["kind"] not in ("task", "review"):
        raise ValueError("Unknown managed request kind")
    validate(KEY, value["correlation"], "managed request correlation")
    for key in ("assignment", "target", "recipient", "job"):
        if value[key] != grant[key]:
            raise ValueError("Managed request is outside the exact issued target scope")
    return delegation.proposal_metadata(grant, digest(value["correlation"]), value["kind"], origin=proof)


def require_origin(project, grant, proposal, *, db=None, project_db=None):
    if "managed_source" in grant:
        actual = from_report(project, grant, db=db, project_db=project_db)
        if proposal != dict(id=digest(actual), **actual):
            raise ValueError("Managed request report or correlation changed")


def require_admitted_origin(project, plan, *, db=None, project_db=None):
    """Verify immutable origin proof, not the old mutable grant/draft authority.

    Revocation is not cancellation of an already approved child. However, an
    altered source report or proposal must not be used as dispatch provenance.
    """
    proposal = plan.get("delegation", {})
    if "origin" not in proposal:
        return
    from contextlib import ExitStack
    with ExitStack() as stack:
        if db is None:
            db = stack.enter_context(journal.connection(Path(plan["workspace"])))
            db.execute("BEGIN")
        if project_db is None:
            project_db = stack.enter_context(database(project, read_only=True))
            project_db.execute("BEGIN")
        grant, _, actual = delegation.load_proposal(project_db, proposal["id"])
        if (actual != proposal or "managed_source" not in grant or
                digest({key: value for key,value in plan.items() if key != "delegation"}) != grant["plan_sha256"]):
            raise ValueError("Approved managed child origin changed")
        require_origin(project, grant, proposal, db=db, project_db=project_db)


def collect(project, grant_id, *, approval=None):
    """Operator collects, or explicitly approves the exact collected child too. Never starts."""
    validate(KEY, grant_id, "delegation grant ID")
    with database(project, read_only=True) as project_db:
        project_db.execute("BEGIN")
        grant, revoked = delegation.load_grant(project_db, grant_id)
        delegation.current(project, project_db, grant, revoked)
        document = from_report(project, grant, project_db=project_db)
    key = digest(document)
    preview_id = key
    child = None
    if grant.get("admit_on_collect"):
        # The flag is operator-issued, but does NOT replace human approval.
        # Freeze the whole child plan and show its digest before consent.
        from team_builder import plan_drafts
        draft = plan_drafts.spec_for_plan(project, grant["assignment"], grant["draft_revision"])
        base = delegation.bounded_plan(project, grant["assignment"], draft)
        if digest(base) != grant["plan_sha256"]:
            raise Conflict("Delegation plan changed; issue a new grant")
        child = dict(base, delegation=dict(id=key, **document))
        child_id = digest(child)
        with journal.connection(Path(grant["workspace"])) as db:
            db.execute("BEGIN")
            root, root_plan, _ = contracts.managed_root(db, child_id, child)
            if contracts.managed_children(db, root, root_plan) is None:
                raise ValueError("Combined admission requires root child allowance")
            contracts.require_child_allowance(db, child, child_id)
        preview_id = digest(dict(proposal=key, child=child_id, action="collect-and-approve"))
    if approval is not None:
        validate(HASH, approval, "managed request preview digest")
        if approval != preview_id:
            raise Conflict("Managed request preview changed")
        # Lock order mirrors existing approval: workspace first, project second.
        # Retain the journal snapshot while atomically collecting the origin.
        with journal.connection(Path(grant["workspace"]), write=True) as db, database(project) as project_db:
            project_db.execute("BEGIN IMMEDIATE")
            current, revoked = delegation.load_grant(project_db, grant_id)
            delegation.current(project, project_db, current, revoked)
            if current != grant or from_report(project, current, db=db, project_db=project_db) != document:
                raise Conflict("Managed request source or grant changed")
            project_db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (run TEXT NOT NULL, job TEXT NOT NULL, "
                               "proposal TEXT UNIQUE NOT NULL, PRIMARY KEY(run,job))")
            source = grant["managed_source"]
            prior = project_db.execute(f"SELECT proposal FROM {TABLE} WHERE run=? AND job=?",
                                       (source["run"], source["job"])).fetchone()
            if prior is not None and prior[0] != key:
                raise Conflict("Managed source job already collected a different request")
            existing = delegation.proposal_for(project_db, grant_id)
            if existing is not None and existing != dict(id=key, **document):
                raise Conflict("Delegation proposal quota reached")
            project_db.execute(f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?,?)", (source["run"], source["job"], key))
            project_db.execute("INSERT OR IGNORE INTO delegation_proposals VALUES (?,?,?)",
                               (grant_id, key, journal.encoded(document)))
    result = dict(id=preview_id, proposal=dict(id=key, **document), collected=approval is not None,
                  requires_human_approval=True, execution_started=False, lifecycle="settled-report-no-native-slot-held")
    if child is not None:
        # Separate transactions deliberately retain an inspectable proposal if
        # a concurrent grant revocation, stale draft or exhausted allowance
        # prevents admission. Replaying the same approved plan is idempotent.
        result["child"] = dict(id=child_id, plan=child, approved=False)
        if approval is not None:
            result["child"] = delegation.preview(project, key, approval=child_id)
            result["requires_human_approval"] = False
    return result


def inbox(project, run):
    """Bounded operator-only metadata. Never returns bearer credentials or report text."""
    workspace = journal.location(project)
    with journal.connection(workspace) as db:
        journal.get_run(db, project, workspace, run)
    entries = []
    for entry in delegation.list_proposals(project):
        public = entry["grant"]
        if public.get("managed_source", {}).get("run") != run:
            continue
        with database(project, read_only=True) as db:
            grant, revoked = delegation.load_grant(db, public["id"])
            try:
                delegation.current(project, db, grant, revoked)
                current = True
            except (ValueError, Conflict):
                current = False
        proposal = entry["proposal"]
        admitted = delegation.approved_run(project, grant, proposal) if proposal else None
        entries.append(dict(entry, current=current, admitted=admitted))
    return dict(run=run, entries=entries, coverage="latest-100-grants", authority="operator-only")


def operator(project, run, grant_id, *, child=False, approval=None):
    validate(KEY, grant_id, "managed grant ID")
    with database(project, read_only=True) as db:
        grant, _ = delegation.load_grant(db, grant_id)
        if grant.get("managed_source", {}).get("run") != run:
            raise ValueError("Managed grant is outside the selected source run")
        proposal = delegation.proposal_for(db, grant_id) if child else None
    if child:
        if proposal is None:
            raise ValueError("Collect the reviewed request before previewing a child plan")
        return delegation.preview(project, proposal["id"], approval=approval)
    return collect(project, grant_id, approval=approval)
