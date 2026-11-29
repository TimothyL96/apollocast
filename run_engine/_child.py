"""Trusted bootstrap. This process waits for containment before starting a harness."""

import json
import os
import signal
import struct
import threading
import subprocess
import sys


def _watch_parent(fd):
    # This trusted bootstrap owns a new session. The vendor process does not
    # inherit this fd (subprocess closes nonstandard descriptors by default).
    try:
        while os.read(fd, 1):
            pass
    except OSError:
        pass
    finally:
        os.close(fd)
    os.killpg(os.getpgrp(), signal.SIGKILL)


def _run():
    try:
        if sys.argv[1:2] == ["--stdio"]:
            # Consume only the authorization byte, never read ahead into the
            # protocol stream. The vendor inherits the remaining pipe handles.
            if os.name == "nt":
                import msvcrt

                msvcrt.setmode(0, os.O_BINARY)
            if os.read(0, 1) != b"\x01":
                return 125
            return subprocess.run(sys.argv[2:], check=False).returncode
        if sys.argv[1:2] == ["--probe"]:
            if sys.stdin.buffer.read(1) != b"\x01":
                return 125
            return subprocess.run(sys.argv[2:], stdin=subprocess.DEVNULL, check=False).returncode
        spec = json.load(sys.stdin)
        return subprocess.run(spec["argv"], cwd=spec["cwd"], env=spec["env"],
                              input=spec["stdin"] or "", encoding="utf-8", check=False).returncode
    except (OSError, ValueError):
        return 125


def main():
    if os.name != "posix" or len(sys.argv) < 4 or sys.argv[-3] != "--supervised-fds":
        return _run()
    if os.getpid() != os.getpgrp():
        return 125
    try:
        guard, completion = map(int, sys.argv[-2:])
        del sys.argv[-3:]
        watcher = threading.Thread(target=_watch_parent, args=(guard,), daemon=True)
        watcher.start()
        result = _run()
        # Report the vendor exit status independently of the bootstrap's exit.
        # Keep the group leader alive (and the watchdog active) until the
        # supervisor has drained output and signalled the group. This protects
        # ordinary descendants even if the vendor has already returned.
        os.write(completion, struct.pack('!i', result))
        os.close(completion)
        os.close(1)
        os.close(2)
        watcher.join()
    except (OSError, ValueError):
        pass
    return 125


if __name__ == "__main__":
    sys.exit(main())
