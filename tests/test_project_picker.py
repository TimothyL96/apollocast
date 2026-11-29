import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrate import RUNS, STATE
from run_engine import registration
from team_builder.app import Handler
from team_builder.projects import Projects, recall
from team_builder.store import perform


class ProjectPickerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.area = Path(directory.name).resolve()
        self.first = self.prepared("Billing exports")
        self.second = self.prepared("Catalog indexing")
        self.outside = self.prepared("Private sandbox")
        account = mock.patch.object(registration, "account_state_dir", return_value=self.area / "account")
        account.start()
        self.addCleanup(account.stop)

    def prepared(self, name):
        root = self.area / name
        (root / RUNS).mkdir(parents=True)
        return root

    def start_server(self, projects):
        server = self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.projects = projects
        server.authority = f"127.0.0.1:{server.server_port}"
        server.token = "fixture-editor-token"
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def post(self, action, args=None, *, scope=None, expected=200, authenticated=True):
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["X-Builder-Token"] = self.server.token
        if scope is not None:
            headers["X-Builder-Project"] = scope
        client = http.client.HTTPConnection(self.server.authority, timeout=4)
        try:
            client.request("POST", "/api/" + action, json.dumps(args if args is not None else {}), headers)
            response = client.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, expected, result)
            return result
        finally:
            client.close()

    def test_named_workspace_reopens_only_its_canonical_roots(self):
        duplicate = self.first / ".." / self.first.name
        selected = Projects(self.first, (self.second, duplicate))
        self.assertEqual(len(selected.entries), 2)
        selected.remember("Release workspace")
        Projects(self.outside).remember("Private workspace")
        reopened = recall("release workspace")
        self.assertEqual([reopened.root(key) for key in reopened.entries], [self.first, self.second])
        self.assertNotEqual(reopened.default, selected.default)
        self.assertEqual(len(Projects(self.first).entries), 1)
        with self.assertRaisesRegex(ValueError, "Unknown editor workspace"):
            recall("Missing workspace")
        Projects(self.second).remember("Release workspace")
        updated = recall("Release workspace")
        self.assertEqual([updated.root(key) for key in updated.entries], [self.second])
        self.assertTrue((self.first / RUNS).is_dir())

    def test_project_ids_gate_api_actions_and_reject_stale_physical_roots(self):
        projects = Projects(self.first, (self.second,))
        self.start_server(projects)
        self.post("projects", expected=403, authenticated=False)
        roster = self.post("projects")
        self.assertEqual([item["name"] for item in roster["projects"]], [self.first.name, self.second.name])
        first, second = (item["id"] for item in roster["projects"])
        self.assertEqual(roster["current"], first)
        self.assertNotIn(self.server.token, json.dumps(roster))
        self.assertNotIn(str(self.area), json.dumps(roster))
        self.post("create", {"title": "Unscoped"}, expected=409)
        self.post("create", {"title": "Arbitrary root"}, scope=str(self.outside), expected=409)
        self.post("projects", {"project": str(self.outside)}, expected=400)

        first_assignment = self.post("create", {"title": "An invoice draft"}, scope=first)
        second_assignment = self.post("create", {"title": "An index draft"}, scope=second)
        self.post("get", {"id": first_assignment["id"]}, scope=second, expected=404)
        self.post("update", first_assignment, scope=second, expected=404)
        self.assertEqual(perform(self.first, "get", {"id": first_assignment["id"]}), first_assignment)
        self.assertEqual(perform(self.second, "get", {"id": second_assignment["id"]}), second_assignment)
        self.assertFalse((self.outside / STATE / "builder.sqlite3").exists())

        self.second.rename(self.area / "Previous catalog")
        self.prepared(self.second.name)
        self.post("create", {"title": "Stale route"}, scope=second, expected=409)
        self.assertFalse((self.second / STATE / "builder.sqlite3").exists())
        self.assertEqual(self.post("list", scope=first)["tickets"][0]["title"], "An invoice draft")
