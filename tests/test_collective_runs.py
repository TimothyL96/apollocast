"""Actual approved scheduler paths for the typed graph checkpoint."""
import copy
import json
import os
import sys
from unittest import TestCase, skipUnless
from unittest.mock import patch

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import adapters, context, graph, planner, process, scheduler, trace
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import script_help
from tests.test_collective_graph import team


class CollectiveRuns(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    run_cli = test_run_engine.RunEngineTests.run_cli
    child = test_run_engine.RunEngineTests.child

    def graph_assignment(self):
        ticket = self.assignment()
        ticket["team"] = team()
        for node in ticket["team"]["nodes"]:
            node["needs"] = []
        return perform(self.project, "update", ticket)

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_rootless_private_and_correlated_exchange(self):
        ticket = self.graph_assignment()
        for node in ticket["team"]["nodes"]:
            node["settings"] = dict(harness="codex", provider="chatgpt")
        ticket["team"]["nodes"][2]["context"] = dict(version=1, mode="standard", inputs=[])
        ticket = perform(self.project, "update", ticket)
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
  out.write_text('PLANTED_PRIVATE')
 elif 'OBSERVE-JOB' in text:
  import json
  supplied=json.loads(text.split('\\n\\n')[-1])
  assert 'PLANTED_PRIVATE' not in text and 'PLANTED_REQUEST' not in text and 'PLANTED_REPLY' not in text, text
  assert set(supplied['observer_metadata']['jobs']) == {'ask'}, supplied
  assert {e['subject'] for e in supplied['observer_metadata']['events']} == {'alpha'}, supplied
  assert 'source' not in supplied and 'dependencies' not in supplied, supplied
  out.write_text('Observed selected lifecycle only')
 elif 'ASK-JOB' in text:
  out.write_text('PLANTED_REQUEST')
 elif 'RESPOND-JOB' in text:
  assert 'PLANTED_REQUEST' in text and 'PLANTED_PRIVATE' not in text, text
  out.write_text('answer PLANTED_REPLY')
 else:
  assert 'PLANTED_REPLY' in text and 'PLANTED_PRIVATE' not in text, text
  out.write_text('Verified reply')
'''), encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        def job(key, seat, instruction, **extra):
            return dict(id=key, seat=seat, kind="harness", instruction=instruction, paths=[], timeout_seconds=60, **extra)
        jobs = [job("secret", "alpha", "PRIVATE-JOB"), job("ask", "alpha", "ASK-JOB"),
                job("respond", "beta", "RESPOND-JOB", needs=["secret", "ask"], disclose=["ask"], routes={"ask":{"kind":"request"}}),
                job("read", "alpha", "Use response", needs=["respond"], disclose=["respond"], retrieval_query="answer", routes={"respond":{"kind":"reply","request":"ask"}}),
                job("observe", "watch", "OBSERVE-JOB", needs=["ask", "secret", "respond"], observe_jobs=["ask"])]
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(cli), "CODEX_HOME": str(home)}), patch.object(adapters, "PROBE_TIMEOUT", 20):
            spec = dict(jobs=jobs, work_contract=dict(max_activations=5),
                        review=dict(authors=[job["id"] for job in jobs], criteria=[dict(id="all", requested="Verify selected reports", evidence=[job["id"] for job in jobs])]))
            plan = planner.make_plan(self.project, ticket["id"], spec)
            graph.require_plan(plan)
            denied = copy.deepcopy(spec)
            denied["jobs"][2]["disclose"].append("secret")
            with self.assertRaisesRegex(ValueError, "directional content"):
                planner.make_plan(self.project, ticket["id"], denied)
            unbounded = copy.deepcopy(spec)
            del unbounded["work_contract"]
            with self.assertRaisesRegex(ValueError, "cumulative work contract"):
                planner.make_plan(self.project, ticket["id"], unbounded)
            for key, value in (("observe_jobs", ["respond"]), ("paths", ["source.txt"]), ("disclose", ["ask"])):
                invalid = copy.deepcopy(spec)
                invalid["jobs"][-1][key] = value
                with self.assertRaises(ValueError):
                    planner.make_plan(self.project, ticket["id"], invalid)
            run = self.approve(plan)
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(context.content_dependencies(plan["jobs"][2]), ["ask"])
        view = trace.read(self.project, run, limit=100)
        records = [h for e in view["events"] for h in e.get("handoffs", []) if h["phase"] == "dispatched"]
        self.assertEqual({h["approved_route"]["kind"] for h in records}, {"request", "reply"})
        self.assertEqual(len({h["approved_route"]["correlation"] for h in records}), 1)
        self.assertEqual({h["origin"]["job"] for h in records}, {"ask", "respond"})
        self.assertNotIn("PLANTED_PRIVATE", json.dumps(view))
        observed = [e["observer_metadata"] for e in view["events"] if "observer_metadata" in e]
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0]["jobs"], ["ask"])
        self.assertGreater(observed[0]["events"], 0)
        from run_engine import review
        self.assertEqual(review.inspect(self.project, run)["handoff"]["issues"], [])

    def test_observer_ownership_preserves_metadata_only_scope(self):
        from run_engine import task_context, task_continuity, task_inbox, tasks
        from team_builder import runs

        ticket = self.graph_assignment()
        for node in ticket["team"]["nodes"]:
            node["settings"] = dict(harness="codex", provider="chatgpt")
        ticket["team"]["nodes"][2]["context"] = dict(version=1, mode="standard", inputs=[])
        ticket = perform(self.project, "update", ticket)
        task = tasks.create(self.project, title="Watch reports", assignment=ticket["id"], agent="watch",
                            role_version=tasks.assigned_role(self.project, ticket["id"], "watch"))
        key = task["id"]
        note = task_context.change_note(self.project, key, task["revision"], text="Private note")
        selected = [note["id"]]
        preview = task_context.inspect(self.project, key, selected=selected)
        task_context.inspect(self.project, key, selected=selected, approval=preview["id"])
        task_continuity.save_decision(self.project, key, revision=tasks.get_task(self.project, key)["revision"],
                                      summary="Private decision", rationale="Owner only")
        task_inbox.send(self.project, key, conversation=task["conversation"], client_request="watch-input",
                        mode="steer", text="Private instruction")
        jobs = [dict(id="ask", seat="alpha", kind="harness", paths=[], instruction="Report", timeout_seconds=60),
                dict(id="observe", seat="watch", kind="harness", paths=[], instruction="Observe", timeout_seconds=60,
                     needs=["ask"], observe_jobs=["ask"])]
        evidence = ["ask", "observe"]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=2),
                    review=dict(authors=evidence, criteria=[dict(id="all", requested="Review", evidence=evidence)]))
        implicit = planner.make_plan(self.project, ticket["id"], dict(spec, jobs=jobs[::-1]))
        self.assertEqual(tasks.primary_seat(implicit), "alpha")
        plan = planner.make_plan(self.project, ticket["id"], spec, task=key)
        self.assertEqual(tasks.primary_seat(plan), "watch")
        self.approve(plan)
        observer = plan["jobs"][1]
        self.assertEqual(observer["observer_input"]["authority"], "metadata-only-no-intervention")
        self.assertTrue(plan["task_inputs"]["messages"] and plan["task_context"]["notes"] and plan["task_decisions"])
        self.assertEqual(scheduler.task_prompt_parts(self.project, plan, observer), ("", "", ""))
        self.assertEqual(runs.plan_view(plan, full_text=True)["task_recipients"], [])
        for isolated in ("managed_reply", "fresh_action"):
            with self.subTest(route=isolated):
                job = {"kind": "harness", "seat": "watch", isolated: {}}
                self.assertEqual(scheduler.task_prompt_parts(self.project, plan, job), ("", "", ""))
        self.assertTrue(all(scheduler.task_prompt_parts(self.project, plan, dict(kind="harness", seat="watch"))))

    def test_pinned_role_restricts_check_without_transferring_the_grant(self):
        from team_builder import configurations
        from team_builder.store import database
        from tool_catalog.checks import SCOPE
        ticket = self.graph_assignment()
        seat = ticket["team"]["nodes"][0]
        seat["custom_role"] = dict(label="Check approved paths", behaviors=["check"], binding="verify",
                                   max_jobs=1, max_attempts_per_job=1, check_tool=SCOPE)
        seat["tools"] = [SCOPE]
        with database(self.project) as db:
            version = configurations.pin(db, ticket["team"])["id"]
            restored, _ = configurations.restore(db, version)
        self.assertEqual(restored["nodes"][0]["custom_role"], seat["custom_role"])
        self.assertFalse(restored["nodes"][0].get("tools"))
        ticket["team"] = restored
        ticket = perform(self.project, "update", ticket)
        spec = dict(jobs=[self.scope_job(seat="alpha")], work_contract=dict(max_attempts_per_job=1))
        with self.assertRaisesRegex(ValueError, "does not grant"):
            planner.make_plan(self.project, ticket["id"], spec)
        ticket["team"]["nodes"][0]["tools"] = [SCOPE]
        ticket = perform(self.project, "update", ticket)
        with self.assertRaisesRegex(ValueError, "role attempt"):
            planner.make_plan(self.project, ticket["id"], dict(spec, work_contract=dict(max_attempts_per_job=2)))
        run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")

    def test_observer_scope_and_final_cadence(self):
        from run_engine import collective
        from team_builder import runs
        from team_builder.model import new_seat
        from tool_catalog.checks import SCOPE
        ticket = self.graph_assignment()
        alpha, beta, watch = ticket["team"]["nodes"]
        beta["custom_role"]["behaviors"] = ["report", "check"]
        for node in (alpha, beta):
            node["tools"] = [SCOPE]
        other = new_seat("worker", "watch-all", None)
        other["custom_role"] = dict(label="Final observer", behaviors=["observe"])
        ticket["team"]["nodes"].append(other)
        arch = ticket["team"]["architecture"]
        arch["edges"][2]["source"] = "branch"
        arch["groups"].append(dict(id="branch-two", label="Second branch", parent="population", members=["beta"]))
        arch["edges"].append(dict(id="global-watch", kind="observe", source="population", target="watch-all", pass_on="none"))
        arch["observers"] = [dict(seat="watch", mode="passive", cadence="live", events=["attempt-passed"], limit=50),
                             dict(seat="watch-all", mode="advisory", cadence="final", events=["attempt-failed", "attempt-passed"], limit=50)]
        ticket = perform(self.project, "update", ticket)
        before = self.git(self.project, "rev-parse", "HEAD")
        (self.project / "source.txt").write_text("Private changed source", encoding="utf-8")
        self.git(self.project, "add", "source.txt")
        self.git(self.project, "commit", "-qm", "Change fixture")
        a = self.scope_job(job="first", seat="alpha")
        b = self.scope_job(job="second", seat="beta")
        b["input"].update(base=before, allowed=["fixture.json"])
        plan = planner.make_plan(self.project, ticket["id"], dict(jobs=[a, b], work_contract=dict(max_activations=2)))
        run = self.approve(plan)
        planned = collective.inspect(self.project, run)
        self.assertEqual(planned["graph"]["coverage"], "planned-only")
        self.assertEqual(len(planned["graph"]["observers"]), 2)
        waiting = collective.inspect(self.project, run, observer="watch-all")
        self.assertEqual(waiting["observations"], [])
        self.assertEqual(waiting["status"], "waiting-for-final-state")
        result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "failed", result)
        local = collective.inspect(self.project, run, observer="watch")
        global_view = collective.inspect(self.project, run, observer="watch-all")
        self.assertEqual({item["subject"] for item in local["observations"]}, {"alpha"})
        self.assertEqual({item["subject"] for item in global_view["observations"]}, {"alpha", "beta"})
        failed = [item for item in global_view["observations"] if item["kind"] == "attempt-failed"]
        self.assertEqual(failed[0]["advice"]["authority"], "operator-proposal-only")
        self.assertNotIn("Private changed source", json.dumps(global_view))
        self.assertEqual(runs.perform(self.project, "collective", dict(id=run, observer="watch")), local)
        self.assertEqual(self.run_cli(run, "--collective", "--observer", "watch"), local)
        with self.assertRaises(ValueError):
            collective.inspect(self.project, run, observer="beta")
        replay = collective.inspect(self.project, run, observer="watch-all", through=waiting["through"])
        self.assertEqual(replay["status"], "waiting-for-final-state")
        self.assertEqual(replay["observations"], [])


class CandidateComparison(TestCase):
    from tests.test_delivery import DeliveryTests as Fixture
    setUp = Fixture.setUp
    git = Fixture.git
    run_candidate = Fixture.run_candidate
    verify_previews = Fixture.verify_previews

    def test_separate_candidate_runs_verified_selection_and_tamper(self):
        from run_engine import collective, edits, review, selection
        from team_builder import runs
        one, status = self.run_candidate(export_count=33)
        self.assertEqual(status["state"], "completed", status)
        two, bad = self.run_candidate(export_count=25)
        self.assertEqual(bad["state"], "failed", bad)
        self.assertNotEqual(one, two)
        compared = collective.compare(self.project, [one, two])
        self.assertEqual(compared["recommendation"], "one-eligible-tree")
        self.assertEqual(compared["eligible_runs"], [one])
        self.assertIsNone(compared["candidates"][0]["human_verdict"])
        self.assertFalse(compared["candidates"][1]["eligible"])
        self.assertEqual(runs.perform(self.project, "candidate-compare", dict(id=one, alternatives=[two])), compared)
        self.assertIsNone(review.inspect(self.project, one)["verdict"])
        selected = selection.preview(self.project, [one, two], dict(method="evidence-only"))
        self.assertEqual(selected["outcome"]["selected_runs"], [one])
        saved = selection.save(self.project, [one, two], dict(method="evidence-only"), approval=selected["id"])
        self.assertTrue(selection.load(self.project, one, saved["id"])["current"])
        self.assertEqual(runs.perform(self.project, "candidate-decision-load", dict(id=one, decision=saved["id"]))["id"], saved["id"])
        excluded = selection.preview(self.project, [one, two], dict(excluded=[one]), parent=saved["id"])
        self.assertIsNone(excluded["outcome"]["selected_tree"])
        excluded = selection.save(self.project, [one, two], dict(excluded=[one]), parent=saved["id"], approval=excluded["id"])
        restored = selection.preview(self.project, [one, two], {}, parent=excluded["id"])
        self.assertEqual(restored["outcome"]["selected_runs"], [one])
        self.assertEqual((self.project / "table.txt").read_bytes(), b"page=25\nexport=25\n")
        self.assertFalse((self.project / "extra.txt").exists())
        with self.assertRaises(ValueError):
            collective.compare(self.project, [one, one])
        attempt = status["jobs"]["edit-table"]["attempts"][0]["id"]
        path = scheduler.attempt_path(self.project, one, attempt) / edits.PATCH
        path.write_bytes(path.read_bytes() + b"tampered\n")
        invalid = collective.compare(self.project, [one, two])
        self.assertEqual(invalid["recommendation"], "none-eligible")
        self.assertFalse(invalid["candidates"][0]["eligible"])
        self.assertFalse(selection.load(self.project, one, saved["id"])["current"])

    def test_verified_conflicting_checks_hold_all_copies_of_same_tree(self):
        from run_engine import collective, edits, selection
        one, good = self.run_candidate(export_count=33)
        two, bad = self.run_candidate(export_count=33, check_exit_override=1)
        self.assertEqual(good["state"], "completed", good)
        self.assertEqual(bad["state"], "failed", bad)
        compared = collective.compare(self.project, [one, two])
        conflict, = compared["protected_conflicts"]
        self.assertEqual({c["candidate"]["target"] for c in compared["candidates"]}, {conflict["tree"]})
        self.assertEqual({(o["run"], o["disposition"]) for o in conflict["observations"]}, {(one,"pass"),(two,"fail")})
        self.assertEqual(compared["eligible_runs"], [])
        selected = selection.preview(self.project, [one, two], dict(excluded=[two]))
        self.assertEqual(selected["outcome"]["reason"], "conflicting-protected-receipts")
        self.assertIsNone(selected["outcome"]["selected_tree"])
        preference = selection.preview(self.project, [one, two], dict(method="preference", excluded=[two],
            ballots=[dict(voter="voter-1", source="1"*64, ranking=[one], veto=[])]))
        self.assertIsNone(preference["outcome"]["selected_tree"])
        # Corrupt the failure's exact candidate proof. It cannot manufacture a veto.
        attempt = bad["jobs"]["edit-table"]["attempts"][0]["id"]
        path = scheduler.attempt_path(self.project, two, attempt) / edits.PATCH
        path.write_bytes(path.read_bytes() + b"tampered\n")
        rechecked = collective.compare(self.project, [one, two])
        self.assertNotIn("protected_conflicts", rechecked)
        self.assertEqual(rechecked["eligible_runs"], [one])
