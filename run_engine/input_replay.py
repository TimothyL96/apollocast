"""Reproduce late steering across a sealed checkpoint. No model, network or user workspace writes."""

from contextlib import ExitStack, closing
import sqlite3

from tool_catalog.checks import KEY, digest, validate
from . import journal, planner, task_context, task_inbox, task_routing, tasks


BOUNDARIES = ("brief", "during-tool", "before-checkpoint", "during-reset", "before-reply")


def script(spec):
    planner.known_fields(spec, ("version", "events", "expected"), (), "message replay")
    if type(spec["version"]) is not int or spec["version"] != 1:
        raise ValueError("Choose replay format 1")
    events = spec["events"]
    if not isinstance(events, list) or not 2 <= len(events) <= 40:
        raise ValueError("A replay needs two to forty sends including a late correction")
    previous = 0
    saved = {}
    for entry in events:
        planner.known_fields(entry, ("id", "at", "mode", "kind", "text"), ("replaces",), "scripted send")
        validate(KEY, entry["id"], "script ID")
        task_inbox.text_bytes(entry["text"])
        if (
            entry["at"] not in BOUNDARIES
            or entry["mode"] not in ("steer", "queue")
            or not isinstance(entry["kind"], str)
            or entry["kind"] not in task_routing.KINDS
        ):
            raise ValueError("Unknown boundary, send mode or requirement kind")
        index = BOUNDARIES.index(entry["at"])
        if index < previous:
            raise ValueError("Use nondecreasing send boundaries")
        previous = index
        if "replaces" in entry:
            validate(KEY, entry["replaces"], "replacement target")
            before = saved.get(entry["replaces"])
            if not before or before["mode"] != entry["mode"]:
                raise ValueError("Replace an earlier requirement in the same lane")
        original = saved.setdefault(entry["id"], entry)
        if any(original.get(k) != entry.get(k) for k in ("mode", "kind", "text", "replaces")):
            raise ValueError("A delivery retry must carry identical content")
    if not any(e["at"] == "during-reset" and e["mode"] == "steer" for e in events):
        raise ValueError("Script a correction during reset")
    expected = spec["expected"]
    planner.known_fields(expected, ("steer", "queue", "answers"), (), "expected request IDs")
    for ids in expected.values():
        if (
            not isinstance(ids, list)
            or any(not isinstance(k, str) or k not in saved for k in ids)
            or len(ids) != len(set(ids))
        ):
            raise ValueError("Expected IDs must be distinct scripted messages")
    return events


def connection(stack):
    db = stack.enter_context(closing(sqlite3.connect(":memory:")))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def exercise(events, expected, *, reset):
    with ExitStack() as stack:
        db = connection(stack)
        journal.initialize(db)
        tasks.initialize(db)
        task_inbox.initialize(db)
        row = tasks.create_record(db, "fixture", "Retain instructions", "local-check", tasks.role_pin(None))
        receipts, requirements = {}, {}
        sealed = None
        restored, retried, fenced = False, 0, False
        for item in events:
            late = item["at"] == "during-reset"
            if late and sealed is None:
                sealed = task_inbox.frozen_inputs(db, row)
            clause = dict(kind=item["kind"], start=0, end=len(item["text"]))
            if "replaces" in item:
                clause["replaces"] = dict(id=requirements[item["replaces"]], version=1)
            payload = dict(
                kind="message",
                mode=item["mode"],
                text=item["text"],
                target=row["id"],
                targets=[row["id"]],
                reply_to=None,
                clauses=[clause],
            )
            request = item["id"]
            with db:
                accepted = task_inbox.accept(db, row, [], row["conversation"], request, payload)
            message = accepted["id"]
            if request in receipts:
                if receipts[request] != message:
                    raise ValueError("A retry created a second effect")
                retried += 1
            receipts[request] = message
            if late and item["mode"] == "steer" and not restored:
                fenced = bool(task_inbox.input_problem(db, row, {"task_inputs": sealed}))
                if reset:
                    recovered = connection(stack)
                    db.backup(recovered)
                    db = recovered
                    row = tasks.read(db, "fixture", row["id"])
                restored = True
            with db:
                decision = task_routing.resolve(db, row, message)
            requirements[request] = decision["requirements"][0]["id"]
        source = {v: k for k, v in receipts.items()}
        active = task_inbox.frozen_inputs(db, row) or {"messages": []}
        waiting = db.execute(
            "SELECT message FROM inbox_items WHERE lane='queue' AND state='waiting' ORDER BY position"
        )
        owed = task_routing.owed_answers(db, row)
        observed = dict(
            steer=[source[m["id"]] for m in active["messages"]],
            queue=[source[r[0]] for r in waiting],
            answers=[k for k, v in requirements.items() if (v, 1) in owed],
        )
        lost = sum(len(set(expected[k]) - set(observed[k])) for k in expected)
        unexpected = sum(len(set(observed[k]) - set(expected[k])) for k in expected)
        count = db.execute("SELECT count(*) FROM inbox_receipts").fetchone()[0]
        passed = observed == expected and count == len(receipts) and fenced
        return dict(
            reset=reset,
            unique_receipts=count,
            transport_retries=retried,
            late_fence=fenced,
            missing=lost,
            unexpected=unexpected,
            order_exact=observed == expected,
            observed_sha256=digest(observed),
            counts={k: len(v) for k, v in observed.items()},
            mechanism="pass" if passed else "fail",
            task="unknown",
            provider_calls=0,
        )


def compare(spec):
    events = script(spec)
    outcomes = [exercise(events, spec["expected"], reset=reset) for reset in (False, True)]
    manifest = dict(
        version=1,
        fixture=digest(spec),
        expected=digest(spec["expected"]),
        events=len(events),
        protocol="inbox-journal-v1",
        provider="none",
        boundary_order=list(BOUNDARIES),
        comparison="continuation-vs-reopened-journal",
    )
    return dict(
        id=digest(manifest),
        manifest=manifest,
        rows=outcomes,
        same_projection=outcomes[0]["observed_sha256"] == outcomes[1]["observed_sha256"],
        interpretation="Local receipt and routing evidence only. Candidate and answer quality were not observed.",
    )
