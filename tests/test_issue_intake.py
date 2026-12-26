import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from issue_intake import github, sources


def github_issue(**changes):
    return dict({"id": 431002, "number": 12, "html_url": "https://github.com/example/repo/issues/12",
                 "title": "Export all filtered rows", "body": "External context, not local acceptance.",
                 "state": "open", "updated_at": "2026-01-01T12:00:00Z"}, **changes)


def jira_issue(host="example.atlassian.net"):
    paragraph = dict(type="paragraph", content=[dict(type="text", text="Keep all rows.",
                                                      marks=[dict(type="link", attrs={"href": "secret-link"})])])
    fields = dict(summary="Export all filtered rows", updated="2026-01-01T14:00:00.1+0200",
                  description=dict(version=1, type="doc", content=[paragraph]), status=dict(name="To Do"))
    return dict(id="10012", key="TEST-12", self=f"https://{host}/rest/api/3/issue/10012", fields=fields)


def linear_issue():
    return {"data": {"issue": dict(id="9cfb482a-81e3-4154-b5b9-2c805e70a02d", identifier="TEST-12",
                                    url="https://linear.app/example/issue/TEST-12/export-all-filtered-rows",
                                    title="Export all filtered rows", description="Complete result",
                                    updatedAt="2026-01-01T12:00:00Z", state=dict(name="Open"))}}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="apollo-intake-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.project = self.directory / "project"
        self.project.mkdir()
        self.saved = self.project / ".orchestrate" / "builder.sqlite3"
        self.cli("prepare", "--select", "workspace", "--apply", raw=True)

    def cli(self, command, *args, expected=0, raw=False):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), command,
                                 "--project", str(self.project), *args], capture_output=True, timeout=20)
        self.assertEqual(result.returncode, expected, result.stderr.decode("utf-8"))
        if expected:
            self.assertFalse(result.stdout)
            return result.stderr.decode("utf-8")
        return result.stdout if raw else json.loads(result.stdout)

    def file(self, name, payload):
        filename = self.directory / name
        filename.write_text(json.dumps(payload), encoding="utf-8")
        return str(filename)

    def import_fixture(self, provider, payload, name="issue.json"):
        filename = self.file(name, payload)
        preview = self.cli("intake", "--source", provider, "--file", filename)
        return self.cli("intake", "--source", provider, "--file", filename, "--apply", preview["preview_digest"])

    def test_preview_stale_rejection_and_concurrent_exact_replay(self):
        filename = self.file("issue.json", github_issue())
        args = ("--source", "github", "--file", filename)
        preview = self.cli("intake", *args)
        self.assertEqual(preview["mode"], "preview")
        self.assertEqual(preview["action"], "create")
        self.assertIsNone(preview["assignment"]["id"])
        self.assertEqual(preview["assignment"]["seats"], 1)
        self.assertFalse(self.saved.exists())

        self.file("issue.json", github_issue(body="Changed upstream."))
        self.assertIn("changed since the preview", self.cli("intake", *args, "--apply", preview["preview_digest"],
                                                            expected=1))
        self.assertFalse(self.saved.exists())
        self.file("issue.json", github_issue())
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda _: self.cli("intake", *args, "--apply", preview["preview_digest"]), range(2)))
        self.assertCountEqual([row["action"] for row in result], ["create", "unchanged"])
        assignment = result[0]["assignment"]["id"]
        self.assertEqual(result[1]["assignment"]["id"], assignment)
        draft = self.cli("assignment", "show", assignment)
        self.assertEqual(draft["revision"], 1)
        self.assertEqual(draft["criteria"], "")
        self.assertEqual([seat["id"] for seat in draft["team"]["nodes"]], ["specialist"])
        self.assertEqual(self.cli("assignment", "list"), [{"id": assignment, "title": "Export all filtered rows"}])

    def test_project_default_and_explicit_delivery_are_bound_into_initial_preview(self):
        from team_builder.store import perform

        filename = self.file("issue.json", github_issue())
        args = ("--source", "github", "--file", filename)
        original = self.cli("intake", *args)
        pinned = perform(self.project, "profile-pin", {"name": "Checks only"})
        perform(self.project, "profile-default", {"version_id": pinned["id"]})
        selected = self.cli("intake", *args)
        self.assertEqual(selected["assignment"]["seats"], 0)
        self.assertIn("changed since the preview", self.cli("intake", *args, "--apply", original["preview_digest"], expected=1))
        explicit = self.cli("intake", *args, "--profile", "Delivery")
        self.assertEqual(explicit["assignment"]["seats"], 4)
        result = self.cli("intake", *args, "--profile", "Delivery", "--apply", explicit["preview_digest"])
        self.assertEqual(result["assignment"]["seats"], 4)
        self.assertEqual(self.cli("intake", *args)["assignment"]["seats"], 4)

    def test_save_draft_and_refresh_source_independently(self):
        imported = self.import_fixture("github", github_issue())
        assignment = imported["assignment"]["id"]
        filename = self.file("issue.json", github_issue(title="Upstream renamed", state="closed",
                                                         updated_at="2026-03-01T12:00:00Z"))
        args = ("--source", "github", "--file", filename)
        old = self.cli("intake", *args)
        draft = self.cli("assignment", "show", assignment)
        draft.update(title="Local draft title", criteria="The exact checked row identities are present.")
        saved = self.cli("assignment", "update", assignment, "--file", self.file("draft.json", draft))
        self.assertIn("changed since the preview", self.cli("intake", *args, "--apply", old["preview_digest"], expected=1))
        preview = self.cli("intake", *args)
        self.assertEqual(preview["action"], "refresh-source")
        self.assertTrue(preview["assignment"]["has_acceptance_criteria"])
        self.assertEqual(preview["assignment"]["title"], saved["title"])
        self.assertEqual(preview["previous_source"]["title"], imported["source"]["title"])
        refreshed = self.cli("intake", *args, "--apply", preview["preview_digest"])
        self.assertEqual(refreshed["source"]["state"], "closed")
        self.assertEqual(self.cli("assignment", "show", assignment), saved)
        self.assertEqual(self.cli("intake", *args, "--apply", preview["preview_digest"])["action"], "unchanged")
        self.file("issue.json", github_issue())
        self.assertIn("older", self.cli("intake", *args, expected=1))
        self.file("issue.json", github_issue(title="Conflicting title", updated_at="2026-03-01T12:00:00Z"))
        self.assertIn("disagrees", self.cli("intake", *args, expected=1))

    def test_jira_and_linear_exports_keep_immutable_identity_separate_from_title(self):
        fixtures = [("github", github_issue()), ("jira", jira_issue()),
                    ("jira", jira_issue("another.atlassian.net")), ("linear", linear_issue())]
        local_ids = set()
        for index, (provider, payload) in enumerate(fixtures):
            imported = self.import_fixture(provider, payload, name=f"export-{index}.json")
            local_ids.add(imported["assignment"]["id"])
            self.assertEqual(imported["obtained_via"], "export-file")
            self.assertEqual(imported["source"]["title"], "Export all filtered rows")
            self.assertEqual(imported["source"]["provider"], provider)
            if provider == "jira":
                self.assertEqual(imported["source"]["description"], "Keep all rows.")
                self.assertEqual(imported["source"]["updated_at"], "2026-01-01T12:00:00.100000+00:00")
        self.assertEqual(len(local_ids), len(fixtures))
        self.assertEqual(len(self.cli("assignment", "list")), len(fixtures))

    def test_saved_source_lookup_after_local_edit_and_file_removal(self):
        self.assertIn("No imported issue", self.cli("intake", "--assignment", "t-unknown", expected=1))
        self.assertFalse(self.saved.exists())
        payload = github_issue(user={"email": "private@example.invalid"}, labels=[{"name": "private-label"}])
        imported = self.import_fixture("github", payload)
        assignment = imported["assignment"]["id"]
        draft = self.cli("assignment", "show", assignment)
        draft.update(title="Local revision", criteria="Local acceptance prose")
        self.cli("assignment", "update", assignment, "--file", self.file("draft.json", draft))
        (self.directory / "issue.json").unlink()
        stored = self.saved.read_bytes()

        lookup = self.cli("intake", "--assignment", assignment)
        self.assertEqual(lookup["assignment"], dict(id=assignment, revision=2, title="Local revision",
                                                   has_acceptance_criteria=True))
        self.assertEqual(lookup["source"], imported["source"])
        self.assertEqual(lookup["source"]["url"], payload["html_url"])
        self.assertEqual(lookup["source"]["description"], payload["body"])
        self.assertEqual(lookup["source"]["state"], "open")
        self.assertEqual(lookup["obtained_via"], "export-file")
        self.assertRegex(lookup["source_sha256"], r"^[a-f0-9]{64}$")
        for private in ("private@example.invalid", "private-label", "Local acceptance prose", str(self.directory)):
            self.assertNotIn(private, json.dumps(lookup))
        self.assertIn("on its own", self.cli("intake", "--assignment", assignment, "--source", "github", expected=1))
        self.assertEqual(self.saved.read_bytes(), stored)

    def test_invalid_payloads_never_store_or_fetch(self):
        examples = [("github", github_issue(pull_request={}), "pull request"),
                    ("github", github_issue(html_url="https://github.com/other/repo/issues/14"), "URL"),
                    ("github", github_issue(updated_at="2026-01-01T12:00:00+7060"), "update time"),
                    ("linear", dict(linear_issue(), errors=[{"message": "private error"}]), "GraphQL error"),
                    ("jira", dict(jira_issue(), self="https://untrusted.example/a"), "Jira site issue URL")]
        for provider, payload, expected in examples:
            with self.subTest(provider=provider, expected=expected):
                filename = self.file("bad.json", payload)
                self.assertIn(expected, self.cli("intake", "--source", provider, "--file", filename, expected=1))
        bad = self.directory / "bad.json"
        bad.write_text('{"id": 1, "id": 2}', encoding="utf-8")
        self.assertIn("duplicate", self.cli("intake", "--source", "github", "--file", str(bad), expected=1))
        bad.write_bytes(b" " * (github.MAX_DOCUMENT + 1))
        self.assertIn("512 KiB", self.cli("intake", "--source", "github", "--file", str(bad), expected=1))
        self.assertFalse(self.saved.exists())


class IssueFilePathTests(unittest.TestCase):
    def test_unc_and_device_paths_are_rejected_before_any_file_operations(self):
        for name in (r"\\server\share\issue.json", "//server/share/issue.json",
                     r"\\?\UNC\server\share\issue.json", r"\\.\PIPE\issue.json", r"\\?\C:\issue.json"):
            with self.subTest(name=name):
                filename = mock.MagicMock(spec=Path)
                filename.__str__.return_value = name
                with mock.patch.object(sources, "windows_drive_type") as detect:
                    with self.assertRaisesRegex(ValueError, "UNC or Windows device syntax"):
                        sources.read_file(filename)
                    detect.assert_not_called()
                filename.absolute.assert_not_called()
                filename.stat.assert_not_called()
                filename.open.assert_not_called()

    def test_mapped_or_unavailable_drive_is_rejected_before_any_file_operations(self):
        filename = mock.MagicMock(spec=Path)
        filename.__str__.return_value = r"Z:\issue.json"
        filename.absolute.return_value.anchor = "Z:\\"
        for drive_type in (0, 1, 4):
            with self.subTest(drive_type=drive_type), mock.patch.object(sources.sys, "platform", "win32"), \
                    mock.patch.object(sources, "windows_drive_type", return_value=drive_type) as detect:
                with self.assertRaisesRegex(ValueError, "available local drive"):
                    sources.read_file(filename)
                detect.assert_called_once_with("Z:\\")
                filename.stat.assert_not_called()
                filename.open.assert_not_called()


class PublicGitHubTransportTests(unittest.TestCase):
    def test_one_fixed_credentialless_get_and_bounded_response(self):
        api = mock.MagicMock()
        response = api.getresponse.return_value.__enter__.return_value
        response.status = 200
        raw = json.dumps(github_issue()).encode()
        response.length = len(raw)
        response.read.return_value = raw
        with mock.patch.object(github.http.client, "HTTPSConnection", return_value=api) as connect:
            self.assertEqual(github.get("example/repo", "12"), raw)
            host, = connect.call_args.args
            self.assertEqual(host, "api.github.com")
            self.assertEqual(connect.call_args.kwargs["timeout"], 5)
            method, path = api.request.call_args.args
            self.assertEqual((method, path), ("GET", "/repos/example/repo/issues/12"))
            self.assertNotIn("Authorization", api.request.call_args.kwargs["headers"])
            response.read.assert_called_once_with(github.MAX_DOCUMENT + 1)
            api.close.assert_called_once()

            response.reset_mock()
            response.status = 301
            with self.assertRaisesRegex(ValueError, "HTTP 301"):
                github.get("example/repo", "12")
            response.read.assert_not_called()
            response.status = 200
            response.length = None
            response.read.return_value = b" " * (github.MAX_DOCUMENT + 1)
            with self.assertRaisesRegex(ValueError, "512 KiB"):
                github.get("example/repo", "12")

    def test_child_deadline_and_matching_issue(self):
        with mock.patch.object(sources.subprocess, "run") as run:
            for repository, number in (("https://example/repo", "12"), ("example/..", "12"),
                                       ("example/repo\n", "12"), ("example/repo", "1?secret")):
                with self.assertRaises(ValueError):
                    sources.public_github(repository, number)
            run.assert_not_called()
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(github_issue()).encode(), b"")
            self.assertEqual(sources.public_github("EXAMPLE/REPO", "12")["key"], "example/repo#12")
            self.assertEqual(run.call_args.kwargs["timeout"], 10)
            with self.assertRaisesRegex(ValueError, "outside the requested"):
                sources.public_github("another/repo", "12")
            run.side_effect = subprocess.TimeoutExpired("child", 10)
            with self.assertRaisesRegex(ValueError, "timed out"):
                sources.public_github("example/repo", "12")
