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
    from harness_discovery import discover
    from run_engine import integration, process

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
    for harness in integration.ROUTES:
        selected = present.get(marker(harness), False)
        installation = discover(harness)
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
    host = process.capabilities()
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
    interfaces = [check, setup, trial]
    for name, help_text in (("assignment", "create and edit local assignments"),
                            ("ticket", "compatibility alias for assignment"),
                            ("profile", "save and reuse team templates"),
                            ("ui", "open the visual Team Builder"),
                            ("tool", "inspect, prepare, verify or run pinned project tools"),
                            ("plan", "preview and approve an assignment execution plan"),
                            ("run", "start, inspect or control an approved local run"),
                            ("amend", "preview or approve selective rework of a reviewed candidate"),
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
    if args.command == "integration-check" and not args.approve_local_probe:
        trial.error("--approve-local-probe is required; this launches the trusted installed executable")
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
        if args.command in ("ticket", "profile", "ui", "tool", "plan", "run", "trial", "research", "amend", "review", "patch-check", "intake", "mcp"):
            return execute(args, project) or 0
        if args.command == "integration-check":
            import json
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            sys.dont_write_bytecode = True
            from run_engine.acp_stdio import native_handshake
            result = native_handshake(args.harness, approved=args.approve_local_probe)
            print(json.dumps(dict(harness=args.harness, state=result.state, capabilities=result.capabilities,
                                  reason=result.reason, managed_execution="not-qualified", native_auth="not-checked")))
            return 0 if result.state == "initialized" else 1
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
