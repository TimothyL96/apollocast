"""Exercise automatic memory selection at preview, approval and the actual provider boundary."""

import json
import unittest
from unittest import mock

from run_engine import (amendment, journal, planner, responses, review, scheduler, scoped_memory, task_context, task_inbox,
                        task_memory, tasks)
from team_builder import runs
from team_builder.store import Conflict
from tests import test_direct, test_run_engine
from tool_catalog.checks import digest


class TaskMemoryTests(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = test_direct.DirectExecutionTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.project = fixture.project
        self.ticket = fixture.ticket()
        self.task = tasks.create(self.project, title="Review the public contract", agent="worker-2",
                                 role_version=tasks.assigned_role(self.project, self.ticket["id"], "worker-2"))
        self.job = dict(id="author", kind="harness", seat="worker-2", paths=["source.txt"], instruction="Review source")
        config = fixture.config()
        config.__enter__()
        self.addCleanup(config.__exit__, None, None, None)

    def save(self, scope, text=None, **kwargs):
        task = tasks.get_task(self.project, self.task["id"])
        return scoped_memory.change_note(self.project, task["id"], task["revision"], scope=scope, text=text, **kwargs)

    def plan(self, *jobs, pinned=True):
        return planner.make_plan(self.project, self.ticket["id"], dict(jobs=list(jobs) or [self.job]),
                                 task=self.task["id"] if pinned else None)

    def test_folder_ancestors_and_same_named_siblings_are_separate_per_owner_job(self):
        paths = ["src/api/v1/get.py", "src/api-old/get.py"]
        for path in paths:
            file = self.project / path
            file.parent.mkdir(parents=True)
            file.write_text("pass\n", encoding="utf-8")
        self.fixture.git(self.project, "add", "src")
        self.fixture.git(self.project, "commit", "-qm", "Add sibling source trees")
        self.save("folder", "API only", folder="src/api")
        self.save("folder", "Nested only", folder="src/api/v1")
        self.save("folder", "Other area", folder="tests")
        self.save("general", "Concise output")
        self.save("project", "Keep both clients")
        self.save("session", "Focus on compatibility")
        jobs = [dict(self.job, paths=[paths[0]]), dict(self.job, id="legacy", paths=[paths[1]])]
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec=dict(jobs=jobs),
                    task=self.task["id"])
        preview = runs.perform(self.project, "plan", args)
        plan = self.plan(*jobs)
        self.assertEqual(preview["id"], digest(plan))
        selected = preview["plan"]["memory_notes"]
        self.assertEqual([n["body"] for n in selected],
                         ["Focus on compatibility", "Nested only", "API only", "Keep both clients", "Concise output"])
        self.assertEqual([n["jobs"] for n in selected],
                         [["author", "legacy"], ["author"], ["author"], ["author", "legacy"], ["author", "legacy"]])
        self.assertNotIn("API only", json.dumps(plan))
        first, second = plan["jobs"]
        self.assertIn("API only", task_context.render(self.project, plan, first))
        self.assertNotIn("API only", task_context.render(self.project, plan, second))
        for excluded in (dict(first, seat="reviewer-4"), dict(first, seat="worker-3"), dict(first, acceptance={}),
                         dict(first, merge={}), dict(first, kind="tool"), dict(first, context={"selected": []})):
            self.assertFalse(task_context.render(self.project, plan, excluded))
        self.assertFalse(task_context.recipient(dict(plan, delegation={}), first))
        self.assertTrue(task_memory.recipient(plan, dict(first, paths=[], new_paths=["src/api/add.py"])))
        approved = runs.perform(self.project, "approve", dict(args, digest=preview["id"]))
        self.assertNotIn("API only", json.dumps(approved))

    def test_implicit_plan_only_recalls_shared_memory_and_resets_drop_session(self):
        self.save("session", "Conversation convention")
        self.save("project", "Project convention")
        self.save("general", "Personal convention")
        task_context.change_note(self.project, self.task["id"], self.task["revision"], text="Private manual note")
        self.assertEqual([n["scope"] for n in task_memory.preview(self.plan())], ["session", "project", "general"])
        implicit = self.plan(pinned=False)
        self.assertNotIn("task", implicit)
        self.assertEqual([n["scope"] for n in task_memory.preview(implicit)], ["project", "general"])
        tasks.change(self.project, self.task["id"], "restart", revision=self.task["revision"])
        self.assertEqual([n["scope"] for n in task_memory.preview(self.plan())], ["project", "general"])
        other = self.fixture.new_project("unrelated")
        ticket = self.fixture.assignment(other, profile="Delivery")
        other_plan = planner.make_plan(other, ticket["id"], dict(jobs=[self.job]), allow_unready=True)
        self.assertEqual([n["body"] for n in task_memory.preview(other_plan)], ["Personal convention"])
        self.assertIsNone(journal.binding(other))

    def test_cold_cli_preview_recalls_without_writing_a_checkpoint(self):
        self.save("project", "Keep legacy consumers")
        child = test_run_engine.RunEngineTests.child(self.fixture,
            "from orchestrate import main\n"
            "sys.argv=['orchestrate.py','context','show',args[0],'--scope','auto','--project',str(project)]\n"
            "sys.exit(main())", self.task["id"])
        output, error = child.communicate(timeout=25)
        self.assertEqual(child.returncode, 0, error)
        self.assertEqual([n["body"] for n in json.loads(output)["notes"]], ["Keep legacy consumers"])
        self.assertIsNone(task_context.inspect(self.project, self.task["id"])["checkpoint"])

    def test_implicit_direct_dispatch_rechecks_forgotten_memory_before_next_tool(self):
        note = self.save("general", "Compact the findings")
        self.save("session", "Private to a different chat")

        def request(body, *_args, **_kwargs):
            self.assertIn(b"Compact the findings", body)
            self.assertNotIn(b"Private to a different chat", body)
            self.save("general", forget=True, note=note["id"], version=note["version"])
            yield from test_direct.complete(1, test_direct.tool(1, "read_lines",
                                                                dict(path="source.txt", start=1, end=1)))

        with mock.patch.object(responses, "request", side_effect=request) as provider:
            run = self.fixture.approve(self.ticket, dict(jobs=[self.job]))
            status = scheduler.execute(self.project, run)
        self.assertEqual(provider.call_count, 1)
        self.assertNotIn("Compact the findings", json.dumps(status))
        self.assertEqual(status["state"], "blocked")
        self.assertIn("saved memory", status["jobs"]["author"]["reason"])
        events = [e["details"]["outcome"] for e in status["events"] if e["kind"] == "direct-tool"]
        self.assertEqual(events, ["skipped"])

    def test_amending_the_first_run_recalls_its_chat_without_copying_bodies_to_the_journal(self):
        spec = dict(jobs=[self.job], review=dict(authors=["author"], criteria=[
            dict(id="compatibility", requested="Describe the file", evidence=["author"])]))
        self.save("project", "Keep existing interfaces")
        with mock.patch.object(responses, "request", return_value=test_direct.complete(1, test_direct.message("Done"))):
            run = self.fixture.approve(self.ticket, spec)
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        report = review.inspect(self.project, run)
        self.assertFalse(report["handoff"]["issues"])
        task = tasks.get_task(self.project, result["task"]["approval"]["id"])
        scoped_memory.change_note(self.project, task["id"], task["revision"], scope="session",
                                  text="Keep this exact chat")
        args = dict(handoff=report["handoff_id"], spec=spec)
        preview = amendment.perform(self.project, run, **args)
        self.assertEqual([n["body"] for n in preview["memory_notes"]],
                         ["Keep this exact chat", "Keep existing interfaces"])
        self.assertEqual(preview["jobs"][0]["disposition"], "rebuild")
        applied = amendment.perform(self.project, run, approval=preview["digest"], **args)
        self.assertNotIn("Keep this exact chat", json.dumps(applied))
        plan = journal.status(self.project, applied["successor"])["plan"]
        self.assertEqual(plan["task"]["conversation"], task["conversation"])
        self.assertNotIn("Keep this exact chat", json.dumps(plan))

    def test_changes_invalidate_pinned_versions_and_forget_prevents_replay(self):
        saved = self.save("project", "Original preference")
        stale = self.plan()
        latest = self.save("project", "New preference", note=saved["id"], version=1)
        with self.assertRaises(Conflict):
            journal.save_approval(self.project, stale, digest(stale))
        plan = self.plan()
        self.assertFalse(journal.same_execution_inputs(stale, plan, stale["jobs"][0], plan["jobs"][0]))
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        self.save("general", "Apply from the next plan only")
        job = plan["jobs"][0]
        original = task_context.render(self.project, plan, job)
        self.assertNotIn("next plan only", original)
        self.save("project", "Corrected preference", note=latest["id"], version=2)
        with journal.connection(self.project) as db:
            self.assertEqual(task_context.historical(db, plan, job), original)
            self.assertTrue(tasks.dispatch_problem(db, run))
        with mock.patch.object(responses, "request") as provider, self.assertRaises(ValueError):
            scheduler.execute(self.project, run)
        provider.assert_not_called()
        self.save("project", note=latest["id"], version=3, forget=True)
        with journal.connection(self.project) as db, self.assertRaises(Conflict):
            task_context.historical(db, plan, job)

    def test_memory_budget_deduplicates_and_preserves_explicit_steering(self):
        self.save("general", "Prefer short replies")
        self.save("session", "Prefer short replies")
        for index in range(18):
            self.save("project", "Item %d" % index)
        task_inbox.send(self.project, self.task["id"], conversation=self.task["conversation"],
                        client_request="direction", mode="steer", text="Explain in detail this time.")
        plan = self.plan()
        self.assertEqual(plan, self.plan())
        self.assertEqual(len(plan["task_memory"]["notes"]), 16)
        self.assertEqual(plan["task_memory"]["omitted"], 3)
        prompt = "".join(scheduler.task_prompt_parts(self.project, plan, plan["jobs"][0]))
        self.assertEqual(prompt.count("Prefer short replies"), 1)
        self.assertGreater(prompt.index("Explain in detail this time."), prompt.index("Prefer short replies"))
        first = task_memory.preview(plan)[0]
        exact = task_context.length([task_memory.payload(first)])
        with mock.patch.object(task_memory, "MAX_BYTES", exact):
            small = self.plan()
        self.assertEqual(len(small["task_memory"]["notes"]), 1)
        self.assertEqual(small["task_inputs"], plan["task_inputs"])
