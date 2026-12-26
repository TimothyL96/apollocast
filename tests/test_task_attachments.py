import json
import unittest
from unittest import mock

from run_engine import journal, planner, process, scheduler, source, task_attachments, task_inbox, tasks
from team_builder.store import Conflict, perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import mock_cli
from tool_catalog.checks import digest


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        mock_cli(self, self.fixture.workspace)
        ticket = self.fixture.assignment(profile="Delivery")
        seat = ticket["team"]["nodes"][1]
        seat["settings"] = dict(harness="codex", provider="chatgpt")
        self.ticket = perform(self.project, "update", ticket)
        self.task = tasks.create(self.project, title="Read committed fixture", agent=seat["id"],
                                 role_version=tasks.assigned_role(self.project, self.ticket["id"], seat["id"]))
        self.job = dict(id="report", seat=seat["id"], kind="harness", instruction="Review the committed fixture",
                        paths=["source.txt"])
        self.origin = self.plan(self.job)
        self.run = self.fixture.approve(self.origin)
        entry = self.origin["jobs"][0]["files"][0]
        self.ref = dict(kind="attachment", project=self.origin["project"], run=self.run, commit=self.origin["commit"],
                        path=entry["path"], blob=entry["blob"])

    def plan(self, *jobs):
        return planner.make_plan(self.project, self.ticket["id"], dict(jobs=list(jobs)), task=self.task["id"])

    def cli(self, *args):
        child = self.fixture.child("from orchestrate import main\n"
                                   "sys.argv=['orchestrate.py','task',*args,'--project',str(project)]\n"
                                   "sys.exit(main())", *args)
        stdout, stderr = child.communicate(timeout=30)
        self.assertEqual(child.returncode, 0, stderr or stdout)
        return json.loads(stdout)

    def send(self, request="source", refs=None, **opts):
        return task_inbox.send(self.project, self.task["id"], conversation=self.task["conversation"],
                               client_request=request, mode="steer", text="Review the referenced input.",
                               references=[self.ref] if refs is None else refs, **opts)

    def test_exact_meta_reference_only_and_no_disclosure_to_an_unscoped_job(self):
        with mock.patch.object(source, "contents", side_effect=AssertionError("Composer read a file")):
            receipt = self.send()
            self.assertEqual(receipt["references"], [self.ref])
            self.assertEqual(self.send(), receipt)
        no_source = dict(self.job, id="summary", paths=[])
        with self.assertRaisesRegex(Conflict, "outside the approved owner or source scope"):
            self.plan(no_source)
        combined = self.plan(self.job, no_source)
        allowed, denied = combined["jobs"]
        self.assertIn("\"attachments\"", task_inbox.prompt_input(combined, allowed))
        self.assertIn(self.ref["blob"], task_inbox.prompt_input(combined, allowed))
        self.assertNotIn("approved source", task_inbox.prompt_input(combined, allowed))
        self.assertNotIn(self.ref["blob"], task_inbox.prompt_input(combined, denied))
        selected = self.fixture.approve(combined)
        self.assertEqual(journal.status(self.project, selected)["jobs"]["report"]["attempts"], [])

    def test_cloned_task_wrong_blob_and_cross_task_delivery_are_refused(self):
        other = tasks.create(self.project, title="Separate task", agent=self.task["agent"],
                             role_version=self.task["role_version"])
        with self.assertRaisesRegex(Conflict, "approved project, revision, path and blob"):
            self.send(refs=[dict(self.ref, blob="0" * len(self.ref["blob"]))])
        with self.assertRaisesRegex(ValueError, "one task"):
            self.send(targets=[other["id"]])
        with self.assertRaisesRegex(Conflict, "current approved run"):
            task_inbox.send(self.project, other["id"], conversation=other["conversation"], client_request="other",
                            mode="steer", text="Use this reference.", references=[self.ref])
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            self.send(refs=[dict(self.ref, path="https://example.invalid/blob")])
        self.assertEqual(task_inbox.read_inbox(self.project, self.task["id"])["messages"], [])

    def test_cli_scope_drift_and_detach_retain_original_receipt(self):
        reference_file = self.fixture.workspace / "references.json"
        reference_file.write_text(json.dumps([self.ref]), encoding="utf-8")
        args = ("send", self.task["id"], "--mode", "steer", "--client-request", "source", "--conversation",
                self.task["conversation"], "--text", "Review the referenced input.", "--references", str(reference_file))
        receipt = self.cli(*args)
        frozen = self.plan(self.job)
        self.fixture.git(self.project, "commit", "--allow-empty", "-qm", "Advance source approval")
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            journal.save_approval(self.project, frozen, digest(frozen))
        with self.assertRaisesRegex(Conflict, "outside the approved owner or source scope"):
            self.plan(self.job)
        snapshot = tasks.get_task(self.project, self.task["id"])
        tasks.change(self.project, self.task["id"], "restart", revision=snapshot["revision"])
        detached = self.cli("inbox-detach", self.task["id"], "--message", receipt["id"], "--version", "1")
        self.assertEqual(detached["message"]["attachments"], [])
        self.assertEqual(self.cli(*args), receipt)
        fresh = self.plan(self.job)
        self.assertNotIn("attachments", fresh["task_inputs"]["messages"][0])
        with self.assertRaisesRegex(Conflict, "no current attachments"):
            task_attachments.detach(self.project, self.task["id"], message=receipt["id"], version=1)

    def test_attachment_scope_is_rechecked_at_native_payload_boundary(self):
        self.send()
        run = self.fixture.approve(self.plan(self.job))
        home = self.fixture.workspace / "fixture-home"
        home.mkdir()

        def before_payload(_invocation, *, started, **_options):
            self.fixture.git(self.project, "commit", "--allow-empty", "-qm", "Advance after preparation")
            self.assertFalse(started())
            return "cancelled", "Cancelled before dispatch"

        with patched_environment({"CODEX_HOME":str(home)}), mock.patch.object(process, "execute", side_effect=before_payload):
            result = scheduler.execute(self.project, run)
        report = result["jobs"]["report"]["attempts"][0]
        self.assertEqual(report["state"], "blocked")
        self.assertIn("project revision", report["reason"])
        self.assertFalse(any(event["kind"] == "attempt-dispatched" for event in result["events"]))
        self.assertIsNone(task_inbox.read_inbox(self.project, self.task["id"])["messages"][0]["delivery"])
