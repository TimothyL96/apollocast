import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import adapters, edits, journal, native_mcp, planner, process, registration, review, scheduler, task_inbox, tasks
from team_builder import runs
from team_builder.store import Conflict, perform
from tests.codex_fixture import mock_cli, observed_profile
from tool_catalog.checks import CSV_ROWS, SCOPE, digest
from tool_catalog.mcp import VERSION, wire_name


def rpc(method, *, key=None, **params):
    result = dict(jsonrpc="2.0", method=method, params=params)
    if key is not None:
        result["id"] = key
    return result


def wire(root, calls):
    messages = [rpc("initialize", key=1, protocolVersion=VERSION, capabilities={}, clientInfo={}),
                rpc("notifications/initialized"), rpc("tools/list", key=2)]
    messages.extend(rpc("tools/call", key=index, name=tool, arguments=args)
                    for index, (tool, args) in enumerate(calls, start=3))
    child = subprocess.run([sys.executable, "-I", "-B", str(adapters.MCP_ENTRY), str(root)],
                           input="".join(json.dumps(message) + "\n" for message in messages),
                           capture_output=True, text=True, check=True, timeout=10)
    replies = [json.loads(line) for line in child.stdout.splitlines()]
    return replies[1]["result"]["tools"], replies[2:]


class NativeMcpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="apollo-native-mcp-test-")
        self.addCleanup(directory.cleanup)
        workspace = Path(directory.name).resolve()
        self.executable = mock_cli(self, workspace)
        registry = mock.patch.object(registration, "account_state_dir", return_value=workspace / "registry")
        registry.start()
        self.addCleanup(registry.stop)
        self.project = workspace / "reservations"
        self.project.mkdir()
        subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), "prepare", "--project", str(self.project),
                        "--select", "workspace", "--apply"], check=True, stdout=subprocess.DEVNULL)
        self.git("init", "-q", "--template=")
        (self.project / "brief.txt").write_text("Verify Friday's bookings.", encoding="utf-8")
        (self.project / "reservations.csv").write_bytes(b"id,room\nb-104,Elm\nb-105,Ash\n")
        (self.project / "unapproved.csv").write_bytes(b"id,room\ncanary,Unapproved\n")
        self.git("add", "brief.txt", "reservations.csv", "unapproved.csv")
        self.git("commit", "-qm", "Approve synthetic booking data")
        self.commit = self.git("rev-parse", "HEAD")
        ticket = perform(self.project, "create", dict(title="Verify bookings", profile="Custom",
                                                      criteria="Both booking IDs appear once."))
        seat = ticket["team"]["nodes"][0]
        seat.update(settings=dict(harness="codex"), tools=[CSV_ROWS, SCOPE])
        self.ticket = perform(self.project, "update", ticket)
        self.seat = self.ticket["team"]["nodes"][0]
        self.args = dict(commit=self.commit, path="reservations.csv", column="id", expected=["b-104", "b-105"])
        self.job = dict(id="check-bookings", seat=self.seat["id"], kind="harness", paths=["brief.txt"],
                        instruction="Report the native check", mcp=dict(tool=CSV_ROWS, input=self.args))
        self.spec = dict(jobs=[self.job], review=dict(authors=[self.job["id"]], criteria=[dict(
            id="bookings", requested="Check the approved booking IDs", evidence=[self.job["id"]])]))

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        "-c", "core.autocrlf=false", *args], cwd=self.project, env=env,
                                       text=True, timeout=10).strip()

    def plan(self):
        return planner.make_plan(self.project, self.ticket["id"], self.spec)

    def test_before_work_answer_blocks_native_grant(self):
        owner = tasks.create(self.project, title="Explain before running the native check", agent=self.seat["id"],
                             role_version=tasks.assigned_role(self.project, self.ticket["id"], self.seat["id"]))
        text = "Explain the fixture decision first."
        task_inbox.send(self.project, owner["id"], conversation=owner["conversation"], client_request="answer-first",
                        mode="steer", text=text, clauses=[
                            dict(start=0, end=len(text), kind="answer", before_work=True)])
        with self.assertRaisesRegex(Conflict, "outstanding answer marked before work"):
            planner.make_plan(self.project, self.ticket["id"], self.spec, task=owner["id"])
        report = {key: value for key, value in self.job.items() if key != "mcp"}
        allowed = planner.make_plan(self.project, self.ticket["id"], dict(jobs=[report]), task=owner["id"])
        self.assertEqual(allowed["task_inputs"]["messages"][0]["text"], text)

    def test_explicit_opt_in_and_frozen_input(self):
        plan = self.plan()
        grant = plan["jobs"][0]["mcp"]
        self.assertEqual(grant["observed_file"]["path"], "reservations.csv")
        self.assertEqual(grant["input_sha256"], digest(self.args))
        self.assertEqual([file["path"] for file in plan["jobs"][0]["files"]], ["brief.txt"])
        self.job["mcp"] = dict(tool=SCOPE, input=self.args)
        with self.assertRaisesRegex(ValueError, "Native MCP supports"):
            self.plan()
        self.job["mcp"] = dict(tool=CSV_ROWS, input=dict(self.args, commit="0" * 40))
        with self.assertRaisesRegex(ValueError, "must match this plan"):
            self.plan()
        del self.job["mcp"]
        with mock.patch.object(adapters, "probe_adapter", return_value=self.ready_route()):
            self.assertFalse(planner.readiness(self.plan(), self.project)[self.job["id"]]["ready"])
        self.job["mcp"] = dict(tool=CSV_ROWS, input=self.args)
        self.seat["tools"] = []
        self.ticket = perform(self.project, "update", self.ticket)
        with self.assertRaisesRegex(ValueError, "does not grant"):
            self.plan()

    def test_wire_exposes_one_tool_and_refuses_off_scope_repeat_and_unlisted_tool(self):
        plan = self.plan()
        run, attempt = digest(plan), "a-fixture"
        root = self.project / "attempt"
        root.mkdir()
        exact = wire_name(CSV_ROWS)
        with native_mcp.staged(self.project, plan, run, plan["jobs"][0], attempt, self.seat, root) as options:
            grant_root = options["mcp_root"]
            tools, replies = wire(grant_root, [(wire_name(SCOPE), {}), (exact, dict(self.args, path="unapproved.csv")),
                                              (exact, self.args), (exact, self.args)])
        self.assertEqual([tool["name"] for tool in tools], [exact])
        self.assertEqual(replies[0]["error"]["code"], -32602)
        self.assertEqual(replies[1]["result"]["structuredContent"], {"denied": "inputs-outside-grant"})
        self.assertEqual(replies[3]["result"]["structuredContent"], {"denied": "grant-already-used"})
        receipt = replies[2]["result"]["structuredContent"]
        self.assertEqual(receipt["outputs"]["observed"], self.args["expected"])
        self.assertEqual(receipt["attempt"], attempt)
        self.assertEqual(receipt["plan_revision"], run)
        self.assertEqual([path.name for path in grant_root.iterdir()], [native_mcp.AUDIT_FILE])

    def ready_route(self):
        observation = observed_profile(self.executable)
        return {**adapters._readiness("codex", str(self.executable), adapters.CODEX_VERSION,
                                     local_login=adapters.CODEX_PROVIDER), **observation}

    def test_matching_telemetry_cannot_validate_a_retry_before_use(self):
        plan = self.plan()
        root = self.project / "attempt"
        (root / "mcp").mkdir(parents=True)
        audit = root / "mcp" / native_mcp.AUDIT_FILE
        observed = native_mcp.Observations(self.project, plan, digest(plan), plan["jobs"][0], "a-fixture")
        retry = dict(denied="grant-already-used")
        receipt = dict(receipt=observed.receipt["id"])

        def verify(events):
            audit.write_text("".join(json.dumps(item) + "\n" for item in events), encoding="ascii")
            calls = [dict(event, id=f"item_{index}") for index, event in enumerate(events)]
            return native_mcp.verified_evidence(root, observed, {"calls": calls})

        with self.assertRaisesRegex(ValueError, "precedes"):
            verify([retry, receipt])
        self.assertEqual(verify([receipt, retry])[1]["denials"], ["grant-already-used"])

    def test_cleanup_failure_keeps_the_unconfirmed_process_lease(self):
        plan = self.plan()
        run = digest(plan)
        journal.save_approval(self.project, plan, run)

        def lost(invocation, *, started, **_):
            self.assertTrue(started())
            raise process.ContainmentLost("Simulate an unconfirmed contained child")

        unlink = Path.unlink

        def held(path, **opts):
            if path.name == native_mcp.GRANT_FILE:
                raise PermissionError("Simulate a grant file held open")
            return unlink(path, **opts)

        with mock.patch.object(adapters, "probe_adapter", return_value=self.ready_route()), \
                mock.patch.object(process, "available", return_value=True), \
                mock.patch.object(process, "execute", side_effect=lost), mock.patch.object(Path, "unlink", held):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "interrupted")
        attempt = status["jobs"][self.job["id"]]["attempts"][0]
        self.assertEqual(attempt["state"], "lease-unconfirmed")
        root = scheduler.attempt_path(self.project, run, attempt["id"]) / "mcp"
        self.assertTrue((root / native_mcp.GRANT_FILE).is_file())
        self.assertFalse((root / native_mcp.SOURCE_FILE).exists())

    def test_scheduler_joins_native_evidence_before_handoff_and_exports_mixed_review(self):
        editor = dict(self.seat, id="worker-edit", role="worker", parent=self.seat["id"], tools=[])
        self.ticket["team"]["nodes"].append(editor)
        self.seat["context"] = dict(version=1, mode="standard", inputs=["native_tool"])
        self.ticket = perform(self.project, "update", self.ticket)
        self.spec["jobs"].extend([
            dict(id="edit-brief", seat=editor["id"], kind="edit", paths=["brief.txt"], write_paths=["brief.txt"],
                 instruction="Clarify the verification instruction", needs=[self.job["id"]]),
            dict(id="summarize", seat=editor["id"], kind="harness", paths=["brief.txt"],
                 instruction="Summarize the agenda", needs=["edit-brief"]),
        ])
        self.spec["review"]["criteria"].append(dict(id="agenda", requested="Summarize the agenda", evidence=["summarize"]))
        plan = self.plan()
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        # Check that Git working tree contents cannot leak into the frozen CSV grant.
        (self.project / "reservations.csv").write_text("id,room\ncanary,Uncommitted\n", encoding="utf-8")

        canary = "synthetic-native-trace-secret"
        legacy_trace = b""

        def vendor(invocation, *, output, stdout, started, **_):
            nonlocal legacy_trace
            self.assertTrue(started())
            self.assertEqual(list(invocation.cwd.iterdir()), [])
            if output.name == edits.PROPOSAL:
                output.write_text(json.dumps(dict(changes=[dict(path="brief.txt", content="Confirm bookings.\n")])),
                                  encoding="utf-8")
                return "passed", None
            mcp_root = output.parent / "mcp"
            if not mcp_root.exists():
                output.write_text("Narrative-only agenda summary.", encoding="utf-8")
                return "passed", None
            self.assertNotIn(self.project, invocation.cwd.parents)
            self.assertIn("unified_exec", invocation.argv)
            self.assertNotIn("Verify Friday's bookings.", invocation.stdin)
            self.assertFalse((output.parent / "inputs").exists())
            self.assertIn('features.code_mode={enabled=false,direct_only_tool_namespaces=["mcp__apollo_cast"]}',
                          invocation.argv)
            self.assertIn("code_mode_host", invocation.argv)
            self.assertIn("shell_tool", invocation.argv)
            changed = dict(self.args, expected=[canary])
            exact = wire_name(CSV_ROWS)
            calls = [(exact, changed), (exact, self.args)]
            _, replies = wire(mcp_root, calls)
            events = []
            for index, ((tool, args), reply) in enumerate(zip(calls, replies)):
                result = reply["result"]
                events.append(dict(type="item.completed", item=dict(id=f"item_{index}", type="mcp_tool_call",
                    server=adapters.MCP_SERVER, tool=tool, arguments=args, error=None,
                    status="failed" if result["isError"] else "completed", result=dict(
                        content=[dict(type="text", text=canary)], structured_content=result["structuredContent"]))))
            legacy_trace = "".join(json.dumps(item) + "\n" for item in events).encode("utf-8")
            stdout(legacy_trace)
            output.write_text("Both bookings present. Draft criterion denied.", encoding="utf-8")
            return "passed", None

        with mock.patch.object(adapters, "probe_adapter", return_value=self.ready_route()), \
                mock.patch.object(process, "available", return_value=True), \
                mock.patch.object(process, "execute", side_effect=vendor):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed")
        attempt = status["jobs"][self.job["id"]]["attempts"][0]
        observed = attempt["result"]["receipt"]
        root = scheduler.attempt_path(self.project, run, attempt["id"])
        self.assertFalse((root / "telemetry.jsonl").exists())
        self.assertNotIn(canary, json.dumps(status))
        self.assertEqual(attempt["result"]["mcp"]["calls"],
                         [{"id": "item_0", "denied": "inputs-outside-grant"}, {"id": "item_1", "receipt": observed["id"]}])
        [inventory] = [event["details"]["tool_calls"] for event in status["events"]
                       if event["attempt"] == attempt["id"] and event["details"].get("stage") == "tool-observations"]
        self.assertEqual(inventory, dict(coverage="partial", calls=[
            dict(kind="native-mcp", state="rejected"),
            dict(kind="native-mcp", state="permitted", receipt=observed["id"]),
        ]))
        prepared = next(event for event in status["events"]
                        if event["kind"] == "dependency-handoff" and event["job"] == "summarize")
        dispatched = next(event for event in status["events"]
                          if event["kind"] == "attempt-dispatched" and event["job"] == "summarize")
        self.assertNotIn("communications", prepared["details"])
        self.assertLess(prepared["cursor"], dispatched["cursor"])
        [communication] = dispatched["details"]["communications"]
        self.assertEqual(communication["kind"], "patch-receipt")
        self.assertGreater(communication["bytes"], 0)
        self.assertNotIn("content", communication)
        with tempfile.TemporaryDirectory(dir=self.project) as location:
            legacy = Path(location).resolve()
            (legacy / "mcp").mkdir()
            audit = (root / "mcp" / native_mcp.AUDIT_FILE).read_bytes()
            (legacy / "mcp" / native_mcp.AUDIT_FILE).write_bytes(audit)
            legacy_trace = legacy_trace.replace(b'"item_0"', b'"item_01"').replace(b'"item_1"', b'"call_1"')
            (legacy / "telemetry.jsonl").write_bytes(legacy_trace)
            old = {"telemetry_sha256": hashlib.sha256(legacy_trace).hexdigest()}
            old_receipt, old_proof = native_mcp.inspect(self.project, legacy, plan, run, plan["jobs"][0], attempt["id"], old)
            self.assertEqual(old_receipt, observed)
            self.assertEqual(old_proof, {**old, "call": "call_1", "denials": ["inputs-outside-grant"],
                                         "audit_sha256": hashlib.sha256(audit).hexdigest()})
            historical = dict(jobs={"check": dict(observation=dict(mcp=old_proof))})
            raw_report = dict(handoff_id=digest(historical), handoff=historical, verdict=None)
            public = review.public_report(raw_report)
            self.assertNotIn("call_1", json.dumps(public))
            self.assertEqual(public["handoff_id"], raw_report["handoff_id"])
            self.assertTrue(review.received_matches(raw_report, raw_report))
            self.assertTrue(review.received_matches(public, raw_report))
        handoff = review.inspect(self.project, run)["handoff"]
        self.assertEqual(handoff["issues"], [])
        self.assertEqual(handoff["join"]["received"], [observed["id"]])
        self.assertEqual({criterion["id"]: criterion["state"] for criterion in handoff["criteria"]},
                         {"bookings": "passed", "agenda": "reported"})
        self.assertEqual(observed["outputs"]["observed"], self.args["expected"])
        evidence = runs.evidence(self.project, dict(id=run, kind="receipt", attempt=attempt["id"],
                                                    sha256=observed["id"]))
        self.assertEqual(evidence["mcp"]["denials"], ["inputs-outside-grant"])
        self.assertEqual(evidence["mcp"]["call"], "item_1")
        item = dict(job=self.job["id"], attempt=attempt["id"], **attempt["result"])
        for dropped in (("mcp",), ("mcp", "receipt"), ("candidate",)):
            with self.subTest(dropped=dropped), self.assertRaisesRegex(ValueError, "complete native MCP evidence"):
                scheduler.dependency_content(self.project, plan, run, [{key: val for key, val in item.items()
                                                                        if key not in dropped}])
        handoff_id = review.inspect(self.project, run)["handoff_id"]
        review.decide(self.project, run, handoff=handoff_id, verdict="approved", by="Test reviewer",
                      note="Verified the native call, candidate and source patch.")
        summary = review.inspect(self.project, run, export_handoff=handoff_id).decode("utf-8")
        patch = status["jobs"]["edit-brief"]["attempts"][0]["result"]["patch"]
        self.assertIn(patch["sha256"], summary)
        self.assertIn(patch["id"], summary)
        self.assertIn(observed["id"], summary)
        self.assertIn("Recorded 1 refused native calls", summary)
        (root / "mcp" / native_mcp.AUDIT_FILE).write_text(json.dumps(dict(receipt=observed["id"])), encoding="utf-8")
        handoff = review.inspect(self.project, run)["handoff"]
        self.assertIsNone(handoff["jobs"][self.job["id"]]["observation"])
        self.assertEqual(handoff["join"]["disposition"], "fail")
        self.assertTrue(any("invalid native MCP" in issue for issue in handoff["issues"]))


if __name__ == "__main__":
    unittest.main()
