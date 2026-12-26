"""Apollo Cast local setup and run commands. Requires Python 3.8 or newer."""

import argparse
import shutil
import sqlite3
import stat
import sys
from pathlib import Path


STATE = Path(".orchestrate")
RUNS = STATE / "runs"
HARNESSES = ("codex", "claude", "copilot")
SELECTIONS = ("workspace", *HARNESSES)


def marker(harness):
    return STATE / "harnesses" / (harness + ".enabled")


def entries_for(selections):
    """List every permitted change, including shared parents, in creation order."""
    entries = {STATE: "directory"}
    if "workspace" in selections:
        entries[RUNS] = "directory"
    for harness in HARNESSES:
        if harness in selections:
            entries[STATE / "harnesses"] = "directory"
            entries[marker(harness)] = "empty file"
    return entries


def exists_as(project, relative, kind):
    path = project / relative
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"{relative} is a link or redirected path")
    if kind == "directory" and stat.S_ISDIR(info.st_mode):
        return True
    if kind == "empty file" and stat.S_ISREG(info.st_mode) and info.st_size == 0:
        return True
    raise ValueError(f"{relative} already exists; expected {kind}")


def doctor(project):
    # `python -I orchestrate.py doctor` must import only this checkout.
    from run_engine import integration

    print(f"verified: Python {sys.version.split()[0]} is running")
    git_status = "executable detected" if shutil.which("git") else "executable not detected"
    print(f"Git: {git_status}")
    present = {
        path: exists_as(project, path, kind)
        for path, kind in entries_for(SELECTIONS).items()
    }
    if present[RUNS]:
        print(f"configured: local run directory {RUNS}")
    else:
        print("workspace: not prepared; preview with prepare --select workspace")

    blocked = False
    inventory = integration.inventory()
    for row in inventory["harnesses"]:
        harness = row["harness"]
        selected = present.get(marker(harness), False)
        installation = row["installation"]
        detected = installation["detected"]
        requirement = "selected" if selected else "optional"
        discovery = "executable detected" if detected else "executable not detected"
        if selected and not detected:
            requirement = "blocked: selected"
            blocked = True
        print(f"{harness} ({requirement}): {discovery}")
        if installation["status"] == "launcher-only":
            print("  Shell launcher detected; no supported native execution route.")
        elif installation["status"] == "invalid-override":
            print("  The explicit executable location is invalid; no PATH fallback was used.")
        print(f"  Route: {row['state']}. {row['reason']}")
    host = inventory["host"]
    print(f"Process lifecycle: {host['backend']}; managed containment " +
          ("available" if host["available"] else "unqualified"))
    if host["reason"]:
        print(host["reason"])
    print("OpenChamber: underlying OpenCode instance not paired; no service scan performed")
    print("unverified: harness versions, sign-in, permissions and MCP tools")
    return 1 if blocked else 0


def prepare(project, selections, apply):
    entries = entries_for(selections)
    # Check the whole selection before creating any part of it.
    pending = []
    for path, kind in entries.items():
        if exists_as(project, path, kind):
            print(f"exists: {kind} {path}")
        else:
            print(f"would create: {kind} {path}")
            pending.append(path)
    if not pending:
        print("Nothing outstanding for this selection.")
        return
    if not apply:
        print("Preview only. To approve, repeat with explicit --select options and --apply.")
        return

    for path in pending:
        kind = entries[path]
        # Recheck parents before touching a child, including on a partial retry.
        for parent in reversed(path.parents):
            if parent != Path(".") and not exists_as(project, parent, "directory"):
                raise ValueError(f"{parent} disappeared; preview again")
        try:
            if kind == "directory":
                (project / path).mkdir(mode=0o700)
            else:
                (project / path).touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            # Another prepare may have created the same entry since the preview.
            if not exists_as(project, path, kind):
                raise ValueError(f"{path} changed during preparation; preview again")
            print(f"exists: {kind} {path}")
        else:
            print(f"created: {kind} {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("doctor", help="check setup without making changes",
                                allow_abbrev=False)
    setup = commands.add_parser("prepare", help="preview or apply project-local setup",
                                allow_abbrev=False)
    trial = commands.add_parser("integration-check", help="explicit local ACP startup qualification (no prompt)",
                                allow_abbrev=False)
    trial.add_argument("--harness", required=True, choices=("copilot", "cline", "opencode"))
    trial.add_argument("--approve-local-probe", action="store_true",
                       help="trust the installed executable for a disposable-home startup probe; not a sandbox")
    version = commands.add_parser("integration-version", help="explicit local CLI version check (no prompt)",
                                  allow_abbrev=False)
    version.add_argument("--harness", required=True, choices=("codex", "claude", "copilot", "cline", "opencode"))
    version.add_argument("--approve-local-probe", action="store_true",
                         help="trust the installed executable for a disposable version probe")
    preflight = commands.add_parser("integration-preflight", help="run the local dispatch checks without a model prompt",
                                    allow_abbrev=False)
    preflight.add_argument("--harness", required=True, choices=("codex", "claude", "copilot", "cline", "opencode"))
    preflight.add_argument("--approve-local-probe", action="store_true",
                           help="trust this installation for version and applicable local sign-in or metadata checks")
    for diagnostic in (trial, version, preflight):
        diagnostic.add_argument("--stamp", help="inventory preflight_stamp for runtime checks, version_stamp for version or capability checks")
    inventory = commands.add_parser("integrations", help="metadata-only local integration inventory", allow_abbrev=False)
    runtime = commands.add_parser("runtime-check", help="metadata-only native runtime request check", allow_abbrev=False)
    runtime.add_argument("--harness", required=True)
    for key in ("provider", "model", "reasoning"):
        runtime.add_argument("--" + key)
    runtime.add_argument("--job-kind", choices=("harness", "edit"), default="harness")
    runtime.add_argument("--include-declarations", action="store_true", help="include current previously consented model declarations")
    credential = commands.add_parser("integration-credential", help="explicit project credential metadata check", allow_abbrev=False)
    credential.add_argument("--harness", choices=("claude",), required=True)
    credential.add_argument("--approve-metadata-check", action="store_true")
    interfaces = [check, setup, trial, version, preflight, inventory, runtime, credential]
    for name, help_text in (("assignment", "create and edit local assignments"),
                            ("ticket", "compatibility alias for assignment"),
                            ("capability", "inspect native metadata and manage explicitly selected shared guidance"),
                            ("profile", "save and reuse team templates"),
                            ("ui", "open the visual Team Builder"),
                            ("tool", "inspect, prepare, verify or run pinned project tools"),
                            ("plan", "preview and approve an assignment execution plan"),
                            ("run", "start, inspect or control an approved local run"),
                            ("task", "inspect and control durable task ownership"),
                            ("amend", "preview or approve selective rework of a reviewed candidate"),
                            ("context", "manage scoped memory and private task context"),
                            ("agent", "manage project agents and their availability"),
                            ("quota", "inspect and configure shared account usage limits"),
                            ("trial", "preview, run or replay paired no-paid local-check fixtures"),
                            ("research", "register and compare controlled research experiments"),
                            ("mcp", "serve and manage scoped external delegation proposals"),
                            ("review", "verify, decide or export a reviewed run handoff"),
                            ("patch-check", "verify an exported patch against a second checkout"),
                            ("intake", "preview or import an external issue as a local assignment")):
        sub = commands.add_parser(name, help=help_text, allow_abbrev=False)
        interfaces.append(sub)
        if sys.argv[1:2] == [name]:
            # Isolated mode omits the script directory. Load only this checkout's modules.
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            sys.dont_write_bytecode = True
            if name == "tool":
                from tool_catalog.cli import configure, execute
            elif name in ("plan", "run"):
                from run_engine.cli import configure, execute
            elif name == "task":
                from run_engine.task_cli import configure, execute
            elif name == "context":
                from run_engine.task_context import configure, execute
            elif name == "agent":
                from run_engine.agents import configure, execute
            elif name == "quota":
                from run_engine.usage_limits import configure, execute
            elif name == "mcp":
                from run_engine.delegation_mcp import configure, execute
            elif name == "trial":
                from run_engine.trials import configure, execute
            elif name == "research":
                from run_engine.research import configure, execute
            elif name == "review":
                from run_engine.review import configure, execute
            elif name == "amend":
                from run_engine.amendment import configure, execute
            elif name == "patch-check":
                from run_engine.delivery import configure, execute
            elif name == "capability":
                from team_builder.capability_cli import configure, execute
            elif name == "intake":
                from issue_intake.cli import configure, execute
            else:
                from team_builder.app import configure, execute
            configure(sub, "ticket" if name == "assignment" else name)
    for command in interfaces:
        command.add_argument("--project", type=Path,
                             help="existing project directory (default: current directory)")
    setup.add_argument("--select", choices=SELECTIONS, action="append",
                       help="repeat for each desired change (preview defaults to workspace)")
    setup.add_argument("--apply", action="store_true", help="create the selected entries")
    args = parser.parse_args()
    if args.command in ("integration-check", "integration-version", "integration-preflight") and not args.approve_local_probe:
        (trial if args.command == "integration-check" else preflight if args.command == "integration-preflight" else version).error("--approve-local-probe is required; this launches the trusted installed executable")
    if args.command == "integration-credential" and not args.approve_metadata_check:
        credential.error("--approve-metadata-check is required")
    if args.command == "prepare" and args.apply and not args.select:
        setup.error("--apply requires at least one explicit --select")
    try:
        try:
            project = (args.project or Path.cwd()).resolve(strict=True)
        except RuntimeError as error:  # pathlib before 3.13 reports symlink loops this way.
            raise ValueError("the selected project path could not be resolved") from error
        if not project.is_dir():
            raise ValueError("the selected project must be an existing directory")
        if args.command == "assignment":
            args.command = "ticket"
        if args.command in ("ticket", "profile", "ui", "tool", "plan", "run", "task", "context", "agent", "quota", "trial", "research", "amend", "review", "patch-check", "intake", "mcp", "capability"):
            return execute(args, project) or 0
        if args.command in ("integrations", "runtime-check", "integration-check", "integration-version", "integration-preflight", "integration-credential"):
            import json
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            sys.dont_write_bytecode = True
            from run_engine import integration
            if args.command == "integrations":
                result = integration.overview()
                code = 0
            elif args.command == "integration-preflight":
                row = next(item for item in integration.overview()["harnesses"] if item["harness"] == args.harness)
                stamp = args.stamp if args.stamp is not None else row["preflight_stamp"]
                result = integration.preflight(project, args.harness, stamp, args.approve_local_probe)
                code = int(result["state"] == "blocked")
            elif args.command == "integration-credential":
                result = integration.credential_check(project, args.harness, args.approve_metadata_check)
                code = int(result["credential_state"] != "present")
            elif args.command == "runtime-check":
                settings = {key: getattr(args, key) for key in ("harness", "provider", "model", "reasoning")
                            if getattr(args, key) is not None}
                result = integration.runtime_preview(settings, args.job_kind)
                if args.include_declarations:
                    from team_builder import native_catalog
                    result["model_declarations"] = native_catalog.model_candidates(project, result["harness"])
                code = int(result["status"] == "blocked")
            else:
                row = next(item for item in integration.overview()["harnesses"] if item["harness"] == args.harness)
                stamp = args.stamp if args.stamp is not None else row["version_stamp"]
                if not stamp:
                    raise ValueError("No supported executable revision. Check integrations first.")
                if args.command == "integration-version":
                    result = integration.version_check(args.harness, stamp, args.approve_local_probe)
                    code = int(result["version_status"] != "observed" or result["version_compatibility"] == "mismatch")
                else:
                    result = integration.capability_check(args.harness, stamp, args.approve_local_probe)
                    # Preserve the CLI's historical state field, while exposing
                    # the exact same sanitized advertisement as the web UI.
                    result["observation_state"] = result["state"]
                    result["state"] = result["probe_state"]
                    result.update(managed_execution="not-qualified", native_auth="not-checked",
                                  capabilities={key: {"advertised": True, "not-advertised": False}.get(item["state"])
                                                for key, item in result["advertisements"].items()} if result["state"] == "initialized" else None,
                                  reason=None if result["state"] == "initialized" else "Local ACP startup not verified.")
                    code = int(result["state"] != "initialized")
            print(json.dumps(result))
            return code
        print(f"Project: {project}")
        if args.command == "doctor":
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            sys.dont_write_bytecode = True
            return doctor(project)
        prepare(project, args.select or ["workspace"], args.apply)
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"blocked: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
