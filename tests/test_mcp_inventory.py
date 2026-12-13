import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import registration
from team_builder import mcp_inventory, runs
from team_builder.store import Conflict


class InventoryTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.project = self.root / "example"
        self.project.mkdir()
        self.stub(registration, "account_state_dir", return_value=self.root / "account")
        from team_builder import mcp_check, mcp_sources
        self.inspect = self.stub(mcp_sources, "inspect_source", side_effect=self.fixture)
        self.revision = self.stub(mcp_sources, "source_revision", return_value="fixture-revision")
        self.matches = self.stub(mcp_sources, "endpoint_matches", return_value=True)
        self.probe = self.stub(mcp_check, "check_endpoint", return_value=dict(
            status="reachable", tools=["read_docs"], complete=True, note="Tool list received."))
        self.endpoint = "http://127.0.0.1:45132/mcp"

    def stub(self, module, method, **kwargs):
        replacement = patch.object(module, method, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    @staticmethod
    def fixture(project, source):
        return dict(state="inspected", source_revision="fixture-revision", source_locator="fixture-locator", servers=[
            dict(name="docs", transport="http", enabled=None, declared_tools=None),
            dict(name="disabled", transport="http", enabled=False, declared_tools=["browse"]),
            dict(name="remote-executor", transport="http", enabled=True, checkable=False, declared_tools=None),
            dict(name="command", transport="stdio", enabled=None, declared_tools=None)])

    def execute(self, action, **args):
        return runs.perform(self.project, "mcp-" + action, args)

    @staticmethod
    def source(inventory):
        return next(item for item in inventory["sources"] if item["id"] == "claude-project")["inspection"]

    def approve_inspection(self):
        return self.execute("inspect", source="claude-project", approved=True)

    def check(self, **overrides):
        inspection = self.source(self.execute("inventory"))
        args = dict(source="claude-project", server="docs", approved=True, endpoint=self.endpoint,
                    revision=inspection["revision"] if inspection else "uninspected")
        return self.execute("check", **dict(args, **overrides))

    def test_setup_preview_is_revision_bound_and_read_only(self):
        inspection = self.source(self.approve_inspection())
        target = next(item["id"] for item in self.execute("inventory")["sources"] if item["id"] != "claude-project")
        args = dict(source="claude-project", server="disabled", revision=inspection["revision"], target=target, approved=True)
        with self.assertRaises(ValueError):
            self.execute("setup-preview", **dict(args, approved=False))
        with self.assertRaises(Conflict):
            self.execute("setup-preview", **dict(args, revision="old"))
        result = self.execute("setup-preview", **args)
        self.assertEqual(result["configured_tools"], ["browse"])
        self.assertFalse(result["enabled"])
        self.assertFalse(result["apply_supported"])
        self.assertEqual(result["state"], "unknown-target")
        self.execute("inspect", source=target, approved=True)
        preview = self.execute("setup-preview", **args)
        self.assertEqual(preview["state"], "possible-name-conflict")
        self.assertEqual(preview["target_observation"]["freshness"], "current")
        self.revision.side_effect = lambda project, source, locator: "changed" if source == target else "fixture-revision"
        preview = self.execute("setup-preview", **args)
        self.assertEqual(preview["state"], "unknown-target")
        self.assertEqual(preview["target_observation"]["freshness"], "stale")
        self.probe.assert_not_called()

    def test_listing_and_permission_do_not_open_files_start_processes_or_contact_servers(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            data = self.execute("inventory")
            self.assertEqual([item["id"] for item in data["harnesses"]], ["codex", "claude", "copilot"])
            self.assertIsNone(self.source(data))
            for permission in (False, 1, "true", None):
                with self.assertRaises(ValueError):
                    self.execute("inspect", source="claude-project", approved=permission)
            for source in ("../settings", ["claude-project"]):
                with self.assertRaises(ValueError):
                    self.execute("inspect", source=source, approved=True)
            with self.assertRaises(ValueError):
                self.execute("inventory", path="unselected")
            with self.assertRaises(ValueError):
                self.check()
        self.assertFalse((self.root / "account").exists())
        self.inspect.assert_not_called()
        self.matches.assert_not_called()
        self.probe.assert_not_called()

    def test_check_is_separate_and_bound_to_current_server_and_source(self):
        inspection = self.source(self.approve_inspection())
        self.assertTrue(inspection["inspected_at"].endswith("Z"))
        self.assertIsNone(inspection["servers"][0]["check"])
        self.probe.assert_not_called()
        self.assertEqual(self.source(self.execute("inventory")), inspection)
        self.inspect.assert_called_once_with(self.project, "claude-project")
        for overrides in (dict(server="unknown"), dict(server="command"), dict(server="disabled"), dict(server="remote-executor"),
                          dict(approved=False), dict(endpoint="http://example.invalid/mcp")):
            with self.assertRaises(ValueError):
                self.check(**overrides)
        self.matches.assert_not_called()
        self.matches.return_value = False
        with self.assertRaises(Conflict):
            self.check()
        self.probe.assert_not_called()
        self.matches.return_value = True
        server = self.source(self.check())["servers"][0]
        self.matches.assert_called_with(self.project, "claude-project", "docs", self.endpoint)
        self.probe.assert_called_once_with(self.endpoint)
        self.assertEqual(server["check"]["tools"], ["read_docs"])
        self.assertTrue(server["check"]["checked_at"].endswith("Z"))
        self.assertIsNone(server["declared_tools"])
        self.assertEqual(self.source(self.execute("inventory"))["servers"][0], server)
        self.assertFalse(registration.registry_path().exists())
        with mcp_inventory.cache() as db:
            stored = db.execute("SELECT document FROM mcp_inspections").fetchone()[0]
            self.assertNotIn(self.endpoint, stored)
        refreshed = self.source(self.approve_inspection())
        self.assertIsNone(refreshed["servers"][0]["check"])
        self.assertIsNone(self.source(self.execute("forget", source="claude-project", revision=refreshed["revision"])))

    def test_stale_forget_preserves_newer_checks_and_inspections(self):
        first = self.source(self.approve_inspection())
        checked = self.source(self.check())
        inspected = self.source(self.approve_inspection())
        for old in (first, checked):
            with self.assertRaises(Conflict):
                self.execute("forget", source="claude-project", revision=old["revision"])
        self.assertEqual(self.source(self.execute("inventory")), inspected)

    def test_other_project_cannot_see_or_use_grant(self):
        self.approve_inspection()
        self.project = self.root / "another"
        self.project.mkdir()
        self.assertIsNone(self.source(self.execute("inventory")))
        with self.assertRaises(ValueError):
            self.check()
        self.probe.assert_not_called()

    def test_project_replacement_during_inspection_discards_observations(self):
        original = self.project.with_name("original")
        def swap(project, source):
            self.project.rename(original)
            self.project.mkdir()
            return self.fixture(project, source)
        self.inspect.side_effect = swap
        with self.assertRaises(Conflict):
            self.approve_inspection()
        self.assertIsNone(self.source(self.execute("inventory")))
        self.project.rmdir()
        original.rename(self.project)
        self.assertIsNone(self.source(self.execute("inventory")))

    def test_project_replacement_during_match_prevents_endpoint_check(self):
        self.approve_inspection()
        def swap(*args):
            self.project.rename(self.project.with_name("original"))
            self.project.mkdir()
            return True
        self.matches.side_effect = swap
        with self.assertRaises(Conflict):
            self.check()
        self.probe.assert_not_called()

    def test_forgetting_or_reinspecting_during_check_cannot_restore_old_status(self):
        revision = self.source(self.approve_inspection())["revision"]
        def check_during_change(endpoint):
            self.execute("forget", source="claude-project", revision=revision)
            self.approve_inspection()
            return dict(status="reachable", tools=["old_tool"], complete=True, note="Previous source.")
        self.probe.side_effect = check_during_change
        with self.assertRaises(Conflict):
            self.check()
        self.assertIsNone(self.source(self.execute("inventory"))["servers"][0]["check"])

    def test_stale_revision_and_source_change_refuse_probe(self):
        first = self.source(self.approve_inspection())["revision"]
        self.approve_inspection()
        with self.assertRaisesRegex(Conflict, "saved inspection changed"):
            self.check(revision=first)
        self.probe.assert_not_called()
        self.revision.return_value = "replaced"
        data = self.execute("inventory")
        row = next(item for item in data["sources"] if item["id"] == "claude-project")
        self.assertEqual(row["freshness"], "stale")
        self.assertEqual(data["capability_manifest"]["registrations"][0]["availability"]["configured"]["state"], "unknown")
        with self.assertRaises(Conflict):
            self.check()
        self.probe.assert_not_called()

    def test_drift_during_probe_discards_endpoint_evidence(self):
        self.approve_inspection()
        def drift(_endpoint):
            self.revision.return_value = "replaced"
            return dict(status="reachable", tools=["old"], complete=True)
        self.probe.side_effect = drift
        with self.assertRaisesRegex(Conflict, "during the endpoint check"):
            self.check()
        data = self.execute("inventory")
        self.assertIsNone(self.source(data)["servers"][0]["check"])
        self.assertIsNone(data["capability_manifest"]["registrations"][0]["endpoint_observation"])

    def test_listing_mcp_does_not_open_provider_storage(self):
        with patch("run_engine.provider_keys.status", side_effect=AssertionError("unexpected provider access")):
            self.assertNotIn("providers", self.execute("inventory"))


if __name__ == "__main__":
    unittest.main()
