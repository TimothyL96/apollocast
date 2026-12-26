import unittest

from run_engine import agents, journal, scheduler, tasks
from team_builder.store import Conflict, Missing
from team_builder.task_routes import perform
from tests import test_run_engine


class ProjectAgentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.ticket = self.fixture.assignment()
        self.fields = dict(title="Verify changes", assignment=self.ticket["id"], agent="local-check")
        self.task = perform(self.project, "create", self.fields)
        self.owner, = perform(self.project, "agents", {})["agents"]

    def change(self, owner, action, **args):
        return perform(self.project, "agent-change", dict(id=owner["id"], revision=owner["revision"],
                                                         action=action, **args))

    def test_role_and_project_scope_are_separate_from_identity(self):
        other = self.fixture.assignment()
        created = perform(self.project, "create", dict(self.fields, assignment=other["id"], agent_id=self.owner["id"]))
        self.assertNotEqual(created["id"], self.task["id"])
        self.assertEqual(created["agent_id"], self.task["agent_id"])
        with journal.transaction(self.project) as db:
            key = self.task["project"]
            identity = agents.attach(db, key, "worker-2", "role-v2", identity=self.owner["id"])
            self.assertEqual(identity, self.owner["id"])
            self.assertEqual(2, db.execute("SELECT count(*) FROM agent_roles WHERE agent=?", (identity,)).fetchone()[0])
            with self.assertRaises(Missing):
                agents.attach(db, "another-project", "worker-2", "role-v2", identity=identity)
        changed = self.change(self.owner, "rename", alias="Reviewer")
        with self.assertRaises(Conflict):
            self.change(self.owner, "pause")
        self.assertEqual(self.change(self.change(changed, "pause"), "resume")["state"], "active")

    def test_rename_preserves_approval_and_retirement_blocks_work(self):
        plan = self.fixture.preview(self.ticket, [self.fixture.scope_job()], task=self.task["id"])
        run = self.fixture.approve(plan)
        renamed = self.change(self.owner, "rename", alias="Reviewer")
        with journal.connection(self.project) as db:
            self.assertIsNone(tasks.dispatch_problem(db, run))
        retired = self.change(renamed, "retire")
        with journal.connection(self.project) as db:
            self.assertIn("retired", tasks.dispatch_problem(db, run))
        with self.assertRaises(Conflict):
            self.change(retired, "resume")
        with self.assertRaises(Conflict):
            perform(self.project, "create", self.fields)

        alternate = perform(self.project, "create", dict(self.fields, assignment=self.fixture.assignment()["id"]))
        updated = perform(self.project, "create", dict(self.fields, agent_id=alternate["agent_id"]))
        self.assertEqual(perform(self.project, "create", self.fields)["agent_id"], updated["agent_id"])

    def test_changed_role_fails_before_claim(self):
        plan = self.fixture.preview(self.ticket, [self.fixture.scope_job()], task=self.task["id"])
        run = self.fixture.approve(plan)
        with journal.transaction(self.project) as db:
            agents.require_roles(db, run, plan)
            db.execute("INSERT INTO agent_roles VALUES (?,?)", (self.owner["id"], "different"))
            db.execute("UPDATE run_agents SET role_version='different' WHERE run=?", (run,))
            with self.assertRaises(Conflict):
                agents.require_roles(db, run, plan)

    def test_local_receipt_identifies_actual_agent(self):
        plan = self.fixture.preview(self.ticket, [self.fixture.scope_job()], task=self.task["id"])
        run = self.fixture.approve(plan)
        scheduler.execute(self.project, run, expected=journal.status(self.project, run)["revision"])
        saved = tasks.get_task(self.project, self.task["id"])
        event, = [entry for entry in saved["events"] if entry["kind"] == "action-intent"]
        action = event["details"]["action"]
        self.assertEqual((action["runtime"], action["actor"]), ("local", self.owner["id"]))
        self.assertEqual((action["model_turns"], action["internal_steps"]), ("none", "journaled"))
