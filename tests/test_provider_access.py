import http.client
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orchestrate import RUNS
from run_engine import provider_keys, registration
from team_builder import provider_access
from team_builder.app import Handler, LoopbackHTTPServer
from team_builder.projects import Projects


class ProviderAccessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        area = Path(temp.name).resolve()
        self.project, self.other = area / "fixture", area / "another"
        for project in (self.project, self.other):
            (project / RUNS).mkdir(parents=True)
        self.patch(registration, "account_state_dir", return_value=area / "account")
        server = self.server = LoopbackHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        server.projects = Projects(self.project, (self.other,))
        server.token = secrets.token_urlsafe()
        server.authority = f"127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.value = secrets.token_hex(24)
        self.saved = {"provider": "anthropic", "key": self.value, "approved": True, "expected_revision": None}
        self.headers = {"Origin": "http://" + server.authority, "X-Builder-Token": server.token,
                        "X-Builder-Project": server.projects.default, "Content-Type": "application/json"}

    def patch(self, module, name, **options):
        replacement = mock.patch.object(module, name, **options)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def post(self, action, payload, *, headers=None):
        data = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        try:
            conn.request("POST", "/api/providers-" + action, data, self.headers if headers is None else headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertFalse(self.value.encode() in raw, "The response contained submitted material")
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(raw)
        finally:
            conn.close()

    def test_mutation_requires_scope_origin_token_approval_and_unambiguous_input(self):
        saving = self.patch(provider_keys, "save")
        removing = self.patch(provider_keys, "forget")
        for header in ("Origin", "X-Builder-Token", "X-Builder-Project"):
            headers = dict(self.headers)
            del headers[header]
            self.assertEqual(self.post("save", self.saved, headers=headers)[0], 403)
        for headers in (dict(self.headers, Origin="https://other.invalid"), dict(self.headers, Host="other.invalid")):
            self.assertEqual(self.post("save", self.saved, headers=headers)[0], 403)
        self.assertEqual(self.post("save", self.saved, headers=dict(self.headers, **{"X-Builder-Project":"unknown"}))[0], 409)
        for payload in (dict(self.saved, approved=False), dict(self.saved, approved=1), dict(self.saved, provider="codex"),
                        dict(self.saved, expected_revision="wrong"), dict(self.saved, extra=1),
                        b'{"approved":false,"approved":true}', b"{" + b"x" * 16384):
            self.assertEqual(self.post("save", payload)[0], 400)
        self.assertEqual(self.post("forget", {"provider": "anthropic", "expected_revision": None, "approved": True})[0], 400)
        saving.assert_not_called()
        removing.assert_not_called()

    def test_status_only_reads_metadata_and_environment_names(self):
        class NamesOnly:
            def __iter__(self):
                return iter(("ANTHROPIC_API_KEY",))

        self.patch(provider_keys, "status", return_value=dict(supported=True, stored=False, revision=None))
        read_key = self.patch(provider_keys, "credential_for_run", side_effect=AssertionError("Unexpected key fetch"))
        with mock.patch.object(provider_access, "os", mock.Mock(environ=NamesOnly())):
            code, data = self.post("status", {})
        self.assertEqual((code, data["project"]), (200, self.project.name))
        routes = {row["id"]: row for row in data["providers"]}
        self.assertTrue(routes["anthropic"]["environment_present"])
        self.assertEqual(routes["anthropic"]["credential"], "present")
        self.assertEqual(routes["anthropic"]["selection"], "Runtime environment")
        self.assertEqual(routes["anthropic"]["endpoint"], "https://api.anthropic.com")
        self.assertFalse(routes["chatgpt"]["manageable"])
        self.assertFalse(routes["copilot"]["manageable"])
        read_key.assert_not_called()

    def test_sensitive_failures_return_a_fixed_message(self):
        self.patch(provider_keys, "save", side_effect=RuntimeError(self.value))
        code, result = self.post("save", self.saved)
        self.assertEqual(code, 400)
        self.assertIn("refresh", result["error"])

    def test_provider_confirmation_distinguishes_projects_with_the_same_name(self):
        same_name = self.other / self.project.name
        (same_name / RUNS).mkdir(parents=True)
        self.server.projects = Projects(self.project, (same_name,))
        for item in self.server.projects.listing(self.server.projects.default)["projects"]:
            code, data = self.post("status", {}, headers=dict(self.headers, **{"X-Builder-Project": item["id"]}))
            self.assertEqual((code, data["project"]), (200, item["name"]))
            self.assertNotEqual(data["project"], self.project.name)

    @unittest.skipUnless(os.name == "nt", "Windows current-user key protection")
    def test_replaced_directory_cannot_receive_a_key_from_the_previous_selection(self):
        decode = provider_access.decode_request
        def replace_during_request(data):
            self.project.rename(self.project.with_name("original-project"))
            (self.project / RUNS).mkdir(parents=True)
            return decode(data)
        self.patch(provider_access, "decode_request", side_effect=replace_during_request)
        self.assertIn(self.post("save", self.saved)[0], {400, 409})
        self.assertFalse(provider_keys.status(self.project)["stored"])
        self.assertFalse(provider_keys.status(self.project.with_name("original-project"))["stored"])

    @unittest.skipUnless(os.name == "nt", "Windows current-user key protection")
    def test_project_key_lifecycle_through_the_loopback_api(self):
        def status(action, payload, **kwargs):
            code, data = self.post(action, payload, **kwargs)
            self.assertEqual(code, 200)
            return next(row for row in data["providers"] if row["id"] == "anthropic")
        created = status("save", self.saved)
        self.assertTrue(created["stored"])
        self.assertEqual(created["credential"], "stored")
        self.assertEqual(status("status", {})["revision"], created["revision"])
        self.assertEqual(self.post("save", self.saved)[0], 409)
        other_id = next(key for key in self.server.projects.entries if key != self.server.projects.default)
        self.assertFalse(status("status", {}, headers=dict(self.headers, **{"X-Builder-Project": other_id}))["stored"])
        replacement = secrets.token_hex(24)
        changed = status("save", dict(self.saved, expected_revision=created["revision"], key=replacement))
        self.assertFalse(replacement in json.dumps(changed), "The response exposed replacement material")
        self.assertTrue(secrets.compare_digest(provider_keys.credential_for_run(self.project), replacement))
        self.assertIsNone(provider_keys.credential_for_run(self.other))
        removal = dict(provider="anthropic", approved=True, expected_revision=created["revision"])
        self.assertEqual(self.post("forget", removal)[0], 409)
        self.assertFalse(status("forget", dict(removal, expected_revision=changed["revision"]))["stored"])


if __name__ == "__main__":
    unittest.main()
