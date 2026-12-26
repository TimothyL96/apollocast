import json
import unittest

from run_engine import note_exchange, task_context, tasks
from team_builder.store import Conflict, Missing
from tests import test_run_engine
from tool_catalog.checks import digest


class NoteExchangeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.task = tasks.create(self.project, title="Review notes", agent="local-check",
                                 role_version=tasks.role_pin(None))
        self.id, self.revision = self.task["id"], self.task["revision"]
        self.body = "Decision approved.\r\n\r\n<script>alert(1)</script>\n[example](https://example.test/)"
        self.note = task_context.change_note(self.project, self.id, self.revision, text=self.body)
        self.other_note = task_context.change_note(self.project, self.id, self.revision, text="Do not include")
        self.selected = [dict(id=self.note["id"], version=self.note["version"])]

    def cli(self, *args):
        child = self.fixture.child("from orchestrate import main\n"
                                   "sys.argv=['orchestrate.py','task',*args,'--project',str(project)]\n"
                                   "sys.exit(main())", *args)
        stdout, stderr = child.communicate(timeout=20)
        self.assertEqual(child.returncode, 0, stderr or stdout)
        return stdout

    def export(self):
        return note_exchange.export_notes(self.project, self.id, revision=self.revision,
                                          selected=self.selected)["markdown"]

    def test_cli_exact_selection_and_reviewed_idempotent_import(self):
        selected = self.project.parent / "selection.json"
        selected.write_text(json.dumps(self.selected), encoding="utf-8")
        bundle = self.project.parent / "notes.md"
        markdown = self.cli("note-export", self.id, "--revision", self.revision, "--selected", str(selected))
        self.assertFalse(bundle.exists())
        self.assertIn("[Note 1](#note-1)", markdown)
        self.assertIn("\n    <script>alert(1)</script>\n    [example](https://example.test/)", markdown)
        self.assertNotIn(self.other_note["id"], markdown)
        bundle.write_text(markdown, encoding="utf-8")
        options = (self.id, "--revision", self.revision, "--markdown", str(bundle))
        preview = json.loads(self.cli("note-import", *options))
        self.assertFalse(preview["saved"])
        self.assertEqual(json.loads(self.cli("note-exchange", self.id))["proposals"], [])
        approved = self.cli("note-import", *options, "--approve", preview["id"])
        self.assertTrue(json.loads(approved)["saved"])
        self.assertEqual(self.cli("note-import", *options, "--approve", preview["id"]), approved)
        proposal, = json.loads(self.cli("note-exchange", self.id))["proposals"]
        note, = proposal["notes"]
        self.assertEqual(note["body"], self.body.replace("\r\n", "\n"))
        self.assertEqual(note["original_sha256"], self.note["hash"])
        self.assertEqual(note["content_sha256"], digest(note["body"]))
        memory = task_context.inspect(self.project, self.id)
        self.assertEqual({note["id"] for note in memory["notes"]}, {self.note["id"], self.other_note["id"]})
        self.assertIsNone(memory["checkpoint"])

    def test_stale_note_and_unsafe_bundle_markup_are_refused(self):
        markdown = self.export()
        for changed in (
            markdown.replace("#note-1", "https://example.test/"),
            markdown + "<a href='https://example.test/'>External</a>\n",
            markdown.replace("    <script>", "<script>"),
            markdown.replace("Decision approved", "Changed the decision"),
        ):
            with self.assertRaises(ValueError):
                note_exchange.import_notes(self.project, self.id, revision=self.revision, markdown=changed)
        with self.assertRaises(ValueError):
            note_exchange.export_notes(self.project, self.id, revision=self.revision, selected=[])
        task_context.change_note(self.project, self.id, self.revision, note=self.note["id"],
                                 version=self.note["version"], text="Superseded decision")
        with self.assertRaisesRegex(Conflict, "selected note changed"):
            self.export()

    def test_transfer_blocks_old_proposal_and_cross_project_access(self):
        markdown = self.export()
        args = dict(revision=self.revision, markdown=markdown)
        preview = note_exchange.import_notes(self.project, self.id, **args)
        note_exchange.import_notes(self.project, self.id, approval=preview["id"], **args)
        other = self.fixture.new_project("unrelated")
        with self.assertRaises(Missing):
            note_exchange.status(other, self.id)
        options = dict(agent="new-owner", role_version=digest("new-owner"), rationale="New owner")
        transfer = tasks.change(self.project, self.id, "transfer", revision=self.revision, options=options)
        current = tasks.change(self.project, self.id, "transfer", revision=self.revision, options=options,
                               approval=transfer["digest"])
        with self.assertRaises(Conflict):
            note_exchange.import_notes(self.project, self.id, approval=preview["id"], **args)
        with self.assertRaisesRegex(Conflict, "receiving owner changed"):
            note_exchange.import_notes(self.project, self.id, revision=current["revision"],
                                       markdown=markdown, approval=preview["id"])
        status = note_exchange.status(self.project, self.id)
        self.assertEqual(status["proposals"], [])
        self.assertEqual(status["notes"], [])
