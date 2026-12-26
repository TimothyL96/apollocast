"""G05: operator-issued, project-local delegation proposals over existing plans.

A capability allows requests for one exact saved review draft, not execution.
Only the operator-facing CLI or authenticated local UI can preview/approve a proposal. The existing
journal owns every admitted run, attempt, result and resource reservation.
"""

import hashlib
import json
import secrets
import time
from pathlib import Path

from team_builder import plan_drafts
from team_builder.projects import identity
from team_builder.store import database, Conflict
from tool_catalog.checks import HASH, KEY, CSV_ROWS, SCOPE, digest, validate
from . import contracts, graph, journal, planner, review, source

VERSION = 1
MAX_GRANTS = 32
MAX_TTL = 86400
MAX_PROPOSALS = 1
MAX_QUEUE_PAGE = 25
MAX_CURSOR = (1 << 63) - 1


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS delegation_grants ("
               "id TEXT PRIMARY KEY, document TEXT NOT NULL, expires INTEGER NOT NULL, "
               "revoked INTEGER NOT NULL DEFAULT 0)")
    db.execute("CREATE INDEX IF NOT EXISTS delegation_active ON delegation_grants(revoked,expires)")
    db.execute("CREATE TABLE IF NOT EXISTS delegation_credentials ("
               "hash TEXT PRIMARY KEY, grant_id TEXT NOT NULL, actor TEXT NOT NULL, lease TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS delegation_proposals ("
               "grant_id TEXT PRIMARY KEY, id TEXT UNIQUE NOT NULL, document TEXT NOT NULL)")


def root_identity(project):
    if project.resolve(strict=True) != project:
        raise ValueError("Project identity changed")
    return dict(path=str(project), identity=list(identity(project)))


def load_grant(db, grant_id):
    if not journal.exists_table(db, "delegation_grants"):
        raise ValueError("Unknown delegation grant")
    row = db.execute("SELECT document,revoked,expires FROM delegation_grants WHERE id=?", (grant_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown delegation grant")
    grant = json.loads(row[0])
    if grant["id"] != grant_id or grant["version"] != VERSION or grant["expires"] != row[2]:
        raise ValueError("Delegation grant changed")
    return grant, bool(row[1])


def require_live(grant, revoked, project=None):
    if revoked or grant["expires"] <= time.time():
        raise ValueError("Delegation grant expired or revoked")
    if project is not None and grant["root"] != root_identity(project):
        raise ValueError("Delegation project identity changed")


def require_draft(db, grant):
    if "request_template" in grant:
        if (not grant.get("addressed_request") or not grant.get("managed_source") or grant["draft_revision"] != 0 or
                plan_drafts.assignment_revision(db, grant["assignment"]) != grant["assignment_revision"] or
                digest(grant["request_template"]) != grant["draft_sha256"]):
            raise Conflict("Delegation template or assignment changed; issue a new grant")
        return
    draft = plan_drafts.stored_draft(db, grant["assignment"])
    if (draft is None or draft["revision"] != grant["draft_revision"] or
            draft["assignment_revision"] != grant["assignment_revision"] or
            plan_drafts.assignment_revision(db, grant["assignment"]) != grant["assignment_revision"] or
            digest(draft["spec"]) != grant["draft_sha256"]):
        raise Conflict("Delegation draft changed; issue a new grant")


def current(project, db, grant, revoked):
    require_live(grant, revoked, project)
    require_draft(db, grant)
    if source.head(project, timeout=3) != grant["commit"]:
        raise Conflict("Delegation source changed; issue a new grant")


def bounded_plan(project, assignment, draft):
    plan = planner.make_plan(project, assignment, draft["spec"], allow_unready=True, recall=False)
    # First route: a single ordinary read-only report or deterministic built-in
    # check, with a real human review checkpoint and no nested delegation.
    if (len(plan["jobs"]) != 1 or "review" not in plan or plan["satisfaction"] or "retry_policy" in plan or
            plan["assignment"]["revision"] != draft["assignment_revision"]):
        raise ValueError("Delegation requires one saved report/check job and a review checkpoint")
    job = plan["jobs"][0]
    if (job["needs"] or job.get("unresolved_dependencies") or job.get("candidate") or
            job["kind"] not in ("harness", "tool") or "mcp" in job or "native_skill" in job or "navigation" in job or "acceptance" in job or
            job.get("restart_context") or "managed_reply" in job or "fresh_action" in job or (job["kind"] == "tool" and job["tool"] not in (CSV_ROWS, SCOPE))):
        raise ValueError("Delegation supports independent ordinary reports or built-in read-only checks only")
    # No discretionary activations, retries, or descendant allowances in this
    # first route. Do not silently relax an explicitly supplied contract.
    if "work_contract" in plan:
        contract = plan["work_contract"]
        if (contract["participation"] != "exact" or contract["max_activations"] != 1 or
                contract["max_attempts_per_job"] != 1 or "managed_child_limit" in contract):
            raise ValueError("Delegation needs an exact single-activation work contract")
    else:
        plan["work_contract"] = contracts.freeze(plan, dict(max_activations=1, max_attempts_per_job=1, max_depth=1))
    return plan


def token_hash(token):
    if not isinstance(token, str) or len(token) != 43 or not all(c.isascii() and (c.isalnum() or c in "_-") for c in token):
        raise ValueError("Missing or invalid delegation credential")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def grant_view(grant):
    return dict({k: v for k, v in grant.items() if k not in ("root", "workspace", "draft_sha256", "request_template")},
                **({"fanout_template_sha256": grant["draft_sha256"]} if "request_template" in grant else {}))


def graph_route(plan, requester, target, recipient, *, evidence_queries=False, request_kind="delegate"):
    """Graph-mode fixed-task delegation must respect both explicit directions.

    Legacy grants transport no request content. Opted-in managed addressed
    reports supply one bounded question; a result is a reviewed reference, not a raw report. Opted-in evidence queries separately require
    an exact operator-approved redacted excerpt release.
    Legacy external grants retain their original operator-selected actor model.
    """
    team = plan["assignment"]["team"]
    if request_kind not in ("delegate", "request"):
        raise ValueError("Unsupported directed request kind")
    if "architecture" not in team:
        if request_kind != "delegate":
            raise ValueError("Peer requests require graph mode")
        return None
    if request_kind == "request" and (plan["jobs"][0]["kind"] != "harness" or recipient != requester):
        raise ValueError("Peer requests require an ordinary report and a correlated reply to the requester")
    edges = graph.channels(team)
    request = edges.get((request_kind, requester, target))
    if request is None:
        raise ValueError("No authorized directed delegation channel" if request_kind == "delegate" else "No authorized directed peer request channel")
    if recipient == target:
        result = None
    else:
        kind = "reply" if recipient == requester else "share"
        result = edges.get((kind, target, recipient))
        if result is None or (result["pass_on"] != "full-authorized" and not (
                evidence_queries and result["pass_on"] == "targeted")):
            raise ValueError("No authorized result channel")
    return dict(request=request["id"], result=result["id"] if result else None,
                architecture_sha256=digest(team["architecture"]))


def issue(project, assignment, *, requester, target, recipient, ttl, approval=None, evidence_queries=False, managed_source=None, request_kind="delegate", admit_on_collect=False, addressed_request=False, request_template=None):
    for label, key in (("requester", requester), ("target", target), ("recipient", recipient)):
        validate(KEY, key, label)
    if requester == target or type(ttl) is not int or not 60 <= ttl <= MAX_TTL:
        raise ValueError("Choose a different requester and target and a TTL of 60 to 86400 seconds")
    if request_template is None:
        draft = plan_drafts.spec_for_plan(project, assignment)
    else:
        # The operator may pin multiple different child templates against one
        # immutable assignment without mutating its single editable draft.
        # Model reports never provide the template or choose arbitrary scopes.
        from .limits import MAX_PLAN_SPEC_BYTES
        if (addressed_request is not True or managed_source is None or not isinstance(request_template, dict) or
                len(journal.encoded(request_template).encode("ascii")) > MAX_PLAN_SPEC_BYTES):
            raise ValueError("Fan-out templates require a managed addressed report and a bounded explicit specification")
        with database(project, read_only=True) as db:
            assignment_rev = plan_drafts.assignment_revision(db, assignment)
        draft = dict(revision=0, assignment_revision=assignment_rev, spec=request_template)
    plan = bounded_plan(project, assignment, draft)
    job = plan["jobs"][0]
    if target != job["seat"]:
        raise ValueError("Target must own the saved draft job")
    # Exact preview excludes the generated credential and clock. Issuance is a
    # human action and does not approve the proposed execution plan.
    scope = dict(version=VERSION, root=root_identity(project), workspace=plan["workspace"],
                 project=plan["project"], assignment=assignment, assignment_revision=draft["assignment_revision"],
                 draft_revision=draft["revision"], draft_sha256=digest(draft["spec"]),
                 commit=plan["commit"], plan_sha256=digest(plan), requester=requester, target=target,
                 recipient=recipient, job=job["id"], kind=job["kind"], ttl_seconds=ttl,
                 max_proposals=MAX_PROPOSALS, max_depth=1, max_activations=1, max_attempts_per_job=1,
                 authority="external-operator-issued", result_policy="reviewed-evidence-references-only")
    if type(evidence_queries) is not bool:
        raise ValueError("Evidence queries must be explicitly enabled")
    if type(admit_on_collect) is not bool or (admit_on_collect and managed_source is None):
        raise ValueError("Combined admission requires an explicit managed source")
    if admit_on_collect:
        scope["admit_on_collect"] = True
    if request_kind != "delegate" and managed_source is None:
        raise ValueError("Peer requests require a managed source report")
    route = graph_route(plan, requester, target, recipient, evidence_queries=evidence_queries, request_kind=request_kind)
    if evidence_queries:
        # An information request is an initiation, not an implicit reverse
        # channel. Restrict this first route to the original requester with a
        # correlated reply edge and an ordinary report (not arbitrary receipts).
        if route is None or route["result"] is None or requester != recipient or job["kind"] != "harness":
            raise ValueError("Evidence queries require graph-bound report delegation with requester as reply recipient")
        scope["evidence_queries"] = True
    if type(addressed_request) is not bool:
        raise ValueError("Addressed requests must be explicitly enabled")
    if addressed_request:
        channel = graph.channels(plan["assignment"]["team"]).get(("request", requester, target)) if route else None
        if (managed_source is None or request_kind != "request" or not channel or
                channel["pass_on"] not in ("targeted", "full-authorized") or job["kind"] != "harness"):
            raise ValueError("Addressed requests require a managed report and an authorized directed content request")
        scope["addressed_request"] = True
    if request_template is not None:
        # A frozen template grants exactly the same read-only single job as
        # the existing saved draft route, with its own reviewed question.
        scope["request_template"] = request_template
    if route is not None:
        scope["graph_route"] = route
    if managed_source is not None:
        from . import managed_requests
        scope["managed_source"] = managed_requests.source_scope(project, managed_source, scope)
        if request_kind != "delegate":
            scope["request_kind"] = request_kind
        scope["authority"] = "managed-report-operator-collected"
    pin = digest(scope)
    if approval is None:
        return dict(digest=pin, scope=grant_view(scope), plan=plan, readiness=planner.readiness(plan, project),
                    issued=False)
    validate(HASH, approval, "grant preview digest")
    if pin != approval:
        raise Conflict("Delegation grant preview changed")
    grant_id = journal.unique_id("grant")
    now = int(time.time())
    document = dict(scope, id=grant_id, issued=now, expires=now + ttl)
    credentials = {actor: secrets.token_urlsafe(32) for actor in {requester, recipient}}
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        initialize(db)
        current(project, db, document, False)
        active = [json.loads(row[0]) for row in db.execute(
            "SELECT document FROM delegation_grants WHERE revoked=0 AND expires>? LIMIT ?", (now, MAX_GRANTS))]
        if len(active) >= MAX_GRANTS:
            raise ValueError("Active delegation grant limit reached")
        if any(g["plan_sha256"] == document["plan_sha256"] for g in active):
            raise ValueError("An active grant already covers this exact draft or template; revoke it first")
        if request_template is not None and any(g.get("managed_source") == document["managed_source"] and
                "request_template" in g and g["target"] == document["target"] and g["job"] == document["job"] for g in active):
            raise ValueError("An active fan-out grant already covers this exact source and target slot")
        db.execute("INSERT INTO delegation_grants(id,document,expires) VALUES (?,?,?)",
                   (grant_id, journal.encoded(document), document["expires"]))
        db.executemany("INSERT INTO delegation_credentials(hash,grant_id,actor) VALUES (?,?,?)",
                       ((token_hash(token), grant_id, actor) for actor, token in credentials.items()))
    return dict(issued=True, grant=grant_view(document), credentials=credentials,
                credential_notice="One-time display. Supply only to the selected external session; never commit or log.")


def revoke(project, grant_id, *, approval=None, preview_only=False):
    validate(KEY, grant_id, "grant ID")
    with database(project, read_only=preview_only) as db:
        db.execute("BEGIN" if preview_only else "BEGIN IMMEDIATE")
        grant, revoked = load_grant(db, grant_id)
        if grant["root"] != root_identity(project):
            raise ValueError("Delegation project identity changed")
        pin = digest(dict(action="revoke-grant", grant=grant))
        if preview_only:
            return dict(id=pin, grant=grant_id, revoked=revoked, existing_approved_runs="unchanged")
        if approval is not None:
            validate(HASH, approval, "revocation digest")
            if approval != pin:
                raise Conflict("Delegation revocation preview changed")
        db.execute("UPDATE delegation_grants SET revoked=1 WHERE id=?", (grant_id,))
    return dict(id=grant_id, revoked=True, existing_approved_runs="unchanged")


def rotate(project, grant_id, actor, *, approval=None):
    """Recover/rotate one actor credential without renewing the grant or proposal.

    A preview binds the existing credential revision and lease; no hash or
    lease identifier is returned. An old process loses authority at its next
    check, but rotation does not attest that the process has exited.
    """
    validate(KEY, grant_id, "grant ID")
    validate(KEY, actor, "delegation actor")
    if approval is not None:
        validate(HASH, approval, "credential rotation digest")
    with database(project, read_only=approval is None) as db:
        db.execute("BEGIN" if approval is None else "BEGIN IMMEDIATE")
        grant, revoked = load_grant(db, grant_id)
        current(project, db, grant, revoked)
        if actor not in {grant["requester"], grant["recipient"]}:
            raise ValueError("Actor is outside the issued grant")
        rows = db.execute("SELECT hash,lease FROM delegation_credentials WHERE grant_id=? AND actor=?",
                          (grant_id, actor)).fetchall()
        if len(rows) != 1:
            raise ValueError("Expected one existing credential for the selected actor")
        prior, lease = rows[0]
        pin = digest(dict(action="rotate-credential", grant=grant, actor=actor, prior=prior, lease=lease))
        result = dict(id=pin, grant=grant_id, actor=actor, expires=grant["expires"],
                      lease_recorded=lease is not None, rotated=False, existing_approved_runs="unchanged")
        if approval is not None:
            if approval != pin:
                raise Conflict("Credential rotation preview changed")
            replacement = secrets.token_urlsafe(32)
            db.execute("DELETE FROM delegation_credentials WHERE hash=?", (prior,))
            db.execute("INSERT INTO delegation_credentials(hash,grant_id,actor) VALUES (?,?,?)",
                       (token_hash(replacement), grant_id, actor))
            result.update(rotated=True, credential=replacement,
                          credential_notice="One-time display. Supply only to the selected session; never commit or log.")
        return result


def revoke_actor(project, grant_id, actor, *, approval=None):
    """Revoke one existing actor credential without changing approved runs.

    Revocation remains available after expiry or draft drift. The preview
    binds the actor, current credential and lease, and reveals neither secret.
    An in-flight process is not terminated by removing its credential.
    """
    validate(KEY, grant_id, "grant ID")
    validate(KEY, actor, "delegation actor")
    if approval is not None:
        validate(HASH, approval, "credential revocation digest")
    with database(project, read_only=approval is None) as db:
        db.execute("BEGIN" if approval is None else "BEGIN IMMEDIATE")
        grant, revoked = load_grant(db, grant_id)
        if grant["root"] != root_identity(project):
            raise ValueError("Delegation project identity changed")
        if actor not in {grant["requester"], grant["recipient"]}:
            raise ValueError("Actor is outside the issued grant")
        rows = db.execute("SELECT hash,lease FROM delegation_credentials WHERE grant_id=? AND actor=?",
                          (grant_id, actor)).fetchall()
        if len(rows) != 1:
            raise ValueError("Expected one existing credential for the selected actor")
        prior, lease = rows[0]
        pin = digest(dict(action="revoke-credential", grant=grant, actor=actor,
                          prior=prior, lease=lease, grant_revoked=revoked))
        result = dict(id=pin, grant=grant_id, actor=actor, expires=grant["expires"],
                      grant_revoked=revoked, lease_recorded=lease is not None,
                      revoked=False, existing_approved_runs="unchanged")
        if approval is not None:
            if approval != pin:
                raise Conflict("Credential revocation preview changed")
            db.execute("DELETE FROM delegation_credentials WHERE hash=?", (prior,))
            result["revoked"] = True
        return result


def proposal_for(db, grant_id):
    row = db.execute("SELECT id,document FROM delegation_proposals WHERE grant_id=?", (grant_id,)).fetchone()
    if row is None:
        return None
    data = json.loads(row[1])
    if digest(data) != row[0]:
        raise ValueError("Delegation proposal changed")
    return dict(id=row[0], **data)


def proposal_metadata(grant, correlation, kind, *, origin=None, question=None):
    if (origin is not None) != ("managed_source" in grant):
        raise ValueError("Managed request provenance is required only for a bound grant")
    if (question is not None) != bool(grant.get("addressed_request")):
        raise ValueError("Addressed question does not match the issued grant")
    if question is not None:
        from .quorum import message_digest
        if not isinstance(question, dict) or not isinstance(question.get("text"), str) or question != dict(
                text=question["text"], **message_digest(question["text"])):
            raise ValueError("Addressed question changed")
    return dict(version=VERSION, grant=grant["id"], correlation=correlation, kind=kind,
                **({"question": question} if question is not None else {}),
                **({"fanout_template_sha256": grant["draft_sha256"]} if "request_template" in grant else {}),
                requester=grant["requester"], target=grant["target"], recipient=grant["recipient"],
                assignment=grant["assignment"], assignment_revision=grant["assignment_revision"],
                draft_revision=grant["draft_revision"], base_plan=grant["plan_sha256"],
                job=grant["job"], depth=1, authority="fresh-human-approval", result_policy=grant["result_policy"],
                **({"graph_route": grant["graph_route"]} if "graph_route" in grant else {}),
                **({"evidence_queries": True} if grant.get("evidence_queries") else {}),
                **({"origin": origin} if origin is not None else {}),
                **({"request_kind": grant["request_kind"]} if "request_kind" in grant else {}),
                **({"admit_on_collect": True} if grant.get("admit_on_collect") else {}))


def approved_run(project, grant, proposal, *, db=None):
    # This mapping is written atomically alongside ordinary plan approval.
    workspace = Path(grant["workspace"])
    if db is None:
        with journal.connection(workspace) as connection:
            connection.execute("BEGIN")
            return approved_run(project, grant, proposal, db=connection)
    if not journal.exists_table(db, "delegation_admissions"):
        return None
    row = db.execute("SELECT run FROM delegation_admissions WHERE proposal=?", (proposal["id"],)).fetchone()
    if row is None:
        return None
    run = journal.get_run(db, project, workspace, row[0])
    plan = json.loads(run["plan"])
    if (plan.get("delegation") != proposal or
            digest({key: value for key, value in plan.items() if key != "delegation"}) != grant["plan_sha256"]):
        raise ValueError("Delegation admission changed")
    return dict(id=run["id"], state=run["state"], superseded=bool(journal.superseded_by(db, run["id"])))


def reviewed_job(project, grant, proposal, *, db, project_db):
    """One journal/project snapshot for all reviewed-result routes.

    Return None for an unreviewed or no-longer-passing outcome; an invalid
    ownership/provenance proof is an error, never a usable result reference.
    """
    workspace = Path(grant["workspace"])
    binding = project_db.execute("SELECT workspace FROM execution_binding WHERE id=1").fetchone() if journal.exists_table(project_db, "execution_binding") else None
    if binding is None or Path(binding[0]) != workspace:
        raise ValueError("Delegation workspace changed")
    if "managed_source" in grant:
        from . import managed_requests
        managed_requests.require_collection(project_db, grant, proposal)
        # build_handoff below verifies the immutable managed origin.
    admitted = approved_run(project, grant, proposal, db=db)
    if not admitted or admitted["superseded"] or admitted["state"] not in review.REVIEW_STATES:
        return None
    row = journal.get_run(db, project, workspace, admitted["id"])
    report = review.build_handoff(project, db, project_db, admitted["id"], row)
    handoff, verdict = report["handoff"], report["verdict"]
    if (report.get("superseded_by") or handoff["issues"] or not verdict or verdict["verdict"] != "approved" or
            verdict["handoff"] != report["handoff_id"]):
        return None
    job = handoff["jobs"][grant["job"]]
    evidence = job["observation"] or {}
    if job["state"] != "passed" or not job["attempt"] or not ({"receipt", "report"} & evidence.keys()):
        return None
    return report, job


def list_proposals(project):
    with database(project, read_only=True) as db:
        if not journal.exists_table(db, "delegation_grants"):
            return []
        return [dict(grant=grant_view(grant), revoked=bool(revoked), proposal=proposal_for(db, grant["id"]))
                for raw, revoked in db.execute("SELECT document,revoked FROM delegation_grants ORDER BY rowid DESC LIMIT 100")
                for grant in (json.loads(raw),) if grant["root"] == root_identity(project)]


def operator_queue(project, *, before=MAX_CURSOR, limit=MAX_QUEUE_PAGE):
    """Bounded project-wide operator inbox, including pre-approval proposals.

    Page over grant creation order, not just the latest 100 or existing runs.
    Do not return credentials, private report questions or scope internals.
    """
    if type(before) is not int or not 0 <= before <= MAX_CURSOR or type(limit) is not int or not 1 <= limit <= MAX_QUEUE_PAGE:
        raise ValueError("Invalid delegation queue cursor or page size")
    entries = []
    selected = []
    root = root_identity(project)
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        if not journal.exists_table(db, "delegation_grants"):
            return dict(entries=[], next_before=None, authority="operator-only")
        rows = db.execute("SELECT rowid,id FROM delegation_grants WHERE rowid<? ORDER BY rowid DESC LIMIT ?",
                          (before, limit + 1)).fetchall()
        for _, key in rows[:limit]:
            grant, revoked = load_grant(db, key)
            if grant["root"] != root:
                continue
            proposal = proposal_for(db, key)
            if proposal:
                _, _, proposal = load_proposal(db, proposal["id"])
            try:
                current(project, db, grant, revoked)
                state = "current"
            except (OSError, ValueError, Conflict):
                state = "revoked" if revoked else "expired" if grant["expires"] <= time.time() else "stale"
            selected.append((grant, proposal, state))
    # Do not hold the project read lock while looking into the journal. The
    # queue is a metadata projection, not an atomic admission/approval view.
    binding = journal.binding(project)
    for grant, proposal, state in selected:
        admitted = None
        if proposal and binding and binding[0] == Path(grant["workspace"]):
            admitted = approved_run(project, grant, proposal)
        if proposal and "question" in proposal:
            proposal = dict(proposal, question={k: v for k, v in proposal["question"].items() if k != "text"})
        entries.append(dict(grant=grant_view(grant), proposal=proposal, state=state, admitted=admitted))
    return dict(entries=entries, next_before=rows[limit-1][0] if len(rows)>limit else None,
                authority="operator-only", coverage="paged-project-grants")


def load_proposal(db, proposal_id):
    validate(HASH, proposal_id, "proposal ID")
    if not journal.exists_table(db, "delegation_proposals"):
        raise ValueError("Unknown delegation proposal")
    row = db.execute("SELECT grant_id FROM delegation_proposals WHERE id=?", (proposal_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown delegation proposal")
    grant, revoked = load_grant(db, row[0])
    proposal = proposal_for(db, row[0])
    validate(HASH, proposal["correlation"], "correlation digest")
    if proposal["kind"] not in ("task", "review") or proposal != dict(
            id=proposal_id, **proposal_metadata(grant, proposal["correlation"], proposal["kind"], origin=proposal.get("origin"), question=proposal.get("question"))):
        raise ValueError("Delegation proposal changed")
    return grant, revoked, proposal


def grant_plan(project, grant):
    if "request_template" in grant:
        draft = dict(revision=0, assignment_revision=grant["assignment_revision"], spec=grant["request_template"])
    else:
        draft = plan_drafts.spec_for_plan(project, grant["assignment"], grant["draft_revision"])
    base = bounded_plan(project, grant["assignment"], draft)
    if digest(base) != grant["plan_sha256"]:
        raise Conflict("Delegation plan changed; issue a new grant")
    return base


def preview(project, proposal_id, *, approval=None):
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        grant, revoked, proposal = load_proposal(db, proposal_id)
        current(project, db, grant, revoked)
        from . import managed_requests
        if "managed_source" in grant:
            managed_requests.require_collection(db, grant, proposal)
        managed_requests.require_origin(project, grant, proposal, project_db=db)
    base = grant_plan(project, grant)
    plan = dict(base, delegation=proposal)
    run = digest(plan)
    if proposal.get("origin") is not None:
        with journal.connection(Path(plan["workspace"])) as allowance_db:
            allowance_db.execute("BEGIN")
            contracts.require_child_allowance(allowance_db, plan, run)
    if approval is not None:
        validate(HASH, approval, "delegated plan digest")
        if approval != run:
            raise Conflict("Delegated plan preview changed")
        journal.save_approval(project, plan, run, draft_revision=None if "request_template" in grant else grant["draft_revision"])
    return dict(id=run, approved=approval is not None, plan=plan, readiness=planner.readiness(plan, project),
                proposal=proposal, start_required=True)


def require_approval(db, plan, *, project, workspace_db=None):
    """Called inside both existing approval checks; no lock-order inversion."""
    proposal = plan.get("delegation")
    if proposal is None:
        return
    grant, revoked, actual = load_proposal(db, proposal["id"])
    require_live(grant, revoked, project)
    require_draft(db, grant)
    from . import managed_requests
    if "managed_source" in grant:
        managed_requests.require_collection(db, grant, proposal)
    managed_requests.require_origin(project, grant, proposal, db=workspace_db, project_db=db)
    route = graph_route(plan, grant["requester"], grant["target"], grant["recipient"],
                        evidence_queries=grant.get("evidence_queries", False), request_kind=grant.get("request_kind", "delegate"))
    if (proposal != actual or grant.get("graph_route") != route or
            digest({k: v for k, v in plan.items() if k != "delegation"}) != grant["plan_sha256"]):
        raise ValueError("Delegated plan is outside the issued scope")


def record_admission(db, plan, run):
    if "delegation" not in plan:
        return
    db.execute("CREATE TABLE IF NOT EXISTS delegation_admissions ("
               "proposal TEXT PRIMARY KEY, run TEXT UNIQUE NOT NULL REFERENCES execution(id))")
    proposal = plan["delegation"]["id"]
    db.execute("INSERT OR IGNORE INTO delegation_admissions VALUES (?,?)", (proposal, run))
    row = db.execute("SELECT run FROM delegation_admissions WHERE proposal=?", (proposal,)).fetchone()
    if row is None or row[0] != run:
        raise ValueError("Delegation proposal already admitted to another run")


def registration_binding(grant, actor, credential, client):
    """An additional scope restriction, never a substitute for the bearer."""
    return digest(dict(version=1, transport="stdio", grant=grant, actor=actor,
                       credential=credential, client=client))


def registration_scope(project, key, actor, client):
    validate(KEY, key, "grant ID")
    validate(KEY, actor, "delegation actor")
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        grant, revoked = load_grant(db, key)
        current(project, db, grant, revoked)
        if actor not in (grant["requester"], grant["recipient"]):
            raise ValueError("Choose a participant in this grant")
        rows = db.execute("SELECT hash,lease FROM delegation_credentials WHERE grant_id=? AND actor=?",
                          (key, actor)).fetchall()
        if len(rows) != 1:
            raise ValueError("No current credential for this participant")
        credential, lease = rows[0]
        return grant, registration_binding(grant, actor, credential, client), lease is not None


class Connection:
    """One bearer capability, one active stdio lease; native identity not attested."""

    def __init__(self, project, token, *, binding=None, client=None):
        self.project = project
        self.root = root_identity(project)
        self.key = token_hash(token)
        self.lease = journal.unique_id("session")
        # A rejected credential must not create a database in another project.
        with database(project, read_only=True) as db:
            if not journal.exists_table(db, "delegation_credentials") or not db.execute(
                    "SELECT 1 FROM delegation_credentials WHERE hash=?", (self.key,)).fetchone():
                raise ValueError("Unknown delegation credential")
        if root_identity(project) != self.root:
            raise ValueError("Delegation project identity changed")
        with database(project) as db:
            db.execute("BEGIN IMMEDIATE")
            if not journal.exists_table(db, "delegation_credentials"):
                raise ValueError("Unknown delegation credential")
            row = db.execute("SELECT grant_id,actor,lease FROM delegation_credentials WHERE hash=?", (self.key,)).fetchone()
            if row is None or row[2] is not None:
                raise ValueError("Unknown or already connected delegation credential")
            self.grant_id, self.actor = row[:2]
            grant, revoked = load_grant(db, self.grant_id)
            if self.actor not in {grant["requester"], grant["recipient"]}:
                raise ValueError("Credential actor is outside the issued grant")
            current(project, db, grant, revoked)
            if binding is not None or client is not None:
                validate(HASH, binding, "registration binding")
                if not client or binding != registration_binding(grant, self.actor, self.key, client):
                    raise ValueError("Registration does not match this actor and grant")
            db.execute("UPDATE delegation_credentials SET lease=? WHERE hash=?", (self.lease, self.key))

    def close(self):
        if root_identity(self.project) != self.root:
            raise ValueError("Delegation project identity changed")
        with database(self.project) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE delegation_credentials SET lease=NULL WHERE hash=? AND lease=?", (self.key, self.lease))

    def authorized(self, db):
        if root_identity(self.project) != self.root:
            raise ValueError("Delegation project identity changed")
        row = db.execute("SELECT grant_id,actor,lease FROM delegation_credentials WHERE hash=?", (self.key,)).fetchone()
        if row != (self.grant_id, self.actor, self.lease):
            raise ValueError("Delegation session no longer authorized")
        grant, revoked = load_grant(db, self.grant_id)
        if self.actor not in {grant["requester"], grant["recipient"]}:
            raise ValueError("Credential actor is outside the issued grant")
        current(self.project, db, grant, revoked)
        return grant

    def inspect(self):
        if root_identity(self.project) != self.root:
            raise ValueError("Delegation project identity changed")
        with database(self.project, read_only=True) as db:
            db.execute("BEGIN")
            return self.authorized(db)

    def propose(self, correlation, kind):
        validate(KEY, correlation, "correlation ID")
        if kind not in ("task", "review"):
            raise ValueError("Unknown proposal type")
        if root_identity(self.project) != self.root:
            raise ValueError("Delegation project identity changed")
        with database(self.project) as db:
            db.execute("BEGIN IMMEDIATE")
            grant = self.authorized(db)
            if self.actor != grant["requester"]:
                raise ValueError("Recipient is reply-only; proposal denied")
            if "managed_source" in grant:
                raise ValueError("Managed report grant requires operator collection, not bearer initiation")
            document = proposal_metadata(grant, digest(correlation), kind)
            proposed = dict(id=digest(document), **document)
            existing = proposal_for(db, self.grant_id)
            if existing is not None:
                if existing != proposed:
                    raise ValueError("Delegation proposal quota reached")
                return existing
            db.execute("INSERT INTO delegation_proposals VALUES (?,?,?)",
                       (self.grant_id, proposed["id"], journal.encoded(document)))
            return proposed

    def lookup(self, proposal_id):
        validate(HASH, proposal_id, "proposal ID")
        with database(self.project, read_only=True) as db:
            db.execute("BEGIN")
            grant = self.authorized(db)
            proposal = proposal_for(db, self.grant_id)
            if proposal is None or proposal["id"] != proposal_id:
                raise ValueError("Unknown or unauthorized proposal")
            actual_grant, _, verified = load_proposal(db, proposal_id)
            if actual_grant != grant or verified != proposal:
                raise ValueError("Delegation proposal changed")
            from . import managed_requests
            if "managed_source" in grant:
                managed_requests.require_collection(db, grant, verified)
            managed_requests.require_origin(self.project, grant, verified, project_db=db)
            return grant, verified

    def status(self, proposal_id):
        grant, proposal = self.lookup(proposal_id)
        admitted = approved_run(self.project, grant, proposal)
        if self.lookup(proposal_id) != (grant, proposal):
            raise ValueError("Delegation authority changed during status lookup")
        return dict(proposal=proposal, state=admitted["state"] if admitted else "awaiting-human-approval",
                    run=admitted["id"] if admitted else None, superseded=admitted["superseded"] if admitted else False)

    def result(self, proposal_id):
        grant, proposal = self.lookup(proposal_id)
        if self.actor != grant["recipient"]:
            raise ValueError("Result recipient not authorized")
        if journal.binding(self.project) is None:
            return dict(proposal=proposal_id, state="not-reviewed")
        with journal.connection(Path(grant["workspace"])) as db, database(self.project, read_only=True) as project_db:
            db.execute("BEGIN")
            project_db.execute("BEGIN")
            if self.authorized(project_db) != grant:
                raise ValueError("Delegation authority changed during result lookup")
            selected = reviewed_job(self.project, grant, proposal, db=db, project_db=project_db)
        if self.lookup(proposal_id) != (grant, proposal):
            raise ValueError("Delegation authority changed during result lookup")
        if selected is None:
            return dict(proposal=proposal_id, state="not-reviewed")
        report, observation = selected
        handoff = report["handoff"]
        evidence = observation["observation"] or {}
        refs = {"attempt": observation["attempt"]}
        for field, key in (("receipt", "id"), ("report", "sha256")):
            if field in evidence:
                refs[field] = evidence[field][key]
        # No report text, candidate paths, input values, verdict notes, native
        # configuration, prompts or arbitrary evidence lookup are returned.
        return dict(proposal=proposal_id, correlation=proposal["correlation"], state="reviewed",
                    run=handoff["run"], handoff=report["handoff_id"],
                    evidence_revision=handoff["evidence_revision"], job=grant["job"],
                    criteria=[dict(id=c["id"], state=c["state"]) for c in handoff["criteria"]], evidence=refs)
