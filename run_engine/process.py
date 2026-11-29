"""Manage trusted native workloads using the supported host lifecycle."""

import ctypes
import json
import os
import re
import stat
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path


OUTPUT_LIMIT = 256 * 1024
TELEMETRY_LIMIT = 2 * 1024 * 1024
BOOTSTRAP = Path(__file__).with_name("_child.py").resolve()


class ContainmentLost(RuntimeError):
    """The scheduler cannot prove a process tree was drained. Keep its lease."""


if os.name == "nt":
    import _winapi
    import msvcrt

    class BasicLimit(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                    ("flags", wintypes.DWORD), ("minimum", ctypes.c_size_t),
                    ("maximum", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD)]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [("basic", BasicLimit), ("io", ctypes.c_ulonglong * 6),
                    ("memory", ctypes.c_size_t * 4)]

    class Accounting(ctypes.Structure):
        _fields_ = [("times", ctypes.c_longlong * 4), ("page_faults", wintypes.DWORD),
                    ("total", wintypes.DWORD), ("active", wintypes.DWORD), ("terminated", wintypes.DWORD)]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def _function(name, args, result=wintypes.BOOL):
        fn = getattr(_kernel, name)
        fn.argtypes = args
        fn.restype = result
        return fn

    _create = _function("CreateJobObjectW", [ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE)
    _set = _function("SetInformationJobObject", [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD])
    _query = _function("QueryInformationJobObject", [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                   wintypes.DWORD, ctypes.c_void_p])
    _open_job = _function("OpenJobObjectW", [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE)
    _assign = _function("AssignProcessToJobObject", [wintypes.HANDLE, wintypes.HANDLE])
    _terminate = _function("TerminateJobObject", [wintypes.HANDLE, wintypes.UINT])
    _open_process = _function("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE)
    _process_times = _function("GetProcessTimes", [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4)
    _wait = _function("WaitForSingleObject", [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD)
    _peek_pipe = _function("PeekNamedPipe", [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p])

    def _check(value):
        if not value:
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    class Job:
        def __init__(self, name=None):
            self.name = name

        def __enter__(self):
            self.handle = _check(_create(None, self.name))
            try:
                if self.name and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                    raise OSError("A recovery containment name was already in use")
                limits = ExtendedLimit()
                limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE; no breakaway flags.
                _check(_set(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
            except BaseException:
                _winapi.CloseHandle(self.handle)
                raise
            return self

        def __exit__(self, *_):
            _winapi.CloseHandle(self.handle)

        def assign(self, pid):
            # Job assignment requires PROCESS_SET_QUOTA | PROCESS_TERMINATE.
            process = _check(_open_process(0x0101, False, pid))
            try:
                _check(_assign(self.handle, process))
            finally:
                _winapi.CloseHandle(process)

        def active(self):
            return _active(self.handle)

        def drain(self, *, settling=0):
            try:
                # Process exit can become observable before Job Object accounting updates.
                stop = time.monotonic() + settling
                while self.active():
                    if time.monotonic() >= stop:
                        break
                    time.sleep(0.01)
                else:
                    return False
                _check(_terminate(self.handle, 125))
                stop = time.monotonic() + 10
                while self.active():
                    if time.monotonic() > stop:
                        raise ContainmentLost("Timed out draining the contained process tree")
                    time.sleep(0.02)
            except OSError as error:
                raise ContainmentLost("Cannot confirm the contained process tree stopped") from error
            return True

    def _active(handle):
        info = Accounting()
        _check(_query(handle, 1, ctypes.byref(info), ctypes.sizeof(info), None))
        return info.active

    def _windows_process(pid):
        handle = _open_process(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return ("stopped", None) if ctypes.get_last_error() == 87 else ("unknown", None)
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not _process_times(handle, *(ctypes.byref(item) for item in times)):
                return "unknown", None
            started = times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
            status = {0: "stopped", 258: "alive"}.get(_wait(handle, 0), "unknown")
            return status, f"win32:{started}" if started else None
        finally:
            _winapi.CloseHandle(handle)


def process_identity(pid):
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        return "unknown", None
    if os.name == "nt":
        return _windows_process(pid)
    if sys.platform == "darwin":
        from . import darwin_identity

        return darwin_identity.identity(pid, darwin_identity.scope())
    if sys.platform != "linux":
        return "unknown", None
    scope = _linux_scope()
    if scope is None:
        return "unknown", None
    try:
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rsplit(") ", 1)[1].split()
        return ("stopped" if fields[0] in ("Z", "X") else "alive", f"{scope}:{int(fields[19])}")
    except FileNotFoundError:
        return "stopped", None
    except (OSError, IndexError, ValueError):
        pass
    return "unknown", None


def _linux_scope():
    try:
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        namespace = os.readlink("/proc/self/ns/pid")
    except OSError:
        return None
    return f"linux:{boot_id}:{namespace}"


def owner_state(pid, expected):
    if not isinstance(expected, str):
        return "unknown"
    if os.name == "nt" and (not expected.startswith("win32:") or not expected[6:].isdigit()):
        return "unknown"
    if sys.platform == "linux":
        scope = _linux_scope()
        prefix, _, ticks = expected.rpartition(":")
        if scope is None or prefix != scope or not ticks.isdigit():
            return "unknown"
    if sys.platform == "darwin":
        from . import darwin_identity

        scope = darwin_identity.scope()
        prefix, _, started = expected.rpartition(":")
        seconds, dot, micros = started.partition(".")
        if (scope is None or prefix != scope or not seconds.isdigit() or dot != "." or
                len(micros) != 6 or not micros.isdigit()):
            return "unknown"
    elif os.name != "nt" and sys.platform != "linux":
        return "unknown"
    state, actual = process_identity(pid)
    if state != "unknown" and actual is not None and actual != expected:
        return "stopped"  # The recorded scheduler's PID has been reused.
    return state if actual == expected or state == "stopped" else "unknown"


def job_name(attempt):
    return "Global\\ApolloCast-" + attempt


def containment_empty(attempt):
    """Check the trusted bootstrap's named, noninheritable Job Object."""
    if os.name != "nt":
        return None
    handle = _open_job(0x0004, False, job_name(attempt))  # JOB_OBJECT_QUERY
    if not handle:
        # The OS destroys the named object only after the last handle closes
        # and associated processes have terminated.
        return True if ctypes.get_last_error() == 2 else None
    try:
        return _active(handle) == 0
    except OSError:
        return None
    finally:
        _winapi.CloseHandle(handle)


def backend():
    if os.name == "nt":
        return "windows-job"
    if sys.platform in ("darwin", "linux"):
        from . import posix_process

        if posix_process.supported():
            return "posix-process-group"
    return "unsupported"


def available():
    if backend() == "posix-process-group":
        return process_identity(os.getpid())[1] is not None
    if backend() != "windows-job":
        return False
    try:
        with Job():
            return True
    except OSError:
        return False


def capabilities():
    """Describe actual lifecycle guarantees, not native harness qualification."""
    managed = available()
    kind = backend()
    if kind == "windows-job":
        probe_available = managed
        reason = None if managed else "Windows Job Objects are unavailable."
    elif kind == "posix-process-group":
        probe_available = True
        reason = ("Trusted local execution uses ordinary process-group cleanup, not a sandbox. "
                  "Detached processes are outside this guarantee." if managed else
                  "Local discovery is available, but scheduler identity is unavailable.")
    else:
        probe_available = False
        reason = "This host has no supported process lifecycle backend."
    return dict(available=managed, backend=kind, probe_available=probe_available,
                owner_identity=process_identity(os.getpid())[1] is not None, reason=reason)


_POSIX_EVIDENCE = "posix-group-v1"


def _posix_evidence(attempt, pid):
    state, identity = process_identity(pid)
    if state != "alive" or not identity or os.getpgid(pid) != pid:
        raise ValueError("The local process group identity could not be recorded")
    if not isinstance(attempt, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", attempt):
        raise ValueError("Invalid process attempt identity")
    return f"{_POSIX_EVIDENCE}:{attempt}:{pid}:{identity}"


def _parse_posix_evidence(attempt, evidence):
    if not isinstance(evidence, str) or not evidence.startswith(_POSIX_EVIDENCE + ":"):
        return None
    try:
        _, key, pid, identity = evidence.split(":", 3)
        if (key != attempt or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key) or
                not pid.isdigit() or not 0 < int(pid) <= 2147483647 or not identity):
            return None
        return int(pid), identity
    except (ValueError, TypeError):
        return None


def valid_attempt_evidence(attempt, evidence):
    if evidence == "windows-job":
        return True
    return _parse_posix_evidence(attempt, evidence) is not None


def attempt_stopped(attempt, evidence):
    if evidence == "windows-job":
        return containment_empty(attempt) is True
    parsed = _parse_posix_evidence(attempt, evidence)
    if backend() != "posix-process-group" or parsed is None:
        return False
    from . import posix_process

    # Recovery uses the recorded boot-scoped leader identity and a read-only
    # group observation. It never signals a numeric PID from disk. This is
    # ordinary group recovery, not proof against a deliberately detached child.
    return owner_state(*parsed) == "stopped" and posix_process.group_live(parsed[0]) is False


def _posix_managed(argv, *, cwd, env, payload, timeout, output_limit, cancel, started,
                   attempt, within_space=lambda: True, stdout_sink=None, exchange=None, cancel_exchange=None):
    from . import posix_process

    def record(pid):
        # Validate group identity even for a standalone check. The scheduler
        # persists the attempt-bound identity before input authorizes execution.
        evidence = _posix_evidence(attempt or "standalone", pid)
        return started(evidence) if attempt is not None else started()

    try:
        return posix_process.supervise(argv, cwd=cwd, env=env, payload=payload,
                                      timeout=timeout, output_limit=output_limit, cancel=cancel,
                                      within_space=within_space, stdout_sink=stdout_sink, managed_start=record,
                                      exchange=exchange, cancel_exchange=cancel_exchange)
    except posix_process.GroupCleanupError as error:
        raise ContainmentLost("Ordinary process group cleanup could not be verified") from error


def managed_stdio(argv, *, cwd, env, payload, timeout, output_limit, cancel, started,
                  attempt, exchange, cancel_exchange=None):
    """Drive one bounded duplex exchange through the existing host lifecycle."""
    if backend() == "posix-process-group":
        return _posix_managed(argv, cwd=cwd, env=env, payload=payload, timeout=timeout,
                              output_limit=output_limit, cancel=cancel, started=started,
                              attempt=attempt, exchange=exchange, cancel_exchange=cancel_exchange)
    if backend() != "windows-job":
        raise ValueError("Managed stdio lifecycle unavailable")
    return _windows_stdio(argv, cwd=cwd, env=env, payload=payload, timeout=timeout,
                          output_limit=output_limit, cancel=cancel, started=started,
                          attempt=attempt, exchange=exchange, cancel_exchange=cancel_exchange)


def _windows_stdio(argv, *, cwd, env, payload, timeout, output_limit, cancel, started,
                   attempt, exchange, cancel_exchange):
    """Job-assigned bootstrap, bounded duplex pipes, no blocking scheduler writes.

    The writer owns stdin; terminating the Job closes its readers before we
    join the writer. The scheduler keeps the deadline and drains both streams.
    No vendor code receives input until the durable admission is recorded.
    """
    import queue
    import threading
    from .posix_process import Observation

    if (not isinstance(payload, bytes) or len(payload) > 2 * 1024 * 1024 + 1 or
            type(timeout) not in (int, float) or not 0 < timeout <= 3600 or
            type(output_limit) is not int or not 0 < output_limit <= 2 * 1024 * 1024):
        raise ValueError("Invalid stdio limits")
    if cancel():
        return Observation("cancelled", None, b"", b"")
    deadline = time.monotonic() + timeout
    bootstrap = writer = None
    outgoing = queue.Queue()
    failed = threading.Event()
    write_lock = threading.Lock()
    pending_writes = 0
    streams = [bytearray(), bytearray()]
    sent = 0
    input_closed = False

    def enqueue(data, close=False):
        nonlocal sent, input_closed, pending_writes
        if input_closed:
            if data:
                raise ValueError("ACP input is closed")
            return
        sent += len(data)
        if sent > 2 * 1024 * 1024 + 1:
            raise ValueError("ACP input exceeded its byte limit")
        if data:
            with write_lock:
                pending_writes += 1
            outgoing.put(data)
        if close:
            input_closed = True
            outgoing.put(None)

    def input_pending():
        with write_lock:
            return pending_writes > 0

    def write_input():
        nonlocal pending_writes
        try:
            while True:
                data = outgoing.get()
                if data is None:
                    return
                view = memoryview(data)
                while view:
                    count = os.write(bootstrap.stdin.fileno(), view)
                    if not count:
                        raise OSError("ACP pipe write failed")
                    view = view[count:]
                with write_lock:
                    pending_writes -= 1
        except OSError:
            failed.set()
        finally:
            bootstrap.stdin.close()

    def read_output():
        received = False
        for index, pipe in enumerate((bootstrap.stdout, bootstrap.stderr)):
            remaining = output_limit - sum(map(len, streams))
            chunk = _read_pipe(pipe, min(32 * 1024, remaining + 1))
            if len(chunk) > remaining:
                return "output-limit"
            if chunk:
                received = True
                streams[index].extend(chunk)
                if index == 0:
                    replies, done = exchange(chunk)
                    enqueue(replies, done)
        return "read" if received else "idle"

    state, exit_status = "failed", None
    try:
        with Job(job_name(attempt) if attempt else None) as job:
            bootstrap = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                job.assign(bootstrap.pid)
            except OSError:
                bootstrap.kill()
                return Observation("failed", None, b"", b"")
            try:
                if cancel() or not (started("windows-job") if attempt is not None else started()):
                    return Observation("deferred", None, b"", b"")
                enqueue(payload)
                input_thread = threading.Thread(target=write_input, name="apollo-acp-writer", daemon=True)
                input_thread.start()
                writer = input_thread
                while True:
                    if cancel():
                        if cancel_exchange is not None and not input_pending() and not input_closed:
                            frame = cancel_exchange()
                            if frame:
                                enqueue(frame)
                                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                        state = "cancelled"
                        break
                    if time.monotonic() >= deadline:
                        state = "timeout"
                        break
                    if failed.is_set():
                        break
                    read = read_output()
                    if read == "output-limit":
                        state = read
                        break
                    exit_status = bootstrap.poll()
                    if exit_status is not None and read == "idle":
                        state = "exit" if input_closed and not input_pending() else "failed"
                        break
                    if read == "idle":
                        time.sleep(0.01)
            finally:
                # The last Job handle remains the parent-crash safety net.
                leftovers = job.drain(settling=0.1 if bootstrap.poll() is not None else 0)
                if state == "exit" and leftovers:
                    state = "left-processes"
            if state == "exit":
                # Observe bytes emitted before process-tree termination, even
                # if the bootstrap's exit became visible first.
                while True:
                    read = read_output()
                    if read == "output-limit":
                        state = read
                        break
                    if read == "idle":
                        break
    finally:
        if bootstrap is not None:
            if writer is not None:
                outgoing.put(None)
                writer.join(timeout=2)
                if writer.is_alive():
                    raise ContainmentLost("ACP input pipe cleanup could not be verified")
            else:
                bootstrap.stdin.close()
            bootstrap.stdout.close()
            bootstrap.stderr.close()
            try:
                bootstrap.wait(timeout=2)
            except subprocess.TimeoutExpired as error:
                raise ContainmentLost("Harness bootstrap exit could not be verified") from error
    return Observation(state, exit_status, bytes(streams[0]), bytes(streams[1]))


def _execute_posix(invocation, *, output, stdout, cancel, timeout, started, attempt):
    if not available():
        return "blocked", "Local process lifecycle is unavailable"
    stream_limit = OUTPUT_LIMIT if invocation.capture_stdout else TELEMETRY_LIMIT
    result = _posix_managed([sys.executable, "-I", "-B", str(BOOTSTRAP)],
                            cwd=invocation.cwd, env=invocation.env, payload=execution_data(invocation),
                            timeout=timeout, output_limit=stream_limit, cancel=cancel, started=started,
                            attempt=attempt, stdout_sink=stdout,
                            within_space=lambda: invocation.capture_stdout or file_size(output) <= OUTPUT_LIMIT)
    if result.state == "deferred":
        return "cancelled", "Cancelled before dispatch"
    if result.state == "cancelled":
        return "cancelled", "Cancellation requested"
    if result.state in ("output-limit", "work-limit") or (
            not invocation.capture_stdout and file_size(output) > OUTPUT_LIMIT):
        return "failed", "Harness output exceeded its byte limit"
    if result.state == "timeout":
        return "failed", "Harness reached its approved time limit"
    if result.state == "left-processes":
        return "failed", "Harness left child processes that had to be stopped"
    if result.state != "exit":
        return "failed", "Harness process did not complete"
    if result.exit_status:
        return "failed", f"Harness exited with code {result.exit_status}"
    if not (result.stdout if invocation.capture_stdout else file_size(output)):
        return "failed", "Harness did not produce a usable candidate output"
    return "passed", None


def file_size(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Harness output must be a regular attempt-owned file")
    return info.st_size


def execution_data(invocation):
    return json.dumps(dict(argv=invocation.argv, cwd=str(invocation.cwd), env=invocation.env,
                           stdin=invocation.stdin), ensure_ascii=True).encode("ascii")


def run_bootstrap(job, bootstrap, invocation, output, stdout, cancel, timeout, started):
    stream_limit = OUTPUT_LIMIT if invocation.capture_stdout else TELEMETRY_LIMIT
    received = 0

    def read_stdout():
        nonlocal received
        remaining_bytes = stream_limit - received
        chunk = _read_pipe(bootstrap.stdout, min(32 * 1024, remaining_bytes + 1))
        if chunk:
            stdout(chunk[:remaining_bytes])
            received += len(chunk)
        return bool(chunk)

    def overflow():
        return received > stream_limit or (not invocation.capture_stdout and file_size(output) > OUTPUT_LIMIT)

    try:
        job.assign(bootstrap.pid)
    except OSError:
        bootstrap.kill()
        return "blocked", "The host refused containment before harness dispatch"
    try:
        if cancel() or not started():
            return "cancelled", "Cancelled before dispatch"
        with bootstrap.stdin:
            bootstrap.stdin.write(execution_data(invocation))
        dead = time.monotonic() + timeout
        reason = None
        state = "failed"
        while True:
            done = bootstrap.poll() is not None
            read = read_stdout()
            if overflow():
                reason = "Harness output exceeded its byte limit"
                break
            if done and not read:
                break
            if cancel():
                state, reason = "cancelled", "Cancellation requested"
                break
            if time.monotonic() >= dead:
                reason = "Harness reached its approved time limit"
                break
            if not read:
                time.sleep(0.025)
    finally:
        remaining = job.drain(settling=0.1 if bootstrap.poll() is not None else 0)
    while not overflow() and read_stdout():
        pass  # Observe bytes queued before cancellation or process-tree drain.
    if reason:
        return state, reason
    if overflow():
        return "failed", "Harness output exceeded its byte limit"
    if remaining:
        return "failed", "Harness left child processes that had to be stopped"
    if bootstrap.returncode:
        return "failed", f"Harness exited with code {bootstrap.returncode}"
    if not (received if invocation.capture_stdout else file_size(output)):
        return "failed", "Harness did not produce a usable candidate output"
    return "passed", None


def execute(invocation, *, output, stdout, cancel, timeout, started, attempt=None):
    if cancel():
        return "cancelled", "Cancelled before dispatch"
    if backend() == "posix-process-group":
        return _execute_posix(invocation, output=output, stdout=stdout, cancel=cancel, timeout=timeout,
                              started=started, attempt=attempt)
    if os.name != "nt":
        return "blocked", "Local process lifecycle is unavailable"
    bootstrap = None
    try:
        with Job(job_name(attempt) if attempt else None) as job:
            # No vendor process can start until the bootstrap receives stdin after assignment.
            bootstrap = subprocess.Popen([sys.executable, "-I", "-B", str(BOOTSTRAP)], stdin=subprocess.PIPE,
                                         cwd=invocation.cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         creationflags=subprocess.CREATE_NO_WINDOW)
            return run_bootstrap(job, bootstrap, invocation, output, stdout, cancel, timeout, started)
    finally:
        if bootstrap is not None:
            # The job's kill-on-close handle is already closed, even if draining failed.
            bootstrap.stdin.close()
            bootstrap.stdout.close()
            try:
                bootstrap.wait(timeout=2)
            except subprocess.TimeoutExpired as error:
                raise ContainmentLost("Harness bootstrap exit could not be verified") from error


def _read_pipe(pipe, limit):
    available = wintypes.DWORD()
    fd = pipe.fileno()
    if not _peek_pipe(msvcrt.get_osfhandle(fd), None, 0, None, ctypes.byref(available), None):
        error = ctypes.get_last_error()
        if error not in (109, 232, 233):  # Broken, closing, or disconnected pipe.
            raise ctypes.WinError(error)
    return os.read(fd, min(limit, available.value)) if available.value else b""


def _probe_output(bootstrap, deadline, limit):
    stdout, stderr = bytearray(), bytearray()
    remaining = limit
    while time.monotonic() < deadline:
        exited = bootstrap.poll() is not None
        read = 0
        for pipe, output in ((bootstrap.stdout, stdout), (bootstrap.stderr, stderr)):
            chunk = _read_pipe(pipe, remaining + 1)
            if len(chunk) > remaining:
                return None
            remaining -= len(chunk)
            read += len(chunk)
            output.extend(chunk)
        if not read:
            if exited:
                return tuple(output.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
                             for output in (stdout, stderr))
            time.sleep(0.01)
    return None


def probe(argv, *, cwd, env, timeout, output_limit, trusted_posix=False):
    """Bound local discovery. POSIX calls require an explicit trusted caller.

    A probe is not evidence of successful managed execution or native policy.
    """
    if os.name != "nt":
        if not trusted_posix or sys.platform not in ("darwin", "linux"):
            return None
        from . import posix_process

        if not posix_process.supported():
            return None
        try:
            result = posix_process.supervise([sys.executable, "-I", "-B", str(BOOTSTRAP), "--probe", *argv],
                                             cwd=cwd, env=env, payload=b"\x01", timeout=timeout,
                                             output_limit=output_limit)
        except (OSError, ValueError, posix_process.GroupCleanupError):
            return None
        if result.state != "exit":
            return None
        return subprocess.CompletedProcess(argv, result.exit_status, *(
            data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            for data in (result.stdout, result.stderr)))
    bootstrap = None
    try:
        try:
            with Job() as job:
                deadline = time.monotonic() + timeout
                bootstrap = subprocess.Popen([sys.executable, "-I", "-B", str(BOOTSTRAP), "--probe", *argv],
                                             cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, bufsize=0,
                                             creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    output = None
                    job.assign(bootstrap.pid)
                    with bootstrap.stdin:
                        bootstrap.stdin.write(b"\x01")
                    output = _probe_output(bootstrap, deadline, output_limit)
                finally:
                    remaining = job.drain(settling=0.1 if output is not None else 0)
                if output is not None and not remaining:
                    return subprocess.CompletedProcess(argv, bootstrap.returncode, *output)
        finally:
            if bootstrap is not None:
                bootstrap.stdin.close()
                bootstrap.stdout.close()
                bootstrap.stderr.close()
                bootstrap.wait(timeout=2)
    except (OSError, ContainmentLost, subprocess.TimeoutExpired):
        return None
    return None


def _observe_output(bootstrap, deadline, output_limit, cancel, within_space):
    streams = (bytearray(), bytearray())
    pending = output_limit
    next_space_check = 0
    while True:
        exited = bootstrap.poll() is not None
        now = time.monotonic()
        if cancel():
            state = "cancelled"
            break
        if now >= deadline:
            state = "timeout"
            break
        if exited or now >= next_space_check:
            if not within_space():
                state = "work-limit"
                break
            next_space_check = now + 0.05
        received = 0
        for pipe, stream in zip((bootstrap.stdout, bootstrap.stderr), streams):
            chunk = _read_pipe(pipe, min(8192, pending + 1))
            stream.extend(chunk[:pending])
            received += len(chunk)
            pending -= len(chunk)
            if pending < 0:
                return "output-limit", streams
        if not received:
            if exited:
                state = "exit"
                break
            time.sleep(0.01)
    return state, streams


def observe(argv, *, cwd, env, timeout, output_limit, cancel, within_space, started, attempt):
    """Capture a bounded local check, retaining the process exit or stop reason."""
    if backend() == "posix-process-group" and available():
        result = _posix_managed([sys.executable, "-I", "-S", "-B", str(BOOTSTRAP), "--probe", *argv],
                                cwd=cwd, env=env, payload=b"\x01", timeout=timeout, output_limit=output_limit,
                                cancel=cancel, within_space=within_space, started=started, attempt=attempt)
        if result.state == "failed":
            raise ValueError("Project check process did not complete")
        state, status = result.state, result.exit_status
        if state == "exit" and not within_space():
            state, status = "work-limit", None
        return dict(state=state, exit_status=status,
                    output_bytes=len(result.stdout) + len(result.stderr),
                    stdout=result.stdout.decode("utf-8", errors="replace"),
                    stderr=result.stderr.decode("utf-8", errors="replace"))
    if os.name != "nt":
        raise ValueError("Local project check lifecycle is unavailable")
    bootstrap = None
    try:
        with Job(job_name(attempt) if attempt else None) as job:
            bootstrap = subprocess.Popen([sys.executable, "-I", "-S", "-B", str(BOOTSTRAP), "--probe", *argv],
                                         cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW)
            state, streams = "cancelled", (b"", b"")
            try:
                job.assign(bootstrap.pid)
                if not cancel():
                    if not started():
                        state = "deferred"
                    elif not cancel():
                        deadline = time.monotonic() + timeout
                        with bootstrap.stdin:
                            bootstrap.stdin.write(b"\x01")
                        state, streams = _observe_output(bootstrap, deadline, output_limit, cancel, within_space)
            finally:
                remaining = job.drain(settling=0.1 if state == "exit" else 0)
            if state == "exit" and remaining:
                state = "left-processes"
            status = bootstrap.returncode if state in ("exit", "left-processes") else None
            return dict(state=state, exit_status=status, output_bytes=sum(map(len, streams)),
                        stdout=streams[0].decode("utf-8", errors="replace"),
                        stderr=streams[1].decode("utf-8", errors="replace"))
    finally:
        if bootstrap is not None:
            bootstrap.stdin.close()
            bootstrap.stdout.close()
            bootstrap.stderr.close()
            try:
                bootstrap.wait(timeout=2)
            except subprocess.TimeoutExpired as error:
                # A failed job assignment leaves the trusted bootstrap waiting for its input.
                raise ContainmentLost("Project check bootstrap exit could not be verified") from error
