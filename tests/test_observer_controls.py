"""Exact active-slot interventions, scope, authority and activation limits."""
import json
from unittest import TestCase

from run_engine import collective, contracts, graph, journal, recovery, review, trace
from team_builder import model, runs
from team_builder.store import perform
from tests import test_quorum


class ObserverControls(TestCase):
    Fixture = test_quorum.QuorumTests
    setUp = Fixture.setUp
    prepare = Fixture.prepare
    git = Fixture.git
    new_project = Fixture.new_project
    assignment = Fixture.assignment
    approve = Fixture.approve
    child = Fixture.child
    run_cli = Fixture.run_cli
    setup_plan = Fixture.setup_plan
    request_plan = Fixture.request_plan
    plan = Fixture.plan
    execute = Fixture.execute

    def observed(self):
        ticket, spec = self.request_plan()
        team = ticket["team"]
        seat = model.new_seat("worker", "advisor", None)
        seat.update(custom_role=dict(label="Scoped advisor", behaviors=["observe"]))
        team["nodes"].append(seat)
        team["next_id"] += 1
        architecture = team["architecture"]
        for key in ("fast", "late"):
            architecture["edges"].append(dict(id="monitor-" + key, source=key, target="advisor",
                                              kind="observe", pass_on="none"))
        architecture["observers"] = [dict(seat="advisor", mode="advisory", cadence="live",
            events=["attempt-started"], limit=100, controls=dict(audience="operator",
            actions=["cancel-slot"], max_activations=0, max_interventions=1))]
        for job in spec["jobs"][:3]:
            job["request_payload"] = "addressed"
        return perform(self.project, "update", ticket), spec

    def test_scoped_cancellation_requires_exact_operator_and_consumes_allowance(self):
        ticket, spec = self.observed()
        plan = self.plan(ticket, spec)
        recorded = []

        def active(run, key):
            if key not in ("fast", "late"):
                return
            args = dict(id=run, observer="advisor", job=key)
            if key == "late":
                with self.assertRaisesRegex(ValueError, "intervention limit"):
                    runs.perform(self.project, "observer-cancel-slot", args)
                recorded.append("held")
                return
            preview = runs.perform(self.project, "observer-cancel-slot", args)
            self.assertEqual(preview, self.run_cli(run, "--observer-cancel-slot", "advisor", key))
            self.assertNotIn("PRIVATE", json.dumps(preview))
            for invalid in (dict(observer="reader"), dict(job="reader"), dict(approval="0" * 64)):
                with self.assertRaises(ValueError):
                    runs.perform(self.project, "observer-cancel-slot", dict(args, **invalid))
            with self.assertRaisesRegex(ValueError, "exact active slot"):
                recovery.control(self.project, run, "cancel-slot", revision=preview["action"]["revision"],
                                 job=key, observer_proposal=dict(preview, subject="reader"))
            control = runs.perform(self.project, "observer-cancel-slot", dict(args, approval=preview["id"]))["control"]
            self.assertEqual(control["observer_proposal"], preview)
            with self.assertRaises(ValueError):
                collective.cancel_observed(self.project, run, "advisor", key, preview["id"])
            recorded.append(control)

        raw = json.dumps(dict(version=2, requests=[dict(job=key, message="PRIVATE-" + key)
                                                   for key in ("fast", "late")], report="PRIVATE"))
        run, result, prompts = self.execute(plan, late_wait=False, outputs={"required": raw}, on_active=active)
        self.assertEqual([item["job"] for item in prompts[0]["dependencies"]], ["late"])
        self.assertEqual(result["jobs"]["fast"]["state"], "cancelled")
        self.assertEqual(recorded[1], "held")
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        view = collective.inspect(self.project, run, observer="advisor", limit=100)
        self.assertEqual(view["effects"][0]["approval"], recorded[0]["event"])
        self.assertNotIn("PRIVATE", json.dumps(view))
        self.assertEqual(view["placement"]["actions"], ["cancel-slot"])
        self.assertEqual(view["activations"], [])
        self.assertEqual(view["placement"]["jobs"], [])
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(contracts.counts(db, run)["fast"], 1)
        observations = trace.read(self.project, run, limit=100)["events"]
        self.assertEqual([e["action"] for e in observations if "observer_proposal" in e], ["cancel-slot"])

    def test_actions_and_activation_caps_are_independent(self):
        ticket, spec = self.observed()
        team = ticket["team"]
        seats = {seat["id"]: seat for seat in team["nodes"]}
        architecture = team["architecture"]
        policy = architecture["observers"][0]
        for change in (dict(mode="passive"), dict(cadence="final"), dict(events=["attempt-passed"])):
            with self.assertRaisesRegex(ValueError, "Observer actions"):
                graph.validate(dict(architecture, observers=[dict(policy, **change)]), seats)
        for change in (dict(actions=["spawn"]), dict(actions=["vote"]), dict(max_interventions=0),
                       dict(max_interventions=True), dict(max_activations=1), dict(audience="all")):
            bad = dict(policy, controls=dict(policy["controls"], **change))
            with self.assertRaisesRegex(ValueError, "Observer actions"):
                graph.validate(dict(architecture, observers=[bad]), seats)
        controls = dict(audience="isolated-observer", actions=[], max_activations=1, max_interventions=0)
        policy["controls"] = controls
        seats["advisor"].update(effective=dict(harness="codex"), effective_context=dict(inputs=["role_instructions"]))
        watch = dict(id="watch", kind="harness", seat="advisor", needs=["fast"], observe_jobs=["fast"])
        jobs = [*spec["jobs"], watch]
        self.assertIsNotNone(graph.observer_inputs(team, jobs, watch))
        with self.assertRaisesRegex(ValueError, "activation limit"):
            graph.observer_inputs(team, jobs + [dict(watch, id="watch-again")], watch)
        target = dict(id="action", seat="reader", adaptive_gate=dict(council=dict(advisors=["watch"])))
        with self.assertRaisesRegex(ValueError, "council voting"):
            graph.observer_inputs(team, jobs + [target], watch)
        plan = dict(assignment=ticket, jobs=jobs, work_contract=dict(required_jobs=["watch"], max_attempts_per_job=2))
        self.assertIn("Observer activation limit", contracts.admission_problem(plan, {"watch": 1}, ["watch"]))
        with self.assertRaisesRegex(ValueError, "excludes this intervention"):
            collective.require_intervention(policy, "retry", [])
