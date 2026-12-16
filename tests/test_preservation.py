"""Approved bounded settlement preservation using synthetic local reports."""
import json
import os
import unittest
from unittest import mock

from run_engine import adapters, amendment, continuation, journal, memory, planner, process, review, scheduler
from team_builder import runs
from tests import test_foundation_followup as fixture


class PreservationTests(unittest.TestCase):
    setUp = fixture.FollowupRuns.setUp
    prepare = fixture.FollowupRuns.prepare
    git = fixture.FollowupRuns.git
    new_project = fixture.FollowupRuns.new_project
    scope_job = fixture.FollowupRuns.scope_job
    assignment = fixture.FollowupRuns.assignment
    approve = fixture.FollowupRuns.approve
    child = fixture.FollowupRuns.child
    run_cli = fixture.FollowupRuns.run_cli
    job = fixture.FollowupRuns.job
    fixture = fixture.FollowupRuns.fixture

    def test_policy_rejects_unknown_jobs_or_unbounded_choices(self):
        plan = dict(jobs=[dict(id="report", kind="harness"), dict(id="check", kind="tool")])
        for raw in (dict(jobs=["check"], max_captures=1, fallback="settlement"),
                    dict(jobs=["report", "report"], max_captures=1, fallback="settlement"),
                    dict(jobs=["report"], max_captures=True, fallback="settlement"),
                    dict(jobs=["report"], max_captures=9, fallback="settlement"),
                    dict(jobs=["report"], max_captures=1, fallback="guess-pressure")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                memory.preservation_policy(plan, raw)

    def test_amendments_cannot_reset_preservation_budget(self):
        approved = {"preservation": {"jobs": ["one"], "max_captures": 1, "fallback": "settlement"}}
        for previous, following in ((approved, {}), ({}, approved), (approved, approved)):
            with self.subTest(previous=previous, following=following), self.assertRaisesRegex(ValueError, "across amendments"):
                memory.require_amendment(previous, following)
        memory.require_amendment({}, {})

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_scheduler_preserves_settlement_metadata_and_budget_without_new_dispatch(self):
        ticket, env = self.fixture()
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        policy = dict(jobs=["primary"], max_captures=1, fallback="settlement")
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy,
                                                                    work_contract=dict(max_activations=1)))
            run = self.approve(plan)
            self.assertEqual(memory.preservation_status(self.project, run, "primary")["remaining"], 1)
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        attempt = result["jobs"]["primary"]["attempts"][0]["id"]
        status = memory.preservation_status(self.project, run, "primary")
        self.assertEqual(status["used"], 1, status)
        self.assertEqual(status["remaining"], 0)
        self.assertEqual(status["policy"]["pressure"], "unknown")
        self.assertEqual(status["checkpoints"][0]["attempt"], attempt)
        verified = memory.verify_preservation(self.project, run, "primary", status["checkpoints"][0]["id"])
        self.assertEqual(verified["state"], "references-verified")
        self.assertEqual(verified["claimed_at_capture"], 1)
        self.assertEqual(verified["claims_now"], 1)
        checkpoint = status["checkpoints"][0]["id"]
        self.assertEqual(runs.perform(self.project, "preservation-status", dict(id=run, job="primary")), status)
        self.assertEqual(runs.perform(self.project, "preservation-verify", dict(id=run, job="primary", checkpoint=checkpoint)), verified)
        self.assertEqual(self.run_cli(run, "--preservation-status", "primary"), status)
        self.assertEqual(self.run_cli(run, "--verify-preservation", "primary", checkpoint), verified)
        with self.assertRaises(ValueError):
            runs.perform(self.project, "preservation-verify", dict(id=run, job="primary", checkpoint=checkpoint, extra=True))
        self.assertNotIn("NEEDLE source fact", repr(verified))
        with self.assertRaises(ValueError):
            memory.verify_preservation(self.project, run, "primary", "0" * 64)
        self.assertNotIn("NEEDLE source fact", repr(status))
        again = memory.proactive_checkpoint(self.project, run, "primary", attempt)
        self.assertEqual(again["state"], "already-preserved")
        self.assertEqual(len(result["jobs"]["primary"]["attempts"]), 1)
        changed = dict(plan, preservation=dict(plan["preservation"], max_captures=8))
        with journal.connection(journal.location(self.project), write=True) as db:
            db.execute("UPDATE execution SET plan=? WHERE id=?", (json.dumps(changed), run))
        with self.assertRaisesRegex(ValueError, "plan has changed"):
            memory.preservation_status(self.project, run, "primary")

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_preservation_failure_does_not_change_settlement(self):
        ticket, env = self.fixture()
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        policy = dict(jobs=["primary"], max_captures=1, fallback="settlement")
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
            run = self.approve(plan)
            with mock.patch.object(memory, "proactive_checkpoint", side_effect=ValueError("simulated failure")):
                result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        status = memory.preservation_status(self.project, run, "primary")
        self.assertEqual(status["used"], 0)
        self.assertEqual(status["settled_without_checkpoint"], [result["jobs"]["primary"]["attempts"][0]["id"]])

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_budget_is_shared_across_jobs_and_missing_capture_is_visible(self):
        ticket, env = self.fixture()
        jobs = [self.job("one", "worker-2", "PRIMARY-JOB"),
                self.job("two", "worker-2", "PRIMARY-JOB", needs=["one"])]
        policy = dict(jobs=["one", "two"], max_captures=1, fallback="settlement")
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
            run = self.approve(plan)
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        first = memory.preservation_status(self.project, run, "one")
        second = memory.preservation_status(self.project, run, "two")
        self.assertEqual((first["used"], second["used"]), (1, 1))
        self.assertEqual(len(first["checkpoints"]), 1)
        self.assertEqual(second["checkpoints"], [])
        attempt = result["jobs"]["two"]["attempts"][0]["id"]
        self.assertEqual(second["settled_without_checkpoint"], [attempt])
        self.assertEqual(memory.proactive_checkpoint(self.project, run, "two", attempt)["state"], "budget-exhausted")

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_successor_reuses_only_remaining_checkpoint_budget(self):
        from run_engine import foundation
        ticket, env = self.fixture()
        jobs = [self.job("report", "worker-2", "PRIMARY-JOB"), self.job("check", "worker-3", "PRIMARY-JOB")]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=6),
                    preservation=dict(jobs=["report"], max_captures=2, fallback="settlement"),
                    review=dict(authors=["report"], criteria=[dict(
                        id="scope-check", requested="Check files", evidence=["check"])]))
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
            self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
            for index in (1, 2):
                previous = run
                previous_attempt = memory.preservation_status(self.project, run, "report")["checkpoints"][0]["attempt"]
                handoff = review.inspect(self.project, run)["handoff_id"]
                jobs[0]["instruction"] += " Confirm again."
                preview = amendment.perform(self.project, run, handoff=handoff, spec=spec)
                run = amendment.perform(self.project, run, handoff=handoff, spec=spec,
                                        approval=preview["digest"])["successor"]
                with self.assertRaises(ValueError):
                    memory.proactive_checkpoint(self.project, previous, "report", previous_attempt)
                self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
                status = memory.preservation_status(self.project, run, "report")
                self.assertEqual((status["inherited"], status["used"], status["remaining"]), (index, 2, 0))
                self.assertEqual(len(status["checkpoints"]), 2-index)
                view = foundation.read(self.project, run)
                self.assertEqual(view["accounting"]["claims"], view["reservation"]["claimed"])
                self.assertEqual(len(view["accounting"]["runs"]), index+1)
                if index == 1:
                    proof = memory.verify_preservation(self.project, run, "report", status["checkpoints"][0]["id"])
                    self.assertEqual(proof["claims_now"], view["accounting"]["claims"])

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_real_amendment_refuses_adding_or_removing_preservation(self):
        ticket, env = self.fixture()
        jobs = [self.job("report", "worker-2", "PRIMARY-JOB"), self.job("check", "worker-3", "PRIMARY-JOB")]
        spec = dict(jobs=jobs, review=dict(authors=["report"], criteria=[dict(
            id="scope-check", requested="Check files", evidence=["check"])]))
        configured = dict(spec, preservation=dict(jobs=["report"], max_captures=1, fallback="settlement"))
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            for prior, successor in ((spec, configured), (configured, spec)):
                plan = planner.make_plan(self.project, ticket["id"], prior)
                run = self.approve(plan)
                self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
                handoff = review.inspect(self.project, run)["handoff_id"]
                with self.assertRaisesRegex(ValueError, "across amendments"):
                    amendment.perform(self.project, run, handoff=handoff, spec=successor)

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_redaction_invalidates_checkpoint_and_does_not_restore_source(self):
        ticket, env = self.fixture()
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        policy = dict(jobs=["primary"], max_captures=1, fallback="settlement")
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
            run = self.approve(plan)
            self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        checkpoint = memory.preservation_status(self.project, run, "primary")["checkpoints"][0]["id"]
        self.assertEqual(memory.verify_preservation(self.project, run, "primary", checkpoint)["state"], "references-verified")
        view = memory.inspect(self.project, run, "primary")
        artifact = view["view"]["archive"][0]["id"]
        memory.redact(self.project, run, "primary", approval=view["id"], artifact=artifact)
        with self.assertRaisesRegex(ValueError, "outside current scope"):
            memory.verify_preservation(self.project, run, "primary", checkpoint)
        status = memory.preservation_status(self.project, run, "primary")
        self.assertEqual((status["used"], status["retired"], status["checkpoints"]), (1, 1, []))
        self.assertFalse(status["settled_without_checkpoint"])

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_checkpoint_retries_a_moving_journal_prefix_without_extra_dispatch(self):
        ticket, env = self.fixture()
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        policy = dict(jobs=["primary"], max_captures=1, fallback="settlement")
        original = continuation.journal_pin
        calls = []
        def advancing(*args, **kwargs):
            result = original(*args, **kwargs)
            calls.append(result["through"])
            if len(calls) == 1:
                return dict(result, through=result["through"] + 1)
            return result
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
            run = self.approve(plan)
            with mock.patch.object(continuation, "journal_pin", side_effect=advancing):
                result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(memory.preservation_status(self.project, run, "primary")["used"], 1)
        self.assertEqual(len(result["jobs"]["primary"]["attempts"]), 1)

    def test_retry_after_contention_never_redispatches(self):
        ticket = self.assignment(profile="Delivery")
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB"), self.job("other", "worker-3", "SECOND-JOB")]
        spec = dict(jobs=jobs, work_contract=dict(max_native_parallel=2, max_native_activations=2),
                    preservation=dict(jobs=["primary"], max_captures=1, fallback="settlement"))
        run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        capture = memory.proactive_checkpoint
        attempts = []

        def contested(project, run, job, attempt):
            attempts.append(attempt)
            if len(attempts) == 1:
                raise ValueError("Concurrent journal change")
            return capture(project, run, job, attempt)

        readiness = {job["id"]: dict(ready=True, reason=None) for job in jobs}
        with mock.patch.object(planner, "readiness", return_value=readiness), \
                mock.patch.object(memory, "proactive_checkpoint", side_effect=contested), \
                mock.patch.object(scheduler, "run_job", return_value=("failed", {}, "Synthetic failure")) as launch:
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(launch.call_count, 2)
        self.assertEqual(attempts, [result["jobs"]["primary"]["attempts"][0]["id"]] * 2)
        self.assertEqual(memory.preservation_status(self.project, run, "primary")["used"], 1)

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX fixture")
    def test_measured_prompt_threshold_captures_only_eligible_reports(self):
        ticket, env = self.fixture()
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        with env, mock.patch.object(adapters, "PROBE_TIMEOUT", 20):
            for minimum in (1, 1000000000):
                policy = dict(jobs=["primary"], max_captures=1, fallback="settlement", minimum_prompt_bytes=minimum)
                plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
                run = self.approve(plan)
                result = scheduler.execute(self.project, run)
                self.assertEqual(result["state"], "completed")
                status = memory.preservation_status(self.project, run, "primary")
                self.assertEqual(status["used"], int(minimum == 1))
                if minimum == 1:
                    record, = status["checkpoints"]
                    self.assertEqual(record["trigger"], "prompt-bytes")
                    verified = memory.verify_preservation(self.project, run, "primary", record["id"])
                    self.assertGreater(verified["context"]["prompt_bytes"], 0)
                    self.assertEqual(verified["context"]["unfinished_required"], [])
                    self.assertTrue(verified["context"]["exposure"]["event"])
                    self.assertNotIn("PRIMARY-JOB", repr(verified))

    def test_cross_platform_settlement_capture_without_a_native_process(self):
        ticket = self.assignment(profile="Delivery")
        jobs = [self.job("primary", "worker-2", "PRIMARY-JOB")]
        policy = dict(jobs=["primary"], max_captures=1, fallback="settlement", minimum_prompt_bytes=100)
        plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, preservation=policy))
        run = self.approve(plan)
        readiness = {"primary": dict(ready=True, reason=None)}
        with mock.patch.object(planner, "readiness", return_value=readiness), \
                mock.patch.object(scheduler, "run_job", return_value=("failed", {}, "Synthetic failure")):
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "failed")
        status = memory.preservation_status(self.project, run, "primary")
        self.assertEqual(status["used"], 1, status)
        self.assertEqual(status["checkpoints"][0]["state"], "failed")
        self.assertEqual(memory.verify_preservation(self.project, run, "primary", status["checkpoints"][0]["id"])["state"],
                         "references-verified")
