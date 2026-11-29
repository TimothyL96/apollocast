"""Account-local storage for the Windows Anthropic API route."""

import ctypes
import hashlib
import os
import re
import secrets
import sqlite3
import stat
import threading
from contextlib import closing, contextmanager
from ctypes import wintypes
from pathlib import Path

from . import registration


MAX_KEY_BYTES = 4096
_MAX_BLOB_BYTES = 65536
_REVISION = re.compile(r"[0-9a-f]{32}")
_CURRENT_REVISION = object()
_LOCK = threading.RLock()
_UNAVAILABLE = "The local Anthropic API key store is unavailable."
_KEY_FORMAT = f"Enter an Anthropic API key of up to {MAX_KEY_BYTES} printable characters without spaces."


class ProviderKeyUnavailable(ValueError):
    pass


class ProviderKeyConflict(ValueError):
    pass


class _DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def _windows():
    return os.name == "nt"


def _project_scope(project, expected_identity=None):
    try:
        path = Path(project)
        resolved = path.resolve(strict=True)
        info = resolved.stat()
        if (not path.is_absolute() or registration.key_for(path) != registration.key_for(resolved)
                or not stat.S_ISDIR(info.st_mode) or not info.st_ino):
            raise ValueError()
        if expected_identity is not None and (info.st_dev, info.st_ino) != expected_identity:
            raise ValueError()
        identity = f"{registration.key_for(resolved)}\0{info.st_dev}\0{info.st_ino}"
        # The same scope indexes the encrypted record and binds DPAPI to this project and provider.
        scoped_identity = b"Apollo Cast\0provider-keys\0anthropic\0v1\0" + identity.encode("utf-8", "surrogatepass")
        return hashlib.sha256(scoped_identity).digest()
    except (OSError, TypeError, ValueError, RuntimeError):
        raise ProviderKeyUnavailable(_UNAVAILABLE) from None


def _account_path(project):
    root = registration.account_state_dir()
    if not root.is_absolute() or root == project or project in root.parents:
        raise ProviderKeyUnavailable(_UNAVAILABLE)
    if os.name == "nt":
        drive_type = ctypes.WinDLL("kernel32").GetDriveTypeW
        drive_type.argtypes = (wintypes.LPCWSTR,)
        drive_type.restype = wintypes.UINT
        if root.anchor.startswith("\\\\") or drive_type(root.anchor) != 3:  # DRIVE_FIXED
            raise ProviderKeyUnavailable(_UNAVAILABLE)
    for parent in reversed(root.parents):
        _check_directory(parent)
    return root / "provider-keys.sqlite3"


def _check_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or registration.redirected(info):
        raise ProviderKeyUnavailable(_UNAVAILABLE)


def _present(path):
    try:
        path.lstat()
        return True
    except FileNotFoundError as error:
        if getattr(error, "winerror", None) not in (None, 2, 3):
            raise
        return False


@contextmanager
def _connection(project, *, write=False, create=False):
    try:
        with _LOCK:
            path = _account_path(project)
            if create:
                path.parent.mkdir(mode=0o700, exist_ok=True)
            if _present(path.parent):
                _check_directory(path.parent)
                registration.checked_database(path)
            existed = _present(path)
            # The store uses only SQLite's durable rollback journal.
            if (any(_present(path.with_name(path.name + suffix)) for suffix in ("-wal", "-shm"))
                    or (not existed and _present(path.with_name(path.name + "-journal")))):
                raise ProviderKeyUnavailable(_UNAVAILABLE)
            if not existed and not create:
                yield None
                return
            mode = "ro" if not write else "rw" if existed else "rwc"
            with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=5)) as db, db:
                if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
                    raise ProviderKeyUnavailable(_UNAVAILABLE)
                if write:
                    db.execute("PRAGMA synchronous=FULL")
                    db.execute("PRAGMA secure_delete=ON")
                    if not existed:
                        db.execute("BEGIN IMMEDIATE")
                        db.execute("CREATE TABLE IF NOT EXISTS provider_keys ("
                                   "scope BLOB PRIMARY KEY NOT NULL, revision TEXT NOT NULL, ciphertext BLOB NOT NULL)")
                        db.commit()
                    db.execute("BEGIN IMMEDIATE")
                yield db
    except (ProviderKeyConflict, ProviderKeyUnavailable):
        raise
    except (OSError, sqlite3.Error, RuntimeError, ValueError):
        raise ProviderKeyUnavailable(_UNAVAILABLE) from None


def _crypt(value, scope, *, protect):
    """Use the current user's DPAPI keys, with no interactive prompts."""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    free = kernel32.LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    if protect:
        call = crypt32.CryptProtectData
        description_type = wintypes.LPCWSTR
        bound = _MAX_BLOB_BYTES
        buffer = (ctypes.c_char * len(value)).from_buffer(value)
    else:
        call = crypt32.CryptUnprotectData
        description_type = ctypes.POINTER(wintypes.LPWSTR)
        bound = MAX_KEY_BYTES
        buffer = ctypes.create_string_buffer(value)
    data = _DataBlob(len(value), ctypes.addressof(buffer))
    entropy_buffer = ctypes.create_string_buffer(scope)
    entropy = _DataBlob(len(scope), ctypes.addressof(entropy_buffer))
    result = _DataBlob()
    pointer = ctypes.POINTER(_DataBlob)
    call.argtypes = (pointer, description_type, pointer, ctypes.c_void_p, ctypes.c_void_p,
                     wintypes.DWORD, pointer)
    call.restype = wintypes.BOOL
    try:
        if (not call(ctypes.byref(data), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(result))
                or not result.data or not 0 < result.size <= bound):
            raise ProviderKeyUnavailable(_UNAVAILABLE)
        output = ctypes.string_at(result.data, result.size)
        return output if protect else output.decode("ascii")
    finally:
        if result.data:
            if not protect:
                ctypes.memset(result.data, 0, result.size)
            free(result.data)


def _metadata(revision=None, *, supported=True):
    return dict(supported=supported, stored=revision is not None, revision=revision)


def _row(db, scope, *, ciphertext=False):
    if db is None:
        return None
    # Limit what SQLite copies into Python, including for a malformed database.
    revision = "CASE WHEN typeof(revision)='text' AND length(CAST(revision AS BLOB))=32 THEN revision END"
    fields = revision
    if ciphertext:
        fields += (", CASE WHEN typeof(ciphertext)='blob' AND length(ciphertext) BETWEEN 1 AND ? "
                   "THEN ciphertext END")
    params = (_MAX_BLOB_BYTES, scope) if ciphertext else (scope,)
    row = db.execute(f"SELECT {fields} FROM provider_keys WHERE scope=?", params).fetchone()
    if row is not None and (row[0] is None or not _REVISION.fullmatch(row[0]) or (ciphertext and row[1] is None)):
        raise ProviderKeyUnavailable(_UNAVAILABLE)
    return row


def _check_revision(db, scope, expected):
    record = _row(db, scope)
    if (record[0] if record else None) != expected:
        raise ProviderKeyConflict("The stored Anthropic API key changed. Refresh Provider access and try again.")


def _check_scope(project, scope):
    if _project_scope(project) != scope:
        raise ProviderKeyUnavailable(_UNAVAILABLE)


def _valid_key(value):
    return (isinstance(value, str) and 0 < len(value) <= MAX_KEY_BYTES
            and all("!" <= char <= "~" for char in value))


def _check_mutation(expected):
    if not _windows():
        raise ProviderKeyUnavailable(_UNAVAILABLE)
    if expected is not None and (not isinstance(expected, str) or not _REVISION.fullmatch(expected)):
        raise ValueError("Refresh Provider access to get the current key revision.")


def status(project, *, expected_identity=None):
    """Return metadata without selecting ciphertext or calling DPAPI."""
    if not _windows():
        return _metadata(supported=False)
    scope = _project_scope(project, expected_identity)
    with _connection(Path(project)) as db:
        record = _row(db, scope)
    _check_scope(project, scope)
    return _metadata(record[0] if record else None)


def save(project, value, expected_revision, *, expected_identity=None):
    """Encrypt and compare-and-swap a complete replacement key."""
    _check_mutation(expected_revision)
    if not _valid_key(value):
        raise ValueError(_KEY_FORMAT)
    scope = _project_scope(project, expected_identity)
    with _connection(Path(project), write=True, create=expected_revision is None) as db:
        _check_revision(db, scope, expected_revision)
        raw = bytearray(value, "ascii")
        try:
            ciphertext = _crypt(raw, scope, protect=True)
        finally:
            ctypes.memset(ctypes.addressof(ctypes.c_char.from_buffer(raw)), 0, len(raw))
        revision = secrets.token_hex(16)
        db.execute("INSERT OR REPLACE INTO provider_keys (scope, revision, ciphertext) VALUES (?, ?, ?)",
                   (scope, revision, ciphertext))
        _check_scope(project, scope)
    return _metadata(revision)


def forget(project, expected_revision, *, expected_identity=None):
    """Remove the key only if the caller still holds its revision."""
    _check_mutation(expected_revision)
    scope = _project_scope(project, expected_identity)
    with _connection(Path(project), write=True) as db:
        _check_revision(db, scope, expected_revision)
        if expected_revision is not None:
            db.execute("DELETE FROM provider_keys WHERE scope=?", (scope,))
        _check_scope(project, scope)
    return _metadata()


def credential_for_run(project, *, expected_revision=_CURRENT_REVISION):
    """Unprotect the selected credential at dispatch, or verify its expected absence."""
    if not _windows():
        if expected_revision is not _CURRENT_REVISION and expected_revision is not None:
            raise ProviderKeyUnavailable(_UNAVAILABLE)
        return None
    scope = _project_scope(project)
    value = None
    with _connection(Path(project)) as db:
        if db is not None:
            db.execute("BEGIN")
        if expected_revision is not _CURRENT_REVISION:
            _check_revision(db, scope, expected_revision)
        if expected_revision is not None:
            record = _row(db, scope, ciphertext=True)
            if record is not None:
                value = _crypt(record[1], scope, protect=False)
                if not _valid_key(value):
                    raise ProviderKeyUnavailable(_UNAVAILABLE)
        _check_scope(project, scope)
    return value
