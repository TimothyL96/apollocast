"""Generate all graph starter job specifications using the real planner."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, mock, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import adapters, journal, planner, process, scheduler, trace, workflows
from team_builder import model, plan_drafts
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import script_help
from tool_catalog.checks import digest
from tool_catalog.registry import manage


class WorkflowTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    child = test_run_engine.RunEngineTests.child

    def test_all_eight_starters_compile_without_implicit_approval(self):
        script = self.project / "check.py"
        script.write_text("print('check')\n", encoding="utf-8")
        self.git(self.project, "add", "check.py")
        self.git(self.project, "commit", "-qm", "Add check fixture")
        definition = dict(ref="starter-check@1.0.0", description="Fixture check", commit=self.git(self.project,"rev-parse","HEAD"),
                          script="check.py", paths=["source.txt"], limits=dict(timeout_seconds=10,output_bytes=4096,work_bytes=65536,work_entries=16))
        pin=manage(self.project,"prepare-project",dict(definition=definition))
        manage(self.project,"approve",dict(digest=digest(pin["tool"])))
        for name in model.GRAPH_PRESETS:
            with self.subTest(name=name):
                ticket=self.assignment(profile=name)
                for seat in ticket["team"]["nodes"]:
                    if seat["id"]=="checker":
                        seat["tools"]=[definition["ref"]]
                    else:
                        seat["settings"]={"harness":"codex","provider":"chatgpt"}
                ticket=perform(self.project,"update",ticket)
                options=dict(preset=name,goal="Investigate fixture",paths=["source.txt"],query="fixture")
                if name.endswith("Maker-checker"):
                    with self.assertRaises(ValueError):
                        workflows.generate(self.project,ticket["id"],ticket["revision"],options)
                    options.update(write_paths=["source.txt"],check=definition["ref"])
                if name.endswith("Bounded hybrid"):
                    options["retry"]=True
                result=plan_drafts.perform(self.project,"plan-draft-workflow",dict(assignment=ticket["id"],revision=ticket["revision"],options=options))
                spec=result["spec"]
                self.assertFalse(result["started"])
                self.assertIsNone(plan_drafts.draft_view(self.project,ticket["id"])["draft"])
                self.assertIsNone(journal.binding(self.project))
                plan=planner.make_plan(self.project,ticket["id"],spec)
                self.assertEqual(plan["work_contract"]["max_activations"],len(spec["jobs"])+int(options.get("retry",False)))
                if name.endswith("Discovery"):
                    last=plan["jobs"][-1]
                    self.assertEqual(set(last["graph_routes"]),{"investigate","challenge"})
                    self.assertTrue(all(r["kind"]=="reply" for r in last["graph_routes"].values()))
                if name.endswith("Maker-checker"):
                    self.assertEqual(plan["delivery"]["edits"],["make"])
                    self.assertTrue(plan["jobs"][-1]["candidate"])
                if name.endswith("Bounded hybrid"):
                    self.assertEqual(plan["retry_policy"]["mode"],"propose")
                    self.assertEqual(plan["retry_policy"]["jobs"],["consolidate"])
                with self.assertRaises(ValueError):
                    workflows.generate(self.project,ticket["id"],ticket["revision"]-1,options)

    @skipUnless(os.name=="posix" and process.available(),"trusted POSIX lifecycle")
    def test_discovery_starter_executes_correlated_replies(self):
        ticket=self.assignment(profile="Graph / Discovery")
        for seat in ticket["team"]["nodes"]:
            seat["settings"]=dict(harness="codex",provider="chatgpt")
        ticket=perform(self.project,"update",ticket)
        exe=self.workspace/"codex"
        exe.write_text(script_help(f"#!{sys.executable}\n"+'''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli '''+adapters.CODEX_VERSION+'''')
elif sys.argv[1:] == ['login','status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read()
 if 'Reconcile only' in text:
  assert 'finding alpha' in text and 'finding beta' in text, text
  assert 'PRIVATE_ALPHA' not in text and 'PRIVATE_BETA' not in text, text
 result='finding alpha\\nPRIVATE_ALPHA' if 'Answer the specific' in text else ('finding beta\\nPRIVATE_BETA' if 'Seek disconfirming' in text else 'question fixture')
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(result,encoding='utf-8')
'''),encoding="utf-8")
        exe.chmod(0o700)
        home=self.workspace/"home";home.mkdir()
        options=dict(preset="Graph / Discovery",goal="Find evidence",query="finding")
        with patched_environment({"APOLLO_CODEX_EXECUTABLE":str(exe),"CODEX_HOME":str(home)}),mock.patch.object(adapters,"PROBE_TIMEOUT",30):
            result=workflows.generate(self.project,ticket["id"],ticket["revision"],options)
            plan=planner.make_plan(self.project,ticket["id"],result["spec"])
            run=self.approve(plan)
            status=scheduler.execute(self.project,run)
        self.assertEqual(status["state"],"completed",status)
        from run_engine import review
        proof=review.inspect(self.project,run)
        self.assertFalse(proof["handoff"]["issues"],proof)
        self.assertIsNone(proof["verdict"])
