"""One topology registry for an OS user's local Apollo Cast workspaces."""

import os
import sqlite3
import stat
import threading
import time
from collections import namedtuple
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from orchestrate import RUNS
from tool_catalog.checks import digest


Admission = namedtuple("Admission", "run journal_id pid identity owner checkpoint")
JOURNAL_MISMATCH = "The workspace journal is missing or no longer matches its active admissions"
UNTRACKED_ADMISSION = "A legacy admission is missing evidence needed to verify workspace capacity"
# Registry transactions may also write to the attached workspace journal.
WRITE_LOCK = threading.RLock()


def account_state_dir():
    # Use the OS account's location so changing shell environment variables cannot
    # create a second registry for the same user.
    if os.name == "nt":
        import ctypes
        import uuid

        ole = ctypes.WinDLL("ole32")
        shell = ctypes.WinDLL("shell32")
        ole.CoInitializeEx.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
        ole.CoInitializeEx.restype = ctypes.c_long
        ole.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
        ole.CoTaskMemFree.restype = None
        shell.SHGetKnownFolderPath.argtypes = (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_void_p))
        shell.SHGetKnownFolderPath.restype = ctypes.c_long
        status = ole.CoInitializeEx(None, 2)
        # RPC_E_CHANGED_MODE means the calling thread already has a COM apartment.
        if status < 0 and status != -2147417850:
            raise OSError("Could not initialize the Windows account path resolver")
        pointer = ctypes.c_void_p()
        try:
            key = uuid.UUID("f1b32785-6fba-4fcf-9d55-7b8e7f157091")  # FOLDERID_LocalAppData
            folder = (ctypes.c_uint32 * 4).from_buffer_copy(key.bytes_le)
            if shell.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(pointer)) < 0 or not pointer:
                raise OSError("Could not locate the Windows account's local application data")
            return Path(ctypes.wstring_at(pointer)) / "ApolloCast"
        finally:
            ole.CoTaskMemFree(pointer)
            if status >= 0:
                ole.CoUninitialize()

    import pwd

    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".apollo-cast"
    except KeyError as error:
        raise OSError("Could not locate the OS account's home directory") from error


def registry_path():
    return account_state_dir() / "workspaces.sqlite3"


def redirected(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def checked_database(path):
    invalid = "Execution database and sidecars must be regular local files"
    for suffix in ("", "-journal", "-wal", "-shm"):
        entry = path.with_name(path.name + suffix)
        retries = 3 if suffix else 0
        for retries_left in range(retries, -1, -1):
            try:
                info = entry.lstat()
            except FileNotFoundError as error:
                if getattr(error, "winerror", None) not in (None, 2, 3):
                    raise
                break
            except OSError as error:
                if not retries_left or getattr(error, "winerror", None) not in (5, 32, 303):
                    raise
            else:
                if not stat.S_ISREG(info.st_mode) or redirected(info):
                    raise ValueError(invalid)
                if info.st_nlink == 1:
                    break
                if info.st_nlink != 0 or not retries_left:
                    raise ValueError(invalid)
            # A sidecar being unlinked can report zero links while SQLite
            # settles. Windows may also report delete-pending access errors.
            # Recheck only bounded transient cases and fail closed otherwise.
            time.sleep(0.01)
    return path


@contextmanager
def connection(*, write, workspace=None):
    with (WRITE_LOCK if write else nullcontext()), _connection(write=write, workspace=workspace) as db:
        yield db


@contextmanager
def _connection(*, write, workspace):
    path = registry_path()
    if write:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        folder = path.parent.lstat()
    except FileNotFoundError:
        yield None
        return
    if not stat.S_ISDIR(folder.st_mode) or redirected(folder):
        raise ValueError("Workspace registry must be in a regular account-local directory")
    checked_database(path)
    if not write and not path.exists():
        yield None
        return
    uri = str(path) if write else path.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        if workspace is not None:
            execution = checked_database(workspace / RUNS / "execution.sqlite3")
            try:
                db.execute("ATTACH DATABASE ? AS execution_log", (execution.as_uri() + "?mode=rw",))
            except sqlite3.Error as error:
                raise ValueError(JOURNAL_MISMATCH) from error
            for schema in ("main", "execution_log"):
                if (db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete" or
                        db.execute(f"PRAGMA {schema}.synchronous").fetchone()[0] < 2):
                    raise ValueError("Execution requires durable rollback journals for the registry and workspace")
        if write:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS roots (key TEXT PRIMARY KEY, location TEXT)")
            if "location" not in {row[1] for row in db.execute("PRAGMA table_info(roots)")}:
                db.execute("ALTER TABLE roots ADD COLUMN location TEXT")
            db.execute("CREATE TABLE IF NOT EXISTS admissions (run TEXT PRIMARY KEY, "
                       "root TEXT NOT NULL REFERENCES roots(key), pid INTEGER NOT NULL, journal_id TEXT)")
            columns = {row[1] for row in db.execute("PRAGMA table_info(admissions)")}
            for column in ("journal_id", "identity", "owner", "checkpoint", "issue"):
                if column not in columns:
                    db.execute(f"ALTER TABLE admissions ADD COLUMN {column} TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS admissions_root ON admissions(root)")
        if workspace is not None:
            db.row_factory = sqlite3.Row
        yield db


def key_for(path):
    return Path(os.path.normcase(path)).as_posix()


def absent_journal(workspace):
    """Absence requires an ordinary path, with no journal files or sidecars left."""
    runs = workspace / RUNS
    for path in (*reversed(runs.parents), runs):
        try:
            info = path.lstat()
        except FileNotFoundError as error:
            return path.parent != path and getattr(error, "winerror", None) in (None, 2, 3)
        except OSError:
            return False
        if not stat.S_ISDIR(info.st_mode) or redirected(info):
            return False
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            (runs / ("execution.sqlite3" + suffix)).lstat()
        except FileNotFoundError as error:
            if getattr(error, "winerror", None) in (None, 2, 3):
                continue
            return False
        except OSError:
            return False
        return False
    return True


def retire(db, key):
    if db.execute("SELECT 1 FROM admissions WHERE root=? LIMIT 1", (key,)).fetchone():
        return False
    location = db.execute("SELECT location FROM roots WHERE key=?", (key,)).fetchone()[0]
    if not location:
        return False
    workspace = Path(location)
    if not workspace.is_absolute() or key_for(workspace) != key or not absent_journal(workspace):
        return False
    db.execute("DELETE FROM roots WHERE key=?", (key,))
    return True


def require_nonoverlap(db, query, params, message, *, reclaim):
    while True:
        row = db.execute(query, params).fetchone()
        if row is None:
            return
        if not reclaim or not retire(db, row[0]):
            raise ValueError(message)


def check_overlap(db, workspace, *, reclaim=False):
    parents = tuple(key_for(parent) for parent in workspace.parents)
    if parents:
        placeholder = ",".join("?" for _ in parents)
        require_nonoverlap(db, f"SELECT key FROM roots WHERE key IN ({placeholder}) LIMIT 1", parents,
                           "This scope is inside a different configured workspace", reclaim=reclaim)
    key = key_for(workspace)
    prefix = key.rstrip("/") + "/"
    # '/' immediately precedes '0' in SQLite's binary collation. This indexed
    # range matches all descendants, including directory names with SQL wildcards.
    require_nonoverlap(db, "SELECT key FROM roots WHERE key>=? AND key<? AND key<>? LIMIT 1",
                       (prefix, prefix[:-1] + "0", key),
                       "This workspace contains a different configured workspace", reclaim=reclaim)
    return key


def active_admissions(db, key):
    return tuple(Admission(*row) for row in db.execute(
        "SELECT run,journal_id,pid,identity,owner,checkpoint FROM admissions WHERE root=?", (key,)))


def checkpoint(db, run):
    execution = db.execute("SELECT state,owner FROM execution WHERE id=?", (run,)).fetchone()
    attempts = db.execute("SELECT id,job,state,result,evidence FROM attempts WHERE run=? ORDER BY id", (run,))
    record = [tuple(execution), [tuple(row) for row in attempts]]
    from . import task_inbox, tasks

    reference = tasks.run_reference(db, run)
    link = tasks.linked(db, run)
    if reference or link is not None:
        actions = db.execute("SELECT * FROM task_actions WHERE run=? ORDER BY id", (run,))
        record.append([tuple(row) for row in db.execute("SELECT * FROM run_agents WHERE run=? ORDER BY seat", (run,))])
        record.extend((reference, tuple(link) if link is not None else None, [tuple(row) for row in actions]))
    deliveries = task_inbox.delivery_checkpoint(db, run)
    if deliveries:
        record.append(deliveries)
    return digest(record)


def save_checkpoint(db, admission):
    db.execute("UPDATE admissions SET checkpoint=?,issue=NULL WHERE run=? AND owner=?",
               (checkpoint(db, admission.run), admission.run, admission.owner))


def release(db, admission):
    db.execute("DELETE FROM admissions WHERE run=? AND owner=?", (admission.run, admission.owner))


def verify_journal(db, workspace, admissions, *, required=None, schema="main"):
    """Confirm this file and its run rows before using it as the admission ledger."""
    mismatch = JOURNAL_MISMATCH
    path = workspace / RUNS / "execution.sqlite3"
    try:
        before = checked_database(path).stat()
        if not admissions and not db.execute(
                f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name='journal_identity'").fetchone():
            raise ValueError("This journal needs a generation. Repeat plan --approve with the existing digest.")
        generation = db.execute("SELECT generation FROM journal_identity WHERE id=1").fetchone()
        if not generation or not before.st_ino:
            raise ValueError(mismatch)
        signature = f"{before.st_dev}:{before.st_ino}:{generation[0]}"
        if any(admission.journal_id != signature for admission in admissions):
            raise ValueError(mismatch)
        expected = [admission.run for admission in admissions]
        if required is not None and required not in expected:
            expected.append(required)
        for run in expected:
            if not db.execute("SELECT 1 FROM execution WHERE id=?", (run,)).fetchone():
                raise ValueError(mismatch)
        for admission in admissions:
            if admission.checkpoint is not None and checkpoint(db, admission.run) != admission.checkpoint:
                raise ValueError(mismatch)
        after = path.stat()
        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ValueError(mismatch)
    except (OSError, sqlite3.Error) as error:
        raise ValueError(mismatch) from error
    return signature


def read_journal(workspace, admissions, *, required=None):
    path = checked_database(workspace / RUNS / "execution.sqlite3")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as db, db:
            db.execute("BEGIN")
            return verify_journal(db, workspace, admissions, required=required)
    except sqlite3.Error as error:
        raise ValueError("The workspace journal is missing or could not be opened for admission") from error


@contextmanager
def approve(workspace):
    with connection(write=True) as db:
        key = check_overlap(db, workspace, reclaim=True)
        admissions = active_admissions(db, key)
        if admissions:
            read_journal(workspace, admissions)
        db.execute("INSERT OR IGNORE INTO roots(key,location) VALUES (?,?)", (key, str(workspace)))
        db.execute("UPDATE roots SET location=? WHERE key=? AND location IS NULL", (str(workspace), key))
        yield admissions


def require(workspace):
    with connection(write=False) as db:
        if db is not None:
            db.execute("BEGIN")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='roots'").fetchone():
                key = check_overlap(db, workspace)
                if db.execute("SELECT 1 FROM roots WHERE key=?", (key,)).fetchone():
                    return
    raise ValueError("Workspace registration is required. Repeat plan --approve with the previewed digest.")


def inspect(db, workspace, run=None):
    key = check_overlap(db, workspace)
    if not db.execute("SELECT 1 FROM roots WHERE key=?", (key,)).fetchone():
        raise ValueError("Workspace registration changed before this run could start")
    admissions = active_admissions(db, key)
    signature = verify_journal(db, workspace, admissions, required=run, schema="execution_log")
    return key, signature, admissions


def require_tracked(admissions):
    if any(admission.checkpoint is None for admission in admissions):
        raise ValueError(UNTRACKED_ADMISSION)


def reserve(db, run, key, signature, owner, identity):
    admission = Admission(run, signature, os.getpid(), identity, owner, None)
    db.execute("INSERT INTO admissions(run,root,pid,journal_id,identity,owner) VALUES (?,?,?,?,?,?)",
               (run, key, admission.pid, signature, identity, owner))
    save_checkpoint(db, admission)
    return admission


def record_issue(workspace, run, issue):
    with connection(write=True) as db:
        db.execute("UPDATE admissions SET issue=? WHERE root=? AND run=?", (issue, key_for(workspace), run))


def issue(workspace, run):
    with connection(write=False) as db:
        if db is None or "issue" not in {row[1] for row in db.execute("PRAGMA table_info(admissions)")}:
            return None
        record = db.execute("SELECT issue FROM admissions WHERE root=? AND run=?",
                            (key_for(workspace), run)).fetchone()
        return record[0] if record else None
