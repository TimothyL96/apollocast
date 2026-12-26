import concurrent.futures
import hashlib
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrate import RUNS
from run_engine import journal, planner, recovery, registration, scheduler, tasks
from team_builder import run_launch
from team_builder.app import Handler
from team_builder.projects import Projects
from team_builder.store import perform
from tool_catalog.checks import CSV_ROWS


class RunApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="apollo-run-api-")
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name).resolve()
        self.project = self.work / "example project"
        self.project.mkdir()
        account = self.work / "account"
        patch = mock.patch.object(registration, "account_state_dir", return_value=account)
        patch.start()
        self.addCleanup(patch.stop)
        (self.project / RUNS).mkdir(parents=True)
        self.git("init", "-q", "--template=")
        (self.project / "members.csv").write_text("id\nm01\npassword=test-value-01\n", encoding="utf-8")
        (self.project / "report.txt").write_text(
            "Recorded result\napi_key: test-value-02\nOpened C:\\Users\\A Local User\\Docs\\one.txt\n"
            "<analysis>test-value-03</analysis>\n" + ("Observed data. " * 1100), encoding="utf-8")
        self.git("add", "members.csv", "report.txt")
        self.git("commit", "-q", "-m", "Fixture")
        self.head = self.git("rev-parse", "HEAD")
        self.ticket = perform(self.project, "create", dict(title="Verify export", criteria="Match recorded identities",
                                                          profile="Checks only"))
        self.job = dict(id="check", seat="local-check", kind="tool", instruction="Check the committed input",
                        tool=CSV_ROWS, input=dict(commit=self.head, path="members.csv", column="id",
                                                  expected=["m01", "password=test-value-01"]))
        self.spec = dict(jobs=[self.job], review=dict(
            authors=["check"], criteria=[dict(id="identities", requested="Observe the recorded IDs", evidence=["check"])],
            candidates=["report.txt"]))
        server = self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = False
        server.projects = Projects(self.project)
        server.authority = f"127.0.0.1:{server.server_port}"
        server.token = "fixture-local-token"
        self.serving = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.serving.start()
        self.addCleanup(self.stop_server)
        self.release = self.work / "allow-work"
        self.release_start = self.work / "allow-start"
        self.release_start.touch()
        worker = self.work / "worker fixture.py"
        worker.write_text(
            "import runpy, sys, time\nfrom pathlib import Path\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from run_engine import registration, scheduler\n"
            f"registration.account_state_dir = lambda: Path({str(account)!r})\n"
            "real_tool = scheduler.run_tool\n"
            "def blocked_tool(*args):\n"
            "    stop = time.monotonic() + 12\n"
            f"    while not Path({str(self.release)!r}).exists() and time.monotonic() < stop:\n"
            "        time.sleep(.025)\n"
            "    return real_tool(*args)\n"
            "scheduler.run_tool = blocked_tool\n"
            "start_deadline = time.monotonic() + 12\n"
            f"while not Path({str(self.release_start)!r}).exists() and time.monotonic() < start_deadline:\n"
            "    time.sleep(.025)\n"
            f"runpy.run_path({str(run_launch.WORKER)!r}, run_name='__main__')\n", encoding="utf-8")
        launch = mock.patch.object(run_launch, "WORKER", worker)
        launch.start()
        self.addCleanup(launch.stop)
        self.addCleanup(self.release_workers)

    def stop_server(self):
        if self.serving.is_alive():
            self.server.shutdown()
            self.server.server_close()
            self.serving.join(3)

    def release_workers(self):
        self.release.touch(exist_ok=True)
        self.release_start.touch(exist_ok=True)
        with run_launch.LOCK:
            workers = [child for (project, _, _), child in run_launch.PROCESSES.items() if project == self.project]
        for child in workers:
            child.wait(timeout=15)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with run_launch.LOCK:
                if not any(project == self.project for project, _, _ in run_launch.PROCESSES):
                    return
            time.sleep(.03)
        self.fail("Scheduler watcher did not release the fixture")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                                       cwd=self.project, env=env, text=True).strip()

    def post(self, action, document, expected=200, *, origin=None, token=None):
        url = "http://" + self.server.authority
        headers = {"Content-Type": "application/json", "X-Builder-Token": token or self.server.token,
                   "Origin": origin or url}
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)
        try:
            endpoint = "/api/" + (action if action.startswith(("plan-draft", "profile-", "research-", "tasks-")) else "runs-" + action)
            connection.request("POST", endpoint, json.dumps(document), headers)
            response = connection.getresponse()
            result = json.loads(response.read())
            if isinstance(expected, tuple):
                self.assertIn(response.status, expected, (action, result))
            else:
                self.assertEqual(response.status, expected, (action, result))
        finally:
            connection.close()
        return result

    def plan_args(self):
        return dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec=self.spec,
                    workspace_slots=1)

    def test_task_lifecycle_is_project_scoped_and_does_not_admit_work(self):
        self.post("tasks-list", {}, expected=403, token="other-token")
        self.assertEqual(self.post("tasks-list", {})["tasks"], [])
        task = self.post("tasks-create", dict(title="Review export", assignment=self.ticket["id"], agent="local-check"))
        args = dict(self.plan_args(), task=task["id"], workspace_slots=2)
        first = self.post("plan", args)
        approved = self.post("approve", dict(args, digest=first["id"]))
        self.assertEqual(approved["task"]["approval"], first["plan"]["task"])
        self.assertEqual(approved["jobs"]["check"]["attempts"], [])
        current = self.post("tasks-status", dict(id=task["id"]))
        stale = dict(action="restart", id=task["id"], revision=task["revision"])
        self.post("tasks-change", stale, expected=409)
        newer = self.post("tasks-change", dict(stale, revision=current["revision"]))
        self.assertEqual(newer["id"], first["plan"]["task"]["id"])
        self.assertEqual(newer["generation"], 2)
        self.assertNotEqual(newer["conversation"], current["conversation"])
        self.assertNotIn("start", self.post("status", {"id": first["id"]})["controls"])
        self.post("approve", dict(args, digest=first["id"]), expected=409)
        second = self.post("plan", args)
        self.assertNotEqual(second["id"], first["id"])
        self.assertEqual(self.post("approve", dict(args, digest=second["id"]))["state"], "approved")

    def test_delegation_operator_queue_approval_and_revocation_http(self):
        from run_engine import delegation
        from team_builder import plan_drafts
        plan_drafts.save(self.project, self.ticket["id"], self.ticket["revision"], 0, self.spec)
        params = dict(requester="external", target="local-check", recipient="reviewer", ttl=300)
        pin = delegation.issue(self.project, self.ticket["id"], **params)
        grant = delegation.issue(self.project, self.ticket["id"], **params, approval=pin["digest"])
        connection = delegation.Connection(self.project, grant["credentials"]["external"])
        self.addCleanup(connection.close)
        proposed = connection.propose("http-review", "review")
        self.post("delegation-queue", {}, expected=403, token=grant["credentials"]["external"])
        queue = self.post("delegation-queue", {})
        self.assertEqual(queue["entries"][0]["proposal"], proposed)
        self.assertIsNone(queue["entries"][0]["admitted"])
        self.assertNotIn(grant["credentials"]["external"], json.dumps(queue))
        self.post("delegation-queue", {"limit":26}, expected=400)
        self.post("delegation-proposal", {"proposal":"0"*64}, expected=400)
        args = dict(proposal=proposed["id"])
        preview = self.post("delegation-proposal", args)
        self.assertFalse(preview["approved"])
        self.assertIsNone(journal.binding(self.project))
        self.post("delegation-proposal", dict(args, approval="0"*64), expected=409)
        result = self.post("delegation-proposal", dict(args, approval=preview["id"]))
        self.assertTrue(result["approved"])
        self.assertEqual(journal.status(self.project, preview["id"])["state"], "approved")
        rev = dict(grant=grant["grant"]["id"])
        revoke = self.post("delegation-revoke", rev)
        self.assertFalse(revoke["revoked"])
        self.post("delegation-revoke", dict(rev, approval="0"*64), expected=409)
        self.assertTrue(self.post("delegation-revoke", dict(rev, approval=revoke["id"]))["revoked"])
        with self.assertRaises(ValueError):
            connection.status(proposed["id"])
        entry = self.post("delegation-queue", {})["entries"][0]
        self.assertEqual(entry["state"], "revoked")
        self.assertEqual(entry["admitted"]["state"], "approved")
        self.assertEqual(journal.status(self.project, preview["id"])["state"], "approved")

    def test_research_registry_http_scope_and_no_implicit_execution(self):
        initial = self.post("research-catalogue", {})
        self.assertEqual(len(initial["projects"]), 1)
        self.assertEqual(initial["versions"], [])
        self.post("research-catalogue", {}, expected=403, token="incorrect-token")
        self.post("research-catalogue", {"project": "0"*64}, expected=400)
        self.post("research-execute", {"id":"0"*64,"approval":"1"*64}, expected=400)
        source = dict(title="HTTP fixture", citation="Fixture", date="2026-01-01", status="reported", method="unknown", sample="unknown", comparator="unknown", route_settings="unknown", resources="unknown", findings="unknown", limitations="fixture", applicability="test")
        saved = self.post("research-put", dict(kind="source",definition=source))
        self.assertEqual(self.post("research-get", {"id":saved["id"]}),saved)
        self.assertEqual(len(self.post("research-catalogue", {})["versions"]),1)
        self.assertEqual(self.post("list", {})["runs"], [])
        self.assertEqual(self.post("research-policy-status", {})["state"], "static")
        self.post("research-policy-status", {}, expected=403, token="incorrect-token")
        self.post("research-policy-promote", {"evaluation": "0"*64}, expected=400)
        self.post("research-policy-fit", {"experiments": ["0"*64], "max_activations": 2}, expected=400)
        self.assertEqual(self.post("list", {})["runs"], [])

    def test_graph_workflow_http_preview_does_not_save_or_approve(self):
        ticket = perform(self.project, "create", dict(title="Investigate independently", criteria="Retain evidence", profile="Graph / Discovery"))
        for seat in ticket["team"]["nodes"]:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        args = dict(assignment=ticket["id"], revision=ticket["revision"],
                    options=dict(preset="Graph / Discovery", goal="Find recorded evidence", paths=["report.txt"], query="evidence"))
        self.post("plan-draft-workflow", args, 403, token="wrong")
        self.post("plan-draft-workflow", args, 403, origin="http://example.invalid")
        self.post("plan-draft-workflow", dict(args, revision=ticket["revision"]-1), 409)
        generated = self.post("plan-draft-workflow", args)
        self.assertFalse(generated["approved"])
        self.assertFalse(generated["started"])
        self.assertEqual(len(generated["spec"]["jobs"]), 4)
        self.assertIsNone(self.post("plan-draft", {"assignment":ticket["id"]})["draft"])
        self.assertIsNone(journal.binding(self.project))
        self.post("fresh-action", dict(id="0"*64, options={}), 403, token="wrong")
        self.post("managed-inbox", dict(id="0"*64), 403, token="wrong")
        self.post("candidate-ballot-input", dict(id="0"*64, alternatives=[]), 403, token="wrong")

    def test_research_view_asset_served_before_controller(self):
        with closing(http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.request("GET", "/research")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            html = response.read().decode("utf-8")
            self.assertLess(html.index("/research-view.js"), html.index("/research.js"))
            conn.request("GET", "/research-view.js")
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn("text/javascript", response.getheader("Content-Type"))
            self.assertEqual(response.read(), (ROOT / "team_builder/web/research-view.js").read_bytes())

    def test_graph_projection_and_observer_http_contract(self):
        from tests.test_collective_graph import team
        from team_builder.model import validate_team
        raw = team()
        raw["nodes"][0]["tools"] = [CSV_ROWS]
        raw["nodes"][1]["needs"] = []
        raw["architecture"]["observers"] = [dict(seat="watch", mode="passive", cadence="live",
                                                        events=["attempt-passed"], limit=3)]
        self.ticket = perform(self.project, "update", dict(self.ticket, team=validate_team(raw)))
        self.spec = dict(jobs=[dict(self.job, seat="alpha")])
        plan = self.post("plan", self.plan_args())
        self.assertEqual(plan["plan"]["collective"]["coverage"], "planned-only")
        self.assertEqual(plan["plan"]["assignment"]["seats"][0]["custom_role"]["label"], "Investigator")
        self.assertEqual(plan["plan"]["jobs"][0]["graph_routes"], {})
        approved = self.post("approve", dict(self.plan_args(), digest=plan["id"]))
        run = approved["id"]
        status = self.post("status", dict(id=run))
        self.assertEqual(status["plan"]["collective"]["groups"], raw["architecture"]["groups"])
        self.assertNotIn("team", status["plan"]["assignment"])
        args = dict(id=run, observer="watch")
        self.post("collective", args, 403, token="wrong")
        observed = self.post("collective", args)
        self.assertEqual(observed["observations"], [])
        self.assertEqual(observed["native_exposure"], "not-performed")
        self.post("collective", dict(args, observer="beta"), 400)

    def test_bounded_policy_http_uses_existing_detached_admission(self):
        self.job["input"]["expected"] = ["m01"]
        self.spec = dict(jobs=[self.job], work_contract=dict(max_activations=2),
                         retry_policy=dict(mode="rule", jobs=["check"], max_retries=1))
        preview = self.post("plan", self.plan_args())
        self.assertEqual(preview["plan"]["retry_policy"]["jobs"], ["check"])
        run = self.post("approve", dict(self.plan_args(), digest=preview["id"]))["id"]
        self.assertIsNone(self.post("policy-preview", dict(id=run))["action"])
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        proposal = self.post("policy-preview", dict(id=run))
        args = dict(id=run, digest=proposal["digest"])
        self.post("policy-apply", args, 403, token="wrong")
        self.post("policy-apply", dict(args, digest="0" * 64), (400, 409))
        self.release_start.unlink()
        admitted = self.post("policy-apply", args)
        self.assertTrue(admitted["launch_pending"])
        self.assertEqual(admitted["control"]["outcome"], "accepted")
        self.assertEqual(admitted["control"]["policy_proposal"], proposal["digest"])
        self.post("policy-apply", args, (400, 409))
        self.release.touch()
        self.release_start.touch()
        settled = self.wait_for(lambda: self.post("status", dict(id=run)),
                                lambda data: data["state"] == "failed" and not data["launch_pending"]
                                and len(data["jobs"]["check"]["attempts"]) == 2)
        self.assertEqual(len(settled["jobs"]["check"]["attempts"]), 2)
        stopped = self.post("policy-preview", dict(id=run))
        self.assertIsNone(stopped["action"])
        self.assertIn("step limit", stopped["reason"])

    def test_observer_linked_retry_http_preserves_detached_admission(self):
        from tests.test_collective_graph import team
        self.ticket["team"] = team()
        self.ticket["team"]["nodes"][0]["tools"] = [CSV_ROWS]
        self.ticket["team"]["architecture"]["observers"] = [dict(seat="watch", mode="advisory", cadence="final", events=["attempt-failed"], limit=50)]
        self.ticket = perform(self.project, "update", self.ticket)
        self.job["input"]["expected"] = ["m01"]
        self.spec = dict(jobs=[dict(self.job, seat="alpha")], work_contract=dict(max_activations=2),
                         retry_policy=dict(mode="rule", jobs=["check"], max_retries=1))
        preview = self.post("plan", self.plan_args())
        run = self.post("approve", dict(self.plan_args(), digest=preview["id"]))["id"]
        args = dict(id=run, observer="watch")
        self.post("observer-retry", args, 403, token="wrong")
        self.post("observer-retry", args, 400)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        proposal = self.post("observer-retry", args)
        self.post("observer-retry", dict(args, approval="0" * 64), 400)
        self.post("observer-retry", dict(args, observer="beta", approval=proposal["id"]), 400)
        self.release_start.unlink()
        admitted = self.post("observer-retry", dict(args, approval=proposal["id"]))
        self.assertTrue(admitted["launch_pending"])
        self.assertEqual(admitted["control"]["observer_proposal"], proposal)
        self.post("observer-retry", dict(args, approval=proposal["id"]), 400)
        self.release.touch()
        self.release_start.touch()
        settled = self.wait_for(lambda: self.post("status", dict(id=run)),
                                lambda data: data["state"] == "failed" and not data["launch_pending"]
                                and len(data["jobs"]["check"]["attempts"]) == 2)
        events = self.post("trace", dict(id=run, limit=100))["events"]
        self.assertEqual([e["observer_proposal"]["id"] for e in events if "observer_proposal" in e], [proposal["id"]])
        self.assertEqual(len(settled["jobs"]["check"]["attempts"]), 2)

    def test_mcp_inventory_is_project_bound_and_requires_separate_approvals(self):
        from team_builder import mcp_check
        fixture = {"mcpServers": {"export-docs": {"type": "http", "url": "https://docs.example.org/mcp",
                                                  "headers": {"Authorization": "fixture-private-header"}}}}
        (self.project / ".mcp.json").write_text(json.dumps(fixture), encoding="utf-8")
        def selected(data):
            return next(row["inspection"] for row in data["sources"] if row["id"] == "claude-project")
        approved = dict(source="claude-project", approved=True)
        result = dict(status="reachable", tools=["read_guides"], complete=True, note="MCP tool discovery completed.")
        with mock.patch.object(mcp_check, "check_endpoint", return_value=result) as probe:
            self.assertIsNone(selected(self.post("mcp-inventory", {})))
            self.post("mcp-inspect", approved, 403, token="wrong")
            self.post("mcp-inspect", dict(approved, approved=False), 400)
            record = selected(self.post("mcp-inspect", approved))
            self.assertEqual(record["servers"][0]["name"], "export-docs")
            self.assertIsNone(record["servers"][0]["check"])
            check = dict(approved, server="export-docs", endpoint="https://docs.example.org/mcp", revision=record["revision"])
            self.post("mcp-check", dict(check, endpoint="https://other.example.org/mcp"), 409)
            self.post("mcp-check", check, 403, origin="https://another.example.invalid")
            probe.assert_not_called()
            checked = self.post("mcp-check", check)
            self.assertEqual(selected(checked)["servers"][0]["check"]["tools"], ["read_guides"])
            self.assertNotIn("fixture-private-header", json.dumps(checked))
            self.assertNotIn(check["endpoint"], json.dumps(checked))
            self.post("mcp-forget", {"source": "claude-project", "revision": record["revision"]}, 409)
            forgotten = self.post("mcp-forget", {"source": "claude-project", "revision": selected(checked)["revision"]})
            self.assertIsNone(selected(forgotten))
            probe.assert_called_once_with(check["endpoint"])

    def test_shared_guidance_http_consent_and_exact_revision(self):
        path = self.work / "guidance"
        path.mkdir()
        (path / "review.md").write_text("Review the approved change", encoding="utf-8")
        args = dict(root=str(path), name="review", kind="instruction", files=["review.md"], approved=True)
        self.post("shared-guidance-inspect", args, 403, token="wrong")
        self.post("shared-guidance-inspect", dict(args, approved=False), 400)
        preview = self.post("shared-guidance-inspect", args)
        self.assertNotIn("Review the approved change", repr(preview))
        saved = self.post("shared-guidance-register", dict(args, digest=preview["digest"]))
        composition = dict(team=[saved["ref"]], seat=[saved["ref"]], task=[], approved=True)
        self.post("shared-guidance-compose", composition, 403, token="wrong")
        self.post("shared-guidance-compose", dict(composition, approved=False), 400)
        result = self.post("shared-guidance-compose", composition)
        self.assertEqual([layer["disposition"] for layer in result["layers"]], ["supplied-once", "deduplicated"])
        self.assertNotIn("Review the approved change", repr(result))
        view = self.post("shared-guidance-view", dict(ref=saved["ref"], revision=saved["revision"], approved=True))
        self.assertEqual(view["files"][0]["text"], "Review the approved change")
        (path / "review.md").write_text("Changed", encoding="utf-8")
        self.post("shared-guidance-view", dict(ref=saved["ref"], revision=saved["revision"], approved=True), 400)

    def test_native_catalog_http_consent_and_revision(self):
        source = "claude-project-settings"
        folder = self.project / ".claude"
        folder.mkdir()
        (folder / "settings.json").write_text('{"enabledPlugins":{"utility@local":true},"apiKeyHelper":"fixture-private"}')
        def selected(data):
            return next(row for row in data["sources"] if row["id"] == source)
        self.assertIsNone(selected(self.post("native-catalog", {}))["observation"])
        request = dict(source=source, approved=True)
        self.post("native-catalog-inspect", request, 403, token="wrong")
        self.post("native-catalog-inspect", dict(request, approved=1), 400)
        row = selected(self.post("native-catalog-inspect", request))
        self.assertEqual(row["records"][0]["name"], "utility@local")
        self.assertNotIn("fixture-private", json.dumps(row))
        self.post("native-catalog-forget", dict(source=source, revision="stale"), 409)
        row = selected(self.post("native-catalog-forget", dict(source=source, revision=row["observation"]["revision"])))
        self.assertIsNone(row["observation"])

    def approve(self):
        args = self.plan_args()
        plan = self.post("plan", args)
        return self.post("approve", dict(args, digest=plan["id"]))

    def wait_for(self, request, predicate):
        stop = time.monotonic() + 12
        while time.monotonic() < stop:
            result = request()
            if predicate(result):
                return result
            time.sleep(.03)
        self.fail(f"Timed out at state {result['state']!r}")

    def test_runtime_metadata_api_and_credential_consent(self):
        from run_engine import adapters, claude, provider_keys
        request = dict(settings=dict(harness="codex", provider="native"), job_kind="harness")
        with mock.patch.object(adapters, "probe_adapter", side_effect=AssertionError("No process")), \
                mock.patch.object(provider_keys, "status", return_value=dict(stored=True, revision="private")) as saved:
            self.post("integration-runtime", request, 403, token="wrong")
            self.assertEqual(self.post("integration-runtime", request)["settings_state"], "blocked")
            self.post("integration-runtime", dict(request, approved=True), 400)
            self.post("integration-runtime", dict(settings=dict(harness=[])), 400)
            self.post("integration-credential", dict(harness="claude", approved=False), 400)
            self.post("integration-credential", dict(harness="claude", approved=True), 403, token="wrong")
            saved.assert_not_called()
            result = self.post("integration-credential", dict(harness="claude", approved=True))
            self.assertEqual(result["source"], claude.SAVED_CREDENTIAL)
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(result["account"], "not-checked")

    def test_scope_setup_and_approval_are_explicit(self):
        self.post("projects", {}, 403, origin="http://example.invalid")
        self.post("projects", {}, 403, token="wrong")
        data = self.post("projects", {})
        self.assertEqual([row["id"] for row in data["assignments"]], [self.ticket["id"]])
        self.assertEqual(data["project"]["path"], str(self.project))
        self.assertEqual(self.post("list", {})["runs"], [])
        choices = self.post("setup", {"selections": ["codex"]})
        self.assertFalse(choices["harnesses"]["codex"]["configured"])
        self.assertEqual(choices["harnesses"]["codex"]["readiness"], "unverified")
        self.post("setup-apply", {"selections": ["claude"], "digest": choices["digest"]}, 409)
        result = self.post("setup-apply", {"selections": ["codex"], "digest": choices["digest"]})
        self.assertTrue(result["harnesses"]["codex"]["configured"])
        self.assertFalse(result["harnesses"]["claude"]["configured"])

        args = self.plan_args()
        self.post("plan", dict(args, workspace=str(self.project / "not permitted")), 400)
        self.post("plan", dict(args, revision=2), 409)
        self.post("approve", dict(args, digest="f" * 64), 409)
        self.assertFalse((self.project / RUNS / "execution.sqlite3").exists())
        run = self.approve()
        self.assertEqual(run["state"], "approved")
        listed = self.post("list", {"assignment": self.ticket["id"]})["runs"][0]
        self.assertEqual(listed["id"], run["id"])
        self.assertGreater(listed["task_counts"]["pending"], 0)
        self.post("status", {"id": "f" * 64}, 404)

    def test_saved_plan_draft_is_scoped_and_preserves_approved_plans(self):
        assignment = self.ticket["id"]
        initial = {"assignment": assignment, "revision": 1}
        allow = dict(initial, draft_revision=0, spec=self.spec)
        self.post("plan-draft-save", allow, 403, origin="http://example.invalid")
        self.assertIsNone(self.post("plan-draft", {"assignment": assignment})["draft"])
        self.post("plan", initial, 404)
        saved = self.post("plan-draft-save", allow)
        self.assertEqual(saved, dict(revision=1, assignment_revision=1, spec=self.spec))
        self.assertEqual(self.post("plan-draft", {"assignment": assignment})["draft"], saved)
        other = perform(self.project, "create", dict(title="Separate assignment"))
        self.assertIsNone(self.post("plan-draft", {"assignment": other["id"]})["draft"])

        saved_args = dict(initial, draft_revision=1)
        original = self.post("plan", saved_args)
        self.assertEqual(original["id"], self.post("plan", dict(initial, spec=self.spec))["id"])
        self.post("approve", dict(saved_args, digest=original["id"]))
        new_spec = dict(self.spec, jobs=[dict(self.job, instruction="Review a new instruction")])
        requests = (
            dict(saved_args, spec=new_spec),
            dict(saved_args, spec=dict(self.spec, jobs=[dict(self.job, instruction="Concurrent update")])),
        )

        def save_again(document):
            return self.post("plan-draft-save", document, (200, 409))

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(save_again, requests))
        self.assertEqual(sum("revision" in item for item in results), 1)
        self.assertIn("The plan draft changed", next(item["error"] for item in results if "error" in item))
        winner = next(item for item in results if "revision" in item)
        self.assertEqual(winner["revision"], 2)
        self.post("plan", saved_args, 409)
        self.post("approve", dict(saved_args, digest=original["id"]), 409)
        approved = self.post("status", {"id": original["id"]})
        self.assertEqual(approved["plan"]["jobs"][0]["instruction"], self.job["instruction"])
        self.assertEqual(perform(self.project, "get", {"id": assignment}), self.ticket)

        updated = perform(self.project, "update", dict(self.ticket, title="Updated export"))
        self.post("plan", dict(initial, revision=updated["revision"]), 409)
        self.post("plan-draft-save", dict(initial, draft_revision=2, spec=winner["spec"]), 409)
        saved = self.post("plan-draft-save", dict(initial, revision=updated["revision"], draft_revision=2,
                                                 spec=winner["spec"]))
        self.assertEqual((saved["assignment_revision"], saved["revision"]), (2, 3))
        revised = self.post("plan", dict(initial, revision=2, draft_revision=3))
        self.assertNotEqual(revised["id"], original["id"])
        self.assertEqual(revised["plan"]["assignment"]["title"], "Updated export")

    def test_guided_profile_components_use_existing_scoped_http_contracts(self):
        def component(kind, definition):
            return self.post("profile-put", {"definition": {"kind": kind, "definition": definition}})["id"]
        definition = {"kind": "role", "definition": {"base_role": "coordinator", "instructions": "Coordinate the approved work."}}
        self.post("profile-put", {"definition": definition}, 403, origin="http://example.invalid")
        role = component("role", definition["definition"])
        agent = component("agent", {"role": role, "settings": {}})
        team = component("team", {"slots": 1, "nodes": [{"id": "lead", "parent": None,
                                                        "agent": agent, "name": "", "name_mode": "id"}]})
        workflow = component("workflow", {"participation": "exact", "max_attempts_per_job": 2})
        version = component("profile", {"team": team, "workflow": workflow})
        self.assertEqual(self.post("profile-version", {"version_id": version})["definition"],
                         {"team": team, "workflow": workflow})
        self.post("profile-default", {"version_id": version})
        self.assertEqual(self.post("profile-versions", {})["default"], version)
        restored = self.post("profile-restore", {"name": "Guided composed team", "version_id": version})
        self.assertEqual(restored["work_contract_defaults"]["max_attempts_per_job"], 2)
        ticket = perform(self.project, "create", {"title": "Composed", "profile": restored["name"]})
        self.assertEqual(ticket["team"]["nodes"][0]["id"], "lead")
        self.assertEqual(ticket["team"]["nodes"][0]["tools"], [])
        self.assertEqual(ticket["team"]["nodes"][0]["scope"], "")
        self.post("profile-default", {"version_id": None})
        self.post("profile-retire", {"version_id": version})
        self.assertEqual(self.post("profile-version", {"version_id": version})["id"], version)
        self.post("profile-restore", {"name": "Retired", "version_id": version}, 400)

    def test_guided_check_draft_requires_fresh_preview_and_explicit_start(self):
        # Exact no-paid starter shape from journey.js, with committed fixture inputs.
        where = dict(assignment=self.ticket["id"], revision=self.ticket["revision"])
        starter = dict(jobs=[dict(self.job, id="check-1", instruction=self.ticket["title"])])
        saved = self.post("plan-draft-save", dict(where, draft_revision=0, spec=starter))
        link = dict(where, draft_revision=saved["revision"])
        first = self.post("plan", link)
        self.assertEqual(self.post("list", {})["runs"], [])
        changed = dict(jobs=[dict(starter["jobs"][0], instruction="Check again")])
        revised = self.post("plan-draft-save", dict(link, spec=changed))
        self.post("plan", link, 409)
        self.post("approve", dict(link, digest=first["id"]), 409)
        current = dict(where, draft_revision=revised["revision"])
        plan = self.post("plan", current)
        self.assertNotEqual(first["id"], plan["id"])
        approved = self.post("approve", dict(current, digest=plan["id"]))
        self.assertEqual(approved["state"], "approved")
        self.assertEqual(approved["jobs"]["check-1"]["attempts"], [])
        self.release.touch()
        self.post("control", dict(id=approved["id"], action="start", revision=approved["revision"]))
        done = self.wait_for(lambda: self.post("status", {"id": approved["id"]}),
                             lambda data: data["state"] == "completed")
        self.assertEqual(done["jobs"]["check-1"]["state"], "passed")
        self.assertEqual(len(done["jobs"]["check-1"]["attempts"]), 1)
        self.assertEqual(done["plan"]["jobs"][0]["instruction"], "Check again")

    def test_plan_preview_keeps_complete_redacted_instructions(self):
        draft = perform(self.project, "create", dict(title="Verify before export", profile="Delivery"))
        owner = next(seat for seat in draft["team"]["nodes"] if seat["id"] == "worker-2")
        owner["tools"] = [CSV_ROWS]
        labels = {"instructions": "Keep all role constraints", "note": "Keep the full seat note",
                  "scope": "Keep the narrow assignment scope", "job": "Keep the last job constraint"}
        for key, label in labels.items():
            # More than the compact inspection limit, including multibyte text.
            text = "🚦" * 340 + "\nAuthorization: Bearer fixture-value\n" + label
            if key == "job":
                job = dict(self.job, seat=owner["id"], instruction=text)
            else:
                owner[key] = text
        draft = perform(self.project, "update", draft)
        result = self.post("plan", dict(assignment=draft["id"], revision=draft["revision"], spec={"jobs": [job]}))
        plan = result["plan"]
        shown = next(seat for seat in plan["assignment"]["seats"] if seat["id"] == owner["id"])
        shown["job"] = plan["jobs"][0]["instruction"]
        for key, label in labels.items():
            with self.subTest(field=key):
                self.assertEqual(shown[key], "🚦" * 340 + "\n[redacted]\n" + label)

    def test_detached_start_survives_http_shutdown_and_stale_control(self):
        args = self.plan_args()
        args["spec"] = dict(jobs=[self.job, dict(self.job, id="queued", needs=["check"])])
        plan = self.post("plan", args)
        run = self.post("approve", dict(args, digest=plan["id"]))
        run_id = run["id"]
        starting = dict(id=run_id, action="start", revision=run["revision"])
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda data: self.post("control", data), [starting, starting]))
        self.assertEqual(first["control"]["event"], second["control"]["event"])
        self.assertEqual(first["control"]["outcome"], "accepted")
        active = self.wait_for(lambda: self.post("status", {"id": run_id}),
                               lambda data: data["jobs"]["check"]["state"] == "running")
        self.assertEqual(active["jobs"]["queued"]["queue"], dict(reason="dependencies", waiting_for=["check"]))
        self.assertEqual(active["capacity"]["run"]["active"], 1)
        self.assertEqual(active["jobs"]["check"]["attempts"][0]["usage"], dict(tokens=None, cost=None))
        self.assertIsInstance(active["jobs"]["check"]["attempts"][0]["elapsed_ms"], int)
        with mock.patch.object(journal, "timestamp", return_value="2099-01-01T00:00:00.000+00:00"):
            at_start = journal.status(self.project, run_id)["jobs"]["check"]["attempts"][0]["elapsed_ms"]
        with mock.patch.object(journal, "timestamp", return_value="2099-01-01T00:00:01.000+00:00"):
            later = journal.status(self.project, run_id)["jobs"]["check"]["attempts"][0]["elapsed_ms"]
        self.assertEqual(later - at_start, 1000)
        stale = self.post("control", dict(starting, action="cancel"))
        self.assertEqual(stale["control"]["outcome"], "rejected")
        self.stop_server()
        self.release.touch()
        done = self.wait_for(lambda: journal.status(self.project, run_id), lambda data: data["state"] == "completed")
        self.assertEqual(sum(event["kind"] == "run-started" for event in done["events"]), 1)
        self.assertEqual(len(done["jobs"]["check"]["attempts"]), 1)
        self.assertEqual(len(done["jobs"]["queued"]["attempts"]), 1)

    def test_active_control_accepts_attempt_activity_only_in_the_observed_admission(self):
        args = self.plan_args()
        plan = self.post("plan", args)
        approved = self.post("approve", dict(args, digest=plan["id"]))
        run = approved["id"]
        request = dict(id=run, revision=approved["revision"], action="start")
        self.post("control", dict(request, allow_attempt_progress=True), 400)
        self.post("control", request)
        active = self.wait_for(lambda: self.post("status", {"id": run}),
                               lambda status: status["jobs"]["check"]["state"] == "running")
        started = next(e["id"] for e in active["events"] if e["kind"] == "run-started")
        self.assertNotEqual(started, active["revision"])
        pause = dict(id=run, action="pause", revision=started)
        self.assertEqual(self.post("control", pause)["control"]["outcome"], "rejected")
        self.assertEqual(self.post("control", dict(pause, revision=approved["revision"],
                                                   allow_attempt_progress=True))["control"]["outcome"], "rejected")
        pause["allow_attempt_progress"] = True
        accepted = self.post("control", pause)["control"]
        self.assertEqual(accepted["outcome"], "accepted")
        self.assertEqual(self.post("control", pause)["control"], accepted)
        self.assertEqual(self.post("control", dict(pause, action="cancel"))["control"]["outcome"], "rejected")
        self.release.touch()
        self.wait_for(lambda: self.post("status", {"id": run}), lambda status: status["state"] == "paused")

    def test_preview_distinguishes_frozen_review_jobs_criteria_and_candidates(self):
        draft = perform(self.project, "create", dict(title="Review the export", criteria="Inspect the committed data",
                                                     profile="Delivery"))
        for seat in draft["team"]["nodes"]:
            if seat["id"] in ("coordinator-1", "reviewer-4"):
                seat["tools"] = [CSV_ROWS]
        draft = perform(self.project, "update", draft)
        jobs = [dict(self.job, id="author", seat="coordinator-1"), dict(self.job, id="reviewed", seat="reviewer-4")]
        owner_criteria = dict(id="rows", requested="Observe the export rows", evidence=["author"])
        review_criteria = dict(id="rows", requested="Observe the review rows\nAuthorization: Bearer test-review-key",
                               evidence=["reviewed"])
        common_args = dict(assignment=draft["id"], revision=draft["revision"])
        owner_args = dict(common_args, spec=dict(jobs=jobs, review=dict(
            authors=["author"], criteria=[owner_criteria], candidates=["members.csv"])))
        review_args = dict(common_args, spec=dict(jobs=jobs, review=dict(
            authors=["author"], reviewer="reviewer-4", criteria=[review_criteria], candidates=["report.txt"])))
        first, second = self.post("plan", owner_args), self.post("plan", review_args)
        self.assertNotEqual(first["id"], second["id"])
        owner_view, review_view = (result["plan"]["review_checkpoint"] for result in (first, second))
        self.assertIsNone(owner_view["reviewer"])
        self.assertEqual(review_view["reviewer"], "reviewer-4")
        self.assertEqual(review_view["authors"], [dict(job="author", seat="coordinator-1")])
        self.assertEqual(owner_view["criteria"][0]["evidence"], ["author"])
        self.assertEqual(review_view["criteria"][0]["evidence"], ["reviewed"])
        self.assertEqual(review_view["observations"]["reviewed"]["seat"], "reviewer-4")
        self.assertEqual(review_view["observations"]["reviewed"]["tool"], CSV_ROWS)
        self.assertTrue(review_view["criteria"][0]["requested_redacted"])
        self.assertIn("Observe the review rows", review_view["criteria"][0]["requested"])
        self.assertEqual(owner_view["candidates"][0]["path"], "members.csv")
        entry = review_view["candidates"][0]
        self.assertEqual(entry["path"], "report.txt")
        self.assertEqual(entry["sha256"], hashlib.sha256((self.project / "report.txt").read_bytes()).hexdigest())
        for secret in ("test-review-key", "test-value-01", "test-value-02"):
            self.assertNotIn(secret, json.dumps([first, second]))
        self.post("approve", dict(review_args, digest=first["id"]), 409)

    def test_replay_and_exact_redacted_evidence_can_be_reviewed(self):
        run = self.approve()
        run_id = run["id"]
        self.release.touch()
        self.post("control", dict(id=run_id, action="start", revision=run["revision"]))
        done = self.wait_for(lambda: self.post("status", {"id": run_id}), lambda data: data["state"] == "completed")
        cursor, replay = 0, []
        while True:
            page = self.post("status", {"id": run_id, "after": cursor, "limit": 2})
            replay.extend(page["events"])
            cursor = page["cursor"]
            if not page["has_more"]:
                break
        self.assertEqual(replay, done["events"])
        self.assertEqual(self.post("status", {"id": run_id, "limit": 500})["events"], replay)
        self.post("status", {"id": run_id, "limit": 501}, 400)
        empty = self.post("status", {"id": run_id, "after": cursor})
        self.assertEqual((empty["events"], empty["cursor"]), ([], cursor))
        self.assertNotIn("pid", next(event["details"] for event in replay if event["kind"] == "run-started"))
        attempt = done["jobs"]["check"]["attempts"][0]
        link = attempt["evidence"][0]
        receipt = self.post("evidence", dict(id=run_id, kind="receipt", attempt=attempt["id"], sha256=link["sha256"]))
        self.assertEqual(receipt["event"], link["event"])
        self.assertEqual(receipt["receipt"]["attempt"], attempt["id"])
        self.assertIn("m01", receipt["preview"]["text"])
        self.assertNotIn("test-value-01", receipt["preview"]["text"])
        self.post("evidence", dict(id=run_id, kind="receipt", attempt=attempt["id"], sha256="0" * 64), 404)

        report = self.post("review", {"id": run_id})
        self.assertEqual(report["handoff"]["criteria"][0]["state"], "passed")
        self.assertIsNone(report["verdict"])
        entry = report["handoff"]["candidates"][0]
        proved = self.post("evidence", dict(id=run_id, kind="committed", path=entry["path"], sha256=entry["sha256"]))
        self.assertTrue(proved["preview"]["truncated"])
        self.assertTrue(proved["preview"]["redacted"])
        self.assertIn("Recorded result", proved["preview"]["text"])
        for secret in ("test-value-02", "test-value-03", "A Local User"):
            self.assertNotIn(secret, proved["preview"]["text"])
        self.post("evidence", dict(id=run_id, kind="committed", path="../report.txt", sha256=entry["sha256"]), 404)
        args = dict(id=run_id, handoff=report["handoff_id"], verdict="approved", by="Quinn", note="Evidence checked")
        self.post("verdict", dict(args, handoff="0" * 64), 400)
        self.assertEqual(self.post("verdict", args)["verdict"]["verdict"], "approved")

    def test_failed_worker_start_is_recorded_before_retry(self):
        run = self.approve()
        self.release_start.unlink()
        starting = dict(id=run["id"], action="start", revision=run["revision"])
        reply = self.post("control", starting)
        self.assertEqual(reply["control"]["outcome"], "accepted")
        self.assertTrue(reply["launch_pending"])
        self.git("commit", "--allow-empty", "-qm", "Changed HEAD after control")
        self.release_start.touch()
        failed = self.wait_for(lambda: self.post("status", {"id": run["id"]}),
                               lambda data: any(event["kind"] == "run-launch-failed" for event in data["events"]))
        self.assertEqual(failed["state"], "approved")
        self.assertFalse(failed["launch_pending"])
        self.assertIn("HEAD changed", failed["reason"])
        self.assertEqual(failed["jobs"]["check"]["attempts"], [])
        already_stale = self.post("control", dict(starting, revision=failed["revision"]))
        self.assertEqual(already_stale["control"]["outcome"], "rejected")
        self.assertIn("HEAD changed", already_stale["control"]["reason"])

    def test_retry_waits_to_requeue_and_keeps_the_review_available_after_stale_admission(self):
        run = self.approve()["id"]
        complete = scheduler.execute(self.project, run)
        report = self.post("review", {"id": run})
        reviewed = self.post("verdict", dict(id=run, handoff=report["handoff_id"], verdict="changes-requested",
                                             by="Quinn", note="Recheck the identities.", jobs=["check"]))
        current = self.post("status", {"id": run})
        retry = dict(id=run, action="retry", revision=current["revision"], job="check")
        original = recovery.retry_plan

        def require_project_reservation(*args, **kwargs):
            with closing(sqlite3.connect(self.project / RUNS.parent / "builder.sqlite3", timeout=0)) as competing:
                with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                    competing.execute("BEGIN IMMEDIATE")
            return original(*args, **kwargs)

        self.release_start.unlink()
        with mock.patch.object(recovery, "retry_plan", side_effect=require_project_reservation):
            reply = self.post("control", retry)
        self.assertEqual(reply["control"]["outcome"], "accepted")
        self.assertTrue(reply["launch_pending"])
        self.assertEqual(reply["state"], "completed")
        self.assertEqual(reply["jobs"], current["jobs"])
        self.assertEqual(self.post("review", {"id": run}), reviewed)

        perform(self.project, "update", dict(self.ticket, title="Update the reviewed assignment"))
        self.release_start.touch()
        failed = self.wait_for(lambda: self.post("status", {"id": run}), lambda data: not data["launch_pending"])
        self.assertEqual(failed["state"], "completed")
        self.assertEqual(failed["jobs"], current["jobs"])
        self.assertIn("assignment changed", failed["reason"])
        self.assertEqual(sum(event["kind"] == "run-launch-failed" for event in failed["events"]), 1)
        self.assertEqual([event["id"] for event in failed["events"] if event["kind"] == "run-started"],
                         [event["id"] for event in complete["events"] if event["kind"] == "run-started"])
        self.assertEqual(self.post("control", retry)["control"], reply["control"])
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(recovery.retry_counts(db, run)["check"], 0)
        stale = self.post("review", {"id": run})
        self.assertIn("stale assignment revision", stale["handoff"]["issues"])
        amended = self.post("amendment-preview", dict(id=run, handoff=stale["handoff_id"], spec=self.spec))
        self.assertEqual(amended["previous_verdict"], "changes-requested")
        self.assertTrue(any(finding["note"] == "Recheck the identities." for finding in amended["findings"]))

    def test_pending_retry_rejects_competing_launch_verdict_and_amendment(self):
        self.job["input"]["expected"] = ["m01"]
        run = self.approve()["id"]
        failed = scheduler.execute(self.project, run)
        self.assertEqual(failed["state"], "failed")
        report = self.post("review", {"id": run})
        self.release_start.unlink()
        retry = dict(id=run, action="retry", revision=failed["revision"], job="check")
        queued = self.post("control", retry)
        self.assertTrue(queued["launch_pending"])
        task = tasks.get_task(self.project, failed["task"]["approval"]["id"])
        self.assertEqual(task["blocker"], journal.PENDING_DISPATCH)
        self.assertEqual(self.post("review", {"id": run}), report)

        competing = self.post("control", dict(retry, revision=queued["revision"]))
        self.assertEqual(competing["control"]["outcome"], "rejected")
        self.assertIn("launch is pending", competing["control"]["reason"])
        self.assertEqual(self.post("control", retry)["control"], queued["control"])
        decision = dict(id=run, handoff=report["handoff_id"], verdict="changes-requested",
                        by="Quinn", note="Check the expected row count.")
        self.assertIn("launch is pending", self.post("verdict", decision, 409)["error"])
        self.job["instruction"] = "Recheck the exact count after reviewing the criterion"
        amendment = dict(id=run, handoff=report["handoff_id"], spec=self.spec)
        preview = self.post("amendment-preview", amendment)
        result = self.post("amendment-apply", dict(amendment, digest=preview["digest"]), 409)
        self.assertIn("launch is pending", result["error"])

        self.release.touch()
        self.release_start.touch()
        retried = self.wait_for(lambda: self.post("status", {"id": run}),
                                lambda data: data["state"] == "failed" and len(data["jobs"]["check"]["attempts"]) == 2)
        self.assertFalse(retried["launch_pending"])
        self.assertNotEqual(self.post("review", {"id": run})["handoff_id"], report["handoff_id"])
        self.assertEqual(sum(event["kind"] == "run-started" for event in retried["events"]), 2)
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(recovery.retry_counts(db, run)["check"], 1)

    def test_candidate_artifact_preview_requires_unchanged_attempt_bytes(self):
        assignment = perform(self.project, "create", {"title": "Inspect candidate", "profile": "Delivery"})
        args = dict(assignment=assignment["id"], revision=assignment["revision"], spec=dict(jobs=[
            dict(id="report", seat="worker-2", kind="harness", instruction="Create a report", paths=["report.txt"])]))
        plan = self.post("plan", args)
        run = self.post("approve", dict(args, digest=plan["id"]))
        produced = []
        body = b"The exact fixture has two identities.\nBearer dummy-value-for-test"

        def adapter_fixture(project, workspace, run_id, frozen, job, attempt, deps, cancel, admission, *, communications):
            path = scheduler.attempt_path(project, run_id, attempt, create=True) / "candidate.txt"
            path.write_bytes(body)
            produced.append(path)
            return "passed", dict(candidate=dict(sha256=hashlib.sha256(body).hexdigest(), bytes=len(body),
                                                  path=path.relative_to(project).as_posix())), None

        with mock.patch.object(planner, "readiness", return_value={"report": {"ready": True}}), \
                mock.patch.object(scheduler, "do_harness", side_effect=adapter_fixture):
            scheduler.execute(self.project, run["id"])
        attempt = self.post("status", {"id": run["id"]})["jobs"]["report"]["attempts"][0]
        link = attempt["evidence"][0]
        lookup = dict(id=run["id"], kind="candidate", attempt=attempt["id"], sha256=link["sha256"])
        output = self.post("evidence", lookup)
        self.assertIn("The exact fixture has two identities.", output["preview"]["text"])
        self.assertNotIn("dummy-value-for-test", output["preview"]["text"])
        produced[0].write_bytes(body.replace(b"exact", b"other"))
        self.post("evidence", lookup, 400)


if __name__ == "__main__":
    unittest.main()
