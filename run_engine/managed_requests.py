"""Deferred managed requests via a reviewed typed report and existing grant.

An ordinary managed activation can produce a request and exit. An opted-in
addressed question is data under a fixed child contract. No suspended
native process, arbitrary task authority, automatic execution, or recursive grant
is introduced. A legacy source job is collected once; opt-in fan-out reserves
one unique correlation and target slot per reviewed report, even after revocation.
"""
from pathlib import Path

from team_builder.store import Conflict, database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, delegation, journal, structured_reports

TABLE = "managed_request_origins"
FANOUT_TABLE = "managed_request_fanout"
MAX_FANOUT = 8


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
        if scope.get("admit_on_collect") or "request_template" in scope:
            root, root_plan, depth = contracts.managed_root(db, source["run"], plan)
            usage = contracts.managed_children(db, root, root_plan)
            if (usage is None or not usage["remaining"] or
                    depth >= root_plan["work_contract"].get("managed_child_max_depth", 1)):
                raise ValueError("Combined admission or fan-out requires available root child allowance and depth")
    require_source(plan, job, scope)
    return dict(source)


def require_source(plan, job, grant):
    if (job["seat"] != grant["requester"] or plan["commit"] != grant["commit"] or
            plan["project"] != grant["project"] or plan["assignment"]["id"] != grant["assignment"] or
            plan["assignment"]["revision"] != grant["assignment_revision"] or
            digest(plan["assignment"]["team"].get("architecture")) != grant["graph_route"]["architecture_sha256"]):
        raise ValueError("Managed request source actor, assignment, architecture or revision changed")


def report_request(grant):
    """Public exact shape for the explicitly authorized managed request route."""
    if "request_template" in grant:
        return dict(version=3, assignment=grant["assignment"], recipient=grant["recipient"], requests=[
                    dict(kind="task", correlation="request-1", target=grant["target"], job=grant["job"], question="Bounded question")])
    return dict(version=2 if grant.get("addressed_request") else 1, kind="task", correlation="request-1", assignment=grant["assignment"],
                target=grant["target"], recipient=grant["recipient"], job=grant["job"],
                **({"question": "Bounded question"} if grant.get("addressed_request") else {}))


def from_report(project, grant, *, db=None, project_db=None):
    source = grant.get("managed_source")
    if source is None:
        raise ValueError("Grant is not bound to a managed report")
    plan, job, value, proof = structured_reports.read(project, source["run"], source["job"],
        workspace=Path(grant["workspace"]), db=db, project_db=project_db, managed=True)
    require_source(plan, job, grant)
    if grant.get("addressed_request"):
        from . import graph
        route = graph.channels(plan["assignment"]["team"]).get(("request", grant["requester"], grant["target"]))
        if (grant.get("request_kind") != "request" or grant["recipient"] != grant["requester"] or
                route is None or route["id"] != grant["graph_route"]["request"] or route["pass_on"] not in ("targeted", "full-authorized")):
            raise ValueError("Addressed managed request content channel changed")
    if "request_template" in grant:
        if (set(value) != {"version", "assignment", "recipient", "requests"} or type(value["version"]) is not int or value["version"] != 3 or
                value["assignment"] != grant["assignment"] or value["recipient"] != grant["requester"] or
                not isinstance(value["requests"], list) or not 1 <= len(value["requests"]) <= MAX_FANOUT):
            raise ValueError("Expected a bounded v3 managed fan-out report")
        from .quorum import message_digest
        correlations, slots, selected = set(), set(), None
        for request in value["requests"]:
            if (not isinstance(request, dict) or set(request) != {"kind", "correlation", "target", "job", "question"} or
                    request["kind"] not in ("task", "review") or not isinstance(request["question"], str)):
                raise ValueError("Invalid managed fan-out request")
            for field in ("correlation", "target", "job"):
                validate(KEY, request[field], "managed fan-out " + field)
            message_digest(request["question"])
            slot = (request["target"], request["job"])
            if request["correlation"] in correlations or slot in slots:
                raise ValueError("Duplicate managed fan-out correlation or target slot")
            correlations.add(request["correlation"]); slots.add(slot)
            if slot == (grant["target"], grant["job"]):
                selected = request
        if selected is None:
            raise ValueError("The reviewed report did not select this authorized child template")
        # Unselected or ungranted slots cannot be admitted. Each selected
        # question is disclosed only through its own exact grant and approval.
        value = dict(version=2, assignment=value["assignment"], recipient=value["recipient"], **selected)
    expected = report_request(grant)
    if "request_template" in grant:
        expected = dict(version=2, assignment=grant["assignment"], recipient=grant["recipient"], **expected["requests"][0])
    if set(value) != set(expected) or type(value.get("version")) is not int or value["version"] != expected["version"]:
        raise ValueError("Unsupported managed request report fields")
    if value["kind"] not in ("task", "review"):
        raise ValueError("Unknown managed request kind")
    validate(KEY, value["correlation"], "managed request correlation")
    for key in ("assignment", "target", "recipient", "job"):
        if value[key] != grant[key]:
            raise ValueError("Managed request is outside the exact issued target scope")
    question = None
    if grant.get("addressed_request"):
        from .quorum import message_digest
        if not isinstance(value["question"], str):
            raise ValueError("Addressed question must be text")
        question = dict(text=value["question"], **message_digest(value["question"]))
    return delegation.proposal_metadata(grant, digest(value["correlation"]), value["kind"], origin=proof, question=question)


def require_origin(project, grant, proposal, *, db=None, project_db=None):
    if "managed_source" in grant:
        actual = from_report(project, grant, db=db, project_db=project_db)
        if proposal != dict(id=digest(actual), **actual):
            raise ValueError("Managed request report or correlation changed")


def require_collection(project_db, grant, proposal):
    source = grant["managed_source"]
    if "request_template" in grant:
        if not journal.exists_table(project_db, FANOUT_TABLE):
            raise ValueError("Missing managed fan-out collection")
        row = project_db.execute(f"SELECT proposal FROM {FANOUT_TABLE} WHERE run=? AND job=? AND correlation=? AND target=? AND target_job=?",
            (source["run"], source["job"], proposal["correlation"], grant["target"], grant["job"])).fetchone()
    else:
        if not journal.exists_table(project_db, TABLE):
            raise ValueError("Missing managed request collection")
        row = project_db.execute(f"SELECT proposal FROM {TABLE} WHERE run=? AND job=?",
            (source["run"], source["job"])).fetchone()
    if row is None or row[0] != proposal["id"]:
        raise ValueError("Managed request collection changed")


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
        require_collection(project_db, grant, proposal)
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
        base = delegation.grant_plan(project, grant)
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
            project_db.execute(f"CREATE TABLE IF NOT EXISTS {FANOUT_TABLE} (run TEXT NOT NULL, job TEXT NOT NULL, "
                               "correlation TEXT NOT NULL, target TEXT NOT NULL, target_job TEXT NOT NULL, proposal TEXT UNIQUE NOT NULL, "
                               "PRIMARY KEY(run,job,correlation), UNIQUE(run,job,target,target_job))")
            source_key = (source["run"], source["job"])
            if "request_template" in grant:
                if prior is not None:
                    raise Conflict("Managed source job already used the single-request route")
                selected = project_db.execute(f"SELECT proposal FROM {FANOUT_TABLE} WHERE run=? AND job=? AND "
                    "(correlation=? OR (target=? AND target_job=?))", (*source_key, document["correlation"], grant["target"], grant["job"])).fetchall()
                if any(row[0] != key for row in selected):
                    raise Conflict("Managed fan-out slot or correlation was already collected")
            else:
                if (prior is not None and prior[0] != key) or project_db.execute(
                        f"SELECT 1 FROM {FANOUT_TABLE} WHERE run=? AND job=?", source_key).fetchone():
                    raise Conflict("Managed source job already collected a different request")
            existing = delegation.proposal_for(project_db, grant_id)
            if existing is not None and existing != dict(id=key, **document):
                raise Conflict("Delegation proposal quota reached")
            if "request_template" in grant:
                project_db.execute(f"INSERT OR IGNORE INTO {FANOUT_TABLE} VALUES (?,?,?,?,?,?)",
                    (*source_key, document["correlation"], grant["target"], grant["job"], key))
            else:
                project_db.execute(f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?,?)", (*source_key, key))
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
        if proposal and proposal.get("question"):
            proposal = dict(proposal, question={k: v for k, v in proposal["question"].items() if k != "text"})
        entries.append(dict(entry, proposal=proposal, current=current, admitted=admitted))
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
