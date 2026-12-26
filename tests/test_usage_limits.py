"""Admission and settlement in an isolated account, without launching a provider."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from run_engine import registration, usage_limits as limits


class UsageLimitsTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        registry = mock.patch.object(registration, "account_state_dir", return_value=self.root / "account")
        registry.start()
        self.addCleanup(registry.stop)
        self.clock = mock.patch.object(limits.time, "time", return_value=100)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.rule = dict(name="pool", routes=["native/sample", "direct/sample"],
                         seconds=100, starts=4, parallel=3, reserve=1)

    def install(self, *rules):
        preview = limits.update(list(rules))
        return limits.update(list(rules), approve=preview["digest"])

    def call(self, key, *, db=None, **changes):
        values = dict(call_id=key, run="run-" + key, job="job", seat="seat", attempt=key,
                      project=self.project, model="sample", route="native/sample")
        values.update(changes)
        if db is not None:
            return limits.reserve(db, **values)
        with registration.connection(write=True) as db:
            return limits.reserve(db, **values)

    def settle(self, key, tokens=None, **options):
        with registration.connection(write=True) as db:
            return limits.settle(db, key, dict(tokens=tokens), **options)

    def window(self):
        return limits.status(self.project)["windows"][0]

    def test_project_report_distinguishes_partial_costs_unknowns_and_cache(self):
        for name in ("a", "b", "c"):
            self.call(name, agent="agent")
        self.call("outside", project=self.root, agent="agent")
        with registration.connection(write=True) as db:
            for name, cost in (("a", 0.1), ("b", 0.2)):
                limits.settle(db, name, dict(tokens=dict(input_tokens=10, cached_input_tokens=4),
                                            reported_cost_usd=cost))
        self.settle("c", uncertain=True)
        self.assertFalse(limits.report(self.project, 0, 100)["groups"])
        group, = limits.report(self.project, 100, 101)["groups"]
        self.assertEqual((group["calls"], group["uncertain"]), (3, 1))
        self.assertEqual(group["observed"], dict(input_tokens=20, cached_input_tokens=8, reported_cost_usd="0.3"))
        self.assertEqual(group["missing"]["reported_cost_usd"], 1)
        self.assertEqual(group["missing"]["output_tokens"], 3)

    def test_call_history_requires_scoped_complete_stable_observations(self):
        from run_engine import resource_history as history

        groups = {("editor", "native/sample", "sample"): ["job"]}
        def observe():
            return history.lookup(self.project, groups)[0]["fields"]
        for index in range(8):
            self.assertIsNone(self.call(str(index), feature="editor"))
            self.settle(str(index), dict(input_tokens=10, cached_input_tokens=0))
            if index < 7:
                self.assertIsNone(observe()["input_tokens"]["span"])
        self.assertEqual(observe()["cached_input_tokens"]["span"], [0, 0])
        self.assertEqual(observe()["output_tokens"]["missing"], 8)
        self.call("other", project=self.root, feature="editor")
        self.call("helper", feature="helper")
        self.assertEqual(observe()["input_tokens"]["span"], [10, 10])
        for index in range(8, 16):
            self.call(str(index), feature="editor")
            self.settle(str(index), dict(input_tokens=100))
        self.assertTrue(observe()["input_tokens"]["drift"])
        self.assertIsNone(observe()["input_tokens"]["span"])
        self.install(self.rule)
        self.assertFalse(history.lookup(self.project, groups))

    def test_revisions_and_nonmutating_preview(self):
        preview = limits.update([self.rule])
        self.assertFalse(registration.registry_path().exists())
        self.install(self.rule)
        with self.assertRaises(ValueError):
            limits.update([self.rule], approve=preview["digest"])
        for fields in (dict(parallel=True), dict(input_tokens=3), dict(max_cost=1),
                       dict(reserve=5), dict(routes=["private label"])):
            with self.assertRaises(ValueError):
                limits.update([dict(self.rule, **fields)])

    def test_verification_consumes_one_reserve_in_its_own_window_only(self):
        self.install(self.rule)
        self.assertIsNone(self.call("early", protected=True))
        self.assertEqual(self.window()["ordinary"], 3)
        self.now.return_value = 201
        self.assertEqual(self.window()["ordinary"], 2)
        self.settle("early")
        self.assertEqual(self.window()["ordinary"], 3)
        with self.assertRaisesRegex(ValueError, "attribution"):
            self.call("false", purpose="verification")
        self.assertIsNone(self.call("check", protected=True))
        self.settle("check")
        for key in ("first", "second", "last"):
            self.assertIsNone(self.call(key))
        self.assertEqual(self.window()["remaining"], 0)

    def test_concurrent_cross_run_admission_and_checks(self):
        self.install(self.rule)
        with ThreadPoolExecutor(max_workers=6) as pool:
            result = list(pool.map(self.call, map(str, range(8))))
        self.assertEqual(result.count(None), 3)
        successful = str(result.index(None))
        self.assertTrue(self.settle(successful))
        self.assertIn("verification", self.call("next", project=self.root))
        self.assertIsNone(self.call("check", route="direct/sample", protected=True))
        self.assertIn("already", self.call("check"))
        self.assertTrue(self.window()["alert"])
        self.assertEqual(self.window()["starts"], 4)
        self.assertIsNone(self.window()["input_tokens"])

    def test_nested_rules_and_rollback(self):
        narrow = dict(self.rule, name="narrow", model="small", project=limits.project_id(self.project),
                      parallel=1, reserve=0)
        self.install(self.rule, narrow)
        self.assertIsNone(self.call("a", model="small"))
        self.assertIn("narrow", self.call("b", model="small"))
        self.assertIsNone(self.call("b", model="small", project=self.root))
        with self.assertRaises(RuntimeError), registration.connection(write=True) as db:
            self.assertIsNone(self.call("aborted", db=db))
            raise RuntimeError("transaction rolled back")
        self.assertEqual(self.window()["starts"], 2)
        self.assertIsNone(self.call("aborted"))

    def test_unknown_usage_late_settlement_and_window_change(self):
        self.install(dict(self.rule, routes=["direct/sample"], input_tokens=10, output_tokens=5))
        options = dict(route="direct/sample", bounds=dict(input_tokens=8, output_tokens=4))
        self.assertIsNone(self.call("a", **options))
        self.assertIn("tokens", self.call("b", **options))
        self.settle("a", uncertain=True)
        self.now.return_value = 200
        self.assertEqual(self.window()["active"], 1)
        self.assertIn("tokens", self.call("b", **options))
        observed = dict(input_tokens=2, output_tokens=1, cached_input_tokens=1)
        self.assertTrue(self.settle("a", observed))
        self.assertFalse(self.settle("a", observed))
        with self.assertRaises(ValueError):
            self.settle("a", dict(input_tokens=1))
        self.assertEqual(self.window()["active"], 0)
        self.assertIsNone(self.call("b", **options))
        self.assertTrue(self.settle("b"))
        self.assertIn("tokens", self.call("c", **options))

    def test_restriction_cannot_be_bypassed_by_weaker_hint(self):
        with registration.connection(write=True) as db:
            limits.hold(db, "native/sample", "authentication")
            limits.hold(db, "native/sample", "rate-limit", until=140)
        self.now.return_value = 250
        self.assertIn("authentication", self.call("a"))
        hold = limits.status(self.project)["holds"]["native/sample"]
        with self.assertRaises(ValueError):
            limits.clear("native/sample", "stale-version")
        self.assertFalse(limits.clear("native/sample", hold["version"])["dispatched"])
        self.assertIsNone(self.call("a"))
        self.assertEqual(limits.retry_at(100, 1, 121, retry_after=20), 120)
        self.assertIsNone(limits.retry_at(100, 1, 115, retry_after=20))
        self.assertIsNone(limits.retry_at(100, 7, 300))

    def test_enabling_rules_counts_preexisting_launches_and_detects_overrun(self):
        self.assertIsNone(self.call("a", route="direct/sample", bounds={"output_tokens": 1}))
        self.install(self.rule)
        self.assertEqual(self.window()["starts"], 1)
        self.settle("a", {"output_tokens": 2})
        self.assertIn("paused", self.call("b", route="direct/sample"))
        self.assertIsNone(self.call("b"))

    def _claim(self, label):
        from orchestrate import RUNS
        from run_engine import journal
        from tool_catalog.checks import digest

        root = self.root / label
        (root / RUNS).mkdir(parents=True)
        job = dict(id="work", seat="lead", kind="harness")
        seat = dict(id="lead", effective=dict(harness="sample", model="small"))
        plan = dict(project=".", workspace=str(root), jobs=[job], assignment=dict(team=dict(nodes=[seat])))
        run = digest(plan)
        with registration.approve(root), journal.connection(root, write=True) as db:
            journal.initialize(db)
            db.execute("INSERT INTO execution(id,project,plan,state,owner) VALUES (?,?,?,'running','owner')",
                       (run, ".", journal.encoded(plan)))
            db.execute("INSERT INTO jobs(run,id,state) VALUES (?,'work','running')", (run,))
            db.execute("INSERT INTO attempts(id,run,job,state,evidence) VALUES (?,?,'work','running','preparing')",
                       (label, run))
        with journal.transaction(root) as db:
            key, signature, _ = registration.inspect(db, root, run)
            admission = registration.reserve(db, run, key, signature, "owner", "synthetic")
        return root, run, job, label, admission

    def test_scheduler_cross_workspace_hold_and_recovery(self):
        from run_engine import journal, process, recovery, scheduler

        self.install(dict(self.rule, parallel=1))
        first = self._claim("first")
        second = self._claim("second")
        self.assertTrue(scheduler.dispatch_started(*first, {}))
        holds = []
        self.assertFalse(scheduler.dispatch_started(*second, {}, holds=holds))
        self.assertIn("concurrent", holds[0])
        with journal.connection(second[0]) as db:
            self.assertFalse(list(journal.matching_events(db, second[1], kind="attempt-dispatched")))
        root, run, _, _, admission = first
        for confirmed in (False, True):
            with journal.transaction(root) as db, mock.patch.object(process, "owner_state", return_value="stopped"), \
                    mock.patch.object(process, "attempt_stopped", return_value=confirmed):
                row = journal.get_run(db, root, root, run)
                outcome = recovery.reconcile(db, root, run, row, admission)[0]
                self.assertEqual(outcome, "accepted" if confirmed else "unknown")
            self.assertEqual(self.window()["active"], 0 if confirmed else 1)
        self.assertTrue(scheduler.dispatch_started(*second, {}))
        root, run, job, attempt, admission = second
        with journal.transaction(root) as db:
            journal.event(db, run, "attempt-progress", job=job["id"], attempt=attempt,
                          stage="provider-failed", reason="billing")
        scheduler.finish(root, run, job["id"], attempt, "failed", {}, "billing", admission)
        self.assertEqual(self.window()["active"], 0)
        self.assertEqual(self.window()["starts"], 2)
        self.assertIn("billing", self.call("third"))
