"""Bounded task generation on the real scheduler with one worker slot."""
import copy
import json
from unittest import TestCase, mock

from run_engine import contracts, foundation, journal, review, scheduler, trace
from tests import test_typed_replies


class ExchangeTests(TestCase):
    for name in ("setUp", "prepare", "git", "new_project", "assignment", "approve", "child", "run_cli",
                 "setup_plan", "request_plan", "plan", "execute", "setup_typed"):
        locals()[name] = getattr(test_typed_replies.TypedReplyTests, name)
    del name

    def configuration(self):
        ticket, spec = self.setup_typed()
        spec["exchange"] = dict(requester="required", continuation="reader", rounds=2,
                                kinds=["clarify", "investigate"])
        spec["jobs"][3]["max_requests"] = 1
        spec["jobs"][-1]["quorum"]["timeout_seconds"] = 120
        spec["work_contract"].update(max_activations=9, max_depth=5)
        return ticket, spec

    def exercise(self, plan, fault=None, *, follow_rules=False):
        original = scheduler.instruction
        prompts, outputs = [], {}

        def instruct(*args, **kwargs):
            result = original(*args, **kwargs)
            data = json.loads(result.split("\n\n")[-1])
            key = data["job"].split("FIXTURE-", 1)[-1]
            prompts.append(data)
            if "approved_exchange" in data:
                first = data["approved_exchange"]["round"] == 1
                task = dict(job="fast" if first else "late-r2", kind="clarify" if first else "investigate",
                            message="Which file?" if first else "What date?",
                            basis=None if first else data["dependencies"][0]["candidate"])
                if follow_rules:
                    task, = data["allowed_questions"]
                if not first and fault == "basis":
                    task["basis"] = "0" * 64
                if first and fault == "extra":
                    extra = dict(task, job="late", message="Can you check?")
                    outputs[key] = json.dumps(dict(version=3, requests=[task, extra], report="With backup"))
                    return result
                if first and fault == "grant":
                    task["paths"] = ["private"]
                outputs[key] = json.dumps(dict(version=3, requests=[task], report="PRIVATE rationale"))
            elif "approved_reply" in data:
                reply = dict(version=1, kind="request-response", **data["approved_reply"],
                             status="unknown" if key == "fast" else "available",
                             text="PRIVATE first response" if key == "fast" else "Wednesday")
                if key == "late" and fault == "replay":
                    reply["correlation"] = prompts[1]["approved_reply"]["correlation"]
                outputs[key] = json.dumps(reply)
            else:
                outputs[key] = "Final assessment"
            return result

        with mock.patch.object(scheduler, "instruction", side_effect=instruct):
            run, result, _ = self.execute(plan, outputs=outputs, late_wait=False)
        return run, result, prompts

    def test_specialists_pin_input_and_count_generated_slots_before_approval(self):
        from team_builder.store import perform
        ticket, spec = self.configuration()
        seats = {seat["id"]: seat for seat in ticket["team"]["nodes"]}
        seats["reader"]["custom_role"] = dict(label="Find missing information", behaviors=["report"],
                                                 binding="seek-information", max_jobs=3, max_attempts_per_job=1)
        role = dict(label="Check the question", behaviors=["report"], binding="answer-request",
                    required_input="dependency_outputs", max_jobs=1)
        seats["fast"]["custom_role"] = role
        ticket = perform(self.project, "update", ticket)
        with self.assertRaisesRegex(ValueError, "role task limit"):
            self.plan(ticket, spec)
        responder = next(seat for seat in ticket["team"]["nodes"] if seat["id"] == "fast")
        responder["custom_role"].update(max_jobs=2, required_input="source")
        ticket = perform(self.project, "update", ticket)
        with self.assertRaisesRegex(ValueError, "required role input"):
            self.plan(ticket, spec)
        responder = next(seat for seat in ticket["team"]["nodes"] if seat["id"] == "fast")
        responder["custom_role"]["required_input"] = "dependency_outputs"
        ticket = perform(self.project, "update", ticket)
        plan = self.plan(ticket, spec)
        run, result, prompts = self.exercise(plan)
        self.assertEqual(result["state"], "completed", result)
        self.assertNotIn("PRIVATE rationale", json.dumps(prompts[1]))
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

    def test_recipient_limits_follow_generated_rounds(self):
        ticket, spec = self.configuration()
        spec["exchange"]["limits"] = dict(fast=dict(question_bytes=11, reply_text_bytes=22),
                                          late=dict(question_bytes=10, reply_text_bytes=9))
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(prompts[2]["approved_exchange"]["limits"]["late-r2"]["question_bytes"], 10)
        self.assertEqual(prompts[3]["reply_text_bytes"], 9)

    def test_overlong_question_blocks_dispatch(self):
        ticket, spec = self.configuration()
        spec["exchange"]["limits"] = dict(fast=dict(question_bytes=10, reply_text_bytes=22))
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(len(prompts), 1)
        self.assertEqual(result["jobs"]["required"]["state"], "failed")

    def test_reply_over_limit_cannot_reach_continuation(self):
        ticket, spec = self.configuration()
        spec["exchange"]["limits"] = dict(late=dict(question_bytes=10, reply_text_bytes=8))
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(len(prompts), 4)
        self.assertEqual(result["jobs"]["late-r2"]["state"], "failed")

    def test_limits_reject_unknown_recipient_and_oversized_fixed_question(self):
        ticket, spec = self.rules()
        for key in ("other", "fast"):
            spec["exchange"]["limits"] = {key: dict(question_bytes=10, reply_text_bytes=22)}
            with self.assertRaises(ValueError):
                self.plan(ticket, spec)

    def test_wait_cycle_from_requester_back_to_its_continuation_is_refused(self):
        ticket, spec = self.configuration()
        requester = next(job for job in spec["jobs"] if job["id"] == "required")
        requester.update(needs=["reader"], disclose=[])
        with self.assertRaises(ValueError) as error:
            self.plan(ticket, spec)
        self.assertRegex(str(error.exception), "cycle|cyclic|circular|Cycle")

    def test_same_run_followup_rechecks_evidence_and_pins_owner(self):
        ticket, spec = self.configuration()
        original = copy.deepcopy(spec)
        plan = self.plan(ticket, spec)
        self.assertEqual(spec, original)
        self.assertEqual(len(plan["jobs"]), 9)
        self.assertEqual(plan["run_slots"], 1)
        run, result, prompts = self.exercise(plan)
        self.assertEqual(result["state"], "completed", result)
        ask, first, follow, second, final = prompts
        self.assertEqual(ask["approved_exchange"]["round"], 1)
        self.assertEqual(follow["approved_exchange"]["round"], 2)
        self.assertIn("PRIVATE first response", json.dumps(follow))
        self.assertNotIn("PRIVATE", json.dumps([first, second, final]))
        self.assertIn("What date?", second["dependencies"][0]["content"])
        self.assertIn("Wednesday", json.dumps(final))
        self.assertNotEqual(first["approved_reply"]["correlation"], second["approved_reply"]["correlation"])
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        events = trace.read(self.project, run, limit=100)["events"]
        active, finished = set(), []
        for event in events:
            if event["kind"] == "attempt-started":
                self.assertFalse(active, "A waiting requester retained the only available slot")
                active.add(event["attempt"])
            elif event["kind"] == "attempt-passed":
                active.remove(event["attempt"])
                finished.append(event["job"])
        self.assertFalse(active)
        self.assertEqual(finished, ["required", "fast", "reader-r1", "late-r2", "reader"])
        tasks = [e["request_gate"]["work_id"] for e in events if e.get("request_gate", {}).get("selected")]
        self.assertEqual(tasks, [item["approved_reply"]["correlation"] for item in (first, second)])
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(sum(contracts.counts(db, run).values()), 5)
        self.assertEqual(foundation.scoped(self.project, run, "late-r2", query="PRIVATE")["matches_returned"], 0)

    def test_replayed_reply_cannot_satisfy_later_wait(self):
        run, result, prompts = self.exercise(self.plan(*self.configuration()), "replay")
        self.assertEqual(len(prompts), 4)
        self.assertEqual(result["jobs"]["late-r2"]["state"], "failed")
        self.assertEqual(result["jobs"]["reader"]["state"], "blocked")

    def test_selected_backup_is_never_dispatched_after_success(self):
        ticket, spec = self.configuration()
        spec["jobs"][3]["max_requests"] = 2
        run, result, prompts = self.exercise(self.plan(ticket, spec), "extra")
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(result["jobs"]["late"]["state"], "blocked")
        self.assertEqual(len(prompts), 5)
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

    def test_dynamic_wait_tracks_two_then_one_selected_reply_in_the_same_run(self):
        ticket, spec = self.configuration()
        spec["exchange"]["wait"] = "all-requested"
        spec["jobs"][3]["max_requests"] = 2
        plan = self.plan(ticket, spec)
        run, result, prompts = self.exercise(plan, "extra")
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual([item["quorum_minimum"] for item in prompts if "quorum_wait" in item], [2, 1])
        self.assertEqual([len(item["dependencies"]) for item in prompts if "quorum_wait" in item], [2, 1])
        events = trace.read(self.project, run, limit=100)["events"]
        self.assertEqual([e["quorum"]["minimum"] for e in events if "quorum" in e], [2, 1])
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

    def rules(self):
        ticket, spec = self.configuration()
        spec["exchange"]["rules"] = [
            dict(when="initial", member="fast", kind="clarify", message="Which file?"),
            dict(when="unknown", member="late", kind="investigate", message="What date?"),
            dict(when="stale", member="fast", kind="clarify", message="Check timestamp")]
        return ticket, spec

    def test_saved_exchange_composition_preserves_respondent_limits_and_generated_capacity(self):
        from team_builder import configurations
        from team_builder.store import database, perform
        ticket, spec = self.rules()
        spec["exchange"].update(selection="rule-order", limits={"late": dict(question_bytes=10, reply_text_bytes=9)})
        spec["exchange"]["rules"][1]["from_member"] = "fast"
        solo = dict(jobs=[dict(id="fast", seat="fast", kind="harness", instruction="FIXTURE-solo", paths=[])],
                    work_contract=dict(participation="exact", max_activations=1, max_attempts_per_job=1, max_depth=5),
                    review=dict(authors=["fast"], criteria=[dict(id="solo", requested="Inspect", evidence=["fast"])]))
        with database(self.project) as db:
            def save(template):
                workflow = dict(participation=template["work_contract"]["participation"],
                                max_attempts_per_job=1, spec=template)
                return configurations.pin(db, ticket["team"], workflow_definition=workflow)["id"]
            version = save(spec)
            with self.assertRaisesRegex(ValueError, "exchange schedules"):
                configurations.compose(db, [version, version], slots=2, include_workflows=True)
            pair = [save(solo), version]
            preview = configurations.compose(db, pair, slots=2, include_workflows=True)
            saved = configurations.compose(db, pair, slots=2, include_workflows=True, approval=preview["id"])
            ticket["team"], _ = configurations.restore(db, saved["profile"])
        ticket = perform(self.project, "update", ticket)
        plan = configurations.workflow_preview(self.project, ticket["id"], ticket["revision"], saved["profile"])["plan"]
        mapped = preview["components"][1]["jobs"]
        self.assertEqual(len(plan["jobs"]), 10)
        self.assertEqual(plan["work_contract"]["max_activations"], 10)
        self.assertEqual(plan["exchange"]["rules"][1]["from_member"], mapped["fast"])
        self.assertEqual(plan["exchange"]["limits"][mapped["late"]]["reply_text_bytes"], 9)
        self.assertEqual(plan["exchange"]["stages"][1]["members"][1], mapped["late"]+"-r2")
        run, result, prompts = self.exercise(plan, follow_rules=True)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(len(prompts), 6)
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        self.assertNotIn("PRIVATE", json.dumps(next(item for item in prompts if "FIXTURE-solo" in item["job"])))

    def test_mandatory_available_member_stays_in_its_own_population(self):
        from team_builder import configurations
        from team_builder.store import database
        ticket, spec = self.setup_typed()
        spec["jobs"][-1]["quorum"].update(selection="reported-available", required_available=["fast"])
        workflow = dict(participation="minimum", max_attempts_per_job=1, spec=spec)
        with database(self.project) as db:
            version = configurations.pin(db, ticket["team"], workflow_definition=workflow)["id"]
            preview = configurations.compose(db, [version, version], slots=2, include_workflows=True)
        jobs = {item["id"]: item for item in preview["workflow"]["spec"]["jobs"]}
        for component in preview["components"]:
            mapping = component["jobs"]
            self.assertEqual(jobs[mapping["reader"]]["quorum"]["required_available"], [mapping["fast"]])

    def test_only_status_matched_questions_and_exact_exposure_survive_replay(self):
        plan = self.plan(*self.rules())
        run, result, prompts = self.exercise(plan)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(prompts[2]["allowed_questions"], [dict(job="late-r2", message="What date?",
                         kind="investigate", basis=prompts[2]["dependencies"][0]["candidate"])])
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        with journal.connection(journal.location(self.project), write=True) as db:
            event, = [e for e in journal.matching_events(db, run, kind="attempt-dispatched") if e["job"] == "reader-r1"]
            event["details"]["communications"] = []
            db.execute("UPDATE events SET document=? WHERE run=? AND id=?", (journal.encoded(event), run, event["id"]))
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "late-r2", query="date")
        self.assertTrue(review.inspect(self.project, run)["handoff"]["issues"])

    def test_rules_deny_unapproved_redisclosure_even_with_a_valid_basis(self):
        ticket, spec = self.rules()
        spec["exchange"]["rules"][1]["message"] = "Ask about a checksum"
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(len(prompts), 3)
        self.assertEqual(result["jobs"]["reader-r1"]["state"], "failed")

    def test_follow_up_threshold_counts_distinct_respondents_only(self):
        from run_engine import exchange
        rule = dict(when="unknown", member="b", kind="clarification", message="Clarify", minimum_replies=2)
        stages = [dict(round=1, members=["a", "b"]), dict(round=2, members=["a-r2", "b-r2"])]
        plan = dict(exchange=dict(stages=stages, rules=[rule]))
        bases = {"one": ("unknown", "a"), "two": ("unknown", "a")}
        self.assertEqual(exchange.questions(plan, stages[1], bases), [])
        bases["two"] = ("unknown", "b")
        self.assertEqual([q["job"] for q in exchange.questions(plan, stages[1], bases)], ["b-r2", "b-r2"])

    def test_ordered_rules_bind_prior_owner_and_choose_first_matching_question(self):
        ticket, spec = self.rules()
        policy = spec["exchange"]
        policy["selection"] = "rule-order"
        follow = policy["rules"][1]
        follow["from_member"] = "fast"
        policy["rules"].insert(1, dict(follow, from_member="late", message="Wrong source"))
        policy["rules"].append(dict(follow, message="Lower priority"))
        run, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual([q["message"] for q in prompts[2]["allowed_questions"]], ["What date?"])
        self.assertNotIn("PRIVATE", json.dumps(prompts[3]))
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        policy["rules"].insert(1, dict(follow, message="Higher priority"))
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(len(prompts), 3)
        self.assertEqual(result["jobs"]["reader-r1"]["state"], "failed")

    def test_ordered_rules_reject_dropped_recipient_and_unapproved_owner(self):
        ticket, spec = self.rules()
        policy = spec["exchange"]
        policy["selection"] = "rule-order"
        spec["jobs"][3]["max_requests"] = 2
        policy["rules"].append(dict(policy["rules"][0], member="late", message="Can you check?"))
        _, result, prompts = self.exercise(self.plan(ticket, spec))
        self.assertEqual(len(prompts), 1)
        self.assertEqual(result["jobs"]["required"]["state"], "failed")
        for i, member in ((0, "fast"), (1, "private")):
            changed = copy.deepcopy(spec)
            changed["exchange"]["rules"][i]["from_member"] = member
            with self.assertRaises(ValueError):
                self.plan(ticket, changed)
        del policy["rules"]
        with self.assertRaises(ValueError):
            self.plan(ticket, spec)

    def test_rules_cannot_depend_on_status_hidden_from_the_requester(self):
        ticket, spec = self.rules()
        spec["jobs"][-1]["quorum"]["selection"] = "reported-available"
        with self.assertRaisesRegex(ValueError, "rules cannot meet"):
            self.plan(ticket, spec)

    def test_forged_responder_delivery_blocks_release_even_with_matching_candidate(self):
        run, result, _ = self.exercise(self.plan(*self.configuration()))
        self.assertEqual(result["state"], "completed", result)
        with journal.connection(journal.location(self.project), write=True) as db:
            event, = [e for e in journal.matching_events(db, run, kind="attempt-dispatched") if e["job"] == "fast"]
            event["details"]["communications"][0]["origin"]["seat"] = "late"
            db.execute("UPDATE events SET document=? WHERE run=? AND id=?", (journal.encoded(event), run, event["id"]))
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "reader", query="Wednesday")
        self.assertTrue(review.inspect(self.project, run)["handoff"]["issues"])

    def test_forged_basis_cannot_release_second_recipient(self):
        _, result, prompts = self.exercise(self.plan(*self.configuration()), "basis")
        self.assertEqual(len(prompts), 3)
        self.assertEqual(result["jobs"]["reader-r1"]["state"], "failed")

    def test_generated_task_cannot_add_a_grant(self):
        _, result, prompts = self.exercise(self.plan(*self.configuration()), "grant")
        self.assertEqual(len(prompts), 1)
        self.assertEqual(result["jobs"]["required"]["state"], "failed")

    def test_expansion_never_relaxes_existing_limits_or_routes(self):
        ticket, template = self.configuration()
        for change in (lambda s: s["work_contract"].update(max_activations=8),
                       lambda s: s["work_contract"].update(max_depth=4),
                       lambda s: s["exchange"].update(rounds=5),
                       lambda s: s["exchange"].update(kinds=["write"]),
                       lambda s: s["jobs"][0].update(routes={}),
                       lambda s: s["jobs"][-1]["quorum"].pop("timeout_seconds"),
                       lambda s: s["jobs"][0].update(disclose=["required", "late"])):
            spec = copy.deepcopy(template)
            change(spec)
            with self.assertRaises(ValueError):
                self.plan(ticket, spec)
        plan = self.plan(ticket, template)
        plan["exchange"]["stages"][1]["members"].reverse()
        with self.assertRaises(ValueError):
            contracts.require(plan)
