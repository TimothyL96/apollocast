"""Transaction and replay invariants for bounded scheduler claims."""
from collections import Counter
from unittest import TestCase, mock

from run_engine import contracts, exchange, journal, planner, process, quorum, recovery, scheduler
from tests import test_exchange, test_run_engine
from team_builder.store import perform


class AdmissionLimits(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve

    def start(self):
        jobs = [self.scope_job(job="one"), self.scope_job(job="two")]
        plan = planner.make_plan(self.project, self.assignment()["id"], dict(
            jobs=jobs, work_contract=dict(max_activations=2)))
        run = self.approve(plan)
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project, workspace, run)
        attempt = scheduler.claim(workspace, run, plan, plan["jobs"][0], admission)
        self.assertIsNotNone(attempt)
        return workspace, run, plan, admission, attempt

    def test_ownership_is_checked_inside_claim_and_settlement(self):
        workspace, run, plan, admission, attempt = self.start()
        second = plan["jobs"][1]
        with self.assertRaisesRegex(ValueError, "approved run"):
            scheduler.claim(workspace, run, plan, dict(second, seat="other"), admission)
        self.assertIsNone(scheduler.claim(workspace, run, plan, second, admission))
        with self.assertRaisesRegex(ValueError, "belongs"):
            scheduler.finish(workspace, run, second["id"], attempt, "passed", {}, None, admission)
        scheduler.finish(workspace, run, "one", attempt, "failed", {}, None, admission)
        with journal.connection(workspace) as db:
            contracts.verify_group_limits(db, run, plan)
            self.assertEqual(contracts.counts(db, run), Counter(one=1))
        self.assertIsNotNone(scheduler.claim(workspace, run, plan, second, admission))

    def test_required_job_state_alone_cannot_establish_completion(self):
        workspace, run, plan, admission, attempt = self.start()
        scheduler.finish(workspace, run, "one", attempt, "passed", {}, None, admission)
        with journal.connection(workspace, write=True) as db:
            db.execute("UPDATE jobs SET state='passed' WHERE run=? AND id='two'", (run,))
        scheduler.close_run(workspace, run, "completed", admission)
        self.assertEqual(journal.status(self.project, run)["state"], "blocked")

    def test_revision_change_while_queued_blocks_without_a_new_claim(self):
        workspace, run, plan, admission, attempt = self.start()
        scheduler.finish(workspace, run, "one", attempt, "failed", {}, None, admission)
        self.git(self.project, "commit", "--allow-empty", "-qm", "Move revision during queue")
        self.assertIsNone(scheduler.claim(workspace, run, plan, plan["jobs"][1], admission, project=self.project))
        self.assertEqual(journal.status(self.project, run)["jobs"]["two"]["state"], "blocked")
        with journal.connection(workspace) as db:
            self.assertEqual(contracts.counts(db, run), Counter(one=1))

    def test_uncertain_lease_cannot_turn_into_success_or_release_on_corrupt_history(self):
        workspace, run, plan, admission, attempt = self.start()
        scheduler.finish(workspace, run, "one", attempt, "lease-unconfirmed", {}, None, admission)
        scheduler.close_run(workspace, run, "interrupted", admission)
        with journal.connection(workspace, write=True) as db:
            journal.event(db, run, "attempt-passed", job="one", attempt=attempt)
            with self.assertRaisesRegex(ValueError, "terminal"):
                contracts.verify_group_limits(db, run, plan)
        with mock.patch.object(process, "owner_state", return_value="stopped"):
            result = recovery.control(self.project, run, "recover",
                                      revision=journal.status(self.project, run)["revision"], dispatch=False)
        self.assertEqual(result["control"]["outcome"], "unknown")
        self.assertEqual(result["jobs"]["one"]["state"], "lease-unconfirmed")


class OverlapTests(TestCase):
    def test_optional_leaf_cannot_take_native_verification_retry(self):
        plan = dict(assignment=dict(id="t", revision=1, title="Goal", criteria="Check", team={}),
                    commit="c" * 40, satisfaction=[], run_slots=3, jobs=[
                        dict(id="extra", seat="one", kind="harness"),
                        dict(id="verify", seat="two", kind="harness", acceptance={}),
                        dict(id="local", seat="three", kind="tool")])
        plan["work_contract"] = contracts.freeze(plan, dict(
            participation="minimum", required_jobs=["verify", "local"], max_activations=4,
            max_native_activations=2, verification_reserve={"verify": 2}))
        for used in (Counter(), Counter(verify=1)):
            self.assertIn("runtime/native", contracts.admission_problem(plan, used, ["extra"]))
            self.assertIsNone(contracts.admission_problem(plan, used, ["verify", "local"]))


class ExchangeLimits(TestCase):
    for name in ("setUp", "prepare", "git", "new_project", "assignment", "approve", "child", "run_cli",
                 "setup_plan", "request_plan", "plan", "execute", "setup_typed", "configuration", "exercise"):
        locals()[name] = getattr(test_exchange.ExchangeTests, name)
    del name

    def test_nested_session_requirement_denies_missing_opening_and_rechecks_history(self):
        ticket, spec = self.setup_plan()
        arch = ticket["team"]["architecture"]
        arch["groups"] = [dict(id="population", label="Team", parent=None, members=[], require_session_ref=True),
                          dict(id="inner", label="Replicas", parent="population", members=["fast", "late"])]
        ticket = perform(self.project, "update", ticket)
        plan = self.plan(ticket, spec)
        opened = dict(type="thread.started", thread_id="scoped-session")
        run, result, prompts = self.execute(plan, late_wait=False, telemetry={"fast": [opened]})
        self.assertEqual(result["jobs"]["late"]["state"], "failed")
        self.assertEqual(result["jobs"]["fast"]["state"], "passed")
        self.assertNotIn("RESULT-late", str(prompts))
        with journal.connection(journal.location(self.project), write=True) as db:
            contracts.verify_group_limits(db, run, plan)
            event = next(e for e in journal.matching_events(db, run, kind="attempt-progress")
                         if e["details"].get("session_ref"))
            event["details"].pop("session_ref")
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
            with self.assertRaisesRegex(ValueError, "session"):
                contracts.verify_group_limits(db, run, plan)

    def test_duplicate_session_is_rejected_before_private_handoff(self):
        ticket, spec = self.setup_plan()
        ticket["team"]["slots"] = 1
        ticket = perform(self.project, "update", ticket)
        plan = self.plan(ticket, spec)
        opened = dict(type="thread.started", thread_id="shared-session")
        run, result, prompts = self.execute(plan, late_wait=False, telemetry={"fast": [opened], "late": [opened]})
        states = [result["jobs"][key]["state"] for key in ("fast", "late")]
        self.assertCountEqual(states, ["passed", "failed"])
        from run_engine import collective
        metrics = collective.inspect(self.project, run)["execution"]["sessions"]["run"]
        self.assertEqual(metrics, dict(dispatches=5, distinct=1, unknown=3, repeated_in_run=2))
        self.assertEqual(len(prompts), 1)
        failed = ("fast", "late")[states.index("failed")]
        self.assertNotIn("RESULT-" + failed, str(prompts))
        with journal.connection(journal.location(self.project)) as db:
            contracts.verify_group_limits(db, run, plan)
            self.assertEqual(len(contracts.conflicting_sessions(db, run)), 1)
            self.assertEqual(sum(contracts.counts(db, run).values()), 5)

    def test_later_round_may_not_swap_member_seats_or_weaken_deadline(self):
        plan = self.plan(*self.configuration())
        index = {job["id"]: job for job in plan["jobs"]}
        first, second = index["fast-r2"], index["late-r2"]
        first["seat"], second["seat"] = second["seat"], first["seat"]
        with self.assertRaisesRegex(ValueError, "membership"):
            exchange.require(plan)
        first["seat"], second["seat"] = second["seat"], first["seat"]
        index["reader"]["quorum"]["timeout_seconds"] += 1
        with self.assertRaisesRegex(ValueError, "continuation"):
            exchange.require(plan)

    def test_first_request_requires_dispatch_provenance(self):
        plan = self.plan(*self.configuration())
        run, result, _ = self.exercise(plan)
        self.assertEqual(result["state"], "completed")
        member = next(job for job in plan["jobs"] if job["id"] == "fast")
        with journal.connection(journal.location(self.project), write=True) as db:
            dispatch = next(event for event in journal.matching_events(db, run, kind="attempt-dispatched")
                            if event["job"] == "required")
            db.execute("DELETE FROM events WHERE id=?", (dispatch["id"],))
            with self.assertRaisesRegex(ValueError, "request report"):
                quorum.request_decision(self.project, db, run, plan, member)

    def test_missing_cancellation_receipt_cannot_publish_late_success(self):
        plan = self.plan(*self.setup_plan())
        run = self.approve(plan)
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project, workspace, run)
        fast = next(job for job in plan["jobs"] if job["id"] == "fast")
        attempt = scheduler.claim(workspace, run, plan, fast, admission, project=self.project)
        response = recovery.control(self.project, run, "cancel-slot", job="fast",
                                    revision=journal.status(self.project, run)["revision"], dispatch=False)
        self.assertEqual(response["control"]["outcome"], "accepted")
        with journal.connection(workspace, write=True) as db:
            db.execute("DELETE FROM controls WHERE run=? AND action='cancel-slot'", (run,))
        with self.assertRaisesRegex(ValueError, "cancellation"):
            scheduler.finish(workspace, run, "fast", attempt, "passed", {}, None, admission)
        with journal.connection(workspace) as db:
            self.assertEqual(db.execute("SELECT state FROM attempts WHERE id=?", (attempt,)).fetchone()[0], "running")
