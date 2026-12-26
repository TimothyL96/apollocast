import concurrent.futures
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrate import RUNS
from run_engine import journal, process, trace
from team_builder import runs
from team_builder.store import Missing, database
from tool_catalog.checks import CSV_ROWS, digest


class TraceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="apollo-trace-")
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name).resolve()
        (self.workspace / RUNS).mkdir(parents=True)
        self.project = self.make_project("selected")
        self.other = self.make_project("other")
        self.source = dict(id="source", seat="writer", kind="harness", needs=[])
        self.check = dict(id="check", seat="local-check", kind="tool", needs=[], tool=CSV_ROWS)
        self.reader = dict(id="reader", seat="reviewer", kind="harness", needs=["source", "check"],
                           context={"order_only_dependencies": ["check"]})
        self.plan = dict(project=journal.project_key(self.project, self.workspace), assignment=dict(id="fixture"),
                         jobs=[self.source, self.check, self.reader], run_slots=2, satisfaction=[], schema=1,
                         workspace=str(self.workspace), workspace_slots=2, project_slots=2, commit="c" * 40)
        self.run = self.approve(self.plan)

    def make_project(self, name):
        project = self.workspace / name
        (project / RUNS).mkdir(parents=True)
        with database(project) as db:
            db.execute("CREATE TABLE execution_binding (id INTEGER PRIMARY KEY, workspace TEXT, slots INTEGER)")
            db.execute("INSERT INTO execution_binding VALUES (1,?,1)", (str(self.workspace),))
        return project

    def approve(self, plan, *, amendment=False):
        run = digest(plan)
        with journal.connection(self.workspace, write=True) as db:
            journal.initialize(db)
            db.execute("INSERT INTO execution(id,project,plan,state) VALUES (?,?,?,'approved')",
                       (run, plan["project"], journal.encoded(plan)))
            db.executemany("INSERT INTO jobs(run,id,state) VALUES (?,?,'pending')",
                           ((run, job["id"]) for job in plan["jobs"]))
            self.record(db, "amendment-approved" if amendment else "plan-approved", run=run)
        return run

    def record(self, db, kind, *, run=None, when="2026-03-15T23:55:00.000+00:00", **kwargs):
        with mock.patch.object(journal, "timestamp", return_value=when):
            event = journal.event(db, run or self.run, kind, **kwargs)
        cursor = db.execute("SELECT cursor FROM events WHERE id=?", (event,)).fetchone()[0]
        return event, cursor

    def test_progress_keeps_stop_target_and_unbound_notices_are_withheld(self):
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, self.source)
            stamp = journal.revision(db, self.run)
            for kind in ("direct-stream", "native-child-observed"):
                self.record(db, kind, job="reader", attempt=attempt, text="private progress")
                self.assertEqual(journal.revision(db, self.run), stamp)
            self.record(db, "task-steering-saved", task="unknown")
            self.assertNotEqual(journal.revision(db, self.run), stamp)
        view = trace.read(self.project, self.run)
        self.assertEqual(view["summary"]["coverage"], "partial")
        self.assertNotIn("private progress", json.dumps(view))
        self.assertEqual([item["kind"] for item in view["events"]], ["plan-approved", "attempt-started"])

    def start(self, db, job, *, run=None, **time):
        attempt = journal.unique_id("a")
        db.execute("INSERT INTO attempts(id,run,job,state) VALUES (?,?,?,'running')", (attempt, run or self.run, job["id"]))
        event, cursor = self.record(db, "attempt-started", run=run, job=job["id"], attempt=attempt, seat=job["seat"], **time)
        return attempt, cursor

    def dispatch(self, db, job, attempt, *, run=None, **details):
        return self.record(db, "attempt-dispatched", run=run, job=job["id"], attempt=attempt, seat=job["seat"], **details)[1]

    def finish(self, db, job, attempt, outcome, *, run=None, output=None, **details):
        db.execute("UPDATE attempts SET state=?,result=? WHERE id=?",
                   (outcome, journal.encoded(output or {}), attempt))
        return self.record(db, "attempt-" + outcome, run=run, job=job["id"], attempt=attempt, **details)[1]

    def test_verified_lifecycle_routes_and_cutoff(self):
        report = b"Recorded finding"
        candidate = hashlib.sha256(report).hexdigest()
        with journal.connection(self.workspace, write=True) as db:
            began = self.record(db, "run-started")[1]
            source, claimed = self.start(db, self.source, when="2026-03-15T23:55:01.000+00:00")
            dispatch = self.dispatch(db, self.source, source, when="2026-03-15T23:55:02.300+00:00", communications=[])
            self.record(db, "attempt-progress", job="source", attempt=source, stage="turn-started")
            self.record(db, "attempt-progress", job="source", attempt=source, stage="turn-completed",
                        usage={"tokens": {"input_tokens": 12, "output_tokens": 3}, "reported_cost_usd": 0.004})
            self.record(db, "attempt-progress", job="source", attempt=source, stage="tool-observations",
                        tool_calls={"coverage": "complete", "calls": []})
            self.finish(db, self.source, source, "passed", output={"candidate": {"sha256": candidate, "bytes": len(report)}},
                        candidate=candidate, when="2026-03-15T23:55:04.400+00:00")
            check, _ = self.start(db, self.check)
            receipt = dict(assignment="fixture", plan_revision=self.run, seat=self.check["seat"], attempt=check,
                           tool=CSV_ROWS, disposition="pass")
            receipt_id = digest(receipt)
            # Built-in tool evidence predates a dedicated dispatch event.
            self.finish(db, self.check, check, "passed", output={"receipt": dict(receipt, id=receipt_id)}, receipt=receipt_id)
            reader, _ = self.start(db, self.reader)
            prepared = self.record(db, "dependency-handoff", job="reader", attempt=reader,
                                   inputs=[dict(job="source", attempt=source, candidate=candidate),
                                           dict(job="check", attempt=check, receipt=receipt_id)])[1]
            delivery = self.dispatch(db, self.reader, reader, communications=[dict(
                kind="candidate-report", origin=dict(run=self.run, job="source", attempt=source, seat="writer"),
                references={"candidate": candidate}, bytes=len(report), truncated=False, sha256=candidate)])
            self.record(db, "attempt-progress", job="reader", attempt=reader, stage="turn-completed",
                        usage={"tokens": {"input_tokens": 4}})
            self.finish(db, self.reader, reader, "failed", reason="The report did not pass")
            self.record(db, "run-failed")
            self.record(db, "review-verdict", verdict="changes-requested")
            db.execute("UPDATE execution SET state='failed' WHERE id=?", (self.run,))

        approved = trace.read(self.project, self.run, through=began - 1)
        self.assertEqual(approved["summary"]["state"], "approved")
        self.assertEqual(approved["today"]["attempts"], dict(started=0, ended=0, retried=0))
        reserved = trace.read(self.project, self.run, through=claimed)
        self.assertIsNone(reserved["events"][-1]["timing"]["dispatched_at"])
        dispatched = trace.read(self.project, self.run, through=dispatch)
        self.assertEqual(dispatched["events"][-1]["timing"]["preparation_ms"], 1300)
        self.assertIsNone(dispatched["events"][-1]["timing"]["execution_ms"])
        self.assertIsNone(dispatched["usage"]["cost"]["reported_usd"])
        prep = trace.read(self.project, self.run, after=prepared - 1, through=prepared)["events"][0]
        self.assertEqual(prep["handoffs"][0]["phase"], "prepared")
        self.assertEqual(len(prep["handoffs"]), 1)
        sent = trace.read(self.project, self.run, after=prepared, through=delivery)["events"][0]
        handoff = sent["handoffs"][0]
        self.assertEqual((handoff["phase"], handoff["origin"]["seat"], handoff["recipient"]["seat"]),
                         ("dispatched", "writer", "reviewer"))
        self.assertEqual(handoff["references"], [dict(id=self.run, job="source", attempt=source, kind="candidate", sha256=candidate)])

        full = trace.read(self.project, self.run, through=trace.MAX_CURSOR,
                          timezone_name="Asia/Singapore", utc_offset_minutes=480)
        self.assertEqual(full["summary"]["state"], "failed")
        self.assertEqual(full["summary"]["coverage"], "complete")
        self.assertEqual(full["summary"]["blocker"], dict(job="reader", seat="reviewer", reason="The report did not pass"))
        self.assertEqual(full["today"]["date"], "2026-03-16")
        self.assertEqual(full["today"]["attempts"], dict(started=3, ended=3, retried=0))
        self.assertEqual(full["today"]["review"], dict(approved=0, changes_requested=1))
        self.assertEqual(full["usage"]["model_requests"]["observed"], 2)
        self.assertEqual(full["usage"]["tool_calls"], dict(observed=1, coverage="partial"))
        self.assertEqual(full["usage"]["cost"], dict(reported_usd=0.004, attempts_reported=1, attempts_unknown=1,
                                                      coverage="partial"))
        self.assertEqual(full["usage"]["tokens"]["reported"], dict(input_tokens=16, output_tokens=3))
        self.assertEqual({(route["kind"], route["origin"]["seat"], route["recipient"]["seat"], route["observed"])
                          for route in full["routes"]["items"]},
                         {("dispatch", None, "writer", 1), ("dispatch", None, "reviewer", 1),
                          ("handoff-item", "writer", "reviewer", 1), ("tool-call", "local-check", None, 1)})

    def test_dispatch_lifecycle_pin_is_verified_and_private(self):
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, self.source)
            evidence = f"posix-group-v1:{attempt}:123:fixture-private-identity"
            pin = process.evidence_pin(attempt, evidence)
            db.execute("UPDATE attempts SET evidence=? WHERE id=?", (evidence, attempt))
            cursor = self.dispatch(db, self.source, attempt, lifecycle=pin)
        result = trace.read(self.project, self.run, through=cursor)
        self.assertEqual(result["events"][-1]["lifecycle"],
                         dict(backend="posix-process-group", coverage="recorded-dispatch-bound"))
        self.assertNotIn(evidence, json.dumps(result))
        self.assertNotIn(pin["sha256"], json.dumps(result))
        with journal.connection(self.workspace, write=True) as db:
            db.execute("UPDATE attempts SET evidence=? WHERE id=?", ("windows-job", attempt))
        corrupted = trace.read(self.project, self.run, through=cursor)
        self.assertEqual(corrupted["summary"]["coverage"], "partial")
        self.assertFalse(any(e["kind"] == "attempt-dispatched" for e in corrupted["events"]))

    def test_historical_trace_identifies_project_capacity_with_a_larger_run_limit(self):
        run = self.approve(dict(self.plan, run_slots=500, project_slots=1))
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started", run=run)
            attempt, claimed = self.start(db, self.source, run=run)
            ended = self.finish(db, self.source, attempt, "failed", run=run)
        full = trace.read(self.project, run, through=claimed)
        waiting = {job["job"]: job["reason"] for job in full["summary"]["waiting"]}
        self.assertEqual(waiting["check"], "Project capacity is in use")
        self.assertEqual(waiting["reader"], "Waiting for prerequisites")
        after = trace.read(self.project, run, through=ended)
        self.assertEqual(after["summary"]["waiting"][0]["reason"], "Waiting for dispatch")

    def test_pages_keep_a_stable_head_across_a_concurrent_append(self):
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started")
            last = self.record(db, "run-paused")[1]
        first = trace.read(self.project, self.run, limit=1)
        self.assertEqual(first["through"], last)
        with concurrent.futures.ThreadPoolExecutor() as workers:
            pinned = workers.submit(trace.read, self.project, self.run, after=first["next_after"], through=last)
            with journal.connection(self.workspace, write=True) as db:
                added = self.record(db, "run-started")[1]
            second = pinned.result(timeout=5)
        self.assertEqual([event["kind"] for event in second["events"]], ["run-started", "run-paused"])
        self.assertEqual(second["summary"]["state"], "paused")
        self.assertIsNone(second["next_after"])
        live = trace.read(self.project, self.run, after=second["cursor"])
        self.assertEqual([event["cursor"] for event in live["events"]], [added])

    def test_carried_handoff_uses_verified_original_run(self):
        report = b"Original approved evidence"
        sha = hashlib.sha256(report).hexdigest()
        with journal.connection(self.workspace, write=True) as db:
            source, _ = self.start(db, self.source)
            self.dispatch(db, self.source, source)
            self.finish(db, self.source, source, "passed", output={"candidate": {"sha256": sha, "bytes": len(report)}},
                        candidate=sha)
        origin = dict(run=self.run, attempt=source, evidence=dict(candidate=sha))
        successor = self.approve(dict(self.plan, amendment=dict(parent=self.run, carried={"source": origin})), amendment=True)
        with journal.connection(self.workspace, write=True) as db:
            carried = self.record(db, "job-carried", run=successor, job="source", attempt=source, origin=origin)[1]
            reader, _ = self.start(db, self.reader, run=successor)
            inserted = self.dispatch(db, self.reader, reader, run=successor, communications=[dict(
                kind="candidate-report", origin=dict(run=self.run, job="source", attempt=source, seat="writer"),
                references={"candidate": sha}, bytes=len(report), truncated=False, sha256=sha)])
        result = trace.read(self.project, successor, through=inserted)
        carry = next(event for event in result["events"] if event["cursor"] == carried)
        self.assertEqual(carry["origin"]["run"], self.run)
        handoff = result["events"][-1]["handoffs"][0]
        self.assertEqual(handoff["references"][0]["id"], self.run)
        with journal.connection(self.workspace, write=True) as db:
            db.execute("UPDATE attempts SET result='{}' WHERE id=?", (source,))
        corrupt = trace.read(self.project, successor, through=inserted)
        self.assertEqual(corrupt["summary"]["coverage"], "partial")
        self.assertFalse(corrupt["events"][-1]["handoffs"])

    def test_stale_control_recovery_and_retries_use_recorded_order(self):
        with journal.connection(self.workspace, write=True) as db:
            stale, _ = self.record(db, "control-stale", action="start", reason="The observed revision changed")
            request, pending = self.record(db, "control-accepted", action="start", pending_admission=True)
            failed = self.record(db, "run-launch-failed", expected=request, reason="Approved inputs changed")[1]
            self.record(db, "run-started")
            first, _ = self.start(db, self.source)
            self.finish(db, self.source, first, "failed", reason="A provider failure")
            self.record(db, "run-failed")
            retry, waiting = self.record(db, "control-accepted", action="retry", job="source", requeued=["source", "reader"])
            self.record(db, "job-pending", job="source", reason="Requeued by retry")
            restarted = self.record(db, "run-started", intent=retry)[1]
            unresolved, _ = self.start(db, self.source)
            final = self.record(db, "control-unknown", action="recover", reason="A recorded worker could not be verified",
                                attempts=[unresolved])[1]
        before = trace.read(self.project, self.run, through=pending)
        self.assertEqual(before["summary"]["launch_pending"], "start")
        self.assertEqual(before["events"][-2]["id"], stale)
        self.assertEqual(trace.read(self.project, self.run, through=failed)["summary"]["reason"], "Approved inputs changed")
        retry_frame = trace.read(self.project, self.run, through=waiting)
        self.assertEqual(retry_frame["summary"]["state"], "failed")
        self.assertEqual(retry_frame["summary"]["launch_pending"], "retry")
        admitted = trace.read(self.project, self.run, through=restarted)
        self.assertEqual(admitted["events"][-1]["control_event"], retry)
        stopped = trace.read(self.project, self.run, through=final)
        self.assertEqual(stopped["events"][-2]["attempt_number"], 2)
        self.assertEqual(stopped["today"]["attempts"]["retried"], 1)
        self.assertEqual(stopped["summary"]["state"], "interrupted")

    def test_recovery_preserves_cancelling_and_distinguishes_an_alive_scheduler(self):
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started")
            attempt, _ = self.start(db, self.source)
            self.dispatch(db, self.source, attempt)
            rejected = self.record(db, "control-blocked", action="recover", reason="The recorded scheduler is still alive")[1]
            naive = self.record(db, "control-unknown", action="recover",
                                reason="The recorded scheduler's identity or exit could not be verified")[1]
            self.record(db, "control-accepted", action="cancel")
            lease = self.finish(db, self.source, attempt, "lease-unconfirmed", reason="Process-tree exit could not be verified")
            interrupted = self.record(db, "run-interrupted", reason="Process-tree reconciliation required")[1]
            unresolved = self.record(db, "control-unknown", action="recover", attempts=[attempt],
                                     reason="Process-tree exit could not be verified for the listed attempts")[1]
        alive = trace.read(self.project, self.run, through=rejected)
        self.assertEqual(alive["summary"]["state"], "running")
        self.assertIsNone(alive["summary"]["reason"])
        self.assertEqual(alive["events"][-1]["reason"], "The recorded scheduler is still alive")
        unknown = trace.read(self.project, self.run, through=naive)
        self.assertEqual(unknown["events"][-1]["kind"], "control-unknown")
        self.assertIn("identity or exit", unknown["events"][-1]["reason"])
        self.assertEqual(unknown["summary"]["coverage"], "complete")
        self.assertEqual(unknown["summary"]["state"], "running")
        retained = trace.read(self.project, self.run, through=lease)
        self.assertIsNone(retained["events"][-1]["timing"]["ended_at"])
        self.assertEqual(retained["today"]["attempts"]["ended"], 0)
        still_cancelling = trace.read(self.project, self.run, through=interrupted)
        self.assertEqual(still_cancelling["summary"]["state"], "cancelling")
        self.assertIsNone(still_cancelling["summary"]["ended_at"])
        held = trace.read(self.project, self.run, through=unresolved)
        self.assertEqual(held["summary"]["state"], "cancelling")
        self.assertIn("unfinished cancellation", held["summary"]["action"])
        self.assertEqual(held["events"][-1]["unresolved_attempts"], [attempt])
        self.assertEqual(held["summary"]["waiting"][-1]["waiting_for"], ["source"])

    def test_successor_replaces_predecessor_action_only_at_its_cursor(self):
        successor = self.approve(dict(self.plan, amendment=dict(parent=self.run)), amendment=True)
        with journal.connection(self.workspace, write=True) as db:
            db.execute("CREATE TABLE amendments (parent TEXT PRIMARY KEY, successor TEXT, preview TEXT)")
            db.execute("INSERT INTO amendments VALUES (?,?,?)", (self.run, successor, "{}"))
            failed = self.record(db, "run-failed", reason="Earlier failure")[1]
            amended = self.record(db, "run-superseded", successor=successor)[1]
            db.execute("UPDATE execution SET state='failed' WHERE id=?", (self.run,))
        preceding = trace.read(self.project, self.run, through=failed)
        self.assertIsNone(preceding["summary"]["superseded_by"])
        self.assertIn("retry", preceding["summary"]["action"])
        at_amendment = trace.read(self.project, self.run, through=amended)
        self.assertEqual(at_amendment["summary"]["state"], "failed")
        self.assertEqual(at_amendment["summary"]["superseded_by"], successor)
        self.assertEqual(at_amendment["events"][-1]["successor"], successor)
        self.assertEqual(at_amendment["summary"]["action"], "Open the approved successor run.")
        self.assertEqual(trace.read(self.project, self.run)["summary"]["superseded_by"], successor)

    def test_pending_jobs_report_satisfaction_gate_until_the_check_finishes(self):
        gated = self.approve(dict(self.plan, satisfaction=["check"]))
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started", run=gated)
            check, active = self.start(db, self.check, run=gated)
            check_finished = self.finish(db, self.check, check, "failed", run=gated, reason="Satisfaction check failed")
        before = trace.read(self.project, gated, through=active)
        waiting = {job["job"]: job for job in before["summary"]["waiting"]}
        self.assertEqual(waiting["reader"]["reason"], "Waiting for the satisfaction checks")
        self.assertEqual(waiting["reader"]["waiting_for"], ["check"])
        after = trace.read(self.project, gated, through=check_finished)
        waiting = {job["job"]: job for job in after["summary"]["waiting"]}
        self.assertEqual(waiting["reader"]["reason"], "Waiting for prerequisites")
        self.assertEqual(waiting["source"]["reason"], "Waiting for dispatch")

    def test_causal_links_stay_stable_across_pages_and_observation_gaps(self):
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started")
            attempt, start = self.start(db, self.source)
            self.record(db, "attempt-progress", job="source", attempt=attempt, stage="turn-started")
            dispatched = self.dispatch(db, self.source, attempt)
            def progress():
                return self.record(db, "attempt-progress", job="source", attempt=attempt, stage="turn-started")[1]
            accepted = progress()
            progress()
            self.finish(db, self.source, attempt, "failed")
            late = progress()
        before = trace.read(self.project, self.run, through=accepted)
        after = trace.read(self.project, self.run, through=late)
        self.assertEqual(before["observations"]["rejected"], {"before-dispatch": 1})
        self.assertEqual(after["observations"]["rejected"], {
            "before-dispatch": 1, "duplicate-progress": 1, "late-progress": 1})
        self.assertEqual(after["observations"]["stages"], {"turn-started": 1})
        self.assertEqual(after["observations"]["unknown_sessions"], 1)
        self.assertEqual(after["observations"]["unknown_generations"], 1)
        by_cursor = {item["cursor"]: item for item in after["events"]}
        self.assertEqual(by_cursor[dispatched]["causal"]["parent"], by_cursor[start]["id"])
        self.assertEqual(by_cursor[accepted]["causal"]["parent"], by_cursor[dispatched]["id"])
        page = trace.read(self.project, self.run, after=dispatched, limit=1, through=late)
        self.assertEqual(page["events"][0]["causal"], before["events"][-1]["causal"])
        spans = trace.otlp(self.project, self.run, through=late)["resourceSpans"][0]["scopeSpans"][0]["spans"]
        self.assertEqual(spans[-1]["parentSpanId"], spans[-2]["parentSpanId"])
        self.assertEqual(spans[-2]["parentSpanId"], spans[-3]["spanId"])

    def test_duplicate_usage_withdraws_ambiguous_charge_and_late_progress_cannot_restore_it(self):
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, self.source)
            self.dispatch(db, self.source, attempt)
            def report(value):
                return self.record(db, "attempt-progress", job="source", attempt=attempt, stage="turn-completed",
                                   usage={"tokens": {"input_tokens": value}, "reported_cost_usd": value})[1]
            first = report(0)
            report(0)
            report(4)
            self.finish(db, self.source, attempt, "failed")
            late = report(8)
        known = trace.read(self.project, self.run, through=first)["usage"]
        self.assertEqual(known["cost"]["reported_usd"], 0)
        self.assertEqual(known["tokens"]["reported"]["input_tokens"], 0)
        unknown = trace.read(self.project, self.run, through=late)["usage"]
        self.assertIsNone(unknown["cost"]["reported_usd"])
        self.assertEqual(unknown["tokens"]["attempts_unknown"], 1)

    def test_repeated_provider_request_keeps_dispatches_and_withdraws_conflicting_totals(self):
        from run_engine import diagnostics

        def observed(run, value):
            events = []
            stream = diagnostics.Stream("codex", byte_limit=4096, publish=events.append, session_scope=run)
            event = dict(type="turn.completed", request_id="private-reference", usage=dict(input_tokens=value))
            stream.feed((json.dumps(event) + "\n").encode())
            self.assertNotIn("private-reference", json.dumps(events))
            return events[0]

        self.assertNotEqual(observed(self.run, 5)["request_ref"], observed("other", 5)["request_ref"])
        with journal.connection(self.workspace, write=True) as db:
            for job, value in ((self.source, 5), (self.reader, 5)):
                attempt, _ = self.start(db, job)
                self.dispatch(db, job, attempt)
                self.record(db, "attempt-progress", job=job["id"], attempt=attempt, **observed(self.run, value))
                self.finish(db, job, attempt, "failed")
        result = trace.read(self.project, self.run)
        self.assertEqual(result["observations"]["model_dispatches"], 2)
        self.assertEqual(result["observations"]["repeated_requests"], 1)
        self.assertEqual(result["usage"]["tokens"]["reported"]["input_tokens"], 5)
        self.assertEqual(result["usage"]["model_requests"]["observed"], 1)
        with journal.connection(self.workspace, write=True) as db:
            event = next(journal.matching_events(db, self.run, attempt=attempt, kind="attempt-progress"))
            event["details"] = observed(self.run, 7)
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        result = trace.read(self.project, self.run)
        self.assertEqual(result["observations"]["conflicting_attempts"], 2)
        self.assertFalse(result["usage"]["tokens"]["reported"])

    def test_split_attempt_keeps_retained_reported_totals_partial(self):
        with journal.connection(self.workspace, write=True) as db:
            old, _ = self.start(db, self.source)
            self.dispatch(db, self.source, old)
            self.record(db, "attempt-progress", job="source", attempt=old, stage="turn-completed")
            self.finish(db, self.source, old, "failed")
            newer, _ = self.start(db, self.source)
            self.dispatch(db, self.source, newer)
            observed = self.record(db, "attempt-progress", job="source", attempt=newer, stage="turn-completed",
                                   usage={"tokens": {"input_tokens": 8}, "reported_cost_usd": 0.0000000002})[1]
        with mock.patch.object(trace, "LOOKBACK", 5):
            result = trace.read(self.project, self.run, through=observed)
        usage = result["usage"]
        self.assertEqual(usage["tokens"], dict(reported={"input_tokens": 8}, attempts_reported=1, attempts_unknown=0,
                                               coverage="partial"))
        self.assertEqual(usage["cost"], dict(reported_usd=0.0000000002, attempts_reported=1, attempts_unknown=0,
                                             coverage="partial"))

    def test_observed_native_receipt_link_waits_for_matching_terminal_cursor(self):
        native = dict(self.source, mcp=dict(tool=CSV_ROWS))
        run = self.approve(dict(self.plan, jobs=[native, self.check, self.reader]))
        report = b"Native tool verified"
        sha = hashlib.sha256(report).hexdigest()
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, native, run=run)
            self.dispatch(db, native, attempt, run=run)
            receipt = dict(assignment="fixture", plan_revision=run, seat=native["seat"], attempt=attempt,
                           tool=CSV_ROWS, disposition="pass")
            key = digest(receipt)
            observed = self.record(db, "attempt-progress", run=run, job="source", attempt=attempt, stage="tool-observations",
                                   tool_calls=dict(coverage="complete", calls=[
                                       dict(kind="native-mcp", state="permitted", receipt=key)]))[1]
            mcp = dict(calls=[dict(id="item_1", receipt=key)])
            output = dict(candidate=dict(sha256=sha, bytes=len(report)), receipt=dict(receipt, id=key), mcp=mcp)
            closed = self.finish(db, native, attempt, "passed", run=run, output=output,
                                 receipt=key, candidate=sha, mcp=digest(mcp))
        before = trace.read(self.project, run, after=observed - 1, through=observed)["events"][0]["tool_calls"]["calls"][0]
        self.assertEqual(before["receipt"], key)
        self.assertNotIn("reference", before)
        self.assertEqual(before["receipt_state"], "awaiting-terminal-evidence")
        after = trace.read(self.project, run, after=observed - 1, through=closed)
        call = after["events"][0]["tool_calls"]["calls"][0]
        self.assertEqual(call["reference"], dict(id=run, attempt=attempt, kind="receipt", job="source", sha256=key))
        self.assertIn(call["reference"], after["events"][-1]["references"])
        self.assertEqual(call["receipt_state"], "receipt-linked")

    def test_unlinked_permitted_call_stays_partial_at_terminal(self):
        native = dict(self.source, mcp=dict(tool=CSV_ROWS))
        run = self.approve(dict(self.plan, jobs=[native, self.check, self.reader]))
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, native, run=run)
            self.dispatch(db, native, attempt, run=run)
            observed = self.record(db, "attempt-progress", run=run, job="source", attempt=attempt,
                                   stage="tool-observations", tool_calls=dict(coverage="complete", calls=[
                                       dict(kind="native-mcp", state="permitted", receipt="1" * 64)]))[1]
            closed = self.finish(db, native, attempt, "failed", run=run)
        frame = trace.read(self.project, run, after=observed - 1, through=closed)
        call = frame["events"][0]["tool_calls"]["calls"][0]
        self.assertEqual(call["receipt_state"], "unverified-terminal")
        self.assertNotIn("reference", call)
        self.assertEqual(frame["events"][0]["tool_calls"]["coverage"], "partial")
        self.assertEqual(frame["usage"]["tool_calls"]["coverage"], "partial")

    def test_multiple_permitted_native_calls_cannot_be_complete_evidence(self):
        native = dict(self.source, mcp=dict(tool=CSV_ROWS))
        run = self.approve(dict(self.plan, jobs=[native, self.check, self.reader]))
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, native, run=run)
            self.dispatch(db, native, attempt, run=run)
            cursor = self.record(db, "attempt-progress", run=run, job="source", attempt=attempt,
                                 stage="tool-observations", tool_calls=dict(coverage="complete", calls=[
                                     dict(kind="native-mcp", state="permitted", receipt="1" * 64),
                                     dict(kind="native-mcp", state="permitted", receipt="2" * 64)]))[1]
        result = trace.read(self.project, run, after=cursor - 1, through=cursor)
        summary = result["events"][0]["tool_calls"]
        self.assertEqual(summary["coverage"], "partial")
        self.assertTrue(all(call["state"] == "unclassified" and "receipt" not in call for call in summary["calls"]))

    def test_shared_guidance_dispatch_binding_and_acp_refusal_projection(self):
        from team_builder.shared_guidance import projection, DELIVERY
        guidance = dict(version=1, delivery=DELIVERY, selection=[], resources=[dict(
            ref="g-" + "1" * 32, revision="2" * 64, name="fixture", kind="instruction", origin="reference",
            files=[dict(path="review.md", bytes=14, sha256="3" * 64, identity="4" * 64, text="private prompt")])])
        job = dict(self.source, guidance=guidance)
        run = self.approve(dict(self.plan, jobs=[job, self.check, self.reader]))
        with journal.connection(self.workspace, write=True) as db:
            attempt, _ = self.start(db, job, run=run)
            dispatch = self.dispatch(db, job, attempt, run=run, guidance_delivery=digest(projection(guidance)))
            cursor = self.record(db, "attempt-progress", run=run, job=job["id"], attempt=attempt,
                                 stage="tool-observations", tool_calls=dict(coverage="partial", calls=[
                                     dict(kind="acp-permission", state="refused", private="private data")]))[1]
        data = trace.read(self.project, run, through=cursor)
        event = next(e for e in data["events"] if e["cursor"] == dispatch)
        self.assertEqual(event["guidance_delivery"]["state"], "dispatch-input-bound")
        self.assertEqual(event["guidance_delivery"]["files"], 1)
        self.assertEqual(data["events"][-1]["tool_calls"], dict(coverage="partial", calls=[dict(kind="acp-permission", state="refused")]))
        self.assertNotIn("private prompt", repr(data))
        self.assertNotIn("private data", repr(data))
        self.assertIsNone(data["usage"]["tool_calls"]["observed"])

    def test_corrupt_foreign_records_and_legacy_are_bounded(self):
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started")
            source, _ = self.start(db, self.source)
            self.dispatch(db, self.source, source)
            self.record(db, "attempt-progress", job="source", attempt=source, stage="tool-observed")
            self.record(db, "attempt-progress", job="source", attempt=source, stage="tool-observations",
                        tool_calls={"coverage": ["complete"], "calls": []})
            self.record(db, "attempt-passed", job="reader", attempt=source, candidate="b" * 64)
            self.record(db, "attempt-progress", job="source", attempt=source, stage="provider-warning",
                        reason="api_key: tool-fact-leak", usage={"tokens": {"input_tokens": 5, "unexpected": 900}})
            last = self.record(db, "run-failed", reason="Authorization: bearer private-data")[1]
        result = trace.read(self.project, self.run, through=last)
        self.assertEqual(result["summary"]["coverage"], "partial")
        self.assertEqual(result["summary"]["reason"], "[redacted]")
        self.assertNotIn("tool-fact-leak", json.dumps(result))
        self.assertNotIn("unexpected", json.dumps(result))
        self.assertEqual(result["usage"]["tool_calls"], dict(observed=None, coverage="unknown"))
        self.assertIsNone(result["usage"]["model_requests"]["observed"])
        self.assertFalse(any(event["kind"] == "attempt-passed" for event in result["events"]))
        with mock.patch.object(trace, "LOOKBACK", 2):
            bounded = trace.read(self.project, self.run, limit=1, through=last)
        self.assertEqual(bounded["events"][0]["kind"], "plan-approved")
        self.assertEqual(bounded["summary"]["coverage"], "partial")
        self.assertIsNotNone(bounded["next_after"])
        with self.assertRaises(Missing):
            trace.read(self.other, self.run)

    def test_portable_page_is_scoped_and_never_exports_authored_content(self):
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-started", reason="private canary")
            attempt, cursor = self.start(db, self.source)
            self.record(db, "attempt-progress", job=self.source["id"], attempt=attempt, message="private canary")
        page = runs.perform(self.project, "trace-otlp", dict(id=self.run, through=cursor))
        raw = json.dumps(page)
        for secret in ("private canary", attempt, self.run, str(self.project)):
            self.assertNotIn(secret, raw)
        spans = page["resourceSpans"][0]["scopeSpans"][0]["spans"]
        self.assertEqual([s["name"] for s in spans], ["apollo.plan-approved", "apollo.run-started", "apollo.attempt-started"])
        self.assertEqual(len({s["spanId"] for s in spans}), 3)
        self.assertEqual(len({s["traceId"] for s in spans}), 1)
        self.assertRegex(spans[0]["traceId"], "^[0-9a-f]{32}$")
        self.assertRegex(spans[0]["startTimeUnixNano"], "^[0-9]{19}$")
        first = trace.otlp(self.project, self.run, limit=1)["resourceSpans"][0]
        self.assertEqual(first["scopeSpans"][0]["spans"], spans[:1])
        self.assertIn("apollo.next_after", [a["key"] for a in first["resource"]["attributes"]])
        for after in (0, cursor - 1, cursor):
            part = trace.otlp(self.project, self.run, after=after, through=cursor)["resourceSpans"][0]
            attrs = {item["key"]: item["value"] for item in part["resource"]["attributes"]}
            self.assertEqual(attrs["apollo.after"]["intValue"], str(after))
            self.assertEqual(attrs["apollo.cursor"]["intValue"], str(cursor))
            self.assertEqual(attrs["apollo.summary_coverage"]["stringValue"], "complete")
            self.assertEqual(attrs["apollo.coverage"]["stringValue"], "partial" if after else "complete")
        with self.assertRaises(Missing):
            trace.otlp(self.other, self.run)
        result = subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), "run", self.run,
                                 "--project", str(self.project), "--trace-otlp", "--through", str(cursor)],
                                text=True, capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout), page)

    def test_retained_page_rechecks_scope_and_can_be_removed_without_changing_history(self):
        from run_engine import trace_archive
        from team_builder.store import database
        with journal.connection(self.workspace, write=True) as db:
            _, cursor = self.record(db, "run-started", reason="private canary")
        args = dict(id=self.run, through=cursor)
        before = trace.read(self.project, self.run, through=cursor)
        saved = runs.perform(self.project, "trace-retain", args)
        self.assertEqual(saved, runs.perform(self.project, "trace-retain", args))
        self.assertEqual(runs.perform(self.project, "trace-pages", dict(id=self.run))["pages"], [saved])
        access = dict(id=self.run, page=saved["id"])
        with self.assertRaises(Missing):
            runs.perform(self.other, "trace-load", access)
        with self.assertRaises(ValueError):
            runs.perform(self.project, "trace-retain", dict(args, through=cursor + 1))
        with journal.connection(self.workspace, write=True) as db:
            self.record(db, "run-paused")
        result = subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), "run", self.run,
                                 "--project", str(self.project), "--trace-load", saved["id"]],
                                text=True, capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout), trace.otlp(self.project, self.run, through=cursor))
        with database(self.project) as db:
            row = db.execute(f"SELECT document FROM {trace_archive.TABLE} WHERE id=?", (saved["id"],)).fetchone()
            self.assertNotIn("private canary", row[0])
            db.execute(f"UPDATE {trace_archive.TABLE} SET document='{{}}' WHERE id=?", (saved["id"],))
        with self.assertRaisesRegex(ValueError, "changed"):
            runs.perform(self.project, "trace-load", access)
        self.assertEqual(runs.perform(self.project, "trace-remove", access)["journal"], "unchanged")
        with self.assertRaises(ValueError):
            runs.perform(self.project, "trace-load", access)
        self.assertEqual(before, trace.read(self.project, self.run, through=cursor))

    def test_cli_and_api_share_the_projection(self):
        args = dict(id=self.run, after=0, limit=1, through=1, timezone="UTC")
        expected = runs.perform(self.project, "trace", args)
        result = subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), "run", self.run,
                                 "--project", str(self.project), "--trace", "--after", "0",
                                 "--limit", "1", "--through", "1", "--timezone", "UTC"],
                                text=True, capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(result.stdout), expected)
        for updates in ({"after": -1}, {"limit": 101}, {"through": True}, {"timezone": "../../private"},
                        {"utc_offset_minutes": 841}, {"after": 2}, {"path": "anything"}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                runs.perform(self.project, "trace", dict(args, **updates))


if __name__ == "__main__":
    unittest.main()
