"""Inspect a frozen plan and prepare exactly one local catalog job grant."""

import json
from pathlib import Path

from team_builder.plan_drafts import stored_draft
from team_builder import shared_guidance
from . import native_skill
from team_builder.store import Conflict, database, matches_ticket
from tool_catalog import project_checks
from tool_catalog.checks import CSV_ROWS, HASH, KEY, SCOPE, digest, validate
from tool_catalog.registry import lookup, stored
from . import acceptance, adapters, capabilities, claude, contracts, context, integration, journal, planner, process, source


TABLE = "execution_tool_grants"
SELECTION = "grant-tool"


def blocked(reason, status="blocked"):
    return dict(ready=False, status=status, reason=reason)


def seats_for(plan):
    return {seat["id"]: seat for seat in plan["assignment"]["team"]["nodes"]}


def scope(job):
    files = [entry["path"] for entry in (job.get("input_file"), job.get("observed_file")) if entry]
    result = dict(permissions=job["permissions"], files=files, write_paths=[])
    if job["kind"] != "tool":
        result.update(files=[entry["path"] for entry in job["files"]], write_paths=job.get("write_paths", []))
        if "native_profile" in job:
            result["native_profile"] = job["native_profile"]
        if "merge" in job:
            result["merge"] = job["merge"]
        if "context" in job:
            result["context"] = job["context"]
        if "native_skill" in job:
            result["native_skill"] = {k: v for k, v in job["native_skill"].items() if k != "content"}
        if "guidance" in job:
            result["guidance"] = shared_guidance.projection(job["guidance"])
        if "mcp" in job:
            result["mcp"] = scope(dict(job["mcp"], kind="tool"))
        if job.get("new_paths"):
            result["new_paths"] = job["new_paths"]
        if "acceptance" in job:
            result.update(acceptance=job["acceptance"], acceptance_protocol=job.get("acceptance_protocol"))
    elif job.get("tool_sha256") and job["tool"] == SCOPE:
        result.update(allowed_paths=job["inputs"]["allowed"], base=job["inputs"]["base"], head=job["inputs"]["head"])
    elif "check" in job:
        result["check"] = job["check"]
    return result


def grant(plan, job, plan_id):
    assignment = plan["assignment"]
    return dict(kind="catalog-job", project=plan["project"], plan=plan_id, assignment=assignment["id"],
                assignment_revision=assignment["revision"], commit=plan["commit"], job=job["id"], seat=job["seat"],
                tool=job["tool"], tool_sha256=job["tool_sha256"], input_sha256=job["input_sha256"],
                scope=scope(job), needs=job["needs"])


def grant_status(db, plan, job, plan_id, seats):
    if planner.has_seat_grant(seats, job["seat"], job["tool"]):
        return "saved-seat"
    if "amendment" in plan:
        # The scoped preparation screens pin the exact execution specification before lineage is added.
        plan_id = digest(journal.base_plan(plan))
    document = grant(plan, job, plan_id)
    recorded = stored(db, TABLE, digest(document))
    if recorded is None:
        return "missing"
    if recorded != document:
        raise ValueError("Approved local tool grant changed. Restore it before continuing.")
    return "prepared-job"


def catalog_pin(db, job):
    if not job.get("tool_sha256"):
        raise ValueError(f"Tool version is not registered: {job['tool']}. Review it in Tools and preview the plan again.")
    tool = lookup(db, job["tool"])
    if digest(tool) != job["tool_sha256"] or tool["ref"] != job["tool"]:
        raise ValueError("Approved tool contract changed. Preview the plan again.")
    if digest(job["inputs"]) != job["input_sha256"]:
        raise ValueError("Approved tool input changed. Preview the plan again.")
    if project_checks.recipe(tool) and (job.get("candidate") is not True or job.get("check") != tool["check"]):
        raise ValueError("A project check job must pin its approved definition to the integrated candidate")
    return tool


def catalog_dependencies(tool):
    return [dict(name=name, status="unverified") for name in tool["dependencies"]]


def require_catalog_dependencies(tool):
    supported = {"Git", "Python"} if project_checks.recipe(tool) else {"Git"}
    unknown = [name for name in tool["dependencies"] if name not in supported]
    if unknown:
        raise ValueError("Unverified catalog dependencies: " + ", ".join(unknown))
    if project_checks.recipe(tool):
        project_checks.require_execution(tool)


def approved_tool(db, plan, job, plan_id, seats):
    tool = catalog_pin(db, job)
    require_catalog_dependencies(tool)
    if grant_status(db, plan, job, plan_id, seats) == "missing":
        planner.require_tool_grant(seats, job["seat"], job["tool"])
    return tool


def require_current(db, plan, draft_revision=None):
    expected = plan["assignment"]
    if not matches_ticket(db, expected):
        raise Conflict("The assignment changed. Preview the current job again.")
    if draft_revision is not None:
        current = stored_draft(db, expected["id"])
        if (current is None or current["revision"] != draft_revision or
                current["assignment_revision"] != expected["revision"]):
            raise Conflict("The saved plan draft changed. Preview the current job again.")


def require_head(project, plan):
    # Bound the final root/HEAD check tightly when a project writer is waiting
    # to publish. The other Git checks run before taking the lock.
    if source.head(project, timeout=3) != plan["commit"]:
        raise Conflict("The project HEAD changed. Preview the current job again.")


def unresolved(job):
    if "unresolved_dependencies" not in job:
        return None
    missing = job["unresolved_dependencies"]
    names = [f"job {key}" for key in missing["jobs"]] + [f"seat {key} without a job" for key in missing["seats"]]
    return "Unresolved prerequisites: " + ", ".join(names)


def require_native_compatibility(plan, *, project=None):
    """Observe the exact frozen operation profiles before entering a writer gate."""
    seats = seats_for(plan)
    report = None
    for job in plan["jobs"]:
        if "native_session" in job:
            from . import native_sessions
            if project is None:
                raise ValueError("Native session approval requires a bound project")
            native_sessions.require_resume(project, Path(plan["workspace"]), plan, job, seats[job["seat"]])
        if (job["kind"] == "tool" or "merge" in job or
                seats[job["seat"]]["effective"].get("harness") != "codex"):
            continue
        operation = adapters.codex_operation(job)
        frozen = job.get("native_profile")
        problem = adapters.codex_profile_problem(frozen, operation)
        if problem:
            raise ValueError(problem)
        if report is None:
            report = adapters.probe_codex_compatibility(expected_stamp=frozen["executable_revision"])
        if adapters.codex_profile(report, operation) != frozen:
            reason = report.get("operations", {}).get(operation, {}).get("reason") or report.get("reason") or (
                "Compatibility evidence changed. Check Integrations and preview again.")
            raise ValueError(f"Codex {operation} is blocked. {reason}")


def codex_job_problem(job, seat):
    requested = adapters._requested_settings(seat)
    problem = adapters.runtime_problem(requested, job_kind=job["kind"], native_mcp="mcp" in job,
                                       tools=seat["tools"] if "mcp" in job else ())
    return problem or adapters.codex_profile_problem(job.get("native_profile"), adapters.codex_operation(job))


def require_approval(db, plan, plan_id, *, project=None):
    from team_builder import configurations
    configurations.require_lineage(db, plan, new=True)
    contracts.require(plan)
    from . import candidate_lifecycle, graph
    graph.require_plan(plan)
    candidate_lifecycle.require_plan(plan)
    from . import direct, native_sessions
    direct.require_plan(plan)
    seats = seats_for(plan)
    for seat in seats.values():
        context.require_seat_setup(seat)
    for job in plan["jobs"]:
        context.require_manifest(seats.get(job["seat"], {}), job)
        shared_guidance.require_current(db, plan, job, seats.get(job["seat"], {}))
        native_skill.require_current(db, job, seats.get(job["seat"], {}))
        native_sessions.require_current(job, seats.get(job["seat"], {}))
        if "navigation" in job:
            from . import navigation
            if project is None:
                raise ValueError("Navigation approval requires the bound project.")
            navigation.require_current(project, plan, job)
        problem = unresolved(job)
        if problem:
            raise ValueError(problem)
        if job["kind"] == "tool":
            approved_tool(db, plan, job, plan_id, seats)
        elif "merge" in job:
            continue  # Exact local reconstruction, not a native edit route.
        elif seats[job["seat"]]["effective"].get("harness") == "direct":
            problem = direct.problem(job, seats[job["seat"]]["effective"])
            if problem:
                raise ValueError(problem)
        elif seats[job["seat"]]["effective"].get("harness") == "codex":
            problem = codex_job_problem(job, seats[job["seat"]])
            if problem:
                raise ValueError(problem)
            if "mcp" in job:
                pinned_mcp(db, plan, job, seats[job["seat"]])
        elif job["kind"] == "edit" and seats[job["seat"]]["effective"].get("harness") == "claude":
            raise ValueError(claude.EDIT_UNSUPPORTED)
        elif (seats[job["seat"]]["effective"].get("harness") == "claude" and
              (project is None or job.get("credential_route") != claude.credential_route(project))):
            raise ValueError("The selected Anthropic credential route changed. Preview and approve again.")
        elif integration.needs_native_profile(seats[job["seat"]]["effective"].get("harness"), job):
            if job["kind"] != "harness" or "mcp" in job or "acceptance" in job:
                raise ValueError("The opt-in native route supports ordinary report jobs only.")
            if not job.get("native_profile") or job["native_profile"] != integration.native_profile(seats[job["seat"]]["effective"].get("harness")):
                raise ValueError("Enable the local native route and preview the current executable and version before approval.")
        elif "mcp" in job:
            pinned_mcp(db, plan, job, seats[job["seat"]])


def tool_inputs(project, job, revision, *, commit_checks=None):
    if job["input_file"] and planner.read_inputs(
            project, job["input_file"], job["tool"], revision) != job["inputs"]:
        raise ValueError("Approved tool input changed")
    if job["tool"] == SCOPE:
        for endpoint in ("base", "head"):
            commit = job["inputs"][endpoint]
            if commit_checks is None:
                source.require_commit(project, commit)
                continue
            if commit not in commit_checks:
                try:
                    source.require_commit(project, commit)
                except (OSError, ValueError) as error:
                    commit_checks[commit] = str(error)
                else:
                    commit_checks[commit] = None
            if commit_checks[commit] is not None:
                raise ValueError(commit_checks[commit])
    elif job["tool"] == CSV_ROWS:
        source.contents(project, job["observed_file"])
    elif "check" in job:
        project_checks.verify_definition(project, job)


def tool_input_problem(project, job, revision, *, commit_checks=None):
    if job.get("tool_sha256"):
        try:
            tool_inputs(project, job, revision, commit_checks=commit_checks)
        except (OSError, ValueError) as error:
            return str(error)
    return None


def tool_readiness(db, plan, job, plan_id, seats, input_problem):
    pin = dict(ref=job["tool"], sha256=job["tool_sha256"], input_sha256=job["input_sha256"],
               status="unverified", grant="unverified")
    result = dict(route=dict(name="Local catalog", status="verified"), tools=[pin], requirements=[])
    try:
        tool = catalog_pin(db, job)
        pin["status"] = "verified"
        result["requirements"] = catalog_dependencies(tool)
        require_catalog_dependencies(tool)
        if input_problem is not None:
            raise ValueError(input_problem)
        for requirement in result["requirements"]:
            requirement["status"] = "verified"
        pin["grant"] = grant_status(db, plan, job, plan_id, seats)
    except (OSError, ValueError) as error:
        result.update(blocked(str(error)), approval_blocked=True)
    else:
        if pin["grant"] == "missing":
            result.update(blocked(f"Seat {job['seat']} does not grant {job['tool']} for this job."),
                          approval_blocked=True)
            result["remediation"] = "Preview and approve the exact local grant for this job."
            result["can_prepare"] = True
        else:
            result.update(ready=True, status="verified", reason="Catalog pin, input contract and local grant verified.")
    return result


def pinned_mcp(db, plan, job, seat):
    context.require_manifest(seat, job)
    grant = job["mcp"]
    if (job["kind"] != "harness" or seat["effective"].get("harness") != "codex" or grant["tool"] != CSV_ROWS
            or grant["seat"] != seat["id"] or grant["inputs"]["commit"] != plan["commit"]
            or grant["observed_file"]["path"] != grant["inputs"]["path"]):
        raise ValueError("Native MCP requires a Codex report job and an exact committed CSV grant")
    planner.require_tool_grant({seat["id"]: seat}, seat["id"], grant["tool"])
    tool = catalog_pin(db, grant)
    validate(tool["inputs"], grant["inputs"])
    require_catalog_dependencies(tool)


def harness_readiness(project, db, plan, job, seat, route_reports):
    from . import native_sessions
    try:
        shared_guidance.require_current(db, plan, job, seat)
        native_skill.require_current(db, job, seat)
        native_sessions.require_current(job, seat)
        if "navigation" in job:
            from . import navigation
            navigation.require_current(project, plan, job)
    except ValueError as error:
        return dict(blocked(str(error)), approval_blocked=True, tools=[], requirements=[],
                    route=dict(name="Shared guidance", status="blocked"))
    claude_seat = seat["effective"].get("harness") == "claude"
    unsupported_edit = claude_seat and job["kind"] == "edit"
    native_kind = seat["effective"].get("harness")
    native_seat = integration.native_acp(native_kind)
    options = {"job_kind": "edit"} if unsupported_edit else {}
    if native_seat:
        options.update(job_kind=job["kind"], native_mcp="mcp" in job)
    # Do not run vendor preflight on an old/unapproved native profile.
    if integration.needs_native_profile(native_kind, job) and (not job.get("native_profile") or job["native_profile"] != integration.native_profile(native_kind)):
        report = adapters._readiness(native_kind, reason="Enable the local native route and preview the current installation before approval.")
        report["approval_blocked"] = True
    elif native_kind == "direct":
        from . import direct
        problem = direct.problem(job, seat["effective"])
        report = adapters._readiness(native_kind, reason=problem)
        report.update(permission_profile=direct.PROFILE, approval_blocked=bool(problem),
                      requested=job.get("direct", {}).get("requested"))
        if not problem:
            report.update(ready=False, status="checks-required",
                          reason="Start checks the approved direct API credential and shared call limits.")
    elif native_kind == "codex":
        operation = adapters.codex_operation(job)
        frozen = job.get("native_profile")
        problem = codex_job_problem(job, seat)
        observation = integration.codex_observation(db, adapters.codex_executable_revision())
        operation_observation = (observation or {}).get("operations", {}).get(operation)
        if operation_observation and operation_observation.get("status") != "compatible":
            problem = operation_observation.get("reason") or f"Codex {operation} support is unverified. Check Integrations."
        report = adapters._readiness(native_kind, reason=problem)
        report.update(compatibility_operation=operation, approval_blocked=bool(problem))
        if not problem:
            report.update(ready=False, status="checks-required", version=frozen["version"],
                          reason=f"Approval checks Codex {operation} compatibility locally. Start separately checks sign-in and dispatch.")
        elif observation:
            report["version"] = observation["version"]
    else:
        report = adapters.probe_seat({**seat, "tools": []}, cwd=project, route_reports=route_reports, **options)
    if "acceptance" in job:
        report["permission_profile"] = adapters.ACCEPTANCE_PROFILE
        try:
            acceptance.instructions(job)
            if job.get("acceptance_profile") != adapters.ACCEPTANCE_PROFILE:
                raise ValueError("Preview and approve the current source-blind acceptance permission profile.")
        except ValueError as error:
            report.update(blocked(str(error)), approval_blocked=True)
    route_ready = report["ready"]
    pins = []
    grant = job.get("mcp")
    selected = seat["tools"] if native_kind != "direct" and "acceptance" not in job and context.selected(job, "native_tool") else []
    for ref in [grant["tool"]] if grant else selected:
        try:
            tool = lookup(db, ref)
        except ValueError:
            pins.append(dict(ref=ref, sha256=None, status="unverified", grant="native route unavailable"))
        else:
            pins.append(dict(ref=ref, sha256=digest(tool), status="verified", grant="native route unavailable"))
    if grant:
        try:
            pinned_mcp(db, plan, job, seat)
            tool_inputs(project, grant, plan["commit"])
        except (OSError, ValueError) as error:
            report.update(blocked(str(error)), approval_blocked=True)
            pins[0]["grant"] = "unverified"
        else:
            pins[0].update(grant="exact attempt input", input_sha256=grant["input_sha256"])
            report["native_mcp"] = "scoped" if route_ready else "blocked"
    elif pins:
        report.update(blocked("Native harness tool access is unverified without an exact attempt grant. Use a local catalog job or opt in explicitly."))
    if native_kind == "direct":
        report["containment"] = "controller-bounded HTTPS requests"
    elif not process.available():
        if report["ready"]:
            report.update(blocked("Local process lifecycle is unavailable on this host"))
        report["containment"] = "unverified"
    else:
        report["containment"] = "trusted process group" if process.backend() == "posix-process-group" else "verified"
    if integration.needs_native_profile(native_kind, job) and (job["kind"] != "harness" or "mcp" in job or "acceptance" in job):
        report.update(blocked("The opt-in native route supports ordinary report jobs only."), approval_blocked=True)
    if unsupported_edit:
        report.update(blocked(claude.EDIT_UNSUPPORTED), approval_blocked=True)
    elif job["kind"] == "edit":
        from . import edits

        try:
            edits.scope(project, plan["commit"], job)
        except (OSError, ValueError) as error:
            report.update(blocked(str(error)))
    if context.isolated_workspace(seat, job):
        try:
            context.scratch_parent(project)
        except (OSError, ValueError):
            report.update(blocked("Isolated job context needs a scratch directory outside Git projects"))
    report["route"] = dict(name=report.get("harness") or "No harness selected", version=report.get("version"),
                           status="verified" if route_ready else "unverified",
                           cli_status="verified" if report.get("version") and native_kind != "codex" else "unverified",
                           sign_in="ChatGPT" if report.get("harness") == "codex" else None,
                           sign_in_status="verified" if report.get("login") else "unverified",
                           profile=report.get("permission_profile"), live_inference=report.get("live_inference"))
    if native_kind == "direct":
        pin = job.get("direct", {})
        report["route"].update(name="Direct API", status=report["status"], billing="OpenAI API account",
                               endpoint=pin.get("endpoint"), account_revision=pin.get("account_revision"),
                               credential_reference=pin.get("account_ref"), credential_status="unverified",
                               cli_status=None, sign_in_status=None)
    if native_seat:
        report["route"].update(name=integration.GUIDES[native_kind][0] + " (native ACP opt-in)", sign_in="Native configured account or BYOK",
                               status="local-preflight" if route_ready else "unverified", sign_in_status="unverified",
                               billing="Native configured provider; not independently verified")
    if claude_seat:
        if integration.needs_native_profile(native_kind, job):
            report["route"]["status"] = "local-preflight" if route_ready else "unverified"
        report["route"].update(name="Claude Code", sign_in="Anthropic Console API key",
                               credential_status=report.get("credential", "unverified"),
                               credential_source=report.get("credential_source"),
                               billing="Anthropic API")
        if not unsupported_edit and job.get("credential_route") != claude.credential_route(project):
            report.update(blocked("The selected Anthropic credential route changed. Preview and approve again."),
                          approval_blocked=True)
    report["tools"] = pins
    return report


def readiness(project, plan, *, only=None):
    seats = seats_for(plan)
    plan_id = digest(plan)
    jobs = [job for job in plan["jobs"] if only is None or job["id"] in only]
    reports = {}
    commit_checks, route_reports = {}, {}
    with database(project, read_only=True) as db:
        for job in jobs:
            if job["kind"] == "tool":
                input_problem = tool_input_problem(project, job, plan["commit"], commit_checks=commit_checks)
                with db:
                    db.execute("BEGIN")
                    report = tool_readiness(db, plan, job, plan_id, seats, input_problem)
            elif "merge" in job:
                from . import candidate_lifecycle
                try:
                    candidate_lifecycle.require_plan(plan)
                    if candidate_lifecycle.reconstruct(project, job["merge"])[0] != job["merge"]:
                        raise ValueError("Merge preview changed")
                    report = dict(ready=True, status="ready", reason="Exact local reconstruction; no native launch",
                                  approval_blocked=False)
                except (OSError, ValueError) as error:
                    report = dict(blocked(str(error)), approval_blocked=True)
                report.update(tools=[], requirements=[], can_prepare=False, route=dict(name="Deterministic merge", status=report["status"]))
            else:
                report = harness_readiness(project, db, plan, job, seats[job["seat"]], route_reports)
            problem = unresolved(job)
            if problem:
                report.update(blocked(problem), can_prepare=False, approval_blocked=True)
                report["remediation"] = "Add the prerequisite to the plan or update this job's dependencies."
            reports[job["id"]] = dict(report, scope=scope(job),
                effective_capabilities=capabilities.job_manifest(job, seats.get(job["seat"], {}), report))
    for job in jobs:
        reports[job["id"]]["dependencies"] = [
            dict(job=key, status=("unresolved" if key not in reports else
                                  "awaiting receipt" if reports[key]["ready"] else "blocked"))
            for key in job["needs"]]
    return reports


def preview_change(db, plan, job, plan_id, seats, draft_revision, input_problem):
    report = tool_readiness(db, plan, job, plan_id, seats, input_problem)
    problem = unresolved(job)
    if problem:
        report.update(blocked(problem), can_prepare=False, approval_blocked=True)
    report["effective_capabilities"] = capabilities.job_manifest(job, seats.get(job["seat"], {}), report)
    item = dict(selection=SELECTION, grant=grant(plan, job, plan_id))
    approval = digest(dict(item=item, draft_revision=draft_revision))
    possible = report.get("can_prepare", False)
    return dict(job=job["id"], digest=approval if possible or report["ready"] else None,
                changes=[item] if possible else [], applied=[], ready=report["ready"], reason=report["reason"],
                readiness=report)


def prepare(project, plan, job_id, *, approval=None, selection=None, draft_revision=None):
    validate(KEY, job_id, "job ID")
    job = next((job for job in plan["jobs"] if job["id"] == job_id), None)
    if job is None or job["kind"] != "tool":
        raise ValueError("Choose a local catalog job from the previewed plan")
    applying = approval is not None or selection is not None
    if applying:
        validate(HASH, approval, "grant preview digest")
        if selection != SELECTION:
            raise ValueError("Select the catalog job grant shown in the preview")
    plan_id, seats = digest(plan), seats_for(plan)
    input_problem = tool_input_problem(project, job, plan["commit"])
    # Work on immutable Git inputs before taking the write lock. The grant is
    # still pinned to this exact commit if HEAD moves after the check.
    require_head(project, plan)
    with database(project, read_only=not applying) as db, db:
        db.execute("BEGIN IMMEDIATE" if applying else "BEGIN")
        require_current(db, plan, draft_revision)
        result = preview_change(db, plan, job, plan_id, seats, draft_revision, input_problem)
        if not applying:
            return result
        if result["digest"] != approval:
            raise Conflict("The grant preview changed. Review the current job before applying a grant.")
        require_head(project, plan)
        if result["changes"]:
            item = result["changes"][0]
            document = item["grant"]
            db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (key TEXT PRIMARY KEY, document TEXT NOT NULL)")
            db.execute(f"INSERT INTO {TABLE} VALUES (?, ?)", (digest(document), json.dumps(document, sort_keys=True)))
            reason = "Prepared the exact catalog job grant."
            report = result["readiness"]
            report.update(ready=True, status="verified", reason=reason, can_prepare=False, approval_blocked=False,
                          remediation=None)
            report["tools"][0]["grant"] = "prepared-job"
            report["effective_capabilities"] = capabilities.job_manifest(job, seats.get(job["seat"], {}), report)
            result.update(ready=True, changes=[], applied=[item], reason=reason)
        return result
