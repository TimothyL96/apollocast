"""G07 follow-up: real local/synthetic execution and deterministic fault fixtures."""
import copy
import json
import os
import sys
from collections import Counter
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import (adapters, bottlenecks, continuation, contracts, foundation, journal,
                        memory, planner, preparation, process, recovery, repository_map, retrieval, scheduler)
from team_builder import runs
from team_builder.store import perform
from tool_catalog.checks import digest
from tests import patched_environment, test_run_engine


class FollowupContracts(TestCase):
    def plan(self):
        return dict(assignment=dict(id="a", revision=1, title="Goal", criteria="Check", team={}),
                    commit="a" * 40, satisfaction=[], run_slots=2, project_slots=2, workspace_slots=3,
                    jobs=[dict(id="work", seat="one", kind="harness", needs=[]),
                          dict(id="check", seat="two", kind="tool", needs=["work"]),
                          dict(id="extra", seat="three", kind="harness", needs=["work"])])

    def test_verification_reserve_and_static_participation(self):
        plan = self.plan()
        for mode in ("minimum", "adaptive"):
            spec = dict(participation=mode, required_jobs=["work", "check"], max_activations=3,
                        max_attempts_per_job=2, verification_reserve={"check": 2}, max_depth=2)
            plan["work_contract"] = contracts.freeze(plan, spec)
            contracts.require(plan)
            self.assertEqual(plan["work_contract"]["optional_jobs"], ["extra"])
            self.assertIsNone(contracts.admission_problem(plan, Counter(), ["work"]))
            self.assertIsNotNone(contracts.admission_problem(plan, Counter(work=1), ["extra"]))
            self.assertIsNotNone(contracts.admission_problem(plan, Counter(work=1), ["work"]))
            self.assertIsNone(contracts.admission_problem(plan, Counter(work=1), ["check", "check"]))
            self.assertEqual(contracts.reservation(plan, Counter(work=1, check=1))["protected_verification"], 1)
            for change in (dict(required_jobs=["check"]), dict(required_jobs=["work"]), dict(max_depth=1),
                           dict(max_activations=2), dict(verification_reserve={"extra": 2}), dict(token_limit=1)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    contracts.freeze(plan, dict(spec, **change))
        old = contracts.freeze(plan, dict(max_activations=3))
        self.assertNotIn("eligible_jobs", old)
        self.assertNotIn("verification_reserve", old)
        plan["work_contract"] = old
        contracts.require(plan)

    def test_static_map_and_redacted_lexical_budget(self):
        files = [dict(path=path, blob="a"*40, bytes=1, symbols=foundation.symbols(path, text)) for path,text in
                 [("pkg/main.py", "from .util import demo\nimport outside\n"), ("pkg/util.py", "def demo(): pass"),
                  ("tests/test_demo.py", "import pkg.util"), ("pyproject.toml", "")]]
        result = repository_map.build(files, "b"*40)
        self.assertEqual(result["edges"][0]["target"], "pkg/util.py")
        self.assertEqual(result["edges"][1]["kind"], "unresolved-static-import")
        self.assertEqual(result["files"][-1]["kind"], "build")
        self.assertEqual(result["files"][2]["kind"], "test")
        selected = retrieval.select("needle public\n<thinking>needle secret</thinking>\nneedle " + "x"*1000,
                                    "needle", 2)
        self.assertEqual(len(selected["matches"]), 2)
        self.assertNotIn("secret", json.dumps(selected))
        self.assertTrue(selected["matches"][-1]["truncated"])
        late = retrieval.select("x" * 2000 + "needle", "needle", 1)["matches"][0]
        self.assertIn("needle", late["text"])
        self.assertGreater(late["redacted_view_column"], 1)
        self.assertTrue(late["truncated"])
        self.assertEqual(retrieval.select("needle", "needle", 0)["status"], "selection-budget-exhausted")
        self.assertEqual(retrieval.select("other", "needle", 1, incomplete=True)["status"], "unknown-incomplete-source")

    def test_known_and_partial_timing_projection(self):
        plan = self.plan()
        def t(n):
            return "2026-01-01T00:00:%02d+00:00" % n
        def event(kind, at, job=None, **details):
            return dict(kind=kind, at=t(at), job=job, details=details, id=kind+str(at))
        events = [event("run-started", 0), event("attempt-started", 1, "work", active=dict(run=1,project=1,workspace=2)),
                  event("attempt-passed", 4, "work"), event("attempt-started", 6, "check", active=dict(run=1,project=1,workspace=1)),
                  event("attempt-passed", 10, "check")]
        attempts = dict(a=dict(job="work", claimed_at=t(1), dispatched_at=t(2), ended_at=t(4)),
                        b=dict(job="check", claimed_at=t(6), dispatched_at=t(6), ended_at=t(10)))
        result = bottlenecks.project(plan, events, attempts, dict(work="passed",check="passed",extra="skipped"), True)
        self.assertEqual(result["dependency_work_path"]["jobs"], ["work", "check"])
        self.assertEqual(result["dependency_work_path"]["observed_weight_ms"], 7000)
        self.assertEqual(result["dependency_work_path"]["coverage"], "partial-observed-weights")
        self.assertEqual(result["ready_to_claim"]["max_ms"], 2000)
        self.assertEqual(result["preparation"]["p50_ms"], 0)
        self.assertEqual(result["observed_active_peaks"]["workspace"], 2)
        self.assertEqual(result["provider_queue"], "unknown")
        partial = bottlenecks.project(plan, events[-2:], dict(b=attempts["b"]), {}, False)
        self.assertEqual(partial["ready_to_claim"]["unknown"], 1)
        self.assertIsNone(partial["ready_to_claim"]["p50_ms"])


class FollowupRuns(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    child = test_run_engine.RunEngineTests.child
    run_cli = test_run_engine.RunEngineTests.run_cli

    def test_profile_default_retire_and_frozen_lineage(self):
        pin = perform(self.project, "profile-pin", {"name": "Checks only"})
        key = pin["id"]
        self.assertEqual(perform(self.project, "profile-default", {}), {"default": None})
        perform(self.project, "profile-default", {"version_id": key})
        with self.assertRaises(ValueError):
            perform(self.project, "profile-retire", {"version_id": pin["definition"]["team"]})
        ticket = perform(self.project, "create", dict(title="Local fixture", criteria="Approved scope"))
        self.assertEqual(ticket["team"]["nodes"], [])
        spec = dict(jobs=[self.scope_job()], work_contract=dict(max_activations=1), configuration_version=key)
        plan = planner.make_plan(self.project, ticket["id"], spec)
        self.assertEqual(plan["configuration_lineage"]["profile"], key)
        self.assertEqual(plan["configuration_lineage"]["components"][key], "profile")
        run = self.approve(plan)
        page = perform(self.project, "profile-versions", {"limit": 1})
        self.assertEqual(len(page["versions"]), 1)
        self.assertTrue(page["next_after"])
        self.assertTrue(perform(self.project, "profile-versions", {"after": page["next_after"]})["versions"])
        perform(self.project, "profile-default", {"version_id": None})
        perform(self.project, "profile-retire", {"version_id": key})
        with self.assertRaisesRegex(ValueError, "retired"):
            planner.make_plan(self.project, ticket["id"], spec)
        self.assertEqual(perform(self.project, "profile-version", {"version_id": key}), dict(id=key, version=1, kind="profile", definition=pin["definition"]))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        self.assertEqual(foundation.read(self.project, run)["configuration_lineage"]["profile"], key)

    def fixture(self):
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"]:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        self.project.joinpath("source.txt").write_text("NEEDLE source fact\nEXCLUDED-SOURCE-LINE\n", encoding="utf-8")
        self.git(self.project,"add","source.txt")
        self.git(self.project,"commit","-qm","targeted source")
        cli = self.workspace / "codex"
        cli.write_text(f"#!{sys.executable}\n" + '''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read()
 out=Path(sys.argv[sys.argv.index('--output-last-message')+1])
 if 'PRIVATE-JOB' in text:
  out.write_text('PRIVATE-PLANTED-FACT')
 elif 'PUBLIC-JOB' in text:
  out.write_text('NEEDLE public fact\\nUNSELECTED-PUBLIC-LINE\\n<thinking>NEEDLE secret reasoning</thinking>')
 elif 'PRIMARY-JOB' in text:
  out.write_text('primary passed')
 elif 'EXTRA-JOB' in text:
  raise AssertionError('optional job should not run')
 else:
  assert 'NEEDLE public fact' in text and 'NEEDLE source fact' in text
  assert all(x not in text for x in ['PRIVATE-PLANTED-FACT','UNSELECTED-PUBLIC-LINE','EXCLUDED-SOURCE-LINE','secret reasoning'])
  if 'structured_restart' not in text:
   sys.exit(9)
  assert 'fresh-activation-not-native-resume' in text and 'failed' in text
  out.write_text('verified structured handoff')
''', encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        return ticket, patched_environment({"APOLLO_CODEX_EXECUTABLE":str(cli),"CODEX_HOME":str(home)})

    def job(self, key, seat, instruction, **fields):
        return dict(id=key, seat=seat, kind="harness", instruction=instruction, paths=["source.txt"], timeout_seconds=30, **fields)

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle fixture")
    def test_distinct_seat_targeted_handoff_restart_and_derived_memory(self):
        ticket, env = self.fixture()
        jobs = [self.job("private","worker-2","PRIVATE-JOB"), self.job("public","worker-3","PUBLIC-JOB"),
                self.job("reader","coordinator-1","Read the selected fact", needs=["private","public"], disclose=["public"],
                         retrieval_query="NEEDLE", restart_context="structured")]
        with env, patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project,ticket["id"],dict(jobs=jobs,work_contract=dict(max_activations=4),
                                     review=dict(authors=["private","public","reader"], criteria=[dict(id="reader-result", requested="Review selected evidence", evidence=["reader"])])))
            run = self.approve(plan)
            failed = scheduler.execute(self.project,run)
            self.assertEqual(failed["state"],"failed",failed)
            self.assertEqual(failed["jobs"]["reader"]["state"], "failed")
            self.assertTrue(failed["jobs"]["reader"]["attempts"][0]["reason"].startswith("Harness exited with code 9"))
            view = runs.perform(self.project,"memory",dict(id=run,job="reader",query="NEEDLE"))
            self.assertNotIn("PRIVATE-PLANTED-FACT",json.dumps(view))
            self.assertNotIn("secret reasoning",json.dumps(view))
            evidence = view["view"]["archive"]
            report = next(item for item in evidence if item["kind"] == "retained-handoff")
            source = next(item for item in evidence if item["kind"] == "committed-source")
            first = dict(kind="finding",evidence=[dict(artifact=report["id"],line=1)],opposes=[])
            opposing = dict(kind="counterexample",evidence=[dict(artifact=source["id"],line=1)],opposes=[digest(first)])
            saved = runs.perform(self.project,"memory-save",dict(id=run,job="reader",approval=view["id"],claims=[first,opposing]))
            self.assertEqual(memory.load(self.project,run,"reader",saved["id"])["claims"][1]["opposes"],[digest(first)])
            with self.assertRaises(ValueError):
                memory.load(self.project,run,"private",saved["id"])
            with self.assertRaises(ValueError):
                memory.save(self.project,run,"reader",approval=view["id"],claims=[dict(first,evidence=[dict(artifact="0"*64,line=1)])])
            queued = recovery.control(self.project,run,"retry",revision=failed["revision"],job="reader",dispatch=False)
            self.assertEqual(queued["control"]["outcome"], "accepted")
            record = queued["control"]["structured_restart"]
            forged = copy.deepcopy(record)
            forged["manifest"]["previous"][0]["start"] = "wrong-event"
            forged["id"] = digest(forged["manifest"])
            reader = next(job for job in plan["jobs"] if job["id"] == "reader")
            with journal.connection(journal.location(self.project)) as db:
                with self.assertRaisesRegex(ValueError, "history changed"):
                    continuation.require_checkpoint(self.project, db, run, plan, reader, forged)
                self.assertEqual(sum(contracts.counts(db, run).values()), 3)
            restarted = dict(scheduler.execute(self.project,run,expected=queued["control"]["event"]), control=queued["control"])
            self.assertEqual(restarted["state"],"completed",restarted)
            self.assertEqual(restarted["control"]["structured_restart"]["manifest"]["previous"][0]["state"],"failed")
            final = foundation.read(self.project,run)
            self.assertEqual(final["claimed"],4)
            self.assertEqual(len({a["agent"] for a in final["attempts"]}),3)
            self.assertEqual(final["participation"]["missing"],[])
            self.assertEqual(final["coverage"],"complete")
            from run_engine import review
            self.assertEqual(review.inspect(self.project,run)["handoff"]["issues"],[])
            with self.assertRaises(ValueError):
                memory.load(self.project,run,"reader",saved["id"])
            self.assertTrue(memory.remove(self.project,run,"reader",saved["id"])["removed"])
            with self.assertRaises(ValueError):
                memory.load(self.project,run,"reader",saved["id"])
            current = self.run_cli(run,"--memory","reader","--query","NEEDLE")
            self.assertEqual(current["id"],memory.inspect(self.project,run,"reader")["id"])
            # Retained original still exists after removing the derived record.
            original = restarted["jobs"]["public"]["attempts"][0]["id"]
            self.assertTrue(scheduler.attempt_path(self.project,run,original).joinpath("candidate.txt").is_file())
            scheduler.attempt_path(self.project,run,original).joinpath("candidate.txt").write_text("tampered",encoding="utf-8")
            with self.assertRaises(ValueError):
                memory.inspect(self.project,run,"reader")

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle fixture")
    def test_optional_leaf_is_not_dispatched_when_required_reserve_fills_budget(self):
        ticket, env = self.fixture()
        jobs = [self.job("extra","worker-2","EXTRA-JOB"), self.job("primary","worker-3","PRIMARY-JOB")]
        with env, patch.object(adapters, "PROBE_TIMEOUT", 20):
            plan = planner.make_plan(self.project,ticket["id"],dict(jobs=jobs,work_contract=dict(
                participation="minimum",required_jobs=["primary"],max_activations=1)))
            run = self.approve(plan)
            with patch.object(preparation, "readiness", wraps=preparation.readiness) as readiness:
                result = scheduler.execute(self.project,run)
            self.assertEqual(readiness.call_args.kwargs["only"], {"primary"})
            self.assertEqual(result["state"],"completed",result)
            self.assertEqual(result["jobs"]["extra"]["state"],"skipped")
            self.assertEqual(result["jobs"]["extra"]["attempts"],[])
            self.assertEqual(foundation.read(self.project,run)["participation"]["optional_skipped"],["extra"])
