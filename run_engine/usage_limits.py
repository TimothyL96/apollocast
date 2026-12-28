"""Shared launch limits and provider observations in the account admission registry.

One writer transaction spans the account registry and the workspace journal.
A native launch is one invocation. Its internal model calls are opaque.
"""

import json
import random
import re
import time
from decimal import Decimal
from pathlib import Path

from tool_catalog.checks import digest
from . import diagnostics, journal, registration


LABEL = re.compile(r"[a-z][a-z0-9_-]{0,47}")
ROUTE = re.compile(r"(?:native|direct)/[a-z][a-z0-9_-]{0,47}")
MAX = 10 ** 12


def _integer(value, name, low=0, high=MAX):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Invalid {name}")
    return value


def _route(value):
    if not isinstance(value, str) or not ROUTE.fullmatch(value):
        raise ValueError("Choose a nonsecret native or direct route label")
    return value


def project_id(project):
    return digest(registration.key_for(Path(project).resolve()))


def _schema(db):
    db.execute("CREATE TABLE IF NOT EXISTS main.usage_policy (id INTEGER PRIMARY KEY CHECK(id=1), "
               "revision INTEGER NOT NULL, document TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS main.usage_calls (call_id TEXT PRIMARY KEY, "
               "route TEXT NOT NULL, project TEXT NOT NULL, model TEXT NOT NULL, "
               "run TEXT NOT NULL, job TEXT NOT NULL, seat TEXT NOT NULL, attempt TEXT NOT NULL, "
               "started INTEGER NOT NULL, state TEXT NOT NULL, input_tokens INTEGER, "
               "output_tokens INTEGER, receipt TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS main.usage_route ON usage_calls(route,started)")
    db.execute("CREATE INDEX IF NOT EXISTS main.usage_active ON usage_calls(route,state)")
    db.execute("CREATE TABLE IF NOT EXISTS main.usage_attribution (call_id TEXT PRIMARY KEY REFERENCES usage_calls(call_id), "
               "agent TEXT NOT NULL, purpose TEXT NOT NULL, retry INTEGER NOT NULL, work TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS main.usage_project_window ON usage_calls(project,started)")
    db.execute("CREATE INDEX IF NOT EXISTS main.usage_work ON usage_attribution(work)")
    db.execute("CREATE TABLE IF NOT EXISTS main.usage_holds (route TEXT PRIMARY KEY, reason TEXT NOT NULL, "
               "until_epoch INTEGER, version TEXT NOT NULL)")


def _present(db, name):
    return db is not None and db.execute(
        "SELECT 1 FROM main.sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def policy(db):
    if _present(db, "usage_policy"):
        row = db.execute("SELECT revision,document FROM main.usage_policy WHERE id=1").fetchone()
        if row:
            return dict(revision=row[0], rules=json.loads(row[1]))
    return dict(revision=0, rules=[])


def _rules(rules):
    if not isinstance(rules, list) or len(rules) > 64:
        raise ValueError("Supply up to 64 usage rules")
    names = set()
    required = {"name", "routes", "seconds", "starts", "parallel"}
    for item in rules:
        if (not isinstance(item, dict) or not required <= item.keys() or
                set(item) - required - {"reserve", "project", "model", "input_tokens", "output_tokens", "alert_percent"}):
            raise ValueError("Unsupported limit. Native routes can bound launches, never internal requests or spend")
        name = item["name"]
        if not isinstance(name, str) or not LABEL.fullmatch(name) or name in names:
            raise ValueError("Choose unique nonsecret rule labels")
        names.add(name)
        routes = item["routes"]
        if (not isinstance(routes, list) or not 1 <= len(routes) <= 32 or
                len({_route(r) for r in routes}) != len(routes)):
            raise ValueError("Choose distinct account routes")
        _integer(item["seconds"], "window", 1, 366 * 86400)
        _integer(item["starts"], "starts", 1, 10 ** 8)
        _integer(item["parallel"], "parallel", 1, 10000)
        _integer(item.get("reserve", 0), "protected starts", 0, item["starts"])
        _integer(item.get("alert_percent", 80), "alert threshold", 1, 100)
        for key in ("input_tokens", "output_tokens"):
            if key in item:
                if any(r.startswith("native/") for r in routes):
                    raise ValueError("Internal token limits cannot be enforced inside installed agents")
                _integer(item[key], key, 1)
        if "project" in item and (not isinstance(item["project"], str) or
                                  not re.fullmatch("[a-f0-9]{64}", item["project"])):
            raise ValueError("Use the project identifier from quota status")
        if "model" in item and (not isinstance(item["model"], str) or
                                not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,128}", item["model"])):
            raise ValueError("Invalid model label")
    return rules


def update(rules, *, approve=None):
    """Replace the entire account policy after an exact, revision-bound preview."""
    rules = _rules(rules)
    with registration.connection(write=approve is not None) as db:
        current = policy(db)
        change = dict(previous=current, rules=rules, scope="account", operation="replace-usage-rules")
        expected = digest(change)
        if approve is not None:
            if approve != expected:
                raise ValueError("Usage rules changed. Preview the entire account policy again")
            _schema(db)
            db.execute("INSERT OR REPLACE INTO main.usage_policy VALUES (1,?,?)",
                       (current["revision"] + 1, journal.encoded(rules)))
        return dict(preview=change, digest=expected, applied=approve is not None)


def _snapshot(db, rule, now):
    start = now - now % rule["seconds"]
    args = list(rule["routes"])
    where = "route IN (" + ",".join("?" for _ in args) + ")"
    for field in ("project", "model"):
        if field in rule:
            where += " AND " + field + "=?"
            args.append(rule[field])
    row = (0, 0, 0, 0, 0, 0, 0)
    if _present(db, "usage_calls"):
        # Live and uncertain reservations stay charged through a window boundary.
        attribution = _present(db, "usage_attribution")
        join = " LEFT JOIN main.usage_attribution USING(call_id)" if attribution else ""
        verified = "coalesce(sum(started>=? AND purpose='verification'),0)" if attribution else "0"
        row = db.execute("SELECT count(*), coalesce(sum(state!='settled'),0), "
                         "coalesce(sum(input_tokens),0), coalesce(sum(output_tokens),0), "
                         "count(*)-count(input_tokens), count(*)-count(output_tokens), " + verified +
                         " FROM main.usage_calls" + join + " WHERE " + where +
                         " AND (started>=? OR state!='settled')",
                         (start, *args, start) if attribution else (*args, start)).fetchone()
    remaining = rule["starts"] - row[0]
    # A check already charged in this window consumes one protected start.
    # A still-unsettled check from a prior window cannot spend this window's reserve.
    protected_remaining = max(0, rule.get("reserve", 0) - row[6])
    result = dict(name=rule["name"], starts=row[0], active=row[1], resets_at=start + rule["seconds"],
                  remaining=max(0, remaining), ordinary=max(0, remaining - protected_remaining),
                  alert=row[0] * 100 >= rule["starts"] * rule.get("alert_percent", 80))
    for i, field in enumerate(("input_tokens", "output_tokens")):
        result[field] = None if row[4 + i] else row[2 + i]
    return result


def _holds(db, now):
    if not _present(db, "usage_holds"):
        return {}
    return {row[0]: dict(reason=row[1], until=row[2], version=row[3]) for row in db.execute(
        "SELECT route,reason,until_epoch,version FROM main.usage_holds WHERE until_epoch IS NULL OR until_epoch>?",
        (now,))}


def status(project):
    with registration.connection(write=False) as db:
        if db is not None:
            db.execute("BEGIN")
        current = policy(db)
        now = int(time.time())
        return dict(project=project_id(project), policy=current, holds=_holds(db, now),
                    windows=[_snapshot(db, r, now) for r in _rules(current["rules"])],
                    provider_remaining=None, scope="Apollo launches on this account")


def report(project, start, end):
    """Aggregate provider observations, keeping every unknown and cache field separate."""
    _integer(start, "window start")
    _integer(end, "window end", start + 1)
    project_key = project_id(project)
    groups = {}
    with registration.connection(write=False) as db:
        if _present(db, "usage_attribution"):
            rows = db.execute("SELECT route,model,agent,purpose,retry,state,receipt FROM main.usage_calls "
                              "LEFT JOIN main.usage_attribution USING(call_id) WHERE project=? "
                              "AND started>=? AND started<? ORDER BY started,call_id", (project_key, start, end))
            for route, model, agent, purpose, retry, state, receipt in rows:
                key = route, model, agent, purpose, retry
                if key not in groups:
                    groups[key] = dict(route=route, model=model, agent=agent, purpose=purpose, retry=bool(retry),
                                       calls=0, pending=0, uncertain=0, observed={}, missing={})
                entry = groups[key]
                entry["calls"] += 1
                entry["pending"] += state == "reserved"
                entry["uncertain"] += state == "uncertain"
                usage = diagnostics.safe_usage(json.loads(receipt) if receipt else None)
                counts = usage["tokens"] or {}
                for field in (*diagnostics.TOKEN_FIELDS, "reported_cost_usd"):
                    value = counts.get(field, usage.get(field))
                    totals, missing = entry["observed"], entry["missing"]
                    if value is None:
                        missing[field] = missing.get(field, 0) + 1
                    elif field == "reported_cost_usd":
                        totals[field] = str(Decimal(totals.get(field, "0")) + Decimal(str(value)))
                    else:
                        totals[field] = totals.get(field, 0) + value
    return dict(project=project_key, from_epoch=start, to_epoch=end, groups=list(groups.values()))


def hold(db, route, reason, *, until=None):
    _route(route)
    if reason not in ("rate-limit", "billing", "authentication", "overload", "unknown"):
        raise ValueError("Unknown provider hold")
    if until is not None:
        _integer(until, "retry time", 1)
    _schema(db)
    db.execute("INSERT INTO main.usage_holds VALUES (?,?,?,?) ON CONFLICT(route) DO UPDATE "
               "SET reason=excluded.reason, until_epoch=excluded.until_epoch, version=excluded.version "
               "WHERE excluded.until_epoch IS NULL OR usage_holds.until_epoch < excluded.until_epoch",
               (route, reason, until, journal.unique_id("hold")))


def retry_at(now, failures, deadline, *, retry_after=None):
    """Return a persisted retry candidate only for known pre-acceptance failures."""
    _integer(now, "time")
    _integer(failures, "failures", 1)
    _integer(deadline, "retry deadline")
    if failures > 6:
        return None
    after = (_integer(retry_after, "retry hint") if retry_after is not None
             else random.randint(1, 2 ** failures))
    due = now + max(1, after)
    return due if due <= deadline else None


def release_hold(db, route, version):
    _schema(db)
    if db.execute("DELETE FROM main.usage_holds WHERE route=? AND version=?",
                  (_route(route), version)).rowcount != 1:
        raise ValueError("Hold changed. Check current provider status first")
    return dict(route=route, cleared=True, dispatched=False)


def clear(route, version):
    with registration.connection(write=True) as db:
        return release_hold(db, route, version)


def reserve(db, *, call_id, route, project, model, run, job, seat, attempt, protected=False, bounds=None,
            agent=None, purpose=None, retry=False, work=None, feature=None):
    """Check every matching limit within the scheduler's writer transaction."""
    if not db.in_transaction:
        raise ValueError("Usage reservation requires the account writer transaction")
    _route(route)
    purpose = purpose or ("verification" if protected else "primary")
    if (purpose not in ("primary", "helper", "verification", "summary") or type(retry) is not bool or
            type(protected) is not bool or protected != (purpose == "verification")):
        raise ValueError("Invalid usage attribution")
    bounds = {} if bounds is None else bounds
    if (not isinstance(bounds, dict) or set(bounds) - {"input_tokens", "output_tokens"} or
            (bounds and route.startswith("native/"))):
        raise ValueError("Unsupported internal request bounds")
    for key, value in bounds.items():
        _integer(value, key, 0, 10 ** 9)
    _schema(db)
    project = project_id(project)
    now = int(time.time())
    if db.execute("SELECT 1 FROM main.usage_calls WHERE call_id=?", (call_id,)).fetchone():
        return "This call already has a reservation. Reconcile the original receipt."
    paused = _holds(db, now).get(route)
    if paused:
        return "Route paused for " + paused["reason"] + ". Inspect account usage before retry."
    current_policy = policy(db)
    for rule in _rules(current_policy["rules"]):
        if (route not in rule["routes"] or rule.get("project", project) != project or
                rule.get("model", model) != model):
            continue
        view = _snapshot(db, rule, now)
        blocker = None
        if view["active"] >= rule["parallel"]:
            blocker = "concurrent launches"
        elif not view["remaining"]:
            blocker = "launch allowance"
        elif not protected and not view["ordinary"]:
            blocker = "verification reserve"
        for key in ("input_tokens", "output_tokens"):
            if key in rule and (view[key] is None or key not in bounds or view[key] + bounds[key] > rule[key]):
                blocker = key
        if blocker:
            return f"Shared limit {rule['name']} held this call for {blocker}. Inspect quota before retry."
    if work and purpose != "verification" and journal.exists_table(db, "execution") and db.execute(
            "SELECT 1 FROM main.usage_attribution a JOIN main.usage_calls c USING(call_id) "
            "WHERE a.work=? AND c.project=? AND c.attempt<>? AND c.state!='settled' "
            "AND a.purpose!='verification' LIMIT 1", (work, project, attempt)).fetchone():
        journal.event(db, run, "usage-overlap", attempt=attempt, job=job, route=route,
                      reason="Another active launch has matching work and inputs")
    db.execute("INSERT INTO main.usage_calls VALUES (?,?,?,?,?,?,?,?,?,'reserved',?,?,NULL)",
               (call_id, route, project, model, run, job, seat, attempt, now,
                bounds.get("input_tokens"), bounds.get("output_tokens")))
    db.execute("INSERT INTO main.usage_attribution VALUES (?,?,?,?,?)",
               (call_id, agent or digest([project, run, seat]), purpose, retry, work))
    if feature is not None:
        from . import resource_history
        resource_history.record(db, call_id, feature, current_policy["revision"], now)
    return None


def settle(db, call_id, usage, *, uncertain=False):
    """Release only confirmed attempts. Never replace missing usage with zero."""
    if not _present(db, "usage_calls"):
        return False
    row = db.execute("SELECT state,receipt,input_tokens,output_tokens,route FROM main.usage_calls "
                     "WHERE call_id=?", (call_id,)).fetchone()
    if not row:
        return False
    safe = diagnostics.safe_usage(usage)
    receipt = journal.encoded(safe)
    if row[0] == "settled":
        if uncertain or row[1] != receipt:
            raise ValueError("Usage receipt conflicts with an already settled call")
        return False
    values = safe["tokens"] or {}
    actual = [values.get(k) for k in ("input_tokens", "output_tokens")]
    if uncertain:
        db.execute("UPDATE main.usage_calls SET state='uncertain' WHERE call_id=?", (call_id,))
    else:
        # A known bound remains reserved if the provider omits the final count.
        for i in (0, 1):
            if row[2 + i] is not None and actual[i] is not None and actual[i] > row[2 + i]:
                hold(db, row[4], "unknown")
        db.execute("UPDATE main.usage_calls SET state='settled',receipt=?,"
                   "input_tokens=coalesce(?,input_tokens),output_tokens=coalesce(?,output_tokens) "
                   "WHERE call_id=?", (receipt, *actual, call_id))
    return True


def native_dispatch(db, workspace, run, job, attempt):
    if job["kind"] == "tool":
        return None
    plan = json.loads(db.execute("SELECT plan FROM execution WHERE id=?", (run,)).fetchone()[0])
    if digest(plan) != run or job not in plan["jobs"]:
        raise ValueError("Usage reservation requires the approved job")
    seat = next(node for node in plan["assignment"]["team"]["nodes"] if node["id"] == job["seat"])
    effective = seat["effective"]
    if not effective.get("harness"):
        return "Select an installed agent or direct route and approve the revised plan before dispatch."
    route = "native/" + effective["harness"]
    from . import tasks
    link = tasks.linked(db, run)
    pin = json.loads(link["pin"]) if link else {}
    purpose = ("verification" if "acceptance" in job else
               "primary" if pin.get("agent", job["seat"]) == job["seat"] else "helper")
    agent = (db.execute("SELECT agent FROM run_agents WHERE run=? AND seat=?", (run, job["seat"])).fetchone()[0]
             if link else None)
    work = digest([plan.get("commit"), job.get("instruction"), job.get("files"), job["kind"]])
    from . import resource_history
    project = workspace / plan["project"]
    reason = reserve(db, call_id=attempt, route=route, project=project,
                     model=effective.get("model") or "", run=run, job=job["id"], seat=job["seat"],
                     attempt=attempt, protected=purpose == "verification", agent=agent, purpose=purpose,
                     feature=resource_history.feature(seat, job, purpose),
                     retry=journal.chargeable_attempts(db, run, job["id"]) > 1, work=work)
    if reason:
        journal.event(db, run, "usage-held", attempt=attempt, job=job["id"], route=route, reason=reason)
    return reason


def finish_native(db, run, attempt, state, result):
    if not settle(db, attempt, result.get("usage"), uncertain=state == "lease-unconfirmed"):
        return
    if state == "passed":
        return
    for event in journal.matching_events(db, run, kind="attempt-progress", attempt=attempt):
        details = event["details"]
        if (details.get("stage") == "provider-failed" and
                details.get("reason") in ("authentication", "billing", "rate-limit")):
            route = db.execute("SELECT route FROM main.usage_calls WHERE call_id=?", (attempt,)).fetchone()[0]
            hold(db, route, details["reason"])
            break


def abandon_direct(db, attempt):
    """Hold unconfirmed HTTP call reservations after proven local controller exit."""
    if _present(db, "usage_calls"):
        return bool(db.execute("UPDATE main.usage_calls SET state='uncertain' WHERE attempt=? "
                               "AND route LIKE 'direct/%' AND state='reserved'", (attempt,)).rowcount)
    return False


def direct_receipts_match(db, project, run, job, attempt, receipts):
    from . import direct

    if not _present(db, "usage_calls"):
        return False
    owner = (direct.ROUTE, project_id(project), run, job["id"], job["seat"], job["direct"]["requested"]["model"], "settled")
    rows = db.execute("SELECT route,project,run,job,seat,model,state,call_id,receipt FROM main.usage_calls WHERE attempt=?",
                      (attempt,)).fetchall()
    return all(tuple(row)[:7] == owner for row in rows) and {row["call_id"]: row["receipt"] for row in rows} == receipts


def configure(parser, command):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--from-epoch", type=int, help="report project usage since this Unix second")
    parser.add_argument("--to-epoch", type=int, help="exclusive end of the project usage report")
    group.add_argument("--file", help="preview replacement account usage rules from a JSON array")
    group.add_argument("--clear", metavar="ROUTE", help="clear a provider hold after verifying account status")
    parser.add_argument("--approve", metavar="DIGEST", help="apply this usage rules preview")
    parser.add_argument("--version", help="exact hold version to clear")


def execute(args, project):
    from team_builder.app import read_document

    if args.approve is not None and not args.file:
        raise ValueError("Supply the previewed rules with --file")
    if bool(args.clear) != bool(args.version):
        raise ValueError("Clearing requires --clear ROUTE and --version VERSION")
    if args.to_epoch is not None and args.from_epoch is None:
        raise ValueError("Supply --from-epoch with --to-epoch")
    if args.from_epoch is not None:
        response = report(project, args.from_epoch, args.to_epoch if args.to_epoch is not None else int(time.time()) + 1)
    elif args.file:
        response = update(read_document(args.file, limit=64 * 1024), approve=args.approve)
    elif args.clear:
        response = clear(args.clear, args.version)
    else:
        response = status(project)
    print(json.dumps(response, indent=2, allow_nan=False))
