"""Read macOS process identity using libproc, without parsing `ps` output."""

import ctypes
import os
import re


class BSDInfo(ctypes.Structure):
    # Public proc_bsdinfo from <sys/proc_info.h>. Darwin MAXCOMLEN is 16.
    _fields_ = [('flags', ctypes.c_uint32), ('status', ctypes.c_uint32),
                ('xstatus', ctypes.c_uint32), ('pid', ctypes.c_uint32),
                ('ppid', ctypes.c_uint32), ('uid', ctypes.c_uint32),
                ('gid', ctypes.c_uint32), ('ruid', ctypes.c_uint32),
                ('rgid', ctypes.c_uint32), ('svuid', ctypes.c_uint32),
                ('svgid', ctypes.c_uint32), ('reserved', ctypes.c_uint32),
                ('comm', ctypes.c_char * 16), ('name', ctypes.c_char * 32),
                ('nfiles', ctypes.c_uint32), ('pgid', ctypes.c_uint32),
                ('jobc', ctypes.c_uint32), ('tdev', ctypes.c_uint32),
                ('tpgid', ctypes.c_uint32), ('nice', ctypes.c_int32),
                ('start_sec', ctypes.c_uint64), ('start_usec', ctypes.c_uint64)]


def scope():
    try:
        libc = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
        sysctl = libc.sysctlbyname
        sysctl.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                           ctypes.c_void_p, ctypes.c_size_t)
        sysctl.restype = ctypes.c_int
        value = ctypes.create_string_buffer(64)
        size = ctypes.c_size_t(len(value))
        if sysctl(b'kern.bootsessionuuid', value, ctypes.byref(size), None, 0) != 0:
            return None
        boot = value.value.decode('ascii').lower()
        if re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', boot):
            return 'darwin:' + boot
    except (OSError, AttributeError, UnicodeError):
        pass
    return None


def identity(pid, boot):
    if boot is None or type(pid) is not int or not 0 < pid <= 2147483647:
        return 'unknown', None
    try:
        libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
        call = libproc.proc_pidinfo
        call.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
        call.restype = ctypes.c_int
        info = BSDInfo()
        ctypes.set_errno(0)
        size = call(pid, 3, 0, ctypes.byref(info), ctypes.sizeof(info))  # PROC_PIDTBSDINFO
        if size != ctypes.sizeof(info):
            # Do not infer exit from a denied/partial libproc result.
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return 'stopped', None
            return 'unknown', None
        if info.pid != pid or not info.start_sec or info.start_usec >= 1000000:
            return 'unknown', None
        # SZOMB is 5 in Darwin sys/proc.h. A zombie cannot execute.
        state = 'stopped' if info.status == 5 else 'alive'
        return state, f'{boot}:{info.start_sec}.{info.start_usec:06d}'
    except (OSError, AttributeError, ValueError):
        return 'unknown', None
