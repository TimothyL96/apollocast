"""Bounded historical call observations for preview. No request bodies or billing estimates."""

from collections import defaultdict
import json
from statistics import median
import sqlite3

from tool_catalog.checks import digest
from . import diagnostics, registration, tasks, usage_limits

VERSION = 1
SAMPLE = 32
MINIMUM = 8


def feature(seat, job, purpose, *, continuation=False):
    size = sum(file["bytes"] for file in job.get("files", []))
    return digest(dict(version=VERSION, role=tasks.role_pin(seat), purpose=purpose,
                       size_class=size.bit_length(), kind=job["kind"], direct=job.get("direct"),
                       **({"phase": "continuation" if continuation else "initial"} if job.get("direct") else {})))


def record(db, call, feature, revision, now):
    db.execute("CREATE TABLE IF NOT EXISTS main.call_features (call_id TEXT PRIMARY KEY REFERENCES usage_calls(call_id), "
               "feature TEXT NOT NULL, policy_revision INTEGER NOT NULL, started INTEGER NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS main.calls_by_feature ON call_features(feature,policy_revision,started)")
    db.execute("INSERT INTO main.call_features VALUES (?,?,?,?)", (call, feature, revision, now))


def observations(rows):
    """Newest first. Withhold ranges on missing observations or a pronounced shift in median."""
    columns = defaultdict(list)
    for state, raw in rows:
        usage = diagnostics.safe_usage(json.loads(raw) if state == "settled" and raw else None)
        for field in ("input_tokens", "output_tokens", "cached_input_tokens"):
            value = (usage["tokens"] or {}).get(field)
            if value is not None:
                columns[field].append(value)
    result = dict(version=VERSION, calls=len(rows), minimum=MINIMUM, fields={})
    for key in ("input_tokens", "output_tokens", "cached_input_tokens"):
        values = columns[key]
        drift = None
        if len(values) == len(rows) and len(values) >= MINIMUM:
            mid = len(values) // 2
            old, new = median(values[mid:]), median(values[:mid])
            drift = max(old, new) > 2 * max(1, min(old, new))
        result["fields"][key] = dict(observed=len(values), missing=len(rows)-len(values), drift=drift,
                                     span=[min(values), max(values)] if drift is False else None,
                                     median=median(values) if drift is False else None)
    return result


def lookup(project, groups):
    if not groups or project is None:
        return []
    key = usage_limits.project_id(project)
    try:
        with registration.connection(write=False) as db:
            if not usage_limits._present(db, "call_features"):
                return []
            db.execute("BEGIN")
            revision = usage_limits.policy(db)["revision"]
            result = []
            for (signature, route, model), jobs in groups.items():
                rows = db.execute("SELECT state,receipt FROM main.call_features f JOIN main.usage_calls u USING(call_id) "
                                  "WHERE f.feature=? AND f.policy_revision=? AND u.project=? AND u.route=? AND u.model=? "
                                  "ORDER BY f.started DESC, f.rowid DESC LIMIT ?",
                                  (signature, revision, key, route, model, SAMPLE)).fetchall()
                if rows:
                    result.append(dict(feature=signature, route=route, model=model, policy_revision=revision,
                                       jobs=jobs, **observations(rows)))
            return result
    except (sqlite3.Error, OSError, ValueError):
        return []
