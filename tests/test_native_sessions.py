"""Interactive ACP through a real local stdio child and ordinary scheduler admission."""

import json
import subprocess
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from run_engine import acp, adapters, integration, journal, native_sessions, planner, process, scheduler
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tool_catalog.checks import digest


AGENT = '''import json, sys
session = 'private-fixture-session'
resumed, turn = False, None
def send(**message):
 print(json.dumps(dict(jsonrpc='2.0', **message)), flush=True)
def text(value):
 send(method='session/update', params=dict(sessionId=session, update=dict(
      sessionUpdate='agent_message_chunk', content=dict(type='text', text=value))))
for line in sys.stdin:
 req = json.loads(line)
 method, params = req['method'], req['params']
 if method == 'initialize':
  send(id=req['id'], result=dict(protocolVersion=1, agentCapabilities=dict(sessionCapabilities=dict(resume={})),
                                _meta=dict(steering=dict(supported=True))))
 elif method == 'session/new':
  assert params['mcpServers'] == []
  send(id=req['id'], result=dict(sessionId=session))
 elif method == 'session/resume':
  assert params['sessionId'] == session and params['mcpServers'] == []
  resumed = True
  send(id=req['id'], result={})
 elif method == 'session/prompt':
  assert params['sessionId'] == session
  turn = req['id']
  if resumed:
   text('Continued the same approved session.')
   send(id=turn, result=dict(stopReason='end_turn'))
  else:
   text('Observed initial approved input. ')
 elif method == '_session/steering':
  assert turn is not None and params['sessionId'] == session
  assert params['_meta']['steering']['idleBehavior'] == 'promptRequired'
  assert params['prompt'][0]['text'] == 'Answer the revised limit.'
  send(id=req['id'], result=dict(outcome='injected'))
  text('Answered the approved correction.')
  send(id=turn, result=dict(stopReason='end_turn'))
'''


class NativeSessionTests(unittest.TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment

    def test_task_fence_during_acknowledgement_keeps_delivery_pending(self):
        steer = dict(id="steer-fixture", text="Preserve the approved interface.")
        job = dict(id="report", native_session=dict(operations=["steer"], steer=steer))
        interaction = native_sessions.Interaction(self.project, self.workspace, "fixture-run", {}, job,
                                                  "fixture-attempt", {}, self.workspace, None, self.workspace,
                                                  lambda db: db is not None)
        with mock.patch.object(interaction, "require"), \
                mock.patch.object(journal, "transaction", return_value=nullcontext(object())), \
                mock.patch.object(journal, "event") as event:
            with self.assertRaisesRegex(acp.ProtocolError, "after its task or approval changed"):
                interaction.acknowledge(steer["id"], "injected")
            event.assert_not_called()
        self.assertFalse(interaction.delivered)

    @unittest.skipUnless(process.available(), "Managed local lifecycle")
    def test_exact_steering_and_resume_use_the_normal_scheduler(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="copilot", provider="native")
        ticket = perform(self.project, "update", ticket)
        fixture = self.workspace / "acp_fixture.py"
        fixture.write_text(AGENT, encoding="utf-8")
        exe = str(Path(sys.executable).resolve())
        version = "1.2.3"
        profile = {("copilot", version): native_sessions.SUPPORTED}
        job = dict(id="report", seat="worker-2", kind="harness", paths=[], instruction="Review the approved limit")
        roots = []

        def plan(controls):
            return planner.make_plan(self.project, ticket["id"], dict(jobs=[dict(job, native_session=controls)]))

        def run(controls):
            preview = plan(controls)
            identifier = digest(preview)
            journal.save_approval(self.project, preview, identifier)
            status = scheduler.execute(self.project, identifier)
            self.assertEqual(status["state"], "completed", status["jobs"])
            [attempt] = status["jobs"]["report"]["attempts"]
            root = scheduler.attempt_path(self.project, identifier, attempt["id"])
            private = json.loads((root / native_sessions.PRIVATE).read_text(encoding="utf-8"))
            roots.append(Path(private["cwd"]).parent)
            self.assertNotIn(private["session"], json.dumps(status))
            self.assertNotIn(private["cwd"], json.dumps(status))
            return dict(run=identifier, attempt=attempt["id"], receipt=attempt["result"]["native_session"]), status

        probe = subprocess.CompletedProcess([], 0, "copilot " + version, "")
        with patched_environment({"APOLLO_COPILOT_ACP_VERSION": version}), \
                mock.patch.object(integration, "discover", return_value={"executable": exe}), \
                mock.patch.object(adapters, "_executable", return_value=exe), \
                mock.patch.object(adapters, "native_command", return_value=[exe, "-I", "-B", str(fixture)]), \
                mock.patch.object(adapters, "_probe", return_value=probe):
            with self.assertRaisesRegex(ValueError, "no reviewed profile"):
                plan({"steer": "Answer the revised limit."})
            with mock.patch.object(native_sessions, "REVIEWED", profile):
                origin, first = run({"steer": "Answer the revised limit."})
                self.assertTrue(any(event["kind"] == "native-steer-acknowledged" for event in first["events"]))
                _receipt, second = run({"resume": origin})
                self.assertTrue(any(event["kind"] == "native-resume-requested" for event in second["events"]))
                self.assertEqual(roots[0], roots[1])
                repeated = plan({"resume": origin, "steer": "A distinct but expired attempt"})
                with self.assertRaisesRegex(ValueError, "already authorized"):
                    journal.save_approval(self.project, repeated, digest(repeated))
                stale = plan({"steer": "A no-longer-eligible input"})
            with self.assertRaisesRegex(ValueError, "native session operation.*changed"):
                journal.save_approval(self.project, stale, digest(stale))
        for root in set(roots):
            # Only remove the exact scratch directory generated by this fixture.
            (root / "harness").rmdir()
            root.rmdir()
