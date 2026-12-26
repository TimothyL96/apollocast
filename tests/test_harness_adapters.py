import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import adapters, diagnostics, process
from tests import patched_environment
from tests.codex_fixture import EXEC_HELP, help_result, schema_result, schemas


class HarnessAdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="apollo-harness-")
        self.addCleanup(temporary.cleanup)
        self.area = Path(temporary.name).resolve()
        self.cwd = self.area / ".orchestrate" / "empty vendor directory"
        self.cwd.mkdir(parents=True)
        self.output = self.area / "report.txt"
        self.seat = {"id": "worker-1", "effective": {"harness": "codex"}, "tools": []}

    def codex_probe(self, login="Logged in using ChatGPT", version=adapters.CODEX_VERSION):
        executable = str(self.area / "codex.exe")
        Path(executable).write_text("native executable fixture", encoding="utf-8")
        completed_version = subprocess.CompletedProcess([executable, "--version"], 0,
                                                        f"codex-cli {version}\n", "")
        completed_login = subprocess.CompletedProcess([executable, "login", "status"], 0, "", login)
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patched_environment({"CODEX_HOME": str(self.area)}))
        patches.enter_context(mock.patch.object(adapters, "_executable", return_value=executable))
        # Exercise a locally qualified Windows containment route independently
        # of the fixture runner's operating system.
        patches.enter_context(mock.patch.object(process, "available", return_value=True))
        def response(argv, *_args, **_kwargs):
            if "--version" in argv:
                return completed_version
            if "--help" in argv:
                return help_result()
            if "generate-json-schema" in argv:
                return schema_result(argv)
            return completed_login
        return patches.enter_context(mock.patch.object(adapters, "_probe", side_effect=response))

    def test_versions_and_local_chatgpt_login_are_distinct_from_live_settings(self):
        probe = self.codex_probe()
        self.seat["effective"].update(provider="chatgpt", model="example-model", reasoning="low")
        result = adapters.probe_seat(self.seat, cwd=self.cwd)
        self.assertTrue(result["ready"])
        self.assertEqual(result["version"], adapters.CODEX_VERSION)
        self.assertEqual(result["confirmed"], {"harness": "codex", "provider": "chatgpt",
                                               "model": None, "reasoning": None})
        self.assertEqual(result["requested"]["model"], "example-model")
        self.assertEqual(result["live_inference"], "unverified")
        self.assertEqual(result["native_mcp"], "blocked")
        self.assertTrue(all(call.args[1] != self.cwd for call in probe.call_args_list))

    def test_rejects_other_billing_routes_and_unqualified_versions(self):
        probe = self.codex_probe(login="Logged in using an API key")
        result = adapters.probe_seat(self.seat)
        self.assertFalse(result["ready"])
        self.assertIn("ChatGPT sign-in", result["reason"])
        self.assertEqual(probe.call_count, 4)
        probe = self.codex_probe(version="0.179.0")
        newer = adapters.probe_seat(self.seat)
        self.assertFalse(newer["ready"])
        self.assertEqual({row["status"] for row in newer["operations"].values()}, {"unqualified"})
        self.assertEqual(probe.call_count, 1)

    def test_per_operation_compatibility_uses_only_disposable_local_metadata(self):
        probe = self.codex_probe()
        report = adapters.probe_codex_compatibility()
        self.assertIsNone(report["reason"])
        self.assertEqual(set(report["operations"]), {"report", "edit", "acceptance", "mcp", "navigation-mcp"})
        profiles = {name: adapters.codex_profile(report, name) for name in report["operations"]}
        self.assertEqual(len({profile["sha256"] for profile in profiles.values()}), len(profiles))
        self.assertIsNone(adapters.codex_profile_problem(profiles["report"], "report"))
        self.assertIn("changed", adapters.codex_profile_problem(profiles["mcp"], "report"))
        self.assertEqual(probe.call_count, 3)
        for call in probe.call_args_list:
            self.assertNotEqual(Path(call.kwargs["env"]["CODEX_HOME"]), self.area)
            self.assertGreater(len(call.args[0]), 1)
        with mock.patch.object(adapters, "_executable", return_value=None):
            self.assertIsNotNone(adapters.codex_profile_problem(profiles["report"], "report"))
            self.assertEqual(adapters.probe_codex_compatibility()["operations"]["edit"]["status"], "unavailable")
        self.assertEqual(probe.call_count, 3)

    def test_missing_json_events_flag_and_malformed_help_refuse_operations(self):
        for content, state in ((EXEC_HELP.replace("--json", "--other"), "incompatible"),
                               ("unexpected diagnostics\n", "unknown")):
            with self.subTest(state=state):
                probe = self.codex_probe()
                version = subprocess.CompletedProcess([], 0, f"codex-cli {adapters.CODEX_VERSION}", "")
                probe.side_effect = [version, subprocess.CompletedProcess([], 0, content, "")]
                report = adapters.probe_codex_compatibility()
                self.assertEqual({row["status"] for row in report["operations"].values()}, {state})

    def test_reviewed_newer_release_rejects_only_operations_with_changed_events(self):
        newer = "0.166.1"
        family = {"restricted-cli-jsonl-v1": {newer: frozenset(adapters.CODEX_OPERATIONS)}}
        probe = self.codex_probe(version=newer)
        observed = probe.side_effect

        def changed(argv, *args, **kwargs):
            if "generate-json-schema" not in argv:
                return observed(argv, *args, **kwargs)
            docs = schemas()
            docs["ItemCompletedNotification"]["definitions"]["ThreadItem"]["oneOf"].pop()
            return schema_result(argv, docs)

        with mock.patch.object(adapters, "CODEX_FAMILIES", family):
            original = adapters.probe_codex_compatibility()
            self.assertEqual(adapters.codex_profile(original, "report")["version"], newer)
            probe.side_effect = changed
            partial = adapters.probe_codex_compatibility()
            self.assertEqual(adapters.codex_profile(partial, "report"), adapters.codex_profile(original, "report"))
            self.assertIsNone(adapters.codex_profile(partial, "mcp"))
            self.assertIn("mcp result schema", partial["operations"]["mcp"]["reason"])

    def test_changed_permissions_in_generated_schema_block_every_operation(self):
        probe = self.codex_probe()
        observed = probe.side_effect

        def changed(argv, *args, **kwargs):
            if "generate-json-schema" not in argv:
                return observed(argv, *args, **kwargs)
            docs = schemas()
            docs["ThreadStartResponse"]["definitions"]["AskForApproval"]["oneOf"] = [{"enum": ["on-request"]}]
            return schema_result(argv, docs)

        probe.side_effect = changed
        report = adapters.probe_codex_compatibility()
        self.assertEqual({row["status"] for row in report["operations"].values()}, {"incompatible"})
        self.assertIn("read only no network policy", report["reason"])

    def test_version_pin_requires_the_exact_vendor_line(self):
        for stdout, stderr in ((f"codex-cli {adapters.CODEX_VERSION}\nextra diagnostic", ""),
                               (f"codex-cli {adapters.CODEX_VERSION}", "unexpected stderr"),
                               (f"other-cli {adapters.CODEX_VERSION}", "")):
            with self.subTest(stdout=stdout, stderr=stderr):
                probe = self.codex_probe()
                probe.side_effect = [subprocess.CompletedProcess([], 0, stdout, stderr)]
                result = adapters.probe_seat(self.seat)
                self.assertFalse(result["ready"])
                self.assertIsNone(result["version"])
                probe.assert_called_once()

    def test_global_instructions_block_report_before_any_login_probe(self):
        (self.area / "AGENTS.md").touch()
        probe = self.codex_probe()
        result = adapters.probe_seat(self.seat)
        self.assertFalse(result["ready"])
        self.assertIn("Global Codex instructions", result["reason"])
        self.assertEqual(probe.call_count, 3)

    def test_codex_probe_and_dispatch_revalidate_executable_and_instruction_sources(self):
        probe = self.codex_probe()
        original = probe.side_effect
        executable = self.area / "codex.exe"
        def swapped(*args, **kwargs):
            if args[0][1:3] == ["login", "status"]:
                executable.write_text("replacement with different identity", encoding="utf-8")
            return original(*args, **kwargs)
        probe.side_effect = swapped
        report = adapters.probe_seat(self.seat)
        self.assertFalse(report["ready"])
        self.assertIn("changed during preflight", report["reason"])

        probe = self.codex_probe()
        invocation = adapters.prepare_adapter(self.seat, prompt="fixture", cwd=self.cwd, output_path=self.output)
        self.assertIsNone(adapters.dispatch_problem(invocation))
        (self.area / "AGENTS.override.md").touch()
        self.assertIn("Global Codex instructions", adapters.dispatch_problem(invocation))
        (self.area / "AGENTS.override.md").unlink()
        executable.write_text("another replacement", encoding="utf-8")
        self.assertIn("executable changed", adapters.dispatch_problem(invocation))

    def test_executable_revision_requires_a_canonical_regular_file(self):
        self.assertIsNone(adapters.integration.executable_stamp(self.area))
        self.assertIsNone(adapters.integration.executable_stamp("relative.exe"))
        self.assertIsNone(adapters.integration.executable_stamp(self.area / "missing"))

    def test_native_preflight_reads_only_noncredential_allowlisted_values(self):
        from collections.abc import Mapping
        class MetadataOnlyEnvironment(Mapping):
            def __iter__(self):
                return iter(("PATH", "CLINE_MODEL", "ANTHROPIC_API_KEY", "OTHER_SECRET"))
            def __len__(self):
                return 4
            def __getitem__(self, name):
                if name in ("ANTHROPIC_API_KEY", "OTHER_SECRET"):
                    raise AssertionError("Preflight read a secret value")
                return str(self_area) if name == "PATH" else "fixture"
        self_area = self.area
        with mock.patch.object(adapters.os, "environ", MetadataOnlyEnvironment()), \
                mock.patch.object(adapters, "search_directories", return_value=[self.area]):
            env = adapters.native_environment("cline", include_credentials=False)
        self.assertEqual(env["CLINE_MODEL"], "fixture")
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("OTHER_SECRET", env)

    def test_settings_and_native_pins_fail_before_cli_probe(self):
        with mock.patch.object(adapters, "probe_adapter") as probe:
            for overrides in ({"provider": "api"}, {"model": "--model"}, {"reasoning": "from-env"}):
                seat = {**self.seat, "effective": {"harness": "codex", **overrides}}
                self.assertFalse(adapters.probe_seat(seat)["ready"])
            self.seat["tools"] = ["change-scope@1.0.0"]
            self.assertIn("MCP", adapters.probe_seat(self.seat)["reason"])
            probe.assert_not_called()

    def test_unavailable_cli_routes_are_never_replaced_by_codex(self):
        with mock.patch.object(adapters, "_executable", return_value=None):
            for kind in ("claude", "copilot", "cursor", None):
                seat = {**self.seat, "effective": {"harness": kind}}
                report = adapters.probe_seat(seat)
                self.assertFalse(report["ready"])
                self.assertEqual(report["requested"]["harness"], kind)
                with self.assertRaises(adapters.AdapterUnavailable):
                    adapters.prepare_adapter(seat, prompt="fixture", cwd=self.cwd, output_path=self.output)

    def test_command_separates_prompt_and_secrets_from_arguments(self):
        self.codex_probe()
        self.seat["effective"].update(model="example-model", reasoning="low")
        prompt = "Synthetic test with Unicode ∑ and punctuation --ignore."
        with patched_environment({"OPENAI_API_KEY": "sentinel", "GITHUB_TOKEN": "sentinel",
                                  "OPENAI_BASE_URL": "https://example.invalid"}):
            invocation = adapters.prepare_adapter(self.seat, prompt=prompt, cwd=self.cwd, output_path=self.output)
        self.assertEqual(invocation.cwd, self.cwd)
        self.assertEqual(invocation.stdin, prompt)
        self.assertNotIn(prompt, invocation.argv)
        self.assertFalse(invocation.capture_stdout)
        self.assertNotIn("OPENAI_API_KEY", invocation.env)
        self.assertNotIn("OPENAI_BASE_URL", invocation.env)
        self.assertNotIn("GITHUB_TOKEN", invocation.env)
        self.assertIn('forced_login_method="chatgpt"', invocation.argv)
        self.assertIn("--ignore-user-config", invocation.argv)
        self.assertIn("shell_tool", invocation.argv)
        self.assertIn("multi_agent", invocation.argv)
        self.assertIn('model_reasoning_effort="low"', invocation.argv)
        self.assertEqual(invocation.argv[invocation.argv.index("--model") + 1], "example-model")
        project_settings = next(value for value in invocation.argv if value.startswith("projects"))
        self.assertTrue(project_settings.startswith('projects={"'))
        self.assertIn(".orchestrate", project_settings)
        self.assertTrue(project_settings.endswith('={trust_level="untrusted"}}'))

    def test_preexisting_output_and_nonempty_workspace_are_rejected(self):
        self.codex_probe()
        self.output.write_text("keep this", encoding="utf-8")
        with self.assertRaisesRegex(adapters.AdapterUnavailable, "new output file"):
            adapters.prepare_adapter(self.seat, prompt="fixture", cwd=self.cwd, output_path=self.output)
        self.codex_probe()
        (self.cwd / "fixture.txt").touch()
        with self.assertRaisesRegex(adapters.AdapterUnavailable, "empty attempt directory"):
            adapters.prepare_adapter(self.seat, prompt="fixture", cwd=self.cwd, output_path=self.output)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "keep this")

    def test_usage_comes_from_typed_vendor_completion_events(self):
        stdout = '\n'.join(("human-readable", '{"type":"turn.failed","usage":{"input_tokens":123}}',
                            '{"type":"turn.completed","usage":{"input_tokens":18,"output_tokens":8,'
                            '"cached_input_tokens":true,"cost":50}}'))
        updates = []
        stream = diagnostics.Stream("codex", byte_limit=8192, publish=updates.append)
        self.assertEqual(stream.usage, {"tokens": None, "cost": None})
        stream.feed(stdout.encode("utf-8"))
        stream.flush()
        self.assertEqual(stream.usage, {"tokens": {"input_tokens": 18, "output_tokens": 8}, "cost": None})

    def test_diagnostics_skip_overlong_and_malformed_events_and_deduplicate_updates(self):
        updates = []
        stream = diagnostics.Stream("codex", byte_limit=150, publish=updates.append)
        stream.feed(b'x' * 200 + b'{"type":"thread.started"}\n')
        stream.feed(b'{"type":"turn.started","type":"turn.completed"}\n{"type":')
        stream.feed(b'"turn.started"}\n' + b'{"type":"turn.started"}\n' * 100)
        stream.feed(b'{"type":"turn.completed","usage":{"input_tokens":1000000001,"output_tokens":0}}\n')
        stream.feed(b'{"type":"turn.completed","usage":{"input_tokens":2,"output_tokens":3}}\n')
        self.assertEqual(updates, [dict(stage="turn-started"), dict(stage="turn-completed",
                                                                  usage=dict(tokens=dict(output_tokens=0), cost=None))])
        for invalid in (-1, True, "0.01", float("nan"), float("inf"), 10**100):
            self.assertNotIn("reported_cost_usd", diagnostics.observed_usage(None, reported_usd=invalid))

    def test_tool_observations_count_distinct_calls_and_project_grant_outcomes(self):
        updates = []
        stream = diagnostics.Stream("codex", byte_limit=4096, publish=updates.append)

        def emit(kind, **fields):
            stream.feed((json.dumps(dict(type=kind, **fields)) + "\n").encode())

        self.assertEqual(stream.tool_calls.snapshot(), dict(coverage="unknown", calls=[]))
        emit("thread.started", thread_id="fixture")
        emit("turn.started")
        for key in ("item_1", "item_2", "item_3", "private-provider-id"):
            native = key != "private-provider-id"
            item = dict(id=key, type="mcp_tool_call" if native else "command_execution",
                        arguments="private-provider-data")
            emit("item.started", item=item)
            emit("item.completed", item=item)
            emit("item.completed", item=item)
        emit("turn.completed", usage={"input_tokens": 2, "output_tokens": 4})
        self.assertEqual(sum(update["stage"] == "tool-observed" for update in updates), 1)

        receipt = "1" * 64
        summary = stream.tool_calls.snapshot([
            dict(id="item_1", receipt=receipt),
            dict(id="item_2", denied="grant-already-used"),
            dict(id="item_3", denied="inputs-outside-grant"),
        ])
        self.assertEqual(diagnostics.safe_tool_observations(summary), dict(coverage="complete", calls=[
            dict(kind="native-mcp", state="permitted", receipt=receipt),
            dict(kind="native-mcp", state="retry-denied"),
            dict(kind="native-mcp", state="rejected"),
            dict(kind="command", state="unclassified"),
        ]))
        self.assertNotIn("private-provider", json.dumps(summary))

    def test_tool_observations_report_a_bounded_partial_inventory(self):
        stream = diagnostics.Stream("claude", byte_limit=4096, publish=lambda _: None)
        init, answer, result = self.claude_events()
        self.feed_events(stream, [init, answer])
        for index in range(diagnostics.MAX_OBSERVED_TOOL_CALLS + 1):
            key = str(index)
            request = dict(type="tool_use", id=key, name="private", input={"secret": "canary"})
            returned = dict(type="tool_result", tool_use_id=key)
            self.feed_events(stream, [
                dict(type="assistant", session_id=init["session_id"], message=dict(content=[request])),
                dict(type="user", session_id=init["session_id"], message=dict(content=[returned])),
            ])
        self.feed_events(stream, [dict(result, total_cost_usd=1.25e-10)])
        summary = stream.tool_calls.snapshot()
        self.assertEqual(summary["coverage"], "partial")
        self.assertEqual(summary["calls"], [dict(kind="provider-tool", state="unclassified")] *
                         diagnostics.MAX_OBSERVED_TOOL_CALLS)
        self.assertEqual(stream.usage["reported_cost_usd"], 1.25e-10)

    @staticmethod
    def claude_events():
        fixture = Path(__file__).parent / "fixtures" / "claude-report.jsonl"
        return [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]

    @staticmethod
    def feed_events(stream, events):
        for event in events:
            stream.feed((json.dumps(event) + "\n").encode())

    def test_claude_denied_or_deferred_tools_preclude_a_confirmed_zero(self):
        init, answer, result = self.claude_events()
        request = dict(tool_name="PrivateTool", tool_use_id="private-provider-id",
                       tool_input={"path": "private-provider-argument"})
        future_block = dict(type="server_tool_use", **request)
        cases = [
            ([init, answer, result], "complete"),
            ([init, answer, dict(result, permission_denials=[request])], "partial"),
            ([init, answer, dict(result, deferred_tool_use=[request])], "partial"),
            ([init, dict(answer, message=dict(content=[future_block])), result], "partial"),
            ([init, answer, dict(result, session_id="another-session")], "partial"),
        ]
        for events, expected in cases:
            with self.subTest(events=events[-1].keys(), expected=expected):
                progress = []
                stream = diagnostics.Stream("claude", byte_limit=4096, publish=progress.append)
                self.feed_events(stream, events)
                snapshot = stream.tool_calls.snapshot()
                self.assertEqual(snapshot, dict(coverage=expected, calls=[]))
                self.assertNotIn("private-provider", json.dumps([progress, snapshot]))

    def test_codex_unknown_or_inconsistent_events_preclude_a_confirmed_zero(self):
        thread = dict(type="thread.started", thread_id="fixture")
        started = dict(type="turn.started")
        answer = dict(type="item.completed", item=dict(type="agent_message", id="item_0", text="Report."))
        result = dict(type="turn.completed", usage=dict(input_tokens=3, output_tokens=4))
        warning = dict(type="item.completed", item=dict(id="item_0", type="error",
                                                        message=diagnostics._CODEX_DISABLED_HOST_WARNING))
        cases = [
            ([thread, started, answer, result], "complete"),
            ([thread, warning, started, dict(answer, item=dict(answer["item"], id="item_1")), result], "complete"),
            ([thread, started, answer, dict(type="future.event", data="private-provider-data"), result], "partial"),
            ([thread, started, dict(answer, item=dict(type="future_tool", id="private-provider-id")), result], "partial"),
            ([thread, started, started, answer, result], "partial"),
            ([thread, started, answer], "partial"),
        ]
        for events, expected in cases:
            with self.subTest(case=len(events), expected=expected):
                progress = []
                stream = diagnostics.Stream("codex", byte_limit=4096, publish=progress.append)
                self.feed_events(stream, events)
                snapshot = stream.tool_calls.snapshot()
                self.assertEqual(snapshot, dict(coverage=expected, calls=[]))
                self.assertNotIn("private-provider", json.dumps([progress, snapshot]))

    def test_source_blind_proof_requires_an_ordered_complete_tool_free_stream(self):
        def trace(events):
            proof = diagnostics.CodexAcceptance()
            stream = diagnostics.Stream("codex", byte_limit=8192, publish=lambda _: None, observe_event=proof.observe)
            for event in events:
                stream.feed((json.dumps(event).encode() if not isinstance(event, bytes) else event) + b"\n")
            stream.flush()
            return proof

        thread = dict(type="thread.started", thread_id="fixture")
        started = {"type": "turn.started"}
        reasoning = {"type": "item.completed", "item": {"type": "reasoning", "id": "item_0", "text": "private"}}
        response = {"type": "item.completed", "item": {"type": "agent_message", "id": "item_1", "text": "exact report"}}
        completed = {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 2}}
        events = [thread, started, reasoning, response, completed]
        proof = trace(events)
        self.assertTrue(proof.verified)
        self.assertEqual(proof.report_sha256, hashlib.sha256(b"exact report").hexdigest())
        warning = {"type": "item.completed", "item": {
            "id": "item_0", "type": "error",
            "message": "Code Mode is unavailable because code-mode host is disabled. Code mode will fail closed; "
                       "enable `features.code_mode_host` and install `codex-code-mode-host`.",
        }}
        self.assertEqual(trace([thread, warning, started, response, completed]).report_sha256, proof.report_sha256)
        for invalid in ([], events[:4], events[1:], [thread, started, response, completed],
                        [thread, started, reasoning, response, dict(completed, usage={})],
                        [thread, started, reasoning, b"{malformed", response, completed],
                        [thread, started, reasoning, b"x" * 8200, response, completed],
                        [thread, started, reasoning, dict(response, item=dict(type="command_execution")), completed],
                        [thread, started, warning, response, completed],
                        [thread, warning, warning, started, response, completed],
                        [thread, dict(warning, item=dict(warning["item"], message="unspecified warning")),
                         started, response, completed],
                        [*events, {"type": "enter.future.event"}]):
            with self.subTest(case=len(invalid)):
                self.assertIsNone(trace(invalid).report_sha256)

    @unittest.skipUnless(os.name == "nt", "Windows probe containment")
    def test_job_can_settle_accounting_after_bootstrap_exit(self):
        job = process.Job()
        with mock.patch.object(job, "active", side_effect=[1, 0]) as active:
            self.assertFalse(job.drain(settling=0.1))
        self.assertEqual(active.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows probe containment")
    def test_probe_timeout_drains_descendants_holding_both_streams(self):
        heartbeat = self.cwd / "alive"
        descendant = (
            "import pathlib,time\n"
            "p=pathlib.Path('alive')\n"
            "for i in range(160):\n"
            " p.write_text(str(i)); time.sleep(.05)\n"
        )
        launcher = ("import subprocess,sys,time; "
                    f"subprocess.Popen([sys.executable,'-I','-B','-c',{descendant!r}]); "
                    "time.sleep(12)")
        started = time.monotonic()
        with mock.patch.object(adapters, "PROBE_TIMEOUT", 2):
            result = adapters._probe([sys.executable, "-I", "-B", "-c", launcher], self.cwd)
        self.assertIsNone(result)
        self.assertLess(time.monotonic() - started, 4)
        self.assertTrue(heartbeat.exists(), "The descendant must start to exercise inherited handles")
        last = heartbeat.stat().st_mtime_ns
        time.sleep(.20)
        self.assertEqual(heartbeat.stat().st_mtime_ns, last)

    @unittest.skipUnless(os.name == "nt", "Windows probe containment")
    def test_probe_caps_combined_stdout_and_stderr(self):
        argv = [sys.executable, "-I", "-B", "-c", "import sys; print('version'); print('login', file=sys.stderr)"]
        good = adapters._probe(argv, self.cwd)
        self.assertEqual((good.returncode, good.stdout, good.stderr), (0, "version\n", "login\n"))
        argv[-1] = "import os,time; os.write(1,b'v'*700); os.write(2,b'e'*700); time.sleep(8)"
        started = time.monotonic()
        with mock.patch.object(adapters, "PROBE_OUTPUT_LIMIT", 1024):
            self.assertIsNone(adapters._probe(argv, self.cwd))
        self.assertLess(time.monotonic() - started, 4)


if __name__ == "__main__":
    unittest.main()
