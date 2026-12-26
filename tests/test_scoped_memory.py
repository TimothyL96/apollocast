"""Exercise scoped memory through the authenticated routes and real local journals."""

import unittest
from unittest import mock

from run_engine import journal, registration, scoped_memory, tasks
from team_builder import task_routes
from team_builder.store import Conflict
from tests import test_run_engine
from tool_catalog.checks import digest


def ref(note):
    return {key: note[key] for key in ("id", "scope", "folder", "hash", "version")}


def record(note):
    return {key: value for key, value in note.items() if key != "changed"}


class ScopedMemoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.task = self.new_task(self.project)

    def new_task(self, project):
        return tasks.create(project, title="Memory fixture", agent="local-check", role_version=tasks.role_pin(None))

    def save(self, **fields):
        return task_routes.perform(self.project, "note", dict(id=self.task["id"], revision=self.task["revision"], **fields))

    def notes(self, project=None, task=None, **args):
        return task_routes.perform(project or self.project, "context", dict(id=(task or self.task)["id"], scope="auto", **args))

    def test_account_project_folder_session_and_legacy_notes_keep_their_audience(self):
        general = self.save(scope="general", text="Use stable contracts")
        shared = self.save(scope="project", text="Project integration notes")
        folder = self.save(scope="folder", folder="src/consumer", text="Consumer convention")
        session = self.save(scope="session", text="This conversation only")
        legacy = self.save(text="Earlier private note")
        self.assertFalse((self.project / "src" / "consumer").exists())
        self.assertEqual({item["id"] for item in self.notes()["notes"]}, {n["id"] for n in (general, shared, folder, session)})
        self.assertTrue(all(note["changed"] for note in (general, shared, folder, session)))
        self.assertEqual(self.notes(query="CONSUMER")["notes"], [record(folder)])
        first, second = self.notes(limit=2), self.notes(after=2, limit=2)
        self.assertEqual((first["total"], first["next_after"], second["next_after"]), (4, 2, None))
        self.assertFalse({n["id"] for n in first["notes"]} & {n["id"] for n in second["notes"]})
        sibling = self.new_task(self.project)
        self.assertEqual({item["id"] for item in self.notes(task=sibling)["notes"]}, {n["id"] for n in (general, shared, folder)})
        other = self.fixture.new_project("other")
        self.assertEqual(self.notes(project=other, task=self.new_task(other))["notes"], [record(general)])
        old = task_routes.perform(self.project, "context", {"id": self.task["id"]})
        self.assertEqual([note["id"] for note in old["notes"]], [legacy["id"]])
        workspace, key = tasks.scope(self.project)
        with journal.connection(workspace) as db:
            self.assertNotIn(session["id"], scoped_memory.entries(db, key))
            self.assertIsNone(scoped_memory.resolve(db, key, tasks.ownership(sibling), ref(session), historical=True))

    def test_versions_are_immutable_and_forgetting_erases_live_and_historical_bodies(self):
        note = self.save(scope="folder", folder="src/consumer", text="Initial wording")
        with self.assertRaisesRegex(Conflict, "folder cannot change"):
            self.save(scope="folder", folder="src/other", text="Different", note=note["id"], version=1)
        with self.assertRaisesRegex(Conflict, "scope changed"):
            self.save(scope="project", text="Different", note=note["id"], version=1)
        amended = self.save(scope="folder", text="Revised wording", note=note["id"], version=1)
        self.assertEqual((amended["version"], amended["folder"]), (2, "src/consumer"))
        with self.assertRaisesRegex(Conflict, "scope changed"):
            self.save(scope="folder", text="Stale wording", note=note["id"], version=1)
        workspace, key = tasks.scope(self.project)
        owner = tasks.ownership(self.task)
        with journal.connection(workspace) as db:
            self.assertIsNone(scoped_memory.resolve(db, key, owner, ref(note)))
            self.assertEqual(scoped_memory.resolve(db, key, owner, ref(note), historical=True), record(note))
            self.assertEqual(scoped_memory.resolve_many(db, key, owner, [ref(amended), ref(note)], historical=True),
                             [record(amended), record(note)])
        erased = self.save(scope="folder", note=note["id"], version=2, forget=True)
        self.assertIsNone(erased["body"])
        self.assertEqual(erased["version"], 3)
        self.assertTrue(erased["changed"])
        with journal.connection(workspace) as db:
            self.assertEqual(db.execute("SELECT count(body) FROM scoped_notes WHERE id=?", (note["id"],)).fetchone()[0], 0)
            self.assertIsNone(scoped_memory.resolve(db, key, owner, ref(note), historical=True))
            with self.assertRaisesRegex(Conflict, "saved memory"):
                scoped_memory.resolve_many(db, key, owner, [ref(amended)], historical=True)
            events = "\n".join(event[0] for event in db.execute("SELECT document FROM task_events"))
            self.assertNotIn("Initial wording", events)
            self.assertNotIn("Revised wording", events)

    def test_general_reads_cannot_be_forged_by_workspace_tables(self):
        general = self.save(scope="general", text="Real account note")
        own = self.save(scope="project", text="Workspace note")
        workspace, key = tasks.scope(self.project)
        with journal.connection(workspace, write=True) as db:
            self.assertEqual(db.execute("SELECT scope FROM scoped_notes").fetchone()[0], "project")
            forged = dict(general, body="Fake account note", scope="general", hash=digest("Fake account note"))
            fields = ("id", "version", "scope", "folder", "hash", "body", "author", "created")
            db.execute("INSERT INTO scoped_notes VALUES (?,?,?,?,?,?,?,?,NULL,NULL,NULL,NULL)", tuple(forged[k] for k in fields))
        with registration.connection(write=False) as db:
            self.assertEqual(db.execute("SELECT scope, body, project FROM main.scoped_notes").fetchone(),
                             ("general", general["body"], None))
        for connection in (journal.connection(workspace), registration.connection(write=False, workspace=workspace)):
            with connection as db:
                self.assertEqual(scoped_memory.resolve_many(db, key, tasks.ownership(self.task), [ref(general), ref(own)]),
                                 [record(general), record(own)])
                self.assertIsNone(scoped_memory.resolve(db, key, None, ref(forged)))

    def test_replays_do_not_add_notes_versions_or_events_and_caps_are_per_audience(self):
        with mock.patch.object(scoped_memory, "MAX_NOTES", 2):
            one = self.save(scope="folder", folder="a", text="Same text")
            two = self.save(scope="folder", folder="b", text="Same text")
            self.assertNotEqual(one["id"], two["id"])
            self.assertEqual(self.save(scope="folder", folder="a", text="Same text"), dict(one, changed=False))
            self.assertEqual(self.save(scope="folder", text="Same text", note=one["id"], version=1), dict(one, changed=False))
            with self.assertRaisesRegex(Conflict, "Forget"):
                self.save(scope="project", text="No capacity in this project")
            self.save(scope="session", text="Independent session capacity")
        workspace, _ = tasks.scope(self.project)
        with journal.connection(workspace) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM scoped_notes").fetchone()[0], 3)
            events = db.execute("SELECT document FROM task_events WHERE document LIKE '%scoped-note-saved%'").fetchall()
            self.assertEqual(len(events), 3)

    def test_route_rejects_implicit_scope_traversal_and_encoded_overflow(self):
        for changes in (dict(scope="auto"), dict(scope="project", folder="src"), dict(scope="folder"),
                        dict(scope="folder", folder="../unrelated"), dict(scope="folder", folder="src\\module"),
                        dict(scope="folder", folder="/absolute")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.save(text="Example", **changes)
        for value in ("a" * 4001, "é" * 1366, "☺" * 1366):
            with self.assertRaises(ValueError):
                self.save(scope="general", text=value)
        encoded_limit = self.save(scope="general", text="é" * 1365)
        self.assertEqual(len(journal.encoded(encoded_limit["body"]).encode("utf-8")), 8192)
        with self.assertRaises(ValueError):
            self.notes(selected=[])
        with self.assertRaises(ValueError):
            self.save(folder="a", text="Missing scope")
        current = tasks.get_task(self.project, self.task["id"])
        restarted = tasks.change(self.project, self.task["id"], "restart", revision=current["revision"])
        self.assertNotEqual(restarted["revision"], self.task["revision"])
        with self.assertRaisesRegex(Conflict, "task changed"):
            self.save(scope="session", text="Old generation")
