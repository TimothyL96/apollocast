"""Local executable discovery only. Never run a launcher or read its configuration."""

import os
import stat
import sys
from pathlib import Path


# Additional well-known install directories are considered only after absolute
# PATH entries. GUI launches on macOS often omit Homebrew and user-local paths.
def search_directories(*, entries=None, home=None, platform=None):
    platform = sys.platform if platform is None else platform
    if entries is None:
        entries = os.get_exec_path()
    if home is None:
        try:
            home = Path.home()
        except RuntimeError:
            home = None
    candidates = [Path(entry.strip('"')) for entry in entries if entry]
    if platform in ('darwin', 'linux') and home is not None:
        candidates.extend(Path(home) / item for item in ('.local/bin', '.npm-global/bin', '.cargo/bin'))
    if platform == 'darwin':
        candidates.extend(map(Path, ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin')))
    elif platform == 'linux':
        candidates.extend(map(Path, ('/usr/local/bin', '/usr/bin', '/bin')))
    seen = set()
    for path in candidates:
        if not path.is_absolute():
            continue  # No implicit project/current-directory executable lookup.
        key = os.path.normcase(str(path))
        if key not in seen:
            seen.add(key)
            yield path


def _candidate(path):
    try:
        target = path.resolve(strict=True)
        if stat.S_ISREG(target.stat().st_mode) and os.access(target, os.X_OK):
            return str(target)
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def discover(name, *, directories=None):
    """Separate a detected launcher from a native executable eligible for probing.

    Names are fixed application identifiers supplied by Apollo, not user paths.
    Native Windows shell wrappers are never invoked as a subprocess command.
    An installed POSIX executable can be a shebang script owned by the harness.
    """
    if not isinstance(name, str) or not name or not all(c.isascii() and (c.isalnum() or c == '-') for c in name):
        raise ValueError('Invalid application identifier')
    override = os.environ.get('APOLLO_' + name.upper().replace('-', '_') + '_EXECUTABLE')
    if directories is None and override is not None:
        path = Path(override)
        found = _candidate(path) if path.is_absolute() else None
        if found and (os.name != 'nt' or Path(found).suffix.lower() == '.exe'):
            return dict(detected=True, executable=found, launcher=None, status='native')
        return dict(detected=False, executable=None, launcher=None, status='invalid-override')
    native = name + '.exe' if os.name == 'nt' else name
    launchers = (name + '.cmd', name + '.bat') if os.name == 'nt' else ()
    first_launcher = None
    for directory in search_directories() if directories is None else directories:
        directory = Path(directory)
        if not directory.is_absolute():
            continue
        found = _candidate(directory / native)
        if found and (os.name != 'nt' or Path(found).suffix.lower() == '.exe'):
            return dict(detected=True, executable=found, launcher=None, status='native')
        if first_launcher is None:
            for launcher in launchers:
                first_launcher = _candidate(directory / launcher)
                if first_launcher:
                    break
    return dict(detected=first_launcher is not None, executable=None, launcher=first_launcher,
                status='launcher-only' if first_launcher else 'missing')
