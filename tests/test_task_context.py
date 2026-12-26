import json
import unittest

from run_engine import journal, task_context as context, task_inbox, tasks
from team_builder.store import Conflict
from tests import test_run_engine


class ContextTests(unittest.TestCase):
    def setUp(self):
        f = self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.project = f.project
        self.assignment = f.assignment()
        self.row = tasks.create(
            self.project, title="Check", agent="local-check", role_version=tasks.role_pin(None)
        )
        self.id = self.row["id"]
        self.note = context.change_note(
            self.project, self.id, self.row["revision"], text="Keep the older consumer"
        )

    def preview(self, **args):
        return context.inspect(self.project, self.id, selected=[self.note["id"]], **args)

    def plan(self):
        return self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=self.id)

    def steer(self, text, key="send"):
        task_inbox.send(
            self.project,
            self.id,
            conversation=self.row["conversation"],
            client_request=key,
            mode="steer",
            text=text,
        )

    def test_compaction_race_and_exact_replay(self):
        old = self.preview()
        self.steer("Never remove the old column")
        with self.assertRaises(Conflict):
            self.preview(approval=old["id"])
        saved = self.preview(approval=self.preview()["id"])
        self.steer("Tell me why", "second")
        plan = self.plan()
        self.assertEqual(saved["id"], plan["task_context"]["id"])
        self.assertEqual(
            [m["text"] for m in plan["task_inputs"]["messages"]], ["Never remove the old column", "Tell me why"]
        )
        self.assertNotIn("older consumer", json.dumps(plan))
        job = dict(kind="harness", seat="local-check")
        self.assertIn("older consumer", context.render(self.project, plan, job))
        for other in (dict(job, seat="other"), dict(job, acceptance={}), dict(job, merge={})):
            self.assertFalse(context.render(self.project, plan, other))
        self.fixture.approve(plan)

    def test_selection_can_revert_and_invalidates_old_preview_and_owner_work(self):
        initial = self.preview()
        self.preview(approval=initial["id"])
        before = self.plan()
        empty = context.inspect(self.project, self.id, selected=[])
        context.inspect(self.project, self.id, selected=[], approval=empty["id"])
        self.assertFalse(self.plan()["task_context"]["notes"])
        with self.assertRaises(Conflict):
            self.preview(approval=initial["id"])
        approved = self.preview(approval=self.preview()["id"])
        after = self.plan()
        self.assertEqual(after["task_context"]["id"], approved["id"])
        self.assertTrue(after["task_context"]["notes"])
        job = dict(id="editor", kind="harness", seat="local-check")
        self.assertTrue(journal.same_execution_inputs(before, before, job, job))
        self.assertFalse(journal.same_execution_inputs(before, after, job, job))
        moved = dict(before, task=dict(before["task"], generation=2))
        self.assertFalse(journal.same_execution_inputs(before, moved, job, job))

    def test_forgetting_between_approval_and_dispatch_excludes_every_version(self):
        saved = context.change_note(
            self.project,
            self.id,
            self.row["revision"],
            note=self.note["id"],
            version=1,
            text="Check the old export",
        )
        with self.assertRaises(Conflict):
            context.change_note(
                self.project, self.id, self.row["revision"], note=saved["id"], version=1, text="stale"
            )
        self.preview(approval=self.preview()["id"])
        plan = self.plan()
        run = self.fixture.approve(plan)
        row = tasks.get_task(self.project, self.id)
        context.change_note(self.project, self.id, row["revision"], note=saved["id"], version=2, forget=True)
        with journal.connection(self.project) as db:
            self.assertIn("selected note", tasks.dispatch_problem(db, run))
            self.assertEqual(db.execute("SELECT count(body) FROM project_notes").fetchone()[0], 0)
        with self.assertRaises(Conflict):
            context.render(self.project, plan, dict(kind="harness", seat="local-check"))
        proposal = context.inspect(self.project, self.id, selected=[])
        context.inspect(self.project, self.id, selected=[], approval=proposal["id"])
        self.assertNotEqual(self.fixture.approve(self.plan()), run)

    def test_search_is_owner_scoped_and_cache_is_optional(self):
        for i in range(16):
            context.change_note(self.project, self.id, self.row["revision"], text=f"Other note {i}")
        query = lambda: context.inspect(self.project, self.id, query="older consumer")["notes"]
        self.assertEqual([self.note], query())
        context.fuse.cache_clear()
        self.assertEqual([self.note], query())
        other = tasks.create(self.project, title="Another", agent="local-check", role_version=tasks.role_pin(None))
        self.assertFalse(context.inspect(self.project, other["id"])["notes"])
        with self.assertRaises(ValueError):
            context.inspect(self.project, other["id"], selected=[self.note["id"]])

    def test_complete_exchanges_only_and_budget_overflow(self):
        history = [[{"tool": "read"}, {"result": "old" * 1000}], [{"request": "keep"}, {"result": "yes"}]]
        result = context.pack_turns(history, 90, 30)
        self.assertEqual(result["turns"], history[1:])
        self.assertEqual(result["omitted"], 1)
        self.assertEqual(result["bytes"], context.length(result["turns"]) + 30)
        with self.assertRaises(Conflict):
            context.pack_turns(history, 20, 21)
