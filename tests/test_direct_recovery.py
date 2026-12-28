"""Recover an interrupted direct admission using disposable provider receipts."""

import unittest
from unittest import mock

from run_engine import journal, process, recovery, responses, scheduler, tasks
from tests import test_direct


class DirectRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_direct.DirectExecutionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project

    def interrupt_report(self):
        ticket = self.fixture.ticket()
        role = tasks.assigned_role(self.project, ticket["id"], "worker-2")
        task = tasks.create(self.project, title="Recover a direct report", agent="worker-2", role_version=role)
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"],
                   instruction="Read the approved source and return a short report")
        calls = iter((test_direct.complete(1, test_direct.tool(1, "read_lines", dict(path="source.txt", start=1, end=1))),
                      test_direct.complete(2, test_direct.message("A short report."))))
        with self.fixture.config(), mock.patch.object(responses, "request", side_effect=lambda *_a, **_kw: next(calls)):
            run = self.fixture.approve(ticket, {"jobs": [job]}, task=task["id"])
            workspace = journal.location(self.project)
            approved = journal.status(self.project, run)["revision"]
            plan, admission = scheduler.start_run(self.project, workspace, run)
            live = journal.status(self.project, run)["revision"]
            pinned = plan["jobs"][0]
            attempt = scheduler.claim(workspace, run, plan, pinned, admission)
            self.assertEqual(scheduler.begin_work(workspace, attempt, pinned, admission), "running")
            result = scheduler.run_job(self.project, workspace, run, plan, pinned, attempt, lambda: False, admission)
            self.assertEqual(result[0], "passed", result[2])
        # Simulate scheduler exit after provider settlement and before publishing the local result.
        return workspace, run, attempt, approved, live

    def recover(self, run):
        revision = journal.status(self.project, run)["revision"]
        with mock.patch.object(process, "owner_state", return_value="stopped"), \
                mock.patch.object(responses, "request", side_effect=AssertionError("Recovery must not send a request")):
            result = recovery.control(self.project, run, "recover", revision=revision, dispatch=False)
        self.assertEqual(result["control"]["outcome"], "accepted", result["control"])
        self.assertEqual(result["state"], "paused")
        self.assertEqual(result["jobs"]["answer"]["state"], "interrupted")
        attempts = result["jobs"]["answer"]["attempts"]
        self.assertEqual([item["state"] for item in attempts], ["interrupted"])
        return result

    def test_exact_settled_calls_release_action_but_leave_local_attempt_interrupted(self):
        workspace, run, attempt, _, _ = self.interrupt_report()
        result = self.recover(run)
        with journal.connection(workspace) as db:
            phase, = db.execute("SELECT phase FROM task_actions WHERE run=? AND attempt=?", (run, attempt)).fetchone()
        self.assertEqual(phase, "settled")
        self.assertIsNone(result["task_blocker"])

    def test_inconsistent_or_incomplete_receipts_keep_the_action_fenced(self):
        for fault in ("missing-settlement", "wrong-ordinal", "uncertain", "reserved", "missing-account", "wrong-usage",
                      "wrong-job"):
            with self.subTest(fault=fault):
                workspace, run, attempt, _, _ = self.interrupt_report()
                with journal.transaction(workspace) as db:
                    intent, _ = journal.matching_events(db, run, kind="direct-call-intent", attempt=attempt)
                    settled, _ = journal.matching_events(db, run, kind="direct-call-settled", attempt=attempt)
                    call = intent["details"]["call"]
                    if fault == "missing-settlement":
                        db.execute("DELETE FROM events WHERE id=?", (settled["id"],))
                    elif fault == "wrong-ordinal":
                        intent["details"]["index"] = 1
                        db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(intent), intent["id"]))
                    elif fault == "uncertain":
                        settled["details"]["uncertain"] = True
                        db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(settled), settled["id"]))
                        db.execute("UPDATE main.usage_calls SET state='uncertain' WHERE call_id=?", (call,))
                    elif fault == "reserved":
                        db.execute("UPDATE main.usage_calls SET state='reserved',receipt=NULL WHERE call_id=?", (call,))
                    elif fault == "missing-account":
                        db.execute("DELETE FROM main.usage_attribution WHERE call_id=?", (call,))
                        db.execute("DELETE FROM main.call_features WHERE call_id=?", (call,))
                        db.execute("DELETE FROM main.usage_calls WHERE call_id=?", (call,))
                    elif fault == "wrong-usage":
                        db.execute("UPDATE main.usage_calls SET receipt=? WHERE call_id=?",
                                   (journal.encoded(dict(tokens=None, cost=None)), call))
                    elif fault == "wrong-job":
                        db.execute("UPDATE main.usage_calls SET job='other' WHERE call_id=?", (call,))
                result = self.recover(run)
                self.assertIn("unresolved external effect", result["task_blocker"])
                with journal.transaction(workspace) as db:
                    phase, = db.execute("SELECT phase FROM task_actions WHERE run=? AND attempt=?", (run, attempt)).fetchone()
                    if fault == "reserved":
                        status, = db.execute("SELECT state FROM main.usage_calls WHERE call_id=?", (call,)).fetchone()
                        self.assertEqual(status, "uncertain")
                self.assertEqual(phase, "uncertain")

    def test_pause_and_cancel_allow_activity_only_within_the_observed_admission(self):
        for action, other, state in (("pause", "cancel", "pausing"), ("cancel", "pause", "cancelling")):
            with self.subTest(action=action):
                workspace, run, attempt, approved, live = self.interrupt_report()
                with journal.transaction(workspace) as db:
                    # The same admission may also have a wrapper attempt publishing child evidence.
                    journal.event(db, run, "native-child-observed", job="answer", attempt=attempt)
                stale = recovery.control(self.project, run, action, revision=approved, allow_attempt_progress=True)
                self.assertEqual(stale["control"]["outcome"], "rejected")
                accepted = recovery.control(self.project, run, action, revision=live, allow_attempt_progress=True)
                self.assertEqual(accepted["control"]["outcome"], "accepted", accepted["control"])
                self.assertEqual(accepted["state"], state)
                stale = recovery.control(self.project, run, other, revision=live, allow_attempt_progress=True)
                self.assertEqual(stale["control"]["outcome"], "rejected")
