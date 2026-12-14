"""Bounded metadata traversal for operator-selected native guidance locations."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import stat

from .mcp_sources import Unavailable


def unredirected(info):
    return not getattr(info, 'st_file_attributes', 0) & 0x400


@contextmanager
def _windows_directory(path):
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
    # READ_ATTRIBUTES, SHARE_READ | SHARE_WRITE, OPEN_EXISTING,
    # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    handle = create(str(path), 0x80, 3, None, 3, 0x02200000, None)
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
def directory(root, relative=None):
    """Yield a directory fd on POSIX and a handle-verified path on Windows."""
    with ExitStack() as stack:
        if relative is None:
            if not root.is_absolute() or root.anchor.startswith(('//', '\\\\')) or '..' in root.parts:
                raise Unavailable()
            if os.name == 'nt':
                current = stack.enter_context(_windows_directory(Path(root.anchor)))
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
                current = stack.enter_context(_windows_directory(current / part))
            else:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
                stack.callback(os.close, child)
                current = child
        yield current


def info(parent, name=None):
    if os.name == 'nt':
        return (parent / name if name else parent).lstat()
    return os.fstat(parent) if name is None else os.stat(name, dir_fd=parent, follow_symlinks=False)
