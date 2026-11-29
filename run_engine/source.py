"""Read approved Git objects without touching the user's working tree."""

import os
import re
import subprocess
import unicodedata

from tool_catalog.checks import OID, validate


MAX_CONTEXT = 64 * 1024
MAX_INPUT = 1024 * 1024
_PRIVATE = {".git", ".orchestrate", ".codex", ".claude", ".cursor", ".github",
            "agents.md", "claude.md", ".mcp.json", ".env"}
_RESERVED = re.compile(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$", re.I)


def git(project, *args, timeout=30, data=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_REPLACE_OBJECTS="1",
               GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    try:
        options = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
        process = subprocess.run(["git", "--no-pager", "-C", str(project), *args], env=env,
                                 capture_output=True, timeout=timeout, **options)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Git inspection timed out") from error
    if process.returncode:
        raise ValueError("Git could not read the project root or an approved commit object")
    return process.stdout


def head(project, *, timeout=30):
    lines = git(project, "rev-parse", "--show-prefix", "--is-inside-work-tree", "--verify", "HEAD^{commit}",
                timeout=timeout).splitlines()
    if len(lines) != 3 or lines[:2] != [b"", b"true"]:
        raise ValueError("Select a Git working-tree root")
    rev = lines[2].decode("ascii")
    validate(OID, rev, "Git commit ID")
    return rev


def require_commit(project, oid):
    validate(OID, oid, "Git commit ID")
    try:
        actual = git(project, "rev-parse", "--verify", oid + "^{commit}").decode("ascii").strip()
    except ValueError as error:
        raise ValueError("Scope checks require an existing Git commit for " + oid) from error
    if actual != oid:
        raise ValueError("Scope checks require an existing Git commit for " + oid)


def safe_path(path):
    if not isinstance(path, str) or not 0 < len(path) <= 240:
        raise ValueError("Snapshot paths must be literal, portable project-relative paths")
    for part in path.split("/"):
        basename = part.partition(".")[0].rstrip(" ")
        if (not part or part[-1] in " ." or part in (".", "..") or
                _RESERVED.fullmatch(basename) or any(c in part for c in '\\:*?<>|"~') or
                any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in part) or part.casefold() in _PRIVATE or
                part.casefold().startswith(".env.")):
            raise ValueError("Unsafe, host-configuring or private snapshot path: " + ascii(path))
    return path


def tree(project, rev, *, include_directories=False):
    entries = {}
    directories = ("-t",) if include_directories else ()
    for item in git(project, "ls-tree", "-r", "-z", "--full-tree", *directories, rev).split(b"\0"):
        if item:
            info, _, path = item.partition(b"\t")
            mode, _, oid = info.decode("ascii").split(" ")
            entries[path.decode("utf-8", errors="surrogateescape")] = (mode, oid)
    return entries


def file_entry(project, entries, path, limit):
    safe_path(path)
    mode, oid = entries.get(path, (None, None))
    if mode not in ("100644", "100755"):
        raise ValueError("Select an existing, regular committed file: " + path)
    size = int(git(project, "cat-file", "-s", oid))
    if size > limit:
        raise ValueError("Approved content exceeds its input limit: " + path)
    return dict(path=path, blob=oid, bytes=size)


def manifest(project, entries, rules, *, max_bytes=MAX_CONTEXT, max_files=128):
    if not isinstance(rules, list) or not 1 <= len(rules) <= 64:
        raise ValueError("Select one to 64 scoped snapshot paths")
    selected = set()
    for rule in rules:
        directory = isinstance(rule, str) and rule.endswith("/")
        safe_path(rule[:-1] if directory else rule)
        if directory:
            matches = {path for path, (mode, _) in entries.items() if path.startswith(rule) and mode != "040000"}
        else:
            matches = {rule} if rule in entries and entries[rule][0] != "040000" else set()
        if not matches:
            raise ValueError("Scope matches no committed content: " + rule)
        selected.update(matches)
        if len(selected) > max_files:
            raise ValueError(f"Snapshot file count exceeds its input limit of {max_files} files")
    # Also check path prefixes for case collisions on case-insensitive hosts.
    seen = {}
    for path in selected:
        safe_path(path)
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            old = seen.setdefault(unicodedata.normalize("NFC", prefix).casefold(), prefix)
            if old != prefix:
                raise ValueError("Snapshot paths collide on case-insensitive filesystems")
    if any(path in selected for path in seen.values() if any(
            path.startswith(parent + "/") for parent in selected)):
        raise ValueError("Snapshot contains incompatible file and directory paths")
    files = []
    budget = max_bytes
    for path in sorted(selected):
        item = file_entry(project, entries, path, budget)
        data = contents(project, item)
        if b"\0" in data:
            raise ValueError("Snapshots require UTF-8 text files: " + path)
        data.decode("utf-8")
        files.append(item)
        budget -= item["bytes"]
    return files


def contents(project, entry):
    validate(OID, entry["blob"], "Blob ID")
    data = git(project, "cat-file", "blob", entry["blob"])
    if len(data) != entry["bytes"]:
        raise ValueError("Approved blob size changed")
    return data
