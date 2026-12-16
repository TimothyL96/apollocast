"""Bounded POSIX lifecycle for trusted local executables.

A fresh process group and parent-death watchdog manage ordinary descendants,
not deliberately detached processes. This is not a security sandbox.
"""

import os
import selectors
import signal
import struct
import subprocess
import time
from dataclasses import dataclass


class GroupCleanupError(RuntimeError):
    """The leader's exit or group signal could not be confirmed."""


@dataclass(frozen=True)
class Observation:
    state: str
    exit_status: object
    stdout: bytes
    stderr: bytes


def process_list():
    """Recovery and exit checks must share the same trusted system tool."""
    return next((path for path in ("/bin/ps", "/usr/bin/ps")
                 if os.path.isfile(path) and os.access(path, os.X_OK)), None)


def supported():
    return (os.name == 'posix' and hasattr(os, 'killpg') and hasattr(os, 'setsid') and
            hasattr(os, 'set_blocking') and process_list() is not None)


def validate_limits(payload, timeout, output_limit):
    if (not isinstance(payload, bytes) or len(payload) > 2 * 1024 * 1024 or
            type(timeout) not in (int, float) or not 0 < timeout <= 3600 or
            type(output_limit) is not int or not 0 < output_limit <= 2 * 1024 * 1024):
        raise ValueError('Invalid supervision limits')


def supervise(argv, *, cwd, env, payload, timeout, output_limit, cancel=lambda: False,
              started=lambda: True, within_space=lambda: True, stdout_sink=None, exchange=None,
              managed_start=None, cancel_exchange=None):
    """Run the trusted Apollo bootstrap in a fresh process group.

    The payload is sent only after `started` authorizes dispatch. Nonblocking
    writes/reads keep the deadline and cancellation effective even if the child
    never consumes stdin or floods both output streams. A separate pipe tells
    the bootstrap when its parent disappears. The caller must pass only the
    trusted bootstrap argv (which accepts the private --supervised-fds suffix).
    For a trusted duplex fixture, exchange(stdout_chunk) returns (bytes,
    close_input). The stdin pipe stays open between frames, closes after the
    final requested write, and is never reopened. For managed execution,
    managed_start(pid) records the actual group leader before dispatch. A
    managed completion additionally checks ordinary group cleanup.
    """
    if not supported():
        raise ValueError('POSIX process-group supervision is unavailable')
    validate_limits(payload, timeout, output_limit)
    if cancel():
        return Observation('cancelled', None, b'', b'')
    deadline = time.monotonic() + timeout
    read_guard, write_guard = os.pipe()
    try:
        read_status, write_status = os.pipe()
    except BaseException:
        os.close(read_guard)
        os.close(write_guard)
        raise
    child = None
    streams = [bytearray(), bytearray()]
    state = 'deferred'
    exit_status = None
    try:
        try:
            # The bootstrap is always the group leader. Do not reap it until
            # the group has been signalled; this prevents PID/PGID reuse in cleanup.
            child = subprocess.Popen([*argv, '--supervised-fds', str(read_guard), str(write_status)], cwd=cwd, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     bufsize=0, start_new_session=True, pass_fds=(read_guard, write_status))
        finally:
            os.close(read_guard)
            os.close(write_status)
        if cancel():
            state = 'cancelled'
        elif time.monotonic() >= deadline:
            state = 'timeout'
        elif (managed_start(child.pid) if managed_start is not None else started()):
            if cancel():
                state = 'cancelled'
            elif time.monotonic() >= deadline:
                state = 'timeout'
            else:
                pending = payload
                outgoing = len(payload)
                close_input = exchange is None
                input_registered = False
                with selectors.DefaultSelector() as selector:
                    for index, pipe in enumerate((child.stdout, child.stderr)):
                        os.set_blocking(pipe.fileno(), False)
                        selector.register(pipe, selectors.EVENT_READ, index)
                    os.set_blocking(read_status, False)
                    selector.register(read_status, selectors.EVENT_READ, 'status')
                    completion = bytearray()
                    status_closed = False
                    os.set_blocking(child.stdin.fileno(), False)
                    if pending:
                        selector.register(child.stdin, selectors.EVENT_WRITE, 'input')
                        input_registered = True
                    elif close_input:
                        child.stdin.close()
                    remaining = output_limit
                    open_outputs = 2
                    next_space_check = 0
                    while True:
                        now = time.monotonic()
                        if cancel():
                            # Best-effort protocol cancellation before ordinary
                            # group cleanup. Never send a partial/interleaved frame
                            # or accept a candidate after cancellation.
                            if cancel_exchange is not None and not pending and not child.stdin.closed:
                                frame = cancel_exchange()
                                if frame:
                                    try:
                                        os.write(child.stdin.fileno(), frame)
                                    except OSError:
                                        pass
                                    else:
                                        time.sleep(min(.1, max(0, deadline - time.monotonic())))
                            state = 'cancelled'
                            break
                        if now >= deadline:
                            state = 'timeout'
                            break
                        if now >= next_space_check:
                            if not within_space():
                                state = 'work-limit'
                                break
                            next_space_check = now + 0.05
                        if not open_outputs and status_closed:
                            state = 'failed' if pending or not close_input else 'exit'
                            exit_status = struct.unpack('!i', completion)[0]
                            if state == 'exit' and not within_space():
                                state, exit_status = 'work-limit', None
                            if state == 'exit':
                                live = group_live(child.pid, ignore=child.pid)
                                if live is None:
                                    raise GroupCleanupError('Could not observe remaining process group')
                                if live:
                                    state = 'left-processes'
                            break
                        overflow = False
                        for key, _ in selector.select(min(0.025, max(0, deadline - now))):
                            if key.data == 'status':
                                try:
                                    chunk = os.read(key.fd, 5 - len(completion))
                                except BlockingIOError:
                                    continue
                                completion.extend(chunk)
                                if len(completion) > 4 or (not chunk and len(completion) != 4):
                                    state = 'failed'
                                    break
                                if not chunk:
                                    selector.unregister(key.fileobj)
                                    status_closed = True
                                continue
                            if key.data == 'input':
                                try:
                                    count = os.write(key.fd, pending[:32768])
                                    pending = pending[count:]
                                except BlockingIOError:
                                    continue
                                except BrokenPipeError:
                                    # Partial input is not a completed invocation.
                                    state = 'failed'
                                    break
                                if not pending:
                                    selector.unregister(key.fileobj)
                                    input_registered = False
                                    if close_input:
                                        key.fileobj.close()
                                continue
                            try:
                                chunk = os.read(key.fd, min(32768, remaining + 1))
                            except BlockingIOError:
                                continue
                            if not chunk:
                                selector.unregister(key.fileobj)
                                open_outputs -= 1
                                continue
                            kept = chunk[:remaining]
                            streams[key.data].extend(kept)
                            if key.data == 0 and stdout_sink is not None:
                                stdout_sink(kept)
                            remaining -= len(kept)
                            if len(chunk) > len(kept):
                                overflow = True
                                break
                            if key.data == 0 and exchange is not None:
                                outbound, finish_input = exchange(kept)
                                if (not isinstance(outbound, bytes) or type(finish_input) is not bool or
                                        outgoing + len(outbound) > 2 * 1024 * 1024 or
                                        (close_input and outbound)):
                                    state = 'failed'
                                    break
                                outgoing += len(outbound)
                                pending += outbound
                                close_input = close_input or finish_input
                                if pending and not input_registered:
                                    selector.register(child.stdin, selectors.EVENT_WRITE, 'input')
                                    input_registered = True
                                elif close_input and not pending and not child.stdin.closed:
                                    child.stdin.close()
                        if state == 'failed':
                            break
                        if overflow:
                            state = 'output-limit'
                            break
    finally:
        try:
            if child is not None:
                _stop_group(child, verify=True)
        finally:
            os.close(write_guard)
            os.close(read_status)
    return Observation(state, exit_status, *map(bytes, streams))


def group_live(pgid, *, ignore=None):
    """Observe live members of one ordinary group, or None if uncertain.

    Zombies cannot execute. Never signal persisted PIDs or groups during
    recovery. Use the system ps, not PATH or a user-controlled command.
    """
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return None
    try:
        ps = process_list()
        if ps is None:
            return None
        output = subprocess.run([ps, '-axo', 'pid=,pgid=,stat='],
                                env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, timeout=2).stdout
        found = False
        for line in output.splitlines():
            pid, group, status = line.split()
            pid, group = int(pid), int(group)
            if group == pgid:
                found = True
                if pid != ignore and status[:1] not in (b'Z', b'X'):
                    return True
        # A group might have disappeared while ps was running. If ps did not
        # see it, only ESRCH establishes that it no longer exists.
        if not found:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return False
            return None
        return False
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _stop_group(child, *, verify=False):
    try:
        # The Popen object has not been polled or waited. This group ID cannot
        # be reused while its unreaped leader still exists.
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait(timeout=2)
        if verify:
            deadline = time.monotonic() + 2
            while group_live(child.pid) is not False:
                if time.monotonic() >= deadline:
                    raise GroupCleanupError('Ordinary process group exit could not be verified')
                time.sleep(.025)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GroupCleanupError('Could not verify POSIX bootstrap cleanup') from error
    finally:
        for pipe in (child.stdin, child.stdout, child.stderr):
            pipe.close()
