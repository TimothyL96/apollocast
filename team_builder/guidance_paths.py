"""Bounded traversal for guidance metadata and exclusive owned revisions."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import stat
import sys

from .mcp_sources import Unavailable


def unredirected(info):
    return not getattr(info, 'st_file_attributes', 0) & 0x400


def author_supported(project):
    """Windows needs both private mkdir support and persistent access controls."""
    if os.name != 'nt':
        return os.name == 'posix' and hasattr(os, 'O_NOFOLLOW')
    import ctypes
    from ctypes import wintypes

    # CPython backported the Windows 0700 ACL to these maintenance releases.
    minimum = {(3, 8): 20, (3, 9): 20, (3, 10): 15, (3, 11): 10, (3, 12): 4}
    if (sys.implementation.name != 'cpython' or
            sys.version_info.micro < minimum.get(sys.version_info[:2], 0) or
            not re.fullmatch(r'[a-zA-Z]:\\', project.anchor)):
        return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    if kernel.GetDriveTypeW(project.anchor) not in (2, 3, 6):
        return False
    volume = kernel.GetVolumeInformationW
    volume.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPDWORD,
                       wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPWSTR, wintypes.DWORD]
    flags = wintypes.DWORD()
    return bool(volume(project.anchor, None, 0, None, None, ctypes.byref(flags), None, 0)
                and flags.value & 0x8)  # FILE_PERSISTENT_ACLS


@contextmanager
def _windows_directory(path, *, writing=False):
    """Keep each local directory pinned without delete sharing during inspection.

    Never open an instruction or skill file. Reject reparse points, redirected
    directories, nonlocal drives and path aliases before enumerating a directory.
    """
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    drive = kernel.GetDriveTypeW
    drive.argtypes = [wintypes.LPCWSTR]
    drive.restype = wintypes.UINT
    if not re.fullmatch(r'[a-zA-Z]:\\', path.anchor) or drive(path.anchor) not in (2, 3, 6):
        raise Unavailable()
    if any(':' in part or part.endswith((' ', '.')) for part in path.parts[1:]):
        raise Unavailable()
    before = path.lstat()
    if not unredirected(before) or not stat.S_ISDIR(before.st_mode):
        raise Unavailable()
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    # READ_ATTRIBUTES, SHARE_READ (metadata inspection also shares writes), OPEN_EXISTING,
    # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    handle = create(str(path), 0x80, 1 if writing else 3, None, 3, 0x02200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise Unavailable()
    try:
        final = kernel.GetFinalPathNameByHandleW
        final.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        final.restype = wintypes.DWORD
        def verify():
            actual = ctypes.create_unicode_buffer(32768)
            count = final(handle, actual, len(actual), 0)
            current = path.lstat()
            if (not 0 < count < len(actual) or Path(actual.value) != Path("\\\\?\\" + str(path)) or
                    not unredirected(current) or not os.path.samestat(before, current)):
                raise Unavailable()
        verify()
        yield path
        verify()
    finally:
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close(handle)


@contextmanager
def directory(root, relative=None, *, writing=False):
    """Yield a directory fd on POSIX and a handle-verified path on Windows."""
    with ExitStack() as stack:
        if relative is None:
            if not root.is_absolute() or root.anchor.startswith(('//', '\\\\')) or '..' in root.parts:
                raise Unavailable()
            if os.name == 'nt':
                current = stack.enter_context(_windows_directory(Path(root.anchor), writing=writing))
            else:
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                current = os.open(root.anchor, flags)
                stack.callback(os.close, current)
            parts = root.parts[1:]
        else:
            current = root
            parts = ()
        for part in (*parts, *(relative.split('/') if relative else ())):
            if part in ('', '.', '..') or '/' in part or '\\' in part:
                raise Unavailable()
            if os.name == 'nt':
                current = stack.enter_context(_windows_directory(current / part, writing=writing))
            else:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
                stack.callback(os.close, child)
                current = child
        yield current


def info(parent, name=None):
    if os.name == 'nt':
        return (parent / name if name else parent).lstat()
    return os.fstat(parent) if name is None else os.stat(name, dir_fd=parent, follow_symlinks=False)


def mkdir(parent, name, *, existing=False):
    try:
        if os.name == 'nt':
            os.mkdir(parent / name, mode=0o700)
        else:
            os.mkdir(name, mode=0o700, dir_fd=parent)
    except FileExistsError:
        if not existing:
            raise


def create_file(parent, name, data):
    """Create exclusively under a pinned private directory."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if os.name == 'nt':
        handle = os.open(parent / name, flags | os.O_BINARY)
    else:
        handle = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    with os.fdopen(handle, 'wb') as stream:
        stream.write(data)
