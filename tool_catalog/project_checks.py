"""Approved project Python checks against selected files from one Git candidate."""

import os
import shutil
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from run_engine import process, source
from .checks import HASH, OID, REF, WORD, digest, obj, text_schema, validate


RECIPE = "project-python"
RUNTIME = "isolated-python-windows@1"
POSIX_RUNTIME = "local-python-posix-group@1"
RUNTIMES = {RUNTIME: "windows-job", POSIX_RUNTIME: "posix-process-group"}
LIMITS = dict(timeout_seconds=(1, 120), output_bytes=(1, 16 * 1024),
              work_bytes=(1, 8 * 1024 * 1024), work_entries=(3, 256))
STATES = {"exit", "cancelled", "deferred", "left-processes", "output-limit", "timeout", "work-limit"}
CHECKOUT_ENTRIES = 3  # The candidate and scratch directories and the reviewed script.
_DELETE_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8)


def _remove_readonly(remove, path, exc_info):
    error = exc_info[1]
    if isinstance(error, FileNotFoundError):
        return
    if getattr(error, "winerror", None) != 5 or remove not in (os.unlink, os.rmdir):
        raise error
    info = os.lstat(path)
    attributes = getattr(info, "st_file_attributes", 0)
    if (not attributes & stat.FILE_ATTRIBUTE_READONLY or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            (remove is os.unlink and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise error
    os.chmod(path, info.st_mode | stat.S_IWRITE)
    remove(path)


def _discard_workspace(root):
    for delay in (*_DELETE_RETRY_DELAYS, None):
        try:
            try:
                info = root.lstat()
            except FileNotFoundError:
                return
            if (not stat.S_ISDIR(info.st_mode) or
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("The project check working directory was replaced")
            shutil.rmtree(root, onerror=_remove_readonly)
            return
        except OSError as error:
            # Windows can briefly lock files even after the process tree has stopped.
            if delay is None or getattr(error, "winerror", None) not in (32, 33):
                raise
            time.sleep(delay)


@contextmanager
def _candidate_workspace():
    root = Path(tempfile.mkdtemp(prefix="apollo-project-check-"))
    contained = True
    try:
        yield root
    except process.ContainmentLost:
        contained = False
        raise
    finally:
        if contained:
            _discard_workspace(root)


def recipe(tool):
    return bool(tool and tool["recipe"] == RECIPE)


def default_runtime():
    return POSIX_RUNTIME if process.backend() == "posix-process-group" else RUNTIME


def require_execution(tool=None):
    runtime = default_runtime() if tool is None else tool["check"]["runtime"]
    if RUNTIMES.get(runtime) != process.backend() or not process.available():
        raise ValueError("The approved project check runtime is unavailable on this host; register a new version for this runtime")


def prepare(project, definition):
    if not isinstance(definition, dict) or set(definition) - {"runtime"} != {"ref", "description", "commit", "script", "paths", "limits"}:
        raise ValueError("Provide ref, description, commit, script, paths and limits for the project check")
    runtime = definition.get("runtime", default_runtime())
    if not isinstance(runtime, str) or runtime not in RUNTIMES:
        raise ValueError("Unsupported project check runtime")
    validate(REF, definition["ref"], "project check reference")
    validate(WORD, definition["description"], "project check description")
    paths = definition["paths"]
    if not isinstance(paths, list) or not 1 <= len(paths) <= 64:
        raise ValueError("Project check paths require one to 64 candidate file or directory paths")
    for path in paths:
        source.safe_path(path[:-1] if isinstance(path, str) and path.endswith("/") else path)
    if len(set(paths)) != len(paths):
        raise ValueError("Project check paths must be unique")
    limits = definition["limits"]
    if not isinstance(limits, dict) or set(limits) != set(LIMITS):
        raise ValueError("Provide timeout_seconds, output_bytes, work_bytes and work_entries limits")
    for name, (minimum, maximum) in LIMITS.items():
        if type(limits[name]) is not int or not minimum <= limits[name] <= maximum:
            raise ValueError(f"Project check {name} must be between {minimum} and {maximum}")
    script = source.safe_path(definition["script"])
    if not script.endswith(".py"):
        raise ValueError("Select a committed Python check script ending in .py")
    commit = definition["commit"]
    source.require_commit(project, commit)
    entry = source.file_entry(project, source.tree(project, commit), script, limits["work_bytes"])
    output = dict(text_schema(length=limits["output_bytes"]), minLength=0)
    limits_schema = obj(**{name: dict(type="integer", minimum=pair[0], maximum=pair[1])
                           for name, pair in LIMITS.items()})
    tool = dict(ref=definition["ref"], description=definition["description"], recipe=RECIPE, inputs=obj(commit=OID),
                outputs=obj(commit=OID, limits=limits_schema, state=text_schema("|".join(sorted(STATES))),
                            exit_status=dict(type="integer", nullable=True),
                            output_bytes=dict(type="integer", minimum=0, maximum=limits["output_bytes"]),
                            stdout=output, stderr=output),
                dependencies=["Git", "Python"],
                permissions=["execute reviewed project Python and selected candidate files under the local user account"],
                check=dict(commit=commit, script=entry, paths=paths, limits=limits, runtime=runtime))
    verify_definition(project, tool)
    return tool


def verify_definition(project, tool):
    check = tool["check"]
    script = check["script"]
    if not isinstance(check["runtime"], str) or check["runtime"] not in RUNTIMES:
        raise ValueError("Unsupported project check runtime")
    source.require_commit(project, check["commit"])
    entry = source.file_entry(project, source.tree(project, check["commit"]), script["path"],
                              check["limits"]["work_bytes"])
    if entry != script:
        raise ValueError("The approved check script differs from its pinned Git blob")
    raw = source.contents(project, entry)
    try:
        raw.decode("utf-8")
        compile(raw, script["path"], "exec", dont_inherit=True)
    except (SyntaxError, UnicodeError) as error:
        raise ValueError("The approved check script must be valid UTF-8 Python") from error
    return raw


def _environment(scratch):
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update({key: str(scratch) for key in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE")})
    return env


def _within_space(root, limits):
    remaining_bytes, remaining_entries = limits["work_bytes"], limits["work_entries"]
    pending = [root]
    try:
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    remaining_entries -= 1
                    if remaining_entries < 0:
                        return False
                    try:
                        # DirEntry.stat reports zero links on Windows. The full stat distinguishes hard links.
                        info = os.stat(entry.path, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        return False
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                        remaining_bytes -= info.st_size
                        if remaining_bytes < 0:
                            return False
                    else:
                        return False
    except OSError:
        return False
    return True


def _checkout(project, check, commit, candidate, script_bytes):
    source.require_commit(project, commit)
    entries = source.tree(project, commit)
    limits = check["limits"]
    # The input cap is checked before copying files into the working directory.
    files = source.manifest(project, entries, check["paths"], max_bytes=limits["work_bytes"] - len(script_bytes),
                            max_files=limits["work_entries"] - CHECKOUT_ENTRIES)
    destinations = [(candidate / entry["path"], entry) for entry in files]
    subdirectories = {parent for path, _ in destinations for parent in path.parents if candidate in parent.parents}
    if CHECKOUT_ENTRIES + len(files) + len(subdirectories) > limits["work_entries"]:
        raise ValueError("Approved project check inputs exceed the working-space limits")
    for destination, entry in destinations:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(source.contents(project, entry))


def evaluate(project, tool, commit, *, cancel=lambda: False, started=lambda evidence=None: True, attempt=None):
    require_execution(tool)
    check = tool["check"]
    raw = verify_definition(project, tool)
    limits = check["limits"]
    with _candidate_workspace() as root:
        candidate, scratch, script = root / "candidate", root / "scratch", root / "check.py"
        candidate.mkdir()
        scratch.mkdir()
        script.write_bytes(raw)
        _checkout(project, check, commit, candidate, raw)
        within_space = lambda: _within_space(root, limits)
        if not within_space():
            raise ValueError("Approved project check inputs exceed the working-space limits")
        argv = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(script), str(candidate)]
        result = process.observe(argv, cwd=candidate, env=_environment(scratch), timeout=limits["timeout_seconds"],
                                 output_limit=limits["output_bytes"], cancel=cancel, within_space=within_space,
                                 started=started, attempt=attempt)
    passed = result["state"] == "exit" and result["exit_status"] == 0
    return dict(disposition="pass" if passed else "fail", outputs=dict(commit=commit, limits=limits, **result))


def scheduled_receipt(project, tool, candidate, context, *, cancel, attempt, started=lambda evidence=None: True):
    commit = candidate["commit"]
    validate(OID, commit, "integrated commit")
    if context["revision"] != commit or context["attempt"] != attempt:
        raise ValueError("Scheduled project check ownership differs from its approved candidate or attempt")
    target = source.git(project, "rev-parse", "--verify", commit + "^{tree}").decode("ascii").strip()
    if candidate["target"] != target:
        raise ValueError("Scheduled project check Git tree differs from its approved candidate")
    result = evaluate(project, tool, commit, cancel=cancel, started=started, attempt=attempt)
    receipt = dict(context, tool=tool["ref"], input_sha256=digest(dict(commit=commit)), candidate=candidate["id"],
                   commit=commit, target=target, check_sha256=digest(tool), **result)
    validate_receipt(tool, candidate, receipt)
    return receipt


def validate_receipt(tool, candidate, receipt):
    commit = candidate["commit"]
    expected = dict(candidate=candidate["id"], commit=commit, target=candidate["target"], revision=commit,
                    tool=tool["ref"], input_sha256=digest(dict(commit=commit)), check_sha256=digest(tool))
    validate(HASH, expected["candidate"], "integrated candidate ID")
    validate(OID, expected["commit"], "integrated commit")
    validate(OID, expected["target"], "integrated tree")
    outputs = receipt["outputs"]
    validate(tool["outputs"], outputs, "project check output")
    if (any(receipt.get(key) != value for key, value in expected.items()) or
            outputs.get("commit") != commit or outputs.get("limits") != tool["check"]["limits"]):
        raise ValueError("Project check receipt belongs to a different candidate or definition")
    state, exit_status, count = outputs["state"], outputs["exit_status"], outputs["output_bytes"]
    completed = state in ("exit", "left-processes")
    passed = state == "exit" and exit_status == 0
    if (completed != (exit_status is not None) or len(outputs["stdout"]) + len(outputs["stderr"]) > count or
            receipt["disposition"] != ("pass" if passed else "fail")):
        raise ValueError("Project check receipt has invalid bounded results")
