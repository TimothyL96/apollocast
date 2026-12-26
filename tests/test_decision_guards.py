"""Conservative counting, controlled re-presentation and exact protected trees."""
import copy
import json
from types import SimpleNamespace
from unittest import TestCase, mock

from run_engine import adapters, ballots, collective, journal, planner, process, review, scheduler, selection
from tests.codex_fixture import mock_invocation
from team_builder.model import new_seat
from team_builder.store import perform
from tests import test_collective_completion
from tool_catalog.checks import digest


class DecisionGuards(TestCase):
    a, b, rejected = ("1" * 64, "2" * 64, "3" * 64)
    first, second, failed = ("a" * 40, "b" * 40, "c" * 40)

    def setUp(self):
        records = [dict(run=run, candidate=dict(target=tree, base="d" * 40), eligible=run != self.rejected)
                   for run, tree in ((self.a, self.first), (self.b, self.second), (self.rejected, self.failed))]
        self.comparison = dict(candidates=records, eligible_runs=[self.a, self.b], evaluator="f" * 64)

    def vote(self, key, *ranking, origins=(), veto=()):
        return dict(voter="judge-" + key, source=key * 64, ranking=list(ranking), veto=list(veto),
                    origins=[item * 64 for item in origins])

    def test_overlapping_sources_collapse_transitively_in_any_order(self):
        votes = [self.vote("4", self.a, origins=["7"]), self.vote("5", self.a, origins=["8"]),
                 self.vote("6", self.a, origins=["7", "8"]), self.vote("9", self.b)]
        for raw in (votes, list(reversed(votes))):
            result = selection.tally(self.comparison, dict(method="preference", ballots=raw, diagnostics=True))
            self.assertEqual(result["scores"], {self.first: 1, self.second: 1})
            self.assertEqual(result["distinct_contributing_sources"], 2)
            self.assertEqual(len(result["diagnostics"]["leave_one_source_out"]), 2)
            self.assertIsNone(result["selected_tree"])
            self.assertEqual(result, selection.tally(self.comparison, result["request"]))
        votes[1]["ranking"] = [self.b]
        changed = selection.tally(self.comparison, dict(method="ranked", ballots=votes))
        self.assertEqual(changed["reason"], "conflicting-reused-source")
        self.assertEqual(changed["scores"][self.first], 0)

    def test_first_choices_require_distinct_support_even_with_rank_points(self):
        ballots = [self.vote("4", self.a, self.b, origins=["7"]),
                   self.vote("5", self.a, self.b, origins=["7"]), self.vote("6", self.a)]
        request = dict(method="ranked", ballots=ballots, safeguards=dict(minimum_first_choices=3))
        result = selection.tally(self.comparison, request)
        self.assertEqual(result["audit"]["first_choice_sources"], 2)
        self.assertEqual(result["reason"], "abstain-too-few-first-choices")
        self.assertIsNone(result["selected_tree"])
        self.assertEqual(selection.tally(self.comparison, result["request"]), result)
        for invalid in (True, 0, 1000):
            with self.assertRaises(ValueError):
                selection.tally(self.comparison, dict(request, safeguards=dict(minimum_first_choices=invalid)))
        ballots[1]["origins"] = []
        self.assertEqual(selection.tally(self.comparison, request)["selected_tree"], self.first)

    def test_weak_lead_minority_and_stability_are_separate_holds(self):
        votes = [self.vote("4", self.a), self.vote("5", self.rejected, self.a), self.vote("6", self.b)]
        policy = dict(method="majority", ballots=votes, safeguards=dict(
            minimum_lead=2, require_stability=True, require_consensus=True))
        result = selection.tally(self.comparison, policy)
        audit = result["audit"]
        self.assertEqual(audit["provisional_tree"], self.first)
        self.assertEqual(audit["selected_success"], "unknown")
        self.assertEqual(audit["protected_eligible_trees"], 2)
        self.assertNotIn(self.failed, result["scores"])
        self.assertEqual(audit["margin"], 1)
        self.assertEqual(audit["dissent"], [dict(voter="judge-6", tree=self.second, kind="alternative")])
        self.assertEqual(audit["holds"], ["abstain-insufficient-lead", "abstain-no-consensus", "abstain-source-sensitive"])
        self.assertEqual(result["selected_runs"], [])
        self.assertIsNone(result["selected_tree"])
        votes[2]["ranking"] = [self.a]
        stable = selection.tally(self.comparison, policy)
        self.assertEqual(stable["selected_tree"], self.first)
        self.assertEqual(stable["audit"]["holds"], [])
        narrow = selection.tally(self.comparison, dict(policy, ballots=votes[:2]))
        self.assertEqual(narrow["reason"], "abstain-source-sensitive")
        self.assertTrue(all(trial["reason"] == "abstain-insufficient-lead"
                            for trial in narrow["diagnostics"]["leave_one_source_out"]))
        votes[2]["ranking"] = []
        self.assertIn("abstain-no-consensus", selection.tally(self.comparison, policy)["audit"]["holds"])

    def test_veto_survives_reuse_and_invalid_fields_fail(self):
        votes = [self.vote("4", self.a), self.vote("5", self.a), self.vote("6", self.b, veto=[self.a])]
        policy = dict(method="preference", ballots=votes, required_voters=["judge-6"], veto_voters=["judge-6"])
        result = selection.tally(self.comparison, policy)
        self.assertEqual(result["selected_tree"], self.second)
        self.assertIn(dict(voter="judge-6", tree=self.first, kind="veto"), result["audit"]["dissent"])
        for options in (None, dict(minimum_lead=True), dict(minimum_lead=257), dict(require_stability="yes"), {"weight": 10}):
            with self.assertRaises(ValueError):
                selection.tally(self.comparison, dict(policy, safeguards=options))
        for bad in ([votes[0]["source"]], ["0" * 64] * 2, [digest(i) for i in range(9)], ["unverified"]):
            with self.assertRaises(ValueError):
                selection.tally(self.comparison, dict(policy, ballots=[dict(votes[0], origins=bad)]))

    def test_each_required_fact_needs_fresh_distinct_executions_for_every_tree(self):
        original, extra = digest("base"), digest("export")
        base = dict(self.comparison, required_checks=[original], verified_checks=[],
                    evaluation_contract=dict(base="d" * 40, goal={}, criteria=[dict(id="original")]))
        extra_pool = copy.deepcopy(base)
        extra_pool.update(evaluator="e" * 64, required_checks=[original, extra], candidates=[], eligible_runs=[])
        extra_pool["evaluation_contract"]["criteria"].append(dict(id="new"))
        investigations = [key * 64 for key in "4567"]
        for index, tree in enumerate((self.first, self.second)):
            runs = investigations[index * 2:index * 2 + 2]
            extra_pool["candidates"].extend(dict(base["candidates"][index], run=key) for key in runs)
            if not index:
                extra_pool["eligible_runs"].extend(runs)
            for check in (original, extra):
                disposition = "fail" if check == extra and index else "pass"
                observations = [dict(run=key, disposition=disposition, receipt=digest([key, check])) for key in runs]
                extra_pool["verified_checks"].append(dict(tree=tree, check=check, observations=observations))
        fact = dict(id="export", check=extra, minimum_runs=2)

        def decide(*facts):
            with mock.patch.object(collective, "compare", side_effect=[base, extra_pool]):
                policy = dict(method="distinguishing-checks", investigations=investigations, required_facts=list(facts))
                return selection.adjudicate(None, [self.a, self.b, self.rejected], self.comparison, policy)

        self.assertEqual(decide(fact)["selected_tree"], self.first)
        short = decide(dict(fact, minimum_runs=3))
        self.assertIsNone(short["selected_tree"])
        self.assertEqual([item["state"] for item in short["distinguishing_matrix"] if "fact" in item],
                         ["pass", "fail"])
        more = dict(id="unmeasured", check=digest("needed"), minimum_runs=1)
        held = decide(fact, more)
        self.assertIsNone(held["selected_tree"])
        self.assertEqual([item["fact"] for item in held["evidence_requests"]], ["unmeasured"] * 2)
        for invalid in (dict(fact, minimum_runs=True), dict(fact, minimum_runs=5), dict(fact, check="claim"),
                        dict(fact, confidence=1)):
            with self.assertRaises(ValueError):
                decide(invalid)
        with self.assertRaises(ValueError):
            decide(fact, dict(fact, id="copy"))
        larger = dict(self.comparison, eligible_runs=[self.a, self.b, self.rejected])
        with self.assertRaisesRegex(ValueError, "eight investigation runs"):
            selection.adjudicate(None, larger["eligible_runs"], larger, dict(
                method="distinguishing-checks", investigations=investigations,
                required_facts=[dict(fact, minimum_runs=3)]))
        first, repeat = extra_pool["verified_checks"][1]["observations"]
        receipt = repeat["receipt"]
        repeat["receipt"] = first["receipt"]
        result = decide(fact)
        self.assertEqual(result["reason"], "missing-distinguishing-evidence")
        self.assertEqual(result["evidence_requests"][0]["additional_runs"], 1)
        repeat.update(receipt=receipt, run=first["run"])
        self.assertIsNone(decide(fact)["selected_tree"])
        repeat.update(disposition="fail", run=investigations[1])
        self.assertEqual(decide(fact)["reason"], "conflicting-distinguishing-checks")

    def test_original_failure_and_fragmented_new_passes_cannot_select(self):
        base = dict(self.comparison, required_checks=["base"], verified_checks=[],
                    evaluation_contract=dict(base="d" * 40, goal={}, criteria=[dict(id="original")]))
        additional = copy.deepcopy(base)
        additional.update(evaluator="e" * 64, required_checks=["base", "extra"])
        additional["evaluation_contract"]["criteria"].append(dict(id="new"))
        x, y = "5" * 64, "6" * 64
        additional["eligible_runs"] = [x]
        additional["candidates"] = [dict(item, run=run) for item, run in zip(base["candidates"], [x, y])]
        for tree, run in ((self.first, x), (self.second, y)):
            for check in ("base", "extra"):
                disposition = "fail" if check == "extra" and run == y else "pass"
                additional["verified_checks"].append(dict(tree=tree, check=check,
                    observations=[dict(run=run, disposition=disposition, receipt=digest([run, check]))]))
        def decide():
            with mock.patch.object(collective, "compare", side_effect=[base, additional]):
                return selection.adjudicate(None, [self.a, self.b, self.rejected], self.comparison,
                                            dict(method="distinguishing-checks", investigations=[x, y]))
        self.assertEqual(decide()["selected_tree"], self.first)
        additional["eligible_runs"] = []
        self.assertEqual(decide()["reason"], "missing-distinguishing-evidence")
        additional["eligible_runs"] = [x]
        additional["verified_checks"][2]["observations"][0]["disposition"] = "fail"
        result = decide()
        self.assertEqual(result["reason"], "conflicting-distinguishing-checks")
        self.assertIsNone(result["selected_tree"])
        self.assertEqual(result["disputed_trees"], [self.second])


class PresentationTests(TestCase):
    setUp = test_collective_completion.CandidateLifecycleTests.setUp
    git = test_collective_completion.CandidateLifecycleTests.git

    def reviewed_ballot(self, prepared, *, favor_first=False, rubric="Compare current candidates"):
        ticket = perform(self.project, "create", dict(title="Compare", criteria=rubric, profile="Checks only"))
        seat = new_seat("worker", "judge", None)
        seat.update(settings=dict(harness="codex", provider="chatgpt"),
                    context=dict(version=1, mode="standard", inputs=["role_instructions"]))
        ticket["team"].update(nodes=[seat], next_id=2, architecture=dict(version=1, groups=[], edges=[]))
        ticket = perform(self.project, "update", ticket)
        job = dict(id="vote", seat="judge", kind="harness", instruction=prepared["instruction"], paths=[])
        spec = dict(jobs=[job], work_contract=dict(max_activations=1, max_attempts_per_job=1),
                    review=dict(authors=["vote"], criteria=[dict(id="valid", requested="Check ballot", evidence=["vote"])]))
        plan = planner.make_plan(self.project, ticket["id"], spec)
        run = digest(plan)
        journal.save_approval(self.project, plan, run)

        def adapter(seat, *, prompt, **kwargs):
            supplied = json.loads(prompt.split("\n\n")[-1])
            self.assertNotIn("source", supplied)
            self.assertNotIn("dependencies", supplied)
            manifest = json.loads(supplied["job"].split("\n")[-1])
            self.assertEqual(manifest, prepared["manifest"])
            order = [item["run"] for item in manifest["candidates"]]
            value = dict(version=1, kind="candidate-ballot", pool=manifest["pool"],
                         ranking=order if favor_first else sorted(order), veto=[])
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile="fixture", capture_stdout=False, source_blind=False,
                                   content=json.dumps(value).encode())

        def execute(invocation, *, output, started, **kwargs):
            self.assertTrue(started())
            output.write_bytes(invocation.content)
            return "passed", None

        with mock.patch.object(planner, "readiness", return_value={"vote": {"ready": True}}), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter)), \
                mock.patch.object(process, "execute", side_effect=execute):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        handoff = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator", note="Reviewed ballot")
        return dict(run=run, job="vote")

    def test_reverse_presentations_are_separately_reviewed_and_never_add_weight(self):
        pool = ["1" * 64, "2" * 64]
        comparison = dict(evaluator="f" * 64, eligible_runs=pool, candidates=[
            dict(run=key, candidate=dict(target=key[:40]), eligible=True, criteria={"check": "passed"}) for key in pool])
        with mock.patch.object(collective, "compare", return_value=comparison):
            prompt = ballots.prepare(self.project, pool)
            reverse = ballots.prepare(self.project, pool, reverse=True)
            from team_builder import runs
            from run_engine import cli
            import argparse
            import io
            from contextlib import redirect_stdout
            args = dict(id=pool[0], alternatives=pool[1:], reverse=True)
            self.assertEqual(runs.perform(self.project, "candidate-ballot-input", args), reverse)
            with self.assertRaises(ValueError):
                runs.perform(self.project, "candidate-ballot-input", dict(args, reverse=1))
            parser = argparse.ArgumentParser()
            cli.configure(parser, "run")
            parser.set_defaults(command="run")
            command = parser.parse_args([pool[0], "--ballot-input", pool[1], "--reverse-ballot"])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.execute(command, self.project), 0)
            self.assertEqual(json.loads(output.getvalue()), reverse)
            self.assertEqual(prompt["pool"], reverse["pool"])
            self.assertEqual(prompt["manifest"]["candidates"][::-1], reverse["manifest"]["candidates"])
            with self.assertRaises(ValueError):
                ballots.prepare(self.project, pool, reverse=1)
            primary = self.reviewed_ballot(prompt)
            matching = self.reviewed_ballot(reverse)
            biased = self.reviewed_ballot(reverse, favor_first=True)
            changed = self.reviewed_ballot(reverse, rubric="Use another rubric")
            policy = dict(method="preference", report_ballots=[primary], reverse_ballots=[matching])
            scoped = dict(policy, specialists={"judge": "worker"})
            verified = selection.preview(self.project, pool, scoped)
            self.assertEqual(verified["outcome"]["audit"]["specialists"][0]["state"], "matched")
            self.assertEqual(verified["outcome"]["selected_runs"], [pool[0]])
            saved = selection.save(self.project, pool, scoped, approval=verified["id"])
            self.assertTrue(selection.load(self.project, pool[0], saved["id"])["current"])
            for roles in ({"judge": "reviewer"}, {"absent": "worker"}):
                held = selection.preview(self.project, pool, dict(policy, specialists=roles))["outcome"]
                self.assertIsNone(held["selected_tree"])
                self.assertEqual(held["reason"], "abstain-unconfirmed-specialist")
                checked = dict(selected_tree=pool[0][:40], selected_runs=[pool[0]], request={},
                               missing_trees=[], disputed_trees=[])
                selection.assess_preference(checked, held, {key[:40] for key in pool}, [pool[0][:40]], "use-checks")
                self.assertIsNone(checked["selected_tree"])
            result = selection.preview(self.project, pool, policy)
            outcome = result["outcome"]
            self.assertEqual(outcome["selected_runs"], [pool[0]])
            self.assertEqual(outcome["distinct_contributing_sources"], 1)
            self.assertEqual(outcome["audit"]["order_checks"][0]["state"], "matched")
            saved = selection.save(self.project, pool, policy, approval=result["id"])
            self.assertTrue(selection.load(self.project, pool[0], saved["id"])["current"])
            for refs, expected in (([biased], "preference-changed"), ([changed], "rubric-changed"), ([], "missing")):
                decision = selection.preview(self.project, pool, dict(policy, reverse_ballots=refs))["outcome"]
                self.assertIsNone(decision["selected_tree"])
                self.assertEqual(decision["audit"]["order_checks"][0]["state"], expected)
                self.assertEqual(decision["reason"], "abstain-unconfirmed-order-repeat")
            with self.assertRaisesRegex(ValueError, "exact pool instruction"):
                selection.preview(self.project, pool, dict(policy, reverse_ballots=[primary]))
            attempt = outcome["reverse_sources"][0]["attempt"]
            path = scheduler.attempt_path(self.project, matching["run"], attempt) / "candidate.txt"
            path.write_bytes(path.read_bytes() + b" ")
            self.assertFalse(selection.load(self.project, pool[0], saved["id"])["current"])
