"""Deterministic controller-series execution and replay through the real scheduler."""

import copy
import json
from unittest import TestCase, mock

from run_engine import collective, contracts, foundation, journal, review, scheduler
from team_builder import model
from team_builder.store import perform
from tests import test_quorum as fixture


class ControllerSeriesTests(TestCase):
    setUp = fixture.QuorumTests.setUp
    prepare = fixture.QuorumTests.prepare
    git = fixture.QuorumTests.git
    new_project = fixture.QuorumTests.new_project
    assignment = fixture.QuorumTests.assignment
    approve = fixture.QuorumTests.approve
    child = fixture.QuorumTests.child
    run_cli = fixture.QuorumTests.run_cli
    plan = fixture.QuorumTests.plan
    execute = fixture.QuorumTests.execute

    def spec(self, *, first="stage1", first_events=None, limit=1):
        ticket = self.assignment()
        keys = ["fast", first, "stage2", "stage3"]
        seats = [model.new_seat("worker", key, None) for key in keys]
        for seat in seats:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
            seat["context"] = dict(version=1, mode="standard", inputs=["role_instructions"])
        ticket["team"].update(nodes=seats, slots=4, next_id=5, architecture=dict(version=1, groups=[], edges=[]))
        ticket = perform(self.project, "update", ticket)
        def stage(key, events):
            return dict(id=key, seat=key, kind="harness", instruction="FIXTURE-" + key, paths=[],
                        needs=["fast"], adaptive_gate=dict(kind="investigate", source="fast", events=events))
        jobs = [dict(id="fast", seat="fast", kind="harness", instruction="FIXTURE-fast", paths=[]),
                stage(first, first_events or ["attempt-passed"]),
                stage("stage2", ["attempt-passed"]), stage("stage3", ["attempt-passed"])]
        spec = dict(jobs=jobs, series=dict(jobs=[first, "stage2", "stage3"], max_activations=limit),
                    work_contract=dict(participation="adaptive", required_jobs=["fast"],
                                       max_activations=4, max_attempts_per_job=1),
                    review=dict(authors=["fast"], criteria=[dict(id="result", requested="Check result", evidence=["fast"])]))
        return ticket, spec

    def gate_events(self, run):
        with journal.connection(journal.location(self.project)) as db:
            return {event["job"]: event for event in journal.matching_events(db, run)
                    if event["kind"] in ("attempt-started", "job-skipped") and "adaptive_gate" in event["details"]}

    def test_proposals_cannot_dispatch_or_spend_reserved_attempts(self):
        from team_builder import runs
        ticket, spec = self.spec()
        run = self.approve(self.plan(ticket, spec))
        request = dict(id=run, kind="stop", options={})
        proposed = runs.perform(self.project, "action-proposal", request)
        self.assertEqual(proposed["preview"], dict(action="cancel"))
        self.assertEqual(proposed["reserve"]["protected_actions"], 3)
        self.assertEqual(proposed, runs.perform(self.project, "action-proposal", request))
        self.assertEqual(runs.perform(self.project, "status", dict(id=run))["state"], "approved")
        for kind, options in (("continue", {}), ("restart", {"job":"fast"}), ("unknown", {}),
                              ("retrieve", {}), ("delegate", {"approval":run}), ("stop", {"job":"fast"}),
                              ("verify", {"checkpoints":[]}), ("merge", {"checkpoints":[{"run":run}]})):
            with self.assertRaises(ValueError):
                runs.perform(self.project, "action-proposal", dict(id=run, kind=kind, options=options))

    def test_limit_and_journal_replay_are_bound_to_prior_stages(self):
        ticket, spec = self.spec()
        plan = self.plan(ticket, spec)
        jobs = {job["id"]: job for job in plan["jobs"]}
        self.assertIn("stage1", jobs["stage2"]["needs"])
        self.assertIn("stage2", jobs["stage3"]["needs"])
        self.assertEqual(contracts.reservation(plan, {})["protected_actions"], 3)
        run, status, _ = self.execute(plan, late_wait=False, readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        events = self.gate_events(run)
        self.assertEqual(events["stage1"]["details"]["adaptive_gate"]["series"]["reason"], "eligible")
        self.assertEqual(events["stage2"]["details"]["adaptive_gate"]["series"]["reason"], "activation-limit")
        self.assertEqual(events["stage2"]["details"]["adaptive_gate"]["series"]["used"], 1)
        self.assertEqual(len(status["jobs"]["stage1"]["attempts"]), 1)
        self.assertFalse(status["jobs"]["stage2"]["attempts"])
        self.assertEqual(foundation.read(self.project, run)["claim_replay"], "pass")
        projection = {node["job"]: node for node in collective.inspect(self.project, run)["execution"]["nodes"]}
        self.assertEqual(projection["stage1"]["series"]["reason"], "eligible")
        self.assertTrue(projection["stage1"]["series"]["selected"])
        self.assertEqual(projection["stage2"]["series"]["reason"], "activation-limit")
        self.assertFalse(projection["stage2"]["series"]["selected"])
        self.assertFalse(any("adaptive" in issue or "series" in issue or "conditional" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))
        with journal.connection(journal.location(self.project), write=True) as db:
            event = events["stage2"]
            event["details"]["adaptive_gate"]["series"]["used"] = 0
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        self.assertTrue(any("adaptive" in issue or "series" in issue or "conditional" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))
        changed = {node["job"]: node for node in collective.inspect(self.project, run)["execution"]["nodes"]}
        self.assertNotIn("series", changed["stage2"])

    def test_skipped_stage_is_not_charged_and_next_can_activate(self):
        ticket, spec = self.spec(first_events=["attempt-failed"])
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, readers=("fast", "stage2"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage2"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        events = self.gate_events(run)
        proof = events["stage2"]["details"]["adaptive_gate"]["series"]
        self.assertEqual(proof["used"], 0)
        self.assertEqual(proof["prior"][0]["state"], "skipped")
        self.assertEqual(proof["reason"], "eligible")

    def test_failed_prior_stage_stops_following_even_with_capacity(self):
        ticket, spec = self.spec(first="bad", limit=2)
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, readers=("fast",))
        self.assertEqual(status["jobs"]["bad"]["state"], "failed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "skipped")
        self.assertEqual(self.gate_events(run)["stage2"]["details"]["adaptive_gate"]["series"]["reason"], "prior-failure")

    def test_peer_fallback_preserves_failure_and_stops_at_first_success(self):
        ticket, spec = self.spec(first="bad", limit=3)
        spec["series"]["first_success"] = True
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, readers=("fast", "stage2"))
        self.assertEqual(status["jobs"]["bad"]["state"], "failed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        proof = self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]
        self.assertEqual((proof["reason"], proof["used"]), ("settled-by-peer", 2))

    def test_invalid_series_is_rejected_before_approval(self):
        ticket, spec = self.spec()
        for policy in (dict(jobs=["stage1"], max_activations=1),
                       dict(jobs=["stage1", "stage1"], max_activations=1),
                       dict(jobs=["stage1", "missing"], max_activations=1),
                       dict(jobs=["fast", "stage1"], max_activations=1),
                       dict(jobs=["stage1", "stage2"], max_activations=0),
                       dict(jobs=["stage1", "stage2"], max_activations=True)):
            with self.subTest(policy=policy):
                changed = copy.deepcopy(spec)
                changed["series"] = policy
                with self.assertRaises(ValueError):
                    self.plan(ticket, changed)

    def test_mixed_observer_then_adaptive_action_share_series_budget(self):
        ticket = self.assignment()
        seats = [model.new_seat("worker", key, None) for key in ("fast", "observer", "action")]
        for seat in seats:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
            watching = seat["id"] == "observer"
            seat["context"] = dict(version=1, mode="standard", inputs=[] if watching else ["role_instructions"])
            seat["custom_role"] = dict(label="Watch" if watching else "Investigate",
                                       behaviors=["observe" if watching else "report"])
        ticket["team"].update(nodes=seats, slots=3, next_id=4, architecture=dict(version=1, groups=[],
            edges=[dict(id="observe", kind="observe", source="fast", target="observer", pass_on="none")],
            observers=[dict(seat="observer", mode="advisory", cadence="live", events=["attempt-passed"], limit=10)]))
        ticket = perform(self.project, "update", ticket)
        def job(key, **extra):
            return dict(id=key, seat=key, kind="harness", instruction="FIXTURE-" + key, paths=[], **extra)
        jobs = [job("fast"), job("observer", needs=["fast"], observe_jobs=["fast"],
                                    observer_trigger=dict(events=["attempt-passed"], minimum=1)),
                job("action", needs=["fast"], adaptive_gate=dict(kind="investigate", source="fast", events=["attempt-passed"]))]
        spec = dict(jobs=jobs, series=dict(jobs=["observer", "action"], max_activations=1),
                    work_contract=dict(participation="adaptive", required_jobs=["fast"], max_activations=3, max_attempts_per_job=1),
                    review=dict(authors=["fast"], criteria=[dict(id="result", requested="Check result", evidence=["fast"])]))
        plan = self.plan(ticket, spec)
        self.assertIn("observer", next(j for j in plan["jobs"] if j["id"] == "action")["needs"])
        run, status, prompts = self.execute(plan, late_wait=False, readers=("observer", "action"))
        self.assertEqual(status["jobs"]["observer"]["state"], "passed")
        self.assertEqual(status["jobs"]["action"]["state"], "skipped")
        self.assertEqual(len(prompts), 1)
        with journal.connection(journal.location(self.project)) as db:
            observed = next(e for e in journal.matching_events(db, run, kind="attempt-started") if e["job"] == "observer")
            skipped = next(e for e in journal.matching_events(db, run, kind="job-skipped") if e["job"] == "action")
        self.assertEqual(observed["details"]["observer_trigger"]["series"]["reason"], "eligible")
        self.assertEqual(skipped["details"]["adaptive_gate"]["series"]["reason"], "activation-limit")
        self.assertNotIn("RESULT-fast", json.dumps(prompts))
        self.assertFalse(any("conditional" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))

    def test_tampered_prior_proof_blocks_next_claim_before_dispatch(self):
        ticket, spec = self.spec(limit=2)
        plan = self.plan(ticket, spec)
        original_claim = scheduler.claim
        changed = []
        def claim(workspace, run, frozen, job, admission, **kwargs):
            if job["id"] == "stage2" and not changed:
                with journal.connection(workspace, write=True) as db:
                    event = next(e for e in journal.matching_events(db, run, kind="attempt-started")
                                 if e["job"] == "stage1")
                    event["details"]["adaptive_gate"]["series"]["used"] = 1
                    db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
                changed.append(True)
            return original_claim(workspace, run, frozen, job, admission, **kwargs)
        with mock.patch.object(scheduler, "claim", side_effect=claim):
            run, status, prompts = self.execute(plan, late_wait=False, readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(changed, [True])
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "blocked")
        self.assertFalse(status["jobs"]["stage2"]["attempts"])
        self.assertNotIn("FIXTURE-stage2", json.dumps(prompts))
        self.assertTrue(any("conditional" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))

    def test_unknown_resource_holds_stage_without_spending_series_budget(self):
        ticket, spec = self.spec()
        spec["jobs"][1]["adaptive_gate"]["resource_gate"] = dict(metric="reported_input_tokens", minimum=1)
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, readers=("fast", "stage2"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage2"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        events = self.gate_events(run)
        first = events["stage1"]["details"]["adaptive_gate"]
        second = events["stage2"]["details"]["adaptive_gate"]
        self.assertFalse(first["selected"])
        self.assertFalse(first["resource"]["selected"])
        self.assertIsNone(first["resource"]["value"])
        self.assertEqual(first["series"]["used"], 0)
        self.assertEqual(second["series"]["used"], 0)
        nodes = {node["job"]: node for node in collective.inspect(self.project, run)["execution"]["nodes"]}
        self.assertFalse(nodes["stage1"]["series"]["selected"])
        self.assertTrue(nodes["stage2"]["series"]["selected"])

    def test_eight_reserved_stages_are_bounded_and_ninth_is_refused(self):
        ticket, spec = self.spec()
        for index in range(4, 9):
            key = "stage" + str(index)
            seat = model.new_seat("worker", key, None)
            seat["settings"] = dict(harness="codex", provider="chatgpt")
            seat["context"] = dict(version=1, mode="standard", inputs=["role_instructions"])
            ticket["team"]["nodes"].append(seat)
            spec["jobs"].append(dict(id=key, seat=key, kind="harness", instruction="FIXTURE-" + key, paths=[],
                                     needs=["fast"], adaptive_gate=dict(kind="investigate", source="fast", events=["attempt-passed"])))
            spec["series"]["jobs"].append(key)
        ticket["team"]["next_id"] = 10
        ticket = perform(self.project, "update", ticket)
        spec["work_contract"]["max_activations"] = 9
        plan = self.plan(ticket, spec)
        self.assertEqual(contracts.reservation(plan, {})["protected_actions"], 8)
        run, status, _ = self.execute(plan, late_wait=False, readers=("fast", "stage1"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertTrue(all(status["jobs"]["stage" + str(i)]["state"] == "skipped" for i in range(2, 9)))
        self.assertEqual(self.gate_events(run)["stage8"]["details"]["adaptive_gate"]["series"]["used"], 1)
        malformed = copy.deepcopy(spec)
        malformed["series"]["jobs"].append("fast")
        with self.assertRaises(ValueError):
            self.plan(ticket, malformed)

    def test_repeated_report_stops_later_stage_without_changing_evidence(self):
        ticket, spec = self.spec(limit=3)
        spec["series"]["stop_on_repeat"] = True
        outputs = {"stage1": "same finding", "stage2": "same finding", "stage3": "not dispatched"}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, outputs=outputs,
                                      readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        proof = self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]
        self.assertEqual(proof["reason"], "repeated-report")
        self.assertEqual(proof["used"], 2)
        self.assertFalse(status["jobs"]["stage3"]["attempts"])
        self.assertFalse(any("conditional" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))

    def test_milestones_stop_on_missing_repeated_regressing_or_complete_claims(self):
        from run_engine import controller
        markers = ["scope", "check", "review"]
        def prior(*claims):
            return [dict(state="passed", progress=controller.reported_progress(
                json.dumps(dict(milestones=value, report="private")).encode(), markers)) for value in claims]
        for claims, reason in (([["scope"], ["scope", "check"]], "eligible"),
                               ([["scope"], ["scope"]], "no-new-milestone"),
                               ([["scope"], ["check"]], "reported-regression"),
                               ([["wrong"]], "unknown-progress"),
                               ([["scope", "scope"]], "unknown-progress"),
                               ([markers], "all-milestones-reported")):
            self.assertEqual(controller.progress_stop(prior(*claims), markers), reason)
        self.assertIsNone(controller.reported_progress(b'{"milestones":[],"milestones":[]}', markers))
        ticket, spec = self.spec(limit=3)
        spec["series"]["milestones"] = markers
        outputs = {key: json.dumps(dict(milestones=[marker], report="private " + key))
                   for key, marker in (("stage1", "scope"), ("stage2", "check"))}
        run, status, prompts = self.execute(self.plan(ticket, spec), late_wait=False, outputs=outputs,
                                             readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        proof = self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]
        self.assertEqual(proof["reason"], "reported-regression")
        self.assertNotIn("private", json.dumps(proof))
        self.assertEqual([item["approved_milestones"] for item in prompts if "approved_milestones" in item], [markers, markers])
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

    def test_distinct_reports_do_not_trigger_repeat_stop(self):
        ticket, spec = self.spec(limit=3)
        spec["series"]["stop_on_repeat"] = True
        outputs = {"stage1": "first finding", "stage2": "second finding", "stage3": "third finding"}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, outputs=outputs,
                                      readers=("fast", "stage1", "stage2", "stage3"))
        self.assertTrue(all(status["jobs"][key]["state"] == "passed" for key in ("stage1", "stage2", "stage3")))
        self.assertEqual(self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]["reason"], "eligible")

    def test_cooldown_counts_skipped_stages_without_charging_them(self):
        ticket, spec = self.spec(limit=3)
        for invalid in (-1, True, 3):
            spec["series"]["cooldown_stages"] = invalid
            with self.assertRaises(ValueError):
                self.plan(ticket, spec)
        spec["series"]["cooldown_stages"] = 1
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, readers=("fast", "stage1", "stage3"))
        self.assertEqual(status["jobs"]["stage3"]["state"], "passed")
        self.assertFalse(status["jobs"]["stage2"]["attempts"])
        events = self.gate_events(run)
        self.assertEqual(events["stage2"]["details"]["adaptive_gate"]["series"]["reason"], "cooldown")
        self.assertEqual(events["stage3"]["details"]["adaptive_gate"]["series"]["used"], 1)

    def test_pinned_workflow_keeps_stage_and_capture_limits(self):
        from team_builder import configurations
        from team_builder.store import database
        ticket, spec = self.spec(limit=2)
        spec["series"]["cooldown_stages"] = 1
        spec["preservation"] = dict(jobs=["fast"], max_captures=1, fallback="settlement")
        with database(self.project) as db:
            version = configurations.pin(db, ticket["team"], workflow_definition=dict(
                participation="adaptive", max_attempts_per_job=1, spec=spec))["id"]
            team, saved = configurations.restore(db, version)
            self.assertEqual(saved["spec"], spec)
            with self.assertRaisesRegex(ValueError, "plan-wide"):
                configurations.compose(db, [version, version], slots=4, include_workflows=True)
        ticket["team"] = team
        ticket = perform(self.project, "update", ticket)
        plan = configurations.workflow_preview(self.project, ticket["id"], ticket["revision"], version)["plan"]
        self.assertEqual(plan["series"], spec["series"])
        self.assertEqual(plan["preservation"]["max_captures"], 1)

    def rearm_spec(self):
        ticket, spec = self.spec(limit=2)
        spec["series"]["rearm_below"] = 3
        for key in ("source2", "source3"):
            seat = model.new_seat("worker", key, None)
            seat["settings"] = dict(harness="codex", provider="chatgpt")
            seat["context"] = dict(version=1, mode="standard", inputs=["role_instructions"])
            ticket["team"]["nodes"].append(seat)
            spec["jobs"].append(dict(id=key, seat=key, kind="harness", instruction="FIXTURE-" + key, paths=[]))
        ticket["team"]["next_id"] = 7
        ticket = perform(self.project, "update", ticket)
        for index, source in enumerate(("fast", "source2", "source3"), 1):
            stage = next(job for job in spec["jobs"] if job["id"] == "stage" + str(index))
            stage["needs"] = [source]
            stage["adaptive_gate"]["source"] = source
            stage["adaptive_gate"]["resource_gate"] = dict(metric="reported_input_tokens", minimum=5)
        spec["work_contract"]["required_jobs"] = ["fast", "source2", "source3"]
        spec["work_contract"]["max_activations"] = 6
        return ticket, spec

    def test_resource_falls_below_reset_then_next_high_stage_rearms(self):
        ticket, spec = self.rearm_spec()
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=value))]
                     for key, value in (("fast", 10), ("source2", 2), ("source3", 10))}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, telemetry=telemetry,
                                      readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage3"]["state"], "passed")
        proof = self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]
        self.assertEqual(proof["reason"], "eligible")
        self.assertEqual(proof["used"], 1)

    def test_increasing_usage_stops_even_after_a_later_drop(self):
        ticket, spec = self.rearm_spec()
        del spec["series"]["rearm_below"]
        spec["series"]["stop_on_increase"] = True
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=value))]
                     for key, value in (("fast", 10), ("source2", 11), ("source3", 8))}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, telemetry=telemetry,
                                      readers=("fast", "stage1"))
        for key in ("stage2", "stage3"):
            self.assertFalse(status["jobs"][key]["attempts"])
            self.assertEqual(self.gate_events(run)[key]["details"]["adaptive_gate"]["series"]["reason"],
                             "resource-increase")

    def test_unknown_resource_never_rearms(self):
        ticket, spec = self.rearm_spec()
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=10))] for key in ("fast", "source3")}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, telemetry=telemetry,
                                      readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        proof = self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]
        self.assertEqual(proof["reason"], "awaiting-reset")
        self.assertEqual(proof["used"], 1)

    def test_reset_equal_to_boundary_does_not_rearm(self):
        ticket, spec = self.rearm_spec()
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=value))]
                     for key, value in (("fast", 10), ("source2", 3), ("source3", 10))}
        run, status, _ = self.execute(self.plan(ticket, spec), late_wait=False, telemetry=telemetry,
                                      readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "skipped")
        self.assertEqual(status["jobs"]["stage3"]["state"], "skipped")
        self.assertEqual(self.gate_events(run)["stage3"]["details"]["adaptive_gate"]["series"]["reason"], "awaiting-reset")

    def test_modified_prior_report_blocks_next_series_claim(self):
        ticket, spec = self.spec(limit=3)
        spec["series"]["stop_on_repeat"] = True
        plan = self.plan(ticket, spec)
        original_claim = scheduler.claim
        changed = []
        def claim(workspace, run, frozen, job, admission, **kwargs):
            if job["id"] == "stage2" and not changed:
                with journal.connection(workspace) as db:
                    attempt = db.execute("SELECT id FROM attempts WHERE run=? AND job=? AND state='passed'",
                                         (run, "stage1")).fetchone()[0]
                candidate = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
                candidate.write_text("changed after settlement", encoding="utf-8")
                changed.append(True)
            return original_claim(workspace, run, frozen, job, admission, **kwargs)
        with mock.patch.object(scheduler, "claim", side_effect=claim):
            run, status, _ = self.execute(plan, late_wait=False, readers=("fast", "stage1", "stage2", "stage3"))
        self.assertEqual(changed, [True])
        self.assertEqual(status["jobs"]["stage1"]["state"], "passed")
        self.assertEqual(status["jobs"]["stage2"]["state"], "blocked")
        self.assertFalse(status["jobs"]["stage2"]["attempts"])
        self.assertTrue(review.inspect(self.project, run)["handoff"]["issues"])

    def test_rearm_rejects_invalid_thresholds_and_inconsistent_observations(self):
        ticket, base = self.rearm_spec()
        invalid = []
        for value in (True, 0, 5, 6, 1000000001):
            changed = copy.deepcopy(base)
            changed["series"]["rearm_below"] = value
            invalid.append(changed)
        changed = copy.deepcopy(base)
        del changed["jobs"][1]["adaptive_gate"]["resource_gate"]
        invalid.append(changed)
        changed = copy.deepcopy(base)
        changed["jobs"][2]["adaptive_gate"]["resource_gate"]["minimum"] = 6
        invalid.append(changed)
        changed = copy.deepcopy(base)
        changed["jobs"][2]["adaptive_gate"]["resource_gate"]["metric"] = "dispatch_elapsed_ms"
        invalid.append(changed)
        changed = copy.deepcopy(base)
        changed["series"]["stop_on_repeat"] = 1
        invalid.append(changed)
        for changed in invalid:
            with self.subTest(policy=changed["series"]), self.assertRaises(ValueError):
                self.plan(ticket, changed)
