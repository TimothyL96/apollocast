"""POSIX project instruction link receipts. Never follow a destination to claim it."""

from contextlib import contextmanager
import json
import os
import re
import stat
import uuid

from orchestrate import STATE
from tool_catalog.checks import digest
from . import guidance_paths as paths
from .store import Conflict

TARGET = "CLAUDE.md"


@contextmanager
def private(directory, token, *, create=False):
    if not re.fullmatch(r"link-[a-f0-9]{32}", token):
        raise Conflict("Invalid link receipt")
    with paths.directory(directory, STATE.as_posix()) as parent:
        if create:
            paths.mkdir(parent, token)
        with paths.directory(parent, token) as handle:
            for fd in (directory, parent, handle):
                info = os.fstat(fd)
                if info.st_uid != os.geteuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                    raise Conflict("A project directory is no longer private to its owner")
            yield handle


def same(handle, name, receipt):
    info = paths.info(handle, name)
    return (stat.S_ISLNK(info.st_mode) and [info.st_dev, info.st_ino] == receipt["inode"]
            and os.readlink(name, dir_fd=handle) == receipt["source"])


def inspect(db, directory, doc):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_instruction'").fetchone():
        return None
    row = db.execute("SELECT document FROM native_instruction WHERE target=?", (TARGET,)).fetchone()
    if not row:
        return None
    receipt = json.loads(row[0])
    parent = os.fstat(directory)
    if (receipt["ref"] != doc["ref"] or receipt["revision"] != doc["revision"]
            or receipt["project_identity"] != [parent.st_dev, parent.st_ino]):
        return None
    try:
        with private(directory, receipt["token"]) as handle:
            if (same(directory, TARGET, receipt) and same(handle, "witness", receipt)
                    and paths.info(handle, "witness").st_nlink == 2):
                return receipt
    except (OSError, ValueError):
        pass
    return None


def create(db, directory, doc, link):
    """Keep a private hard link to the symlink inode, preventing reuse after replacement."""
    token = "link-" + uuid.uuid4().hex
    db.execute("CREATE TABLE IF NOT EXISTS native_instruction (target TEXT PRIMARY KEY, document TEXT NOT NULL)")
    with private(directory, token, create=True) as handle:
        os.symlink(link["source"], "witness", dir_fd=handle)
        info = paths.info(handle, "witness")
        receipt = dict(link, token=token, ref=doc["ref"], approval=digest(link), inode=[info.st_dev, info.st_ino])
        db.execute("INSERT OR REPLACE INTO native_instruction VALUES (?,?)", (TARGET, json.dumps(receipt)))
        try:
            os.link("witness", TARGET, src_dir_fd=handle, dst_dir_fd=directory, follow_symlinks=False)
        except OSError:
            os.unlink("witness", dir_fd=handle)
            raise
        if not same(directory, TARGET, receipt):
            raise Conflict("Link changed during registration. Inspect the project before continuing.")


def remove(db, directory, doc, approval):
    receipt = inspect(db, directory, doc)
    if not receipt or digest(receipt) != approval:
        raise Conflict("The managed link changed. Inspect setup again.")
    with private(directory, receipt["token"]) as handle:
        # Move first, then verify the identity of the object actually moved before removing it.
        name = "retiring-" + uuid.uuid4().hex
        os.rename(TARGET, name, src_dir_fd=directory, dst_dir_fd=handle)
        if not same(handle, name, receipt):
            try:
                os.link(name, TARGET, src_dir_fd=handle, dst_dir_fd=directory, follow_symlinks=False)
            except OSError:
                raise Conflict(f"Another entry won the race. Recover {STATE}/{receipt['token']}/{name}.") from None
            raise Conflict(f"Another entry was restored. Backup retained at {STATE}/{receipt['token']}/{name}.")
        os.unlink(name, dir_fd=handle)
        os.unlink("witness", dir_fd=handle)
        db.execute("DELETE FROM native_instruction WHERE target=?", (TARGET,))
    return dict(state="removed", target=TARGET, native_activation="unverified")
