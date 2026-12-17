"""Freeze and enforce the input groups delivered to a model job."""

import tempfile
from pathlib import Path

from team_builder.model import (ACCEPTANCE_CONTEXT, CONTEXT_VERSION, SEAT_CUSTOMIZATION_FIELDS, SEAT_PREVIEW_FIELDS,
                                SEAT_SETUP_FIELDS, seat_context, seat_setup)
from tool_catalog.checks import HASH, digest, validate
from . import acceptance, integration


def check_route(seat, job):
    policy = seat["effective_context"] if "effective_context" in seat else seat_context(seat)
    if policy["mode"] == ACCEPTANCE_CONTEXT and (job["kind"] != "harness" or "acceptance" not in job):
        raise ValueError(f"Seat {seat['id']} requires a source-blind acceptance job")
    if "navigation" in job:
        nav = job["navigation"]
        if (not isinstance(nav, dict) or job["kind"] != "harness" or "acceptance" in job
                or "source" not in policy["inputs"] or
                (nav.get("delivery") == "mcp" and "native_tool" not in policy["inputs"])):
            raise ValueError("Navigation requires source access and any requested native tool permission")
    if ("mcp" in job or "native_skill" in job) and "native_tool" not in policy["inputs"]:
        raise ValueError(f"Seat {seat['id']} excludes native tool calls from job context")
    return policy


def require_seat_setup(seat):
    if any(key in seat for key in (*SEAT_PREVIEW_FIELDS, *SEAT_CUSTOMIZATION_FIELDS)):
        setup = seat_setup(seat)
        if any(seat.get(key) != setup[key] for key in SEAT_PREVIEW_FIELDS if key in seat or key in SEAT_SETUP_FIELDS):
            raise ValueError("The frozen seat setup differs from the saved assignment")


def manifest(seat, job):
    policy = check_route(seat, job)
    effective = ["assignment_intent", "job_instruction"]
    if "acceptance" in job:
        return dict(version=CONTEXT_VERSION, mode=ACCEPTANCE_CONTEXT, selected=[],
                    effective=[*effective, "acceptance_observations"], order_only_dependencies=[])
    effective.extend(("seat_identity", "commit"))
    if job["kind"] == "edit":
        effective.append("edit_contract")
    selected = policy["inputs"]
    disclosed = job.get("disclose", job["needs"] if "dependency_outputs" in selected else [])
    if (not isinstance(disclosed, list) or any(not isinstance(key, str) for key in disclosed)
            or len(set(disclosed)) != len(disclosed) or not set(disclosed) <= set(job["needs"])
            or (disclosed and "dependency_outputs" not in selected)):
        raise ValueError("Disclosure must select only approved content dependencies")
    if seat.get("effective_instructions"):
        effective.append("role_instructions")
    if "navigation" in job:
        effective.append("navigation")
    if "native_skill" in job:
        effective.append("native_skill")
    if job.get("guidance"):
        effective.append("shared_guidance")
    if "observe_jobs" in job:
        effective.append("observer_metadata")
    if "adaptive_gate" in job:
        effective.append("adaptive_origin_metadata")
    if "managed_reply" in job:
        effective.append("reviewed_managed_reply")
    if "fresh_action" in job:
        effective.append("fresh_action_origin")
    if "retrieval_query" in job:
        effective.append("targeted_retrieval")
    if job.get("restart_context") == "structured":
        effective.append("structured_restart")
    available = dict(role_instructions=True, assignment_note=True, written_scope=True,
                     source=bool(job["files"]), dependency_outputs=bool(disclosed), native_tool="mcp" in job or job.get("navigation", {}).get("delivery") == "mcp")
    effective.extend(key for key in selected if available[key])
    return dict(version=CONTEXT_VERSION, mode=policy["mode"], selected=selected, effective=effective,
                order_only_dependencies=[key for key in job["needs"] if key not in disclosed])


def require_manifest(seat, job):
    check_route(seat, job)
    if job["kind"] == "tool":
        return
    if "acceptance" in job:
        if "guidance" in job:
            raise ValueError("Source-blind acceptance cannot receive shared guidance")
        acceptance.instructions(job)
    current = "effective_context" in seat
    if current:
        expected = "" if "acceptance" in job else seat["effective_instructions"]
        if job.get("seat_instructions") != expected:
            raise ValueError("The job instructions differ from the approved seat guidance")
    elif "seat_instructions" in job:
        raise ValueError("The job instructions differ from the approved seat guidance")
    if "context" not in job and "context" not in seat and not current:
        return  # Approved before seat policies were introduced.
    if job.get("context") != manifest(seat, job):
        raise ValueError("The job context differs from the approved seat policy")
    if (job["files"] or job["paths"]) and not includes(job, "source"):
        raise ValueError("The job manifest contains excluded source")


def includes(job, group):
    return "context" not in job or group in job["context"]["effective"]


def selected(job, group):
    return "context" not in job or group in job["context"]["selected"]


def isolated_workspace(seat, job):
    return ("acceptance" in job or integration.native_acp(seat["effective"].get("harness")) or
            (seat["effective"].get("harness") == "codex"
             and not selected(job, "source")))


def scratch_parent(project):
    parent = Path(tempfile.gettempdir()).resolve(strict=True)
    ancestry = (parent, *parent.parents)
    if project in ancestry or any((path / ".git").exists() for path in ancestry):
        raise ValueError("Isolated job context needs a scratch directory outside Git projects")
    return parent


def content_dependencies(job):
    if "graph_routes" in job and job["kind"] == "tool":
        return []
    order_only = job.get("context", {}).get("order_only_dependencies", ())
    return [key for key in job["needs"] if key not in order_only
            and job.get("graph_routes", {}).get(key, {}).get("pass_on") != "assignment-only"]


def proof(run, job, attempt, prompt_sha256):
    validate(HASH, prompt_sha256, "job prompt digest")
    content = dict(version=CONTEXT_VERSION, run=run, job=job["id"], attempt=attempt,
                   input_manifest_sha256=digest(job), prompt_sha256=prompt_sha256)
    return dict(id=digest(content), **content)
