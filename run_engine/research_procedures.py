"""Versioned, explicitly reusable lessons backed by scoped task evidence."""

import json
import re

from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import journal, tasks


MAX_SOURCES = 8
EVENT = re.compile(r"(?:task-event|task-rev)-[a-f0-9]{32}")
ORIGIN = "reviewed task feedback"
ACTIONS = {"procedure-inspect", "procedure-package"}
DECISIONS = {"reject", "retire", "retain-for-manual-review", "adopt-for-manual-use", "rollback"}


def eligible_source(root, key):
    from . import research as r

    with database(root, read_only=True) as db:
        record = r.body(db, key, "source")
        superseded = bool(r.source_successors(db, key))
    return dict(source=key, kind="attributed-source", version_sha256=digest(record), status=record["status"],
                eligible=not superseded and record["status"] in ("checked", "reported", "reproduced"),
                reason="Superseded source" if superseded else
                "Withdrawn, contradicted or superseded evidence" if record["status"] not in ("checked", "reported", "reproduced") else None)


def require_development(root, project):
    from . import research as r

    with database(root, read_only=True) as db:
        for item in db.execute(f"SELECT id FROM {r.TABLE}"):
            record = r.get(db, item[0])
            if (record["kind"] == "task" and record["definition"]["split"] == "held-out"
                    and record["definition"]["reference"]["project"] == project):
                raise ValueError("Procedure feedback cannot use a registered held-out project")


def verified_requirement(project, workspace, db, row, details):
    from . import review

    requirement = db.execute(
        "SELECT q.state AS source_state,e.state AS local_state,q.document FROM task_requirement_edges e "
        "JOIN task_requirements q ON q.project=e.project AND q.id=e.requirement AND q.version=e.version "
        "WHERE e.project=? AND e.task=? AND e.requirement=? AND e.version=?",
        (row["project"], row["id"], details["requirement"], details["version"])).fetchone()
    run = details["run"]
    link = tasks.linked(db, run)
    if (requirement is None or link is None or link["task"] != row["id"] or link["project"] != row["project"] or
            requirement["source_state"] != "open" or requirement["local_state"] != "verified"):
        return None
    verdict = review.recorded_verdict(db, run)
    if not verdict or verdict["verdict"] != "approved" or verdict["handoff"] != details["handoff"]:
        return None
    execution = journal.get_run(db, project, workspace, run)
    with database(project, read_only=True) as project_db:
        project_db.execute("BEGIN")
        retained = review.build_handoff(project, db, project_db, run, execution, historical=True)
    if (retained.get("superseded_by") or retained["handoff_id"] != details["handoff"] or retained["handoff"]["issues"] or
            not any(check["id"] == details["criterion"] and check["state"] == "passed"
                    for check in retained["handoff"]["criteria"])):
        return None
    pin = json.loads(link["pin"])
    return dict(run=run, handoff=details["handoff"], criterion=details["criterion"], role=pin["agent"],
                role_version=pin["role_version"], requirement=details["requirement"], version=details["version"],
                source_sha256=digest(json.loads(requirement["document"])))


def reviewed_decision(_project, _workspace, db, row, details):
    entry = db.execute("SELECT document FROM continuity_decisions WHERE project=? AND task=? AND id=? "
                       "ORDER BY version DESC LIMIT 1", (row["project"], row["id"], details["decision"])).fetchone()
    if entry is None:
        return None
    current = json.loads(entry[0])
    if current["version"] != details["version"] or current["visibility"] != "current-owner":
        return None
    return dict(decision=current["id"], version=current["version"], role=current["owner"]["agent"],
                role_version=current["owner"]["role_version"], source_sha256=digest(current),
                effective_at=current["effective_at"], commit=current["commit"])


def decided_correction(_project, _workspace, db, row, details):
    route = db.execute("SELECT decision FROM task_routing WHERE project=? AND message=? AND version=? AND state='routed'",
                       (row["project"], details["message"], details["version"])).fetchone()
    if route is None:
        return None
    verified = json.loads(route[0])
    corrections = []
    for item in verified["requirements"]:
        if not item.get("replaces") or row["id"] not in item["targets"]:
            continue
        linked = db.execute("SELECT i.state,i.version,i.lane,q.state FROM inbox_items i JOIN task_requirements q "
                            "ON i.project=q.project AND i.message=q.message AND i.version=q.version "
                            "WHERE i.project=? AND i.task=? AND i.message=? AND q.id=?",
                            (row["project"], row["id"], details["message"], item["id"])).fetchone()
        if linked is not None and linked[0] != "withdrawn" and linked[1] == details["version"] and linked[2] == "steer" and linked[3] == "open":
            corrections.append(dict(requirement=item["id"], replaces=item["replaces"], source_sha256=item["source_sha256"]))
    if not corrections:
        return None
    recipient = details.get("recipient")
    if not recipient or recipient.get("id") != row["id"]:
        return None
    return dict(message=details["message"], version=details["version"], corrections=corrections,
                role=recipient["agent"], role_version=recipient["role_version"],
                source_sha256=digest(verified))


EVENTS = {"requirement-verified": verified_requirement, "decision-saved": reviewed_decision,
          "message-routed": decided_correction}


def observation(root, projects, reference):
    from . import research as r

    if isinstance(reference, dict) and set(reference) == {"source"}:
        return eligible_source(root, reference["source"])
    r.fields(reference, ("project", "task", "event"), label="procedure feedback reference")
    identifier = reference["event"]
    if not isinstance(identifier, str) or not EVENT.fullmatch(identifier):
        raise ValueError("Choose an exact task feedback event ID")
    project = r.project_for(projects, reference["project"])
    require_development(root, reference["project"])
    location = tasks.scope(project)
    if location is None:
        raise ValueError("Procedure feedback requires a prepared source task")
    workspace, key = location
    with journal.connection(workspace) as db:
        db.execute("BEGIN")
        row = tasks.read(db, key, reference["task"])
        found = db.execute("SELECT document FROM task_events WHERE project=? AND task=? AND id=?",
                           (key, row["id"], identifier)).fetchone()
        if found is None:
            raise ValueError("The procedure feedback event is unavailable in this project task")
        event = json.loads(found[0])
        resolve = EVENTS.get(event["kind"])
        if resolve is None:
            raise ValueError("The procedure source must be verified work, a shared decision, or an explicit correction")
        pin = resolve(project, workspace, db, row, event["details"])
    return dict(reference, kind=event["kind"], event_sha256=digest(event), recorded_at=event["at"],
                evidence=pin, eligible=pin is not None,
                reason="The feedback changed, was withdrawn or is no longer shared" if pin is None else None)


def role_versions(items):
    from . import research as r

    if not isinstance(items, list) or not 1 <= len(items) <= MAX_SOURCES:
        raise ValueError("Choose one to eight exact role versions")
    roles = []
    for item in items:
        r.fields(item, ("role", "version"), label="lesson role")
        validate(KEY, item["role"], "lesson role")
        validate(HASH, item["version"], "lesson role version")
        roles.append(dict(item))
    if len({(item["role"], item["version"]) for item in roles}) != len(roles):
        raise ValueError("Duplicate lesson role versions")
    return roles


def preview(root, projects, args, development, metadata):
    from . import research as r

    r.fields(args, ("task", "project", "conditions", "lesson", "roles", "sources", "counterexamples"), ("prior",),
             "feedback lesson")
    r.project_for(projects, args["project"])
    conditions = r.text(args["conditions"], "procedure applicability", 2000)
    lesson = r.text(args["lesson"], "edited reusable lesson", 4000)
    roles = role_versions(args["roles"])
    sources, counterexamples = args["sources"], args["counterexamples"]
    if (not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES or
            not isinstance(counterexamples, list) or not 1 <= len(counterexamples) <= MAX_SOURCES):
        raise ValueError("Supply at least one exact source and one scoped counterexample")
    originals = [observation(root, projects, ref) for ref in sources]
    if len({digest(ref) for ref in sources}) != len(sources) or any(not item["eligible"] for item in originals):
        raise ValueError("Procedure sources must be distinct and currently eligible")
    if not any(item["kind"] != "attributed-source" for item in originals):
        raise ValueError("A reusable lesson needs at least one scoped task feedback event")
    known_roles = {(item["evidence"].get("role"), item["evidence"].get("role_version"))
                   for item in originals if item.get("evidence")}
    known_roles.discard((None, None))
    if known_roles and any((role["role"], role["version"]) not in known_roles for role in roles):
        raise ValueError("A lesson role version is outside the observed feedback scope")
    oppositions = []
    for item in counterexamples:
        r.fields(item, ("condition", "reason"), ("reference",), "lesson counterexample")
        condition = r.text(item["condition"], "counterexample conditions", 1200)
        reason = r.text(item["reason"], "counterexample implication", 1600)
        cited = observation(root, projects, item["reference"]) if "reference" in item else None
        if cited is not None and not cited["eligible"]:
            raise ValueError("A cited counterexample is no longer eligible")
        oppositions.append(dict(condition=condition, reason=reason, observation=cited, reference=item.get("reference"),
                                assurance="scoped-evidence" if cited is not None else "operator-declared boundary"))
    scope = {args["project"], development["reference"]["project"],
             *(ref["project"] for ref in sources if "project" in ref),
             *(item["reference"]["project"] for item in oppositions if item["reference"] and "project" in item["reference"])}
    if args.get("prior"):
        with database(root, read_only=True) as db:
            prior = r.body(db, args["prior"], "procedure-candidate")
        if prior["metadata"] != metadata or prior["project"] != args["project"]:
            raise ValueError("The prior lesson uses a different applicability scope")
        for key in prior["projects"]:
            r.project_for(projects, key)
        scope.update(prior["projects"])
    value = dict(task=args["task"], project=args["project"], roles=roles, conditions=conditions, lesson=lesson,
                 sources=list(sources), evidence=originals, counterexamples=oppositions, projects=sorted(scope),
                 metadata=metadata, prior=args.get("prior"), state="unevaluated", origin=ORIGIN,
                 observed_task_count=len({(item["project"],item["task"]) for item in originals if "task" in item}),
                 evaluation="Transfer and comparative efficacy remain unverified")
    return dict(id=digest(dict(version=r.VERSION, kind="procedure-candidate", definition=value)), preview=value,
                instructions=lesson, saved=False)


def reviews(db, identifier):
    from . import research as r

    rows = []
    for item in db.execute(f"SELECT id FROM {r.TABLE} ORDER BY rowid"):
        record = r.get(db, item[0])
        if record["kind"] == "procedure-review" and record["definition"]["candidate"] == identifier:
            rows.append(record)
    prior = None
    for review in rows:
        entry = review["definition"]
        if "previous_review" in entry and entry["previous_review"] != prior:
            raise ValueError("The procedure review chain changed")
        prior = review["id"]
    return rows


def live_sources(root, projects, candidate):
    observations = [(ref, pinned) for ref, pinned in zip(candidate["sources"], candidate["evidence"])]
    observations.extend((item["reference"], item["observation"])
                        for item in candidate["counterexamples"] if item["reference"] is not None)
    current = []
    for ref, pinned in observations:
        try:
            observed = observation(root, projects, ref)
        except (TypeError, ValueError, KeyError):
            observed = dict(eligible=False, reason="The original scoped source cannot be reverified")
        current.append(dict(reference=ref, pinned=pinned, current=observed,
                            eligible=observed["eligible"] and observed == pinned))
    return current


def read_candidate(db, projects, identifier):
    from . import research as r

    candidate = r.body(db, identifier, "procedure-candidate")
    for key in candidate["projects"]:
        r.project_for(projects, key)
    return candidate


def inspect(root, projects, identifier):
    with database(root, read_only=True) as db:
        db.execute("BEGIN")
        candidate = read_candidate(db, projects, identifier)
        history = reviews(db, identifier)
    state = history[-1]["definition"]["decision"] if history else "unreviewed"
    if candidate["origin"] != ORIGIN:
        return dict(id=identifier, candidate=candidate, reviews=history, state=state, manual_use_eligible=False,
                    blockers=["Original role extraction has no verified task-feedback or transfer evidence"])
    sources = live_sources(root, projects, candidate)
    blockers = [item["current"]["reason"] or "A pinned source changed" for item in sources if not item["eligible"]]
    return dict(id=identifier, candidate=candidate, reviews=history, state=state, sources=sources,
                manual_use_eligible=state == "adopt-for-manual-use" and not blockers, blockers=blockers,
                observed_task_count=candidate["observed_task_count"], comparative_efficacy="unverified")


def review(root, projects, args):
    from . import research as r

    r.fields(args, ("id","decision","reason"), ("approval",))
    decision = r.choice(args["decision"], DECISIONS, "procedure review decision")
    reason = r.text(args["reason"], "review rationale")
    approval = args.get("approval")
    if "approval" in args:
        validate(HASH, approval, "exact lesson review approval")
    with database(root, read_only=approval is None) as db:
        db.execute("BEGIN" if approval is None else "BEGIN IMMEDIATE")
        identifier = args["id"]
        candidate = read_candidate(db, projects, identifier)
        history = reviews(db, identifier)
        previous = history[-1] if history else None
        current = previous["definition"]["decision"] if previous else None
        if approval is not None and previous and previous["id"] == approval:
            if current == decision and previous["definition"]["reason"] == reason:
                return previous
            raise ValueError("The approved lesson review has different fields")
        if current in ("retire", "reject", "rollback"):
            raise ValueError("This lesson review is closed. Review an edited successor if needed.")
        if current == "adopt-for-manual-use" and decision not in ("retire", "rollback"):
            raise ValueError("Choose retirement or rollback for an adopted lesson")
        if candidate["origin"] != ORIGIN:
            raise ValueError("This action requires a scoped feedback lesson")
        current_sources = live_sources(root, projects, candidate)
        if decision == "adopt-for-manual-use" and any(not item["eligible"] for item in current_sources):
            raise ValueError("A lesson source changed or was withdrawn")
        value = dict(candidate=identifier, decision=decision, reason=reason, projects=candidate["projects"],
                     previous_review=previous["id"] if previous else None,
                     source_check_sha256=digest(current_sources),
                     authority="reviewed manual decision; no profile or instruction installation")
        if decision == "rollback":
            prior = candidate.get("prior")
            if current != "adopt-for-manual-use" or not prior:
                raise ValueError("Rollback needs an adopted lesson with a reviewed prior version")
            fallback = inspect(root, projects, prior)
            if not fallback["manual_use_eligible"]:
                raise ValueError("The prior lesson is no longer eligible for manual reuse")
            value["replacement"] = prior
            value["projects"] = sorted(set(value["projects"]) | set(fallback["candidate"]["projects"]))
            value["replacement_review"] = fallback["reviews"][-1]["id"]
        key = digest(dict(version=r.VERSION, kind="procedure-review", definition=value))
        if approval is None:
            return dict(id=key, preview=value, saved=False)
        if approval != key:
            raise ValueError("The reviewed lesson, current source eligibility or decision changed")
        return r.store(db, "procedure-review", value)


def package(root, projects, args):
    from . import research as r

    r.fields(args, ("id", "project", "role", "role_version"), label="manual lesson package")
    r.project_for(projects, args["project"])
    validate(KEY, args["role"], "lesson recipient role")
    validate(HASH, args["role_version"], "lesson recipient role version")
    state = inspect(root, projects, args["id"])
    candidate = state["candidate"]
    if not state["manual_use_eligible"]:
        raise ValueError("The lesson has no current eligible manual adoption")
    if (args["project"] != candidate["project"] or
            {"role":args["role"], "version":args["role_version"]} not in candidate["roles"]):
        raise ValueError("This recipient is outside the reviewed lesson scope")
    return dict(id=args["id"], review=state["reviews"][-1]["id"], project=args["project"],
                role=args["role"], role_version=args["role_version"], instructions=candidate["lesson"],
                conditions=candidate["conditions"], source_versions=[item["pinned"] for item in state["sources"]],
                counterexamples=candidate["counterexamples"], comparative_efficacy="unverified",
                authority="manual reference; does not edit a project or grant permissions")


def perform(root, projects, action, args):
    from . import research as r

    if action == "procedure-inspect":
        r.fields(args, ("id",))
        return inspect(root, projects, args["id"])
    return package(root, projects, args)
