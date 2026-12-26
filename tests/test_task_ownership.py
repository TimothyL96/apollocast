import json
import unittest
from concurrent.futures import ThreadPoolExecutor

from run_engine import journal, recovery, scheduler, tasks
from team_builder.store import Conflict
from tests import test_run_engine
from tool_catalog.checks import digest


class TaskOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.assignment = self.fixture.assignment()

    def cli(self, *args):
        child = self.fixture.child("from orchestrate import main\n"
                                   "sys.argv=['orchestrate.py',*args,'--project',str(project)]\n"
                                   "sys.exit(main())", *args)
        stdout, stderr = child.communicate(timeout=20)
        self.assertEqual(child.returncode, 0, stderr or stdout)
        return json.loads(stdout)

    def create(self):
        return tasks.create(self.project, title="Check fixtures", agent="local-check",
                            role_version=tasks.role_pin(None))

    def plan(self, task=None):
        return self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=task)

    def test_cli_task_survives_pause_and_restart_without_inheriting_approval(self):
        one = self.cli("task", "create", "--title", "Check fixtures", "--agent", "local-check",
                       "--assignment", self.assignment["id"])
        plan = self.plan(one["id"])
        first = self.fixture.approve(plan)
        current = self.cli("task", "status", one["id"])
        self.assertEqual(current["active_run"], first)
        pause = self.cli("task", "pause", one["id"], "--revision", current["revision"])
        denied = recovery.control(self.project, first, "resume", revision=journal.status(self.project, first)["revision"])
        self.assertEqual(denied["control"]["outcome"], "rejected")
        self.assertEqual(pause["state"], "paused")
        resumed = self.cli("task", "resume", one["id"], "--revision", pause["revision"])
        self.assertEqual(resumed["generation"], one["generation"])
        result = recovery.control(self.project, first, "resume", revision=journal.status(self.project, first)["revision"])
        self.assertEqual(result["state"], "completed")
        fresh = self.cli("task", "restart", one["id"], "--revision", resumed["revision"])
        self.assertEqual(fresh["generation"], 2)
        self.assertNotEqual(fresh["conversation"], one["conversation"])
        self.assertEqual([event["kind"] for event in fresh["events"] if event["kind"].startswith("action-")],
                         ["action-intent", "action-settled"])
        retry = recovery.control(self.project, first, "retry", job="scope",
                                 revision=journal.status(self.project, first)["revision"])
        self.assertIn("current task owner", retry["control"]["reason"])
        with self.assertRaisesRegex(Conflict, "current task owner"):
            self.fixture.approve(plan)
        second = self.fixture.approve(self.plan(one["id"]))
        self.assertNotEqual(second, first)
        self.assertEqual(journal.status(self.project, second)["jobs"]["scope"]["attempts"], [])

    def test_transfer_requires_exact_preview_and_serializes_racing_reviews(self):
        task = self.create()
        task_id = task["id"]
        first = dict(agent="agent-two", role_version=digest("role-two"), rationale="The designated owner changed")
        second = dict(agent="agent-three", role_version=digest("role-three"), rationale="A different designated owner")
        options = (first, second)
        args = dict(revision=task["revision"])
        proposals = [tasks.change(self.project, task_id, "transfer", options=option, **args) for option in options]
        with self.assertRaisesRegex(Conflict, "current proposal"):
            tasks.change(self.project, task_id, "transfer", options=first, approval=proposals[1]["digest"], **args)

        def apply(item):
            option, preview = item
            try:
                return tasks.change(self.project, task_id, "transfer", options=option, approval=preview["digest"], **args)
            except Conflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(apply, zip(options, proposals)))
        selected = [outcome for outcome in outcomes if outcome is not None]
        self.assertEqual(len(selected), 1)
        result = tasks.get_task(self.project, task_id)
        self.assertEqual(result["generation"], 2)
        self.assertIn(result["agent"], ("agent-two", "agent-three"))
        self.assertEqual(result["events"][-1]["kind"], "task-transfer")
        self.assertEqual(result["events"][-1]["details"]["previous"]["agent"], "local-check")
        self.assertEqual(tasks.list_tasks(self.fixture.new_project("other"))["tasks"], [])

    def test_active_or_orphaned_attempt_blocks_task_takeover(self):
        task = self.create()
        plan = self.plan(task["id"])
        run = self.fixture.approve(plan)
        current = tasks.get_task(self.project, task["id"])
        _, admission = scheduler.start_run(self.project, self.project, run)
        attempt = scheduler.claim(self.project, run, plan, plan["jobs"][0], admission, project=self.project)
        self.assertIsNotNone(attempt)
        with self.assertRaisesRegex(Conflict, "reconcile"):
            tasks.change(self.project, task["id"], "restart", revision=current["revision"])
        paused = tasks.change(self.project, task["id"], "pause", revision=current["revision"])
        self.assertEqual(scheduler.begin_work(self.project, attempt, plan["jobs"][0], admission), "pausing")
        scheduler.finish(self.project, run, "scope", attempt, "deferred", {}, "Paused", admission)
        scheduler.close_run(self.project, run, "paused", admission)
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE attempts SET state='lease-unconfirmed' WHERE id=?", (attempt,))
        with self.assertRaisesRegex(Conflict, "reconcile"):
            tasks.change(self.project, task["id"], "retire", revision=paused["revision"])

    def test_lost_link_and_unsettled_external_effect_remain_fenced_on_implicit_task(self):
        plan = self.plan()
        run = self.fixture.approve(plan)
        view = journal.status(self.project, run)
        task_id = view["task"]["approval"]["id"]
        self.assertNotIn("task", view["plan"])
        _, admission = scheduler.start_run(self.project, self.project, run)
        job = plan["jobs"][0]
        attempt = scheduler.claim(self.project, run, plan, job, admission, project=self.project)
        with journal.transaction(self.project) as db:
            tasks.action_intent(db, run, "scope", attempt, native={"harness": "copilot"})
            scheduler.registration.save_checkpoint(db, admission)
        scheduler.finish(self.project, run, "scope", attempt, "failed", {}, "No result receipt", admission)
        scheduler.close_run(self.project, run, "failed", admission)
        current = tasks.get_task(self.project, task_id)
        self.assertIn("unresolved external effect", current["blocker"])
        with self.assertRaisesRegex(Conflict, "external effect"):
            tasks.change(self.project, task_id, "restart", revision=current["revision"])
        with journal.connection(self.project, write=True) as db:
            db.execute("DELETE FROM task_actions WHERE run=?", (run,))
            db.execute("DELETE FROM inbox_turns WHERE run=?", (run,))
            db.execute("DELETE FROM task_runs WHERE run=?", (run,))
        result = recovery.control(self.project, run, "retry", job="scope",
                                  revision=journal.status(self.project, run)["revision"])
        self.assertIn("task link is missing", result["control"]["reason"])
