import json
import unittest

from run_engine import attention, journal, native_mcp, scheduler, task_continuity, task_inbox, tasks
from team_builder.store import Conflict
from tests import test_native_mcp, test_run_engine
from tool_catalog.checks import digest
from tool_catalog.mcp import wire_name


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.task = tasks.create(self.project, title="Keep approved behavior", agent="local-check",
                                 role_version=tasks.role_pin(None))

    def test_recipient_brief_withholds_old_author_scope_and_keeps_shared_decisions(self):
        identifier = self.task["id"]
        private = task_continuity.save_decision(self.project, identifier, revision=self.task["revision"],
                                               summary="Original owner only", rationale="Private investigation")
        current = tasks.get_task(self.project, identifier)
        shared = task_continuity.save_decision(self.project, identifier, revision=current["revision"],
                                               summary="Keep the old field", rationale="Consumer compatibility",
                                               visibility="current-owner")
        with self.assertRaisesRegex(Conflict, "task changed"):
            task_continuity.save_decision(self.project, identifier, revision=current["revision"],
                                          summary="Stale draft", rationale="Race", decision=private["id"], version=1)
        present = tasks.get_task(self.project, identifier)
        args = dict(revision=present["revision"], options=dict(agent="replacement", role_version=digest("new role"),
                    rationale="Reviewed owner change"))
        transfer = tasks.change(self.project, identifier, "transfer", **args)
        tasks.change(self.project, identifier, "transfer", approval=transfer["digest"], **args)
        brief = task_continuity.brief(self.project, identifier)
        self.assertEqual([item["id"] for item in brief["decisions"]], [shared["id"]])
        self.assertEqual(brief["withheld_decisions"], 1)
        review = task_continuity.brief(self.project, identifier, recipient="independent-review")
        self.assertNotIn("decisions", review)

    def test_wait_cycles_and_review_limit_hold_actual_run_controls(self):
        main = self.task["id"]
        other = tasks.create(self.project, title="Second check", agent="local-check", role_version=tasks.role_pin(None))
        assignment = self.fixture.assignment()
        run = self.fixture.approve(self.fixture.preview(assignment, [self.fixture.scope_job()], task=main))
        main_status = tasks.get_task(self.project, main)
        task_continuity.wait_control(self.project, main, revision=main_status["revision"], operation="set",
                                     target=other["id"], reason="Dependent check", next_action="Review the dependency")
        held = task_continuity.wait_control(self.project, other["id"], revision=other["revision"], operation="set",
                                          target=main, reason="Dependent check", next_action="Resolve cycle")
        self.assertTrue(held["cycle"])
        self.assertIn("cyclic wait", task_continuity.brief(self.project, main)["blockers"][0])
        with self.assertRaisesRegex(ValueError, "cyclic wait"):
            scheduler.execute(self.project, run)
        for _ in range(task_continuity.MAX_REVIEWS):
            held = task_continuity.wait_control(self.project, other["id"], revision=held["revision"], operation="escalate")
        with self.assertRaisesRegex(Conflict, "eligible"):
            task_continuity.wait_control(self.project, other["id"], revision=held["revision"], operation="escalate")
        self.assertIn("review limit", task_continuity.brief(self.project, other["id"])["blockers"][0])


class EffectRecoveryTests(unittest.TestCase):
    def test_lost_reply_uses_independent_exact_local_read_and_settles_once(self):
        fixture = test_native_mcp.NativeMcpTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        project = fixture.project
        plan = fixture.plan()
        run = digest(plan)
        journal.save_approval(project, plan, run)
        job = plan["jobs"][0]
        _, admission = scheduler.start_run(project, project, run)
        attempt = scheduler.claim(project, run, plan, job, admission, project=project)
        self.assertEqual(scheduler.begin_work(project, attempt, job, admission), "running")
        root = scheduler.attempt_path(project, run, attempt, create=True)
        with native_mcp.staged(project, plan, run, job, attempt, fixture.seat, root) as stage:
            self.assertTrue(scheduler.dispatch_started(project, run, job, attempt, admission, {"harness":"codex"}))
            _, replies = test_native_mcp.wire(stage["mcp_root"], [(wire_name(fixture.job["mcp"]["tool"]), fixture.args)])
            receipt = replies[0]["result"]["structuredContent"]["id"]
        scheduler.finish(project, run, job["id"], attempt, "failed", {}, "The reply disappeared", admission)
        scheduler.close_run(project, run, "failed", admission)
        task = journal.status(project, run)["task"]["approval"]["id"]
        item, = attention.page(project)["items"]
        self.assertEqual((item["task"], item["run"], item["action"]), (task, run, "reconcile"))
        current = tasks.get_task(project, task)
        task_inbox.stop(project, task, conversation=current["conversation"], client_request="stop-unknown")
        item, = attention.page(project)["items"]
        self.assertEqual((item["task"], item["run"], item["action"]), (task, run, "reconcile"))
        brief = task_continuity.brief(project, task)
        action = brief["unresolved_effects"][0]["id"]
        args = dict(action=action, revision=brief["revision"])
        check = task_continuity.reconcile(project, task, **args)
        self.assertEqual(check["outcome"], "effect-verified")
        self.assertEqual(check["proof"]["receipt"], receipt)
        evidence = root / "mcp" / native_mcp.AUDIT_FILE
        saved = evidence.read_bytes()
        evidence.write_text(json.dumps({"receipt": "0" * 64}) + "\n", encoding="ascii")
        with self.assertRaisesRegex(Conflict, "verified effect"):
            task_continuity.reconcile(project, task, approval=check["digest"], **args)
        evidence.write_bytes(saved)
        confirmation = task_continuity.reconcile(project, task, approval=check["digest"], **args)
        self.assertTrue(confirmation["applied"])
        self.assertEqual(task_continuity.reconcile(project, task, approval=check["digest"], **args), confirmation)
        self.assertEqual(task_continuity.brief(project, task)["unresolved_effects"], [])
        self.assertEqual(attention.page(project)["items"], [])
        self.assertEqual(tasks.get_task(project, task)["state"], "stopped")
        result = scheduler.execute(project, run)
        self.assertEqual(len(result["jobs"][job["id"]]["attempts"]), 1)
