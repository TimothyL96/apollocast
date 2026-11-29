"""The canonical projects explicitly exposed by one loopback editor."""

import json
import secrets
from collections import Counter
from pathlib import Path

from run_engine.journal import checked_state
from run_engine.registration import connection, key_for
from .store import Conflict


def canonical(path):
    try:
        return path.resolve(strict=True)
    except RuntimeError as error:  # pathlib before 3.13 reports symlink loops this way.
        raise ValueError("The project path could not be resolved") from error


def identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


class Projects:
    def __init__(self, project, included=()):
        roots = {}
        for path in (project, *included):
            root = canonical(path)
            checked_state(root)
            roots.setdefault(key_for(root), root)
        counts = Counter((root.name or root.anchor).casefold() for root in roots.values())
        positions = Counter()
        self.entries = {}
        for root in roots.values():
            name = root.name or root.anchor
            key = name.casefold()
            positions[key] += 1
            if counts[key] > 1:
                name += f" · {positions[key]} of {counts[key]}"
            self.entries[secrets.token_urlsafe(16)] = (root, identity(root), name)
        self.default = next(iter(self.entries))

    def locate(self, selected, *, listing=False):
        if selected is None and (listing or len(self.entries) == 1):
            selected = self.default
        if selected not in self.entries:
            raise Conflict("This tab has no active project link. Reopen the local URL printed by the CLI.")
        return selected

    def root(self, selected):
        path, expected, _name = self.entries[selected]
        try:
            if key_for(canonical(path)) == key_for(path) and identity(path) == expected:
                return path
        except (OSError, ValueError):
            pass
        raise Conflict("This project directory changed after the editor started. Reopen it from the CLI.")

    def listing(self, selected):
        return dict(current=selected,
                    projects=[dict(id=key, name=name) for key, (_root, _identity, name) in self.entries.items()])

    def display_name(self, selected):
        return self.entries[selected][2]

    def selected_identity(self, selected):
        return self.entries[selected][1]

    def remember(self, name):
        check_name(name)
        roots = json.dumps([str(entry[0]) for entry in self.entries.values()])
        with connection(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS editor_workspaces "
                       "(name TEXT PRIMARY KEY COLLATE NOCASE, projects TEXT NOT NULL)")
            db.execute("INSERT INTO editor_workspaces VALUES (?,?) "
                       "ON CONFLICT(name) DO UPDATE SET projects=excluded.projects", (name, roots))


def check_name(name):
    if not name.strip() or len(name) > 80 or not name.isprintable() or name.strip() != name:
        raise ValueError("Use a workspace name of up to 80 printable characters without surrounding spaces")


def recall(name):
    check_name(name)
    with connection(write=False) as db:
        row = None
        if db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                         "AND name='editor_workspaces'").fetchone():
            row = db.execute("SELECT projects FROM editor_workspaces WHERE name=?", (name,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown editor workspace {name!r}. Set it up with ui --save-workspace.")
    paths = tuple(Path(path) for path in json.loads(row[0]))
    for path in paths:
        if not path.is_absolute() or key_for(canonical(path)) != key_for(path):
            raise ValueError("A saved project path changed. Save the editor workspace again with its current paths.")
    return Projects(paths[0], paths[1:])
