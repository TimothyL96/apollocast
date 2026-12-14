"""G08 follow-up: reusable topology, graph-bound requests and bounded controls."""
import copy
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import graph
from team_builder import configurations, model, store


class PresetTests(TestCase):
    def test_every_graph_preset_is_editable_portable_and_has_no_grants(self):
        self.assertEqual(len(model.GRAPH_PRESETS), 8)
        with closing(sqlite3.connect(":memory:")) as db:
            for name, preset in model.GRAPH_PRESETS.items():
                with self.subTest(name=name):
                    self.assertEqual(model.validate_team(preset), preset)
                    self.assertEqual(store.profile_version(preset), 5)
                    self.assertFalse(preset["defaults"])
                    self.assertTrue(all(not node["tools"] and not node["settings"] and not node["scope"]
                                        for node in preset["nodes"]))
                    pinned = configurations.pin(db, preset)
                    restored, _ = configurations.restore(db, pinned["id"])
                    self.assertEqual(configurations.signature(restored), configurations.signature(preset))
                    restored["nodes"][0]["instructions"] = "My custom guidance"
                    self.assertNotEqual(restored, preset)
                    self.assertEqual(model.validate_team(restored), restored)
            self.assertEqual(len(model.GRAPH_PRESETS["Graph / Focused solo"]["nodes"]), 1)
            self.assertEqual(len(graph.observers(model.GRAPH_PRESETS["Graph / Bounded hybrid"])), 1)
            self.assertEqual(graph.observers(model.GRAPH_PRESETS["Graph / Independent challenge"]), [])

    def test_new_builtin_does_not_shadow_old_user_profile(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE profiles(name TEXT PRIMARY KEY,team TEXT NOT NULL)")
            name = "Graph / Focused solo"
            old = model.LEGACY_PRESETS["Delivery"]
            db.execute("INSERT INTO profiles VALUES (?,?)", (name, json.dumps(old)))
            self.assertEqual(store.profile(db, name), old)
            with self.assertRaises(store.Missing):
                store.profile(db, name.lower())
            self.assertEqual(store.profile(db, "Delivery"), old)


class RetryPolicyTests(TestCase):
    from tests.test_run_engine import RunEngineTests as Fixture
    setUp = Fixture.setUp
    prepare = Fixture.prepare
    git = Fixture.git
    new_project = Fixture.new_project
    scope_job = Fixture.scope_job
    assignment = Fixture.assignment
    approve = Fixture.approve
    run_cli = Fixture.run_cli
    child = Fixture.child

    def spec(self, mode="rule", max_retries=2, cooldown=0, repeated=2, max_activations=3):
        from run_engine import planner
        ticket = self.assignment()
        before = self.git(self.project, "rev-parse", "HEAD")
        (self.project / "source.txt").write_text("changed fixture", encoding="utf-8")
        self.git(self.project, "add", "source.txt")
        self.git(self.project, "commit", "-qm", "Change fixture")
        job = self.scope_job()
        job["input"].update(base=before, allowed=["fixture.json"])
        spec = dict(jobs=[job], work_contract=dict(max_activations=max_activations),
                    retry_policy=dict(mode=mode, jobs=[job["id"]], max_retries=max_retries,
                                      cooldown_seconds=cooldown, repeat_failure_limit=repeated))
        return ticket, spec

    def test_rule_step_uses_actual_scheduler_and_stops_repeated_failure(self):
        from run_engine import journal, planner, policy, recovery, scheduler, trace
        from team_builder import runs
        ticket, spec = self.spec()
        plan = planner.make_plan(self.project, ticket["id"], spec)
        run = self.approve(plan)
        self.assertIsNone(policy.inspect(self.project, run)["action"])
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        proposed = policy.inspect(self.project, run)
        self.assertEqual(proposed["action"]["job"], "scope")
        self.assertEqual(proposed, self.run_cli(run, "--policy"))
        self.assertEqual(proposed, runs.perform(self.project, "policy-preview", dict(id=run)))
        with self.assertRaises(ValueError):
            policy.advance(self.project, run, "0" * 64)
        result = policy.advance(self.project, run, proposed["digest"])
        self.assertEqual(result["control"]["outcome"], "accepted")
        self.assertEqual(result["control"]["policy_proposal"], proposed["digest"])
        self.assertEqual(result["state"], "failed")
        with self.assertRaisesRegex(ValueError, "relabeled"):
            recovery.control(self.project, run, "retry", revision=proposed["revision"], job="scope",
                             policy_proposal="0" * 64, dispatch=False)
        stopped = policy.inspect(self.project, run)
        self.assertIsNone(stopped["action"])
        self.assertIn("circuit breaker", stopped["blocked"][0]["reason"])
        with self.assertRaises(ValueError):
            policy.advance(self.project, run, proposed["digest"])
        self.assertEqual(len(journal.status(self.project, run)["jobs"]["scope"]["attempts"]), 2)
        events = trace.read(self.project, run, limit=100)["events"]
        self.assertIn(proposed["digest"], [event.get("policy_proposal") for event in events])

    def test_policy_propose_only_and_cooldown_and_capacity(self):
        from run_engine import planner, policy, scheduler
        ticket, spec = self.spec(mode="propose")
        plan = planner.make_plan(self.project, ticket["id"], spec)
        run = self.approve(plan)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        proposed = policy.inspect(self.project, run)
        self.assertIsNotNone(proposed["action"])
        with self.assertRaisesRegex(ValueError, "Propose-only"):
            policy.advance(self.project, run, proposed["digest"])
        # Different frozen policy, same actual task. No mutation of old approval.
        spec["retry_policy"].update(mode="rule", cooldown_seconds=3600)
        second = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, second)["state"], "failed")
        blocked = policy.inspect(self.project, second)
        self.assertIn("cooldown", blocked["blocked"][0]["reason"])
        spec["retry_policy"]["cooldown_seconds"] = 0
        spec["work_contract"]["max_activations"] = 1
        third = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, third)["state"], "failed")
        blocked = policy.inspect(self.project, third)
        self.assertIn("limit", blocked["blocked"][0]["reason"])

    def test_foreground_controller_stops_at_exact_repeat_guard(self):
        from run_engine import journal, planner, policy, scheduler
        ticket, spec = self.spec(repeated=3)
        run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        proposal = policy.inspect(self.project, run)
        driven = self.run_cli(run, "--run-policy", proposal["digest"])
        self.assertEqual(len(driven["steps"]), 2)
        self.assertTrue(all(step["outcome"] == "accepted" for step in driven["steps"]))
        self.assertIsNone(driven["current"]["action"])
        self.assertEqual(len(journal.status(self.project, run)["jobs"]["scope"]["attempts"]), 3)
        with self.assertRaises(ValueError):
            policy.drive(self.project, run, proposal["digest"])

    def test_automatic_rule_retries_within_same_approval_and_stops(self):
        from run_engine import journal, planner, policy, scheduler, trace
        ticket, spec = self.spec(mode="automatic", repeated=3)
        run = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        stopped = policy.inspect(self.project, run)
        self.assertEqual(stopped["used_steps"], 2)
        self.assertIsNone(stopped["action"])
        status = journal.status(self.project, run)
        self.assertEqual(len(status["jobs"]["scope"]["attempts"]), 3)
        auto = [e for e in trace.read(self.project, run, limit=100)["events"] if "automatic_policy" in e]
        self.assertEqual(len(auto), 2)
        self.assertTrue(all(e["automatic_policy"]["job"] == "scope" for e in auto))
        # Repeated Start cannot advance a settled run or charge more claims.
        self.assertIsNone(policy.automatic_step(self.project, run, "stale"))
        scheduler.execute(self.project, run)
        self.assertEqual(len(journal.status(self.project, run)["jobs"]["scope"]["attempts"]), 3)

    def test_automatic_rule_holds_on_cooldown_and_protected_capacity(self):
        from run_engine import journal, planner, policy, scheduler
        ticket, spec = self.spec(mode="automatic", cooldown=3600)
        first = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, first)["state"], "failed")
        self.assertIn("cooldown", policy.inspect(self.project, first)["blocked"][0]["reason"])
        spec["retry_policy"]["cooldown_seconds"] = 0
        spec["work_contract"]["max_activations"] = 1
        second = self.approve(planner.make_plan(self.project, ticket["id"], spec))
        self.assertEqual(scheduler.execute(self.project, second)["state"], "failed")
        self.assertIn("limit", policy.inspect(self.project, second)["blocked"][0]["reason"])
        for run in (first, second):
            self.assertEqual(len(journal.status(self.project, run)["jobs"]["scope"]["attempts"]), 1)

    def test_policy_is_frozen_and_cannot_retry_nonleaf_or_without_contract(self):
        from run_engine import planner, policy
        ticket, spec = self.spec()
        plan = planner.make_plan(self.project, ticket["id"], spec)
        invalid = copy.deepcopy(plan)
        invalid["retry_policy"]["cooldown_seconds"] += 1
        # Freeze checks the work contract and the policy's structural contract.
        # A syntactically valid change is still a new approved plan digest.
        from tool_catalog.checks import digest
        self.assertNotEqual(digest(invalid), digest(plan))
        invalid["retry_policy"]["work_contract_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "changed"):
            policy.require(invalid)
        without = copy.deepcopy(spec)
        del without["work_contract"]
        with self.assertRaisesRegex(ValueError, "work contract"):
            planner.make_plan(self.project, ticket["id"], without)
        with_child = copy.deepcopy(spec)
        with_child["jobs"].append(self.scope_job(job="child", needs=["scope"]))
        with self.assertRaisesRegex(ValueError, "leaves"):
            planner.make_plan(self.project, ticket["id"], with_child)


class DecisionTests(TestCase):
    def test_preferences_dedup_veto_ties_and_exclusion(self):
        from run_engine import selection
        a, b, c, fail = [str(n) * 64 for n in range(1, 5)]
        tree_a, tree_b, tree_fail = [str(n) * 40 for n in range(5, 8)]
        comparison = dict(candidates=[dict(run=run, candidate=dict(target=tree)) for run, tree in
            ((a, tree_a), (b, tree_b), (c, tree_a), (fail, tree_fail))], eligible_runs=[a, b, c])
        def ballot(voter, source, ranking, veto=()):
            return dict(voter=voter, source=source * 64, ranking=ranking, veto=list(veto))
        request = dict(method="ranked", ballots=[ballot("one", "a", [a, c, b]),
                       ballot("copy", "a", [c, a, b]), ballot("two", "b", [b, a])], minimum_sources=2)
        result = selection.tally(comparison, request)
        self.assertEqual(result["reason"], "abstain-tied-or-no-preference")
        self.assertEqual(result["distinct_contributing_sources"], 2)
        self.assertFalse(result["ballots"][1]["counted_source"])
        # A copied preference and a second run of the same tree add no weight.
        majority = dict(request, method="majority")
        self.assertEqual(selection.tally(comparison, majority)["reason"], "abstain-no-strict-majority")
        ballots = request["ballots"] + [ballot("third", "d", [a])]
        self.assertEqual(selection.tally(comparison, dict(majority, ballots=ballots))["selected_tree"], tree_a)
        third = "8"*64
        pool = dict(comparison, candidates=comparison["candidates"] + [
            dict(run=third, candidate=dict(target="9"*40))], eligible_runs=[a,b,c,third])
        ballots.append(ballot("fourth", "e", [third]))
        self.assertEqual(selection.tally(pool, dict(majority, ballots=ballots))["reason"], "abstain-no-strict-majority")
        self.assertEqual(selection.tally(pool, dict(majority, method="preference", ballots=ballots))["selected_tree"], tree_a)
        request["required_voters"] = ["guard"]
        request["veto_voters"] = ["guard"]
        self.assertEqual(selection.tally(comparison, request)["reason"], "missing-required-voters")
        request["ballots"].append(ballot("guard", "c", [b, fail], [a]))
        result = selection.tally(comparison, request)
        self.assertEqual(result["selected_tree"], tree_b)
        self.assertNotIn(tree_fail, result["scores"])
        self.assertEqual(result["vetoed_trees"], [tree_a])
        # Excluding one copy of a tree must not erase a veto on that tree.
        pruned = selection.tally(comparison, dict(request, excluded=[a]))
        self.assertEqual(pruned["vetoed_trees"], [tree_a])
        self.assertEqual(pruned["selected_tree"], tree_b)
        request["ballots"][1]["ranking"] = [b, a]
        self.assertEqual(selection.tally(comparison, request)["reason"], "conflicting-reused-source")
        result = selection.tally(comparison, dict(method="evidence-only", excluded=[b]))
        self.assertEqual(result["selected_runs"], [a, c])
