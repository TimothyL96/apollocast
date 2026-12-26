"""Codex compatibility admission through the plan and scheduler entry points."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from orchestrate import main
from run_engine import adapters, integration, journal, planner, process, scheduler
from team_builder import runs
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import help_result
from tool_catalog.checks import digest


class CodexCompatibilityTests(unittest.TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment

    def fixture(self):
        ticket = self.assignment(profile="Delivery")
        seat = ticket["team"]["nodes"][1]
        seat["settings"] = dict(harness="codex")
        ticket = perform(self.project, "update", ticket)
        job = dict(id="report", seat=seat["id"], kind="harness", paths=["source.txt"], instruction="Check the source")
        return ticket, dict(assignment=ticket["id"], revision=ticket["revision"], spec={"jobs": [job]})

    def test_preview_is_inert_and_both_approval_entry_points_recheck_compatibility(self):
        ticket, args = self.fixture()
        with patch.object(adapters, "_probe", side_effect=AssertionError("Preview must only read metadata")):
            preview = runs.perform(self.project, "plan", args)
        self.assertEqual(preview["readiness"]["report"]["status"], "checks-required")
        self.assertEqual(preview["plan"]["jobs"][0]["native_profile"]["operation"], "report")
        with patch.object(adapters, "_probe", return_value=subprocess.CompletedProcess([], 0, "codex-cli 0.179.0", "")):
            with self.assertRaisesRegex(ValueError, "0\\.179\\.0.*reviewed"):
                runs.perform(self.project, "approve", dict(args, digest=preview["id"]))

        execution_file = self.workspace / "spec.json"
        execution_file.write_text(json.dumps(args["spec"]), encoding="utf-8")
        cli = ["orchestrate.py", "plan", ticket["id"], "--project", str(self.project),
               "--file", str(execution_file), "--approve", preview["id"]]
        output = io.StringIO()
        with patch("sys.argv", cli), redirect_stdout(output):
            self.assertEqual(main(), 0)
        self.assertTrue(json.loads(output.getvalue())["approved"])
        status = journal.status(self.project, preview["id"])
        self.assertEqual(status["jobs"]["report"]["attempts"], [])

    def test_missing_or_replaced_executable_requires_new_approval(self):
        ticket, args = self.fixture()
        with patch.object(adapters, "_executable", return_value=None), \
                patch.object(adapters, "_probe", side_effect=AssertionError("No executable")):
            missing = runs.perform(self.project, "plan", args)
            self.assertTrue(missing["readiness"]["report"]["approval_blocked"])
            with self.assertRaisesRegex(ValueError, "selected executable"):
                runs.perform(self.project, "approve", dict(args, digest=missing["id"]))
        plan = planner.make_plan(self.project, ticket["id"], args["spec"])
        self.codex_fixture.write_text("Replacement", encoding="utf-8")
        with patch.object(adapters, "_probe", side_effect=AssertionError("Stale selection")):
            replacement = runs.perform(self.project, "plan", args)["id"]
            self.assertNotEqual(replacement, digest(plan))
            with self.assertRaisesRegex(ValueError, "compatibility changed"):
                journal.save_approval(self.project, plan, digest(plan))

    def test_dispatch_reprobes_and_refuses_changed_event_support_before_payload(self):
        ticket, args = self.fixture()
        preview = runs.perform(self.project, "plan", args)
        approved = runs.perform(self.project, "approve", dict(args, digest=preview["id"]))
        home = self.workspace / "disposable-home"
        home.mkdir()
        original = adapters._probe

        def broken(argv, *args, **kwargs):
            if argv[-1] == "--help":
                changed = help_result()
                changed.stdout = changed.stdout.replace("--json", "--other")
                return changed
            return original(argv, *args, **kwargs)

        with patched_environment({"CODEX_HOME": str(home)}), patch.object(adapters, "_probe", side_effect=broken), \
                patch.object(process, "execute", side_effect=AssertionError("No Codex payload may be sent")):
            run = scheduler.execute(self.project, approved["id"])
        self.assertEqual(run["jobs"]["report"]["state"], "blocked")
        self.assertIn("required isolation, event or output options", run["jobs"]["report"]["reason"])
        self.assertFalse(any(event["kind"] == "attempt-dispatched" for event in run["events"]))

    def test_consented_newer_family_probe_pins_its_observed_version_in_approval(self):
        _ticket, args = self.fixture()
        newer = "0.166.1"
        previous = adapters._probe
        original_family = adapters.CODEX_FAMILIES["restricted-cli-jsonl-v1"]
        reviewed = {"restricted-cli-jsonl-v1": {**original_family, newer: {"report", "edit"}}}

        def probe(argv, *args, **kwargs):
            if argv[-1] == "--version":
                return subprocess.CompletedProcess(argv, 0, f"codex-cli {newer}", "")
            return previous(argv, *args, **kwargs)

        def discover(kind):
            return dict(status="native", executable=str(self.codex_fixture)) if kind == "codex" else dict(status="missing", executable=None)

        legacy = runs.perform(self.project, "plan", args)
        home = self.workspace / "disposable-home"
        home.mkdir()
        with patch.object(integration, "discover", side_effect=discover), \
                patch.object(adapters, "_probe", side_effect=probe), \
                patch.object(adapters, "CODEX_FAMILIES", reviewed), \
                patched_environment({"CODEX_HOME": str(home)}):
            selected = integration.overview()["harnesses"][0]
            observed = integration.preflight(self.project, "codex", selected["preflight_stamp"], True)
            self.assertEqual(observed["operations"]["mcp"]["status"], "unqualified")
            self.assertEqual(observed["operations"]["report"]["status"], "compatible")
            preview = runs.perform(self.project, "plan", args)
            self.assertNotEqual(preview["id"], legacy["id"])
            self.assertEqual(preview["plan"]["jobs"][0]["native_profile"]["version"], newer)
            approved = runs.perform(self.project, "approve", dict(args, digest=preview["id"]))
            self.assertEqual(approved["jobs"]["report"]["attempts"], [])

    def test_opted_in_child_events_are_correlated_redacted_and_observation_only(self):
        ticket, args = self.fixture()
        home = self.workspace / "disposable-home"
        home.mkdir()
        raw_child, raw_prompt = "private-child-identifier", "private-child-prompt"

        def fixture(invocation, *, started, stdout, output, **_):
            self.assertTrue(started())
            index = invocation.argv.index("multi_agent")
            self.assertEqual(invocation.argv[index - 1], "--disable")
            opening = dict(type="thread.started", thread_id="approved-parent")
            item = dict(type="collab_tool_call", id="item_1", tool="spawn_agent", sender_thread_id="approved-parent",
                        receiver_thread_ids=[raw_child], prompt=raw_prompt,
                        agents_states={raw_child: dict(status="running", message=raw_prompt)}, status="completed")
            child = dict(type="item.completed", item=item)
            for event in (opening, child, child):
                stdout((json.dumps(event) + "\n").encode())
            output.write_text("Synthetic report.", encoding="utf-8")
            return "passed", None

        with patched_environment({"CODEX_HOME": str(home)}), patch.object(process, "execute", side_effect=fixture):
            for selected in (False, True):
                spec = args["spec"]
                if selected:
                    spec["jobs"][0]["observe_native_children"] = True
                plan = planner.make_plan(self.project, ticket["id"], spec)
                run = digest(plan)
                journal.save_approval(self.project, plan, run)
                status = scheduler.execute(self.project, run)
                child_events = [event for event in status["events"] if event["kind"] == "native-child-observed"]
                self.assertEqual(len(child_events), int(selected))
                self.assertEqual(status["jobs"]["report"]["state"], "failed")
                self.assertNotIn(raw_child, json.dumps(status))
                self.assertNotIn(raw_prompt, json.dumps(status))
                if selected:
                    self.assertEqual(child_events[0]["details"]["coverage"], "reported-only")
