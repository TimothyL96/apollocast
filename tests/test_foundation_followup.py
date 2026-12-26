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
from tests.codex_fixture import script_help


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

    def test_scoped_import_alias_call_hints_are_not_runtime_resolution(self):
        files = [dict(path=path, blob="a"*40, symbols=foundation.symbols(path, text)) for path, text in [
            ("pkg/main.py", "from .util import demo as go\nimport pkg.util as u\ngo()\nu.demo()\nother.demo()"),
            ("pkg/util.py", "def demo(): pass")]]
        mapped = repository_map.build(files, "b"*40, query="go")
        self.assertEqual(mapped["lookup"]["files"], ["pkg/main.py", "pkg/util.py"])
        self.assertEqual([c["inferred_definition"]["line"] for c in mapped["calls"]
                          if "inferred_definition" in c], [1, 1])
        self.assertNotIn("inferred_definition", mapped["calls"][-1])
        self.assertEqual(mapped["runtime_resolution"], "unknown")
        self.assertNotIn("inferred_definition", json.dumps(repository_map.build(files[:1], "b"*40)))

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

    def test_field_coverage_admission_intervals_and_static_calls(self):
        models = [dict(state="passed", usage=dict(tokens=dict(input_tokens=9, cached_input_tokens=0))),
                  dict(state="failed", usage=dict(tokens=dict(output_tokens=2)))]
        models[0]["usage"]["reported_cost_usd"] = 0
        models[0]["tool_calls"] = dict(coverage="complete", calls=[dict(kind="acp-permission"), dict(kind="tool")])
        usage = foundation.resource_observation(models, True, [dict(dispatch_cursor=1, references={})])
        self.assertEqual(usage["charge"]["reported_usd"], 0)
        self.assertEqual(usage["charge"]["coverage"], "partial")
        self.assertIsNone(usage["charge"]["estimated_usd"])
        self.assertIsNone(foundation.resource_observation(models[1:], True)["charge"]["reported_usd"])
        self.assertEqual(usage["tools"], dict(local_dispatches=1, local_receipts=0,
                                              native_calls_observed=1, native_attempts_unknown=1))
        fields = usage["fields"]
        self.assertEqual(fields["cached_input_tokens"], dict(reported=0, attempts_reported=1,
                         attempts_missing=1, coverage="partial"))
        self.assertIsNone(fields["cache_creation_input_tokens"]["reported"])
        self.assertEqual(fields["cache_creation_input_tokens"]["coverage"], "unknown")
        self.assertEqual(foundation.resource_observation(models[:1], True)["fields"]["input_tokens"]["coverage"], "complete")
        self.assertEqual(foundation.resource_observation(models[:1], False)["fields"]["input_tokens"]["coverage"], "partial")
        self.assertEqual(foundation.resource_observation([], True)["fields"]["input_tokens"]["coverage"], "not-applicable")
        def e(kind, second):
            return dict(kind=kind, at="2026-01-01T00:00:%02d+00:00" % second)
        events = [e("run-started", 1), e("run-paused", 3), e("run-started", 10), e("run-completed", 14)]
        observed = bottlenecks.admission_time(events, True, "completed")
        self.assertEqual(observed["total_ms"], 6000)
        self.assertEqual(observed["observed_admissions"], 2)
        self.assertIsNone(bottlenecks.admission_time(events[:-1], True, "running")["total_ms"])
        self.assertIsNone(bottlenecks.admission_time(events, False, "completed")["total_ms"])
        self.assertIsNone(bottlenecks.admission_time([e("run-started", 1), e("run-interrupted", 3),
                                                   e("run-paused", 10)], True, "paused")["total_ms"])
        parsed = foundation.symbols("pkg/main.py", "class Demo:\n def run(self):\n  self.worker.go()\n  getattr(self, 'other')()\n")
        self.assertIn("Demo.run", [item.get("qualified_name") for item in parsed["items"]])
        self.assertTrue(all(call["resolution"] == "unresolved-static-call" for call in parsed["calls"]))
        view = repository_map.build([dict(path="pkg/main.py", blob="a"*40, symbols=parsed)], "b"*40)
        self.assertIn("self.worker.go", [call["callee"] for call in view["calls"]])
        self.assertNotEqual(view["analyzer_key"], repository_map.build(
            [dict(path="pkg/main.py", blob="a"*40, symbols=parsed)], "c"*40)["analyzer_key"])
        missing = foundation.lexical("needle", "needle", 0)
        self.assertEqual(missing["status"], "selection-budget-exhausted")
        self.assertEqual(missing["omitted_matches"], 1)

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
        self.assertEqual(result["occupancy"]["busy_ms"], 7000)
        self.assertEqual(result["occupancy"]["overlap_ms"], 0)
        concurrent = dict(attempts, c=dict(claimed_at=t(2), ended_at=t(7)))
        measured = bottlenecks.occupancy(concurrent, 2, True)
        self.assertEqual(measured["busy_ms"], 9000)
        self.assertEqual(measured["overlap_ms"], 3000)
        self.assertEqual(measured["at_capacity_ms"], 3000)
        self.assertIsNone(bottlenecks.occupancy(concurrent, 1, True)["busy_ms"])
        self.assertIsNone(bottlenecks.occupancy(concurrent, 2, False)["busy_ms"])
        concurrent["c"]["ended_at"] = None
        self.assertIsNone(bottlenecks.occupancy(concurrent, 2, True)["overlap_ms"])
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
        view = foundation.read(self.project, run)
        self.assertEqual(view["configuration_lineage"]["profile"], key)
        task, = view["identities"]
        self.assertEqual(task["profile"], key)
        self.assertIsNone(task["role_sha256"])
        self.assertIsNone(task["role"])

    def fixture(self):
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"]:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        self.project.joinpath("source.txt").write_text("NEEDLE source fact\nEXCLUDED-SOURCE-LINE\n", encoding="utf-8")
        self.git(self.project,"add","source.txt")
        self.git(self.project,"commit","-qm","targeted source")
        cli = self.workspace / "codex"
        cli.write_text(script_help(f"#!{sys.executable}\n" + '''import sys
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
'''), encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        return ticket, patched_environment({"APOLLO_CODEX_EXECUTABLE":str(cli),"CODEX_HOME":str(home)})

    def job(self, key, seat, instruction, **fields):
        return dict(id=key, seat=seat, kind="harness", instruction=instruction, paths=["source.txt"], timeout_seconds=30, **fields)

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle fixture")
    def test_read_only_restart_requires_separate_local_verification(self):
        from run_engine import review
        ticket, env = self.fixture()
        check = self.scope_job(job="verify", seat="reviewer-4", needs=["reader"])
        ticket["team"]["nodes"][3]["tools"] = [check["tool"]]
        ticket = perform(self.project, "update", ticket)
        jobs = [self.job("public", "worker-3", "PUBLIC-JOB"),
                self.job("reader", "coordinator-1", "Read the selected fact", needs=["public"],
                         disclose=["public"], retrieval_query="NEEDLE", restart_context="structured"), check]
        spec = dict(jobs=jobs, preservation=dict(jobs=["public", "reader"], max_captures=3, fallback="settlement"),
                    work_contract=dict(max_activations=4, max_attempts_per_job=2,
                                                verification_reserve={"verify": 1}),
                    review=dict(authors=["public", "reader"], criteria=[dict(
                        id="scope", requested="Check committed paths", evidence=["verify"])]))
        with env, patch.object(adapters, "PROBE_TIMEOUT", 20):
            denied = copy.deepcopy(spec)
            denied["jobs"][1]["paths"] = ["../outside.txt"]
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], denied)
            run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
            initial = scheduler.execute(self.project, run)
            self.assertEqual(initial["state"], "failed")
            before = review.progress_receipt(self.project, run)
            self.assertNotEqual(before["state"], "checks-passed")
            self.assertIsNone(before["checks"][0]["evidence"][0]["attempt"])
            restart = recovery.control(self.project, run, "retry", revision=initial["revision"],
                                       job="reader", dispatch=False)
            self.assertEqual(restart["control"]["outcome"], "accepted")
            result = scheduler.execute(self.project, run)
            self.assertEqual(result["state"], "completed", result)
            final = foundation.read(self.project, run)
            self.assertEqual(final["accounting"]["settled"], 4)
            self.assertEqual(final["participation"]["missing"], [])
            self.assertEqual(final["exposure"]["count"], 2)
            status = memory.preservation_status(self.project, run, "reader")
            self.assertEqual(status["used"], 3, status)
            self.assertEqual(status["remaining"], 0)
            self.assertEqual(len(status["checkpoints"]), 2)
            for record in status["checkpoints"]:
                saved = memory.verify_preservation(self.project, run, "reader", record["id"])
                self.assertEqual(saved["claims_now"], 4)
                self.assertEqual(len(saved["context"]["failures"]), 1)
                self.assertEqual(restart["control"]["event"] in saved["context"]["decisions"],
                                 record["state"] == "passed")
                if saved["claimed_at_capture"] < 4:
                    self.assertIn("verify", saved["context"]["unfinished_required"])
                self.assertEqual("reader" in saved["context"]["unfinished_required"], record["state"] == "failed")
                self.assertIsNotNone(saved["context"]["exposure"])
                self.assertNotIn("NEEDLE", repr(saved))
            self.assertEqual(review.progress_receipt(self.project, run)["state"], "checks-passed")
            with self.assertRaises(ValueError):
                review.progress_receipt(self.project, run, expected=before["id"])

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
            page = runs.perform(self.project,"memory-list",dict(id=run,job="reader",limit=1))
            self.assertEqual(page["records"],[dict(id=saved["id"],status="current")])
            self.assertEqual(memory.catalog(self.project,run,"private")["records"],[])
            self.assertEqual(memory.catalog(self.project,run,"reader",after=saved["id"])["records"],[])
            self.assertEqual(self.run_cli(run,"--memory","reader","--list-memory")["records"],page["records"])
            with self.assertRaises(ValueError):
                memory.catalog(self.project,run,"unknown-job")
            with self.assertRaises(ValueError):
                memory.catalog(self.project,run,"reader",limit=0)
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
                for field in ("role_sha256", "team_sha256", "seat", "task", "contract_sha256"):
                    changed = copy.deepcopy(record)
                    changed["manifest"]["identity"][field] = "0" * 64
                    changed["id"] = digest(changed["manifest"])
                    with self.assertRaisesRegex(ValueError, "identity changed"):
                        continuation.require_checkpoint(self.project, db, run, plan, reader, changed)
                self.assertEqual(sum(contracts.counts(db, run).values()), 3)
            self.assertEqual(record["manifest"]["version"], 3)
            with journal.connection(journal.location(self.project),write=True) as db:
                event = next(journal.matching_events(db,run,kind="plan-approved"))
                original = journal.encoded(event)
                event["details"]["unexpected"] = "changed-prefix"
                db.execute("UPDATE events SET document=? WHERE id=?",(journal.encoded(event),event["id"]))
                with self.assertRaisesRegex(ValueError,"journal prefix changed"):
                    continuation.require_checkpoint(self.project,db,run,plan,reader,record)
                db.execute("UPDATE events SET document=? WHERE id=?",(original,event["id"]))
            self.assertEqual(memory.catalog(self.project,run,"reader")["records"],[dict(id=saved["id"],status="stale-or-unavailable")])
            restarted = dict(scheduler.execute(self.project,run,expected=queued["control"]["event"]), control=queued["control"])
            self.assertEqual(restarted["state"],"completed",restarted)
            self.assertEqual(restarted["control"]["structured_restart"]["manifest"]["previous"][0]["state"],"failed")
            replay = memory.inspect(self.project,run,"reader")["view"]
            self.assertEqual(replay["targeted_selection"]["phase"], "dispatch-recorded")
            self.assertNotIn("PRIVATE-PLANTED-FACT", json.dumps(replay))
            final = foundation.read(self.project,run)
            self.assertEqual(final["claimed"],4)
            self.assertGreater(final["exposure"]["count"], 0)
            self.assertNotIn("PRIVATE-PLANTED-FACT", json.dumps(final["exposure"]))
            self.assertEqual(final["accounting"]["claims"], 4)
            binding = record["manifest"]["identity"]
            self.assertEqual(binding["role"], "coordinator")
            self.assertEqual(binding["team_sha256"], digest(plan["assignment"]["team"]))
            self.assertEqual(binding["contract_sha256"], digest(plan["work_contract"]))
            attempts = [a for a in final["attempts"] if a["job"] == "reader"]
            self.assertEqual(len({a["id"] for a in attempts}), 2)
            for attempt in attempts:
                self.assertEqual({k: attempt[k] for k in binding}, binding)
                self.assertIsNone(attempt["native_session"])
            legacy = copy.deepcopy(record)
            legacy["manifest"]["version"] = 2
            del legacy["manifest"]["identity"]
            legacy["id"] = digest(legacy["manifest"])
            retry = next(a["id"] for a in attempts if a["state"] == "passed")
            with journal.connection(journal.location(self.project)) as db:
                continuation.require_checkpoint(self.project, db, run, plan, reader, legacy,
                                                attempt=retry, historical=True)
                legacy["manifest"]["identity"] = binding
                legacy["id"] = digest(legacy["manifest"])
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    continuation.require_checkpoint(self.project, db, run, plan, reader, legacy,
                                                    attempt=retry, historical=True)
            self.assertEqual(len({a["agent"] for a in final["attempts"]}),3)
            self.assertEqual(final["participation"]["missing"],[])
            self.assertEqual(final["coverage"],"complete")
            from run_engine import review
            self.assertEqual(review.inspect(self.project,run)["handoff"]["issues"],[])
            with self.assertRaises(ValueError):
                memory.load(self.project,run,"reader",saved["id"])
            self.assertTrue(memory.remove(self.project,run,"reader",saved["id"])["removed"])
            self.assertEqual(memory.catalog(self.project,run,"reader")["records"],[])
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
