import hashlib
import json
import os
import sys
import unittest
from unittest import mock

from run_engine import adapters, journal, process, recovery, scheduler, scoped_memory, task_inbox, task_routing, tasks
from team_builder import inbox_routes
from team_builder.store import Conflict, perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import mock_cli


class TaskInboxTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.assignment = self.fixture.assignment()
        self.task = tasks.create(self.project, title="Check fixtures", agent="local-check",
                                 role_version=tasks.role_pin(None))
        self.id = self.task["id"]

    def cli(self, *args):
        child = self.fixture.child("from orchestrate import main\n"
                                   "sys.argv=['orchestrate.py','task',*args,'--project',str(project)]\n"
                                   "sys.exit(main())", *args)
        stdout, stderr = child.communicate(timeout=20)
        self.assertEqual(child.returncode, 0, stderr or stdout)
        return json.loads(stdout)

    def send(self, request, mode, text, **opts):
        return task_inbox.send(self.project, self.id, conversation=self.task["conversation"],
                               client_request=request, mode=mode, text=text, **opts)

    def inbox(self):
        return task_inbox.read_inbox(self.project, self.id)

    def current(self):
        return tasks.get_task(self.project, self.id)

    def plan(self):
        return self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=self.id)

    def test_persistence_exact_replay_and_reconnect_after_restart(self):
        text = " Keep the input as `a  b`.\nDo not edit the schema. "
        command = ("send", self.id, "--conversation", self.task["conversation"], "--client-request", "msg-one",
                   "--mode", "steer", "--text", text)
        receipt = self.cli(*command)
        with mock.patch.object(task_inbox, "MAX_WAITING", 0):
            self.assertEqual(self.send("msg-one", "steer", text), receipt)
            with self.assertRaisesRegex(Conflict, "different accepted input"):
                self.send("msg-one", "steer", text + "changed")
            with self.assertRaisesRegex(Conflict, "inbox is full"):
                self.send("msg-two", "steer", text)
        changed = tasks.change(self.project, self.id, "restart", revision=self.current()["revision"])
        self.assertNotEqual(changed["conversation"], receipt["conversation"])
        self.assertEqual(self.cli(*command), receipt)
        self.assertEqual(self.cli("inbox", self.id)["messages"][0]["text"], text)
        with self.assertRaisesRegex(Conflict, "conversation changed"):
            self.send("msg-three", "steer", "The old conversation cannot accept a new send.")

    def test_explicit_collections_retain_unrelated_fragments_and_separate_intent(self):
        from run_engine import message_groups
        one = self.send("one", "queue", "And for", collect="burst")
        two = self.send("two", "queue", "older clients.", collect="burst")
        self.send("three", "queue", "older clients.", collect="later")
        self.assertEqual(two, self.send("two", "queue", "older clients.", collect="burst"))
        with self.assertRaises(ValueError):
            self.send("steer", "steer", "Bypass queue", collect="burst")
        pending = lambda: task_inbox.read_inbox(self.project, self.id, waiting=True)
        group, = pending()["groups"]
        self.assertEqual(group["reasons"], ["collected together"])
        self.assertEqual([m["message"] for m in group["members"]], [one["id"], two["id"]])
        self.assertNotIn("task_inputs", self.plan())
        message_groups.use_together(self.project, self.id, approval=group["approval"])
        self.assertEqual([m["text"] for m in self.plan()["task_inputs"]["messages"]], ["And for", "older clients."])
        self.assertFalse(pending()["groups"])
        for index in range(16):
            self.send(f"bounded-group-{index}", "queue", f"Fragment {index}", collect="bounded-group")
        bounded, = pending()["groups"]
        self.assertEqual(len(bounded["members"]), 16)
        self.send("over-group-bound", "queue", "Next fragment", collect="bounded-group")
        self.assertFalse(pending()["groups"])

    def test_atomic_grouping_rechecks_versions_preserves_repeats_and_does_not_dispatch(self):
        from run_engine import message_groups

        one = self.send("first", "queue", "Add parser tests.")
        two = self.send("second", "queue", "Include empty strings.", reply_to=one["id"])
        self.send("repeat", "queue", "Run parser tests again.")
        group, = task_inbox.read_inbox(self.project, self.id, waiting=True)["groups"]
        self.assertEqual([item["message"] for item in group["members"]], [one["id"], two["id"]])
        task_inbox.change_waiting(self.project, self.id, message=two["id"], version=1, action="edit",
                                  text="Do not discard empty strings.")
        with self.assertRaises(Conflict):
            message_groups.use_together(self.project, self.id, approval=group["approval"])
        group, = task_inbox.read_inbox(self.project, self.id, waiting=True)["groups"]
        message_groups.use_together(self.project, self.id, approval=group["approval"])
        inputs = self.plan()["task_inputs"]
        self.assertEqual([m["text"] for m in inputs["messages"]], ["Add parser tests.", "Do not discard empty strings."])
        self.assertEqual(self.inbox()["messages"][-1]["mode"], "queue")
        with self.assertRaises(Conflict):
            message_groups.use_together(self.project, self.id, approval=group["approval"])

    def test_matching_reference_is_a_suggestion_and_never_a_silent_merge(self):
        ref = [dict(kind="symbol", value="parseRows")]
        self.send("one", "queue", "Return empty values.", references=ref)
        self.send("two", "queue", "Add a compatibility test.", references=ref)
        self.send("three", "queue", "Add a compatibility test again.", references=ref)
        page = task_inbox.read_inbox(self.project, self.id, waiting=True)
        self.assertEqual(page["groups"][0]["reasons"], ["shared reference"])
        self.assertTrue(all(m["mode"] == "queue" for m in page["messages"]))
        self.assertNotIn("task_inputs", self.plan())

    def test_queue_order_edit_and_linked_correction_are_exact_and_steer_fences(self):
        one = self.send("one", "queue", "Notice the first condition.")
        two = self.send("two", "queue", "Notice the second condition.", reply_to=one["id"])
        queue = self.inbox()
        self.assertEqual(queue["steering_revision"], 0)
        reordered = task_inbox.reorder(self.project, self.id, messages=[two["id"], one["id"]],
                                      queue_revision=queue["queue_revision"])
        corrected = task_inbox.change_waiting(self.project, self.id, message=two["id"], version=1,
                                             action="edit", text="Do not omit the second condition.")
        self.assertEqual(corrected["message"]["version"], 2)
        with self.assertRaisesRegex(Conflict, "queue changed"):
            task_inbox.change_waiting(self.project, self.id, message=two["id"], version=2, action="promote",
                                      queue_revision=reordered["queue_revision"])
        task_inbox.change_waiting(self.project, self.id, message=two["id"], version=2, action="promote",
                                  queue_revision=corrected["queue_revision"])
        self.assertEqual(self.plan()["task_inputs"]["messages"][0]["text"], "Do not omit the second condition.")
        first, second = self.inbox()["messages"]
        self.assertEqual(first["mode"], "queue")
        self.assertEqual(second["mode"], "steer")
        self.assertEqual(second["reply_to"], one["id"])
        self.assertEqual(self.send("two", "queue", "Notice the second condition.", reply_to=one["id"]), two)

    def test_steer_race_and_stop_require_fresh_approval_then_explicit_start(self):
        plan = self.plan()
        first = self.fixture.approve(plan)
        _, admission = scheduler.start_run(self.project, self.project, first)
        job = plan["jobs"][0]
        attempt = scheduler.claim(self.project, first, plan, job, admission, project=self.project)
        self.send("future", "queue", "Run it once more later.")
        self.assertEqual(scheduler.snapshot(self.project, first)[0], "running")
        self.send("steer", "steer", "Keep the old field in the check.")
        self.assertEqual(scheduler.begin_work(self.project, attempt, job, admission), "pausing")
        scheduler.finish(self.project, first, job["id"], attempt, "deferred", {}, "Paused for steering", admission)
        scheduler.close_run(self.project, first, "completed", admission)
        old = journal.status(self.project, first)
        self.assertEqual(old["state"], "paused")
        denied = recovery.control(self.project, first, "resume", revision=old["revision"])
        self.assertIn("Saved steering changed", denied["control"]["reason"])
        revised = self.plan()
        self.assertEqual([message["text"] for message in revised["task_inputs"]["messages"]],
                         ["Keep the old field in the check."])
        approved = self.fixture.approve(revised)
        self.assertEqual(journal.status(self.project, approved)["jobs"]["scope"]["attempts"], [])
        with mock.patch.object(task_inbox, "MAX_RETAINED_WRITES", 0):
            stopped = task_inbox.stop(self.project, self.id, conversation=self.task["conversation"], client_request="stop")
            self.assertEqual(stopped, task_inbox.stop(self.project, self.id, conversation=self.task["conversation"],
                                                     client_request="stop"))
        status = self.current()
        self.assertEqual(status["state"], "stopped")
        self.assertEqual(journal.status(self.project, approved)["state"], "cancelled")
        self.assertEqual(len(self.inbox()["messages"]), 2)
        resumed = tasks.change(self.project, self.id, "resume", revision=status["revision"])
        self.assertGreater(resumed["generation"], revised["task"]["generation"])
        later = self.fixture.approve(self.plan())
        self.assertNotEqual(later, approved)
        _, new_admission = scheduler.start_run(self.project, self.project, later)
        self.assertEqual(stopped, task_inbox.stop(self.project, self.id, conversation=self.task["conversation"],
                                                 client_request="stop"))
        self.assertEqual(scheduler.snapshot(self.project, later)[0], "running")
        self.assertEqual(journal.status(self.project, later)["jobs"]["scope"]["attempts"], [])
        scheduler.close_run(self.project, later, "paused", new_admission)

    @unittest.skipUnless(process.available(), "managed local process lifecycle")
    def test_burst_survives_cold_cli_and_links_exact_dispatched_prompt_and_turn(self):
        ticket = self.fixture.assignment(profile="Delivery")
        seat = ticket["team"]["nodes"][1]
        seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        owner = tasks.create(self.project, title="Review fixture", agent=seat["id"],
                             role_version=tasks.assigned_role(self.project, ticket["id"], seat["id"]))
        scoped_memory.change_note(self.project, owner["id"], owner["revision"], scope="session",
                                  text="Keep the public fixture contract stable")
        scoped_memory.change_note(self.project, owner["id"], owner["revision"], scope="folder",
                                  folder="private", text="Only for the private subtree")
        question = "Tell me why first, then add the fixture note."
        texts = [question] + [f"Keep existing behavior for fixture {index}." for index in range(35)]
        texts.append(texts[5])
        requests = [dict(conversation=owner["conversation"], client_request=f"burst-{index}", mode="steer", text=text)
                    for index, text in enumerate(texts)]
        messages = [task_inbox.send(self.project, owner["id"], **request) for request in requests]
        self.assertEqual(task_inbox.send(self.project, owner["id"], **requests[5]), messages[5])
        self.assertNotEqual(messages[5]["id"], messages[-1]["id"])
        ids = [message["id"] for message in messages]
        cold = self.cli("inbox", owner["id"])
        self.assertEqual([(item["id"], item["text"]) for item in cold["messages"]], list(zip(ids, texts)))
        self.assertTrue(all(item["delivery"] is None for item in cold["messages"]))
        mock_cli(self, self.fixture.workspace)
        home = self.fixture.workspace / "fixture-home"
        home.mkdir()
        code = ("import hashlib, json, sys; from pathlib import Path; msg = sys.stdin.read(); "
                "assert msg.count('Keep the public fixture contract stable') == 1; "
                "assert 'Only for the private subtree' not in msg; "
                "items = json.JSONDecoder().raw_decode(msg.split('They do not grant additional tool access.\\n', 1)[1])[0]; "
                f"assert [(item['id'], item['text']) for item in items] == {list(zip(ids, texts))!r}; "
                "Path(sys.argv[1]).write_text(hashlib.sha256(msg.encode('utf-8')).hexdigest(), encoding='utf-8')")
        original = process.execution_data

        def payload(invocation):
            captured = json.loads(original(invocation))
            output = invocation.argv[invocation.argv.index("--output-last-message") + 1]
            captured["argv"] = [sys.executable, "-I", "-B", "-c", code, output]
            return json.dumps(captured).encode("ascii")

        env = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
        job = dict(id="report", seat=seat["id"], kind="harness", instruction="Review approved fixture",
                   paths=["source.txt"], timeout_seconds=8)
        with patched_environment({"CODEX_HOME": str(home)}), mock.patch.object(adapters, "_vendor_env", return_value=env), \
                mock.patch.object(process, "execution_data", side_effect=payload):
            plan = self.fixture.preview(ticket, [job], task=owner["id"])
            self.assertEqual([item["id"] for item in plan["task_inputs"]["messages"]], ids)
            run = self.fixture.approve(plan)
            result = scheduler.execute(self.project, run)
            self.assertEqual(len(scheduler.execute(self.project, run)["jobs"]["report"]["attempts"]), 1)
        self.assertEqual(result["state"], "completed", result)
        report = result["jobs"]["report"]["attempts"][0]
        observed = (scheduler.attempt_path(self.project, run, report["id"]) / "candidate.txt").read_text()
        self.assertEqual(report["result"]["task_prompt_sha256"], observed)
        self.assertEqual(len(bytes.fromhex(observed)), hashlib.sha256().digest_size)
        inbox = task_inbox.read_inbox(self.project, owner["id"])
        self.assertEqual([(item["id"], item["delivery"]) for item in inbox["messages"]],
                         [(identifier, "included") for identifier in ids])
        event = tasks.get_task(self.project, owner["id"])["events"][-1]
        self.assertEqual(event["kind"], "turn-closed")
        self.assertTrue(event["details"]["steering_current"])
        self.assertEqual(len(event["details"]["answers_owed"]), 1)

    def test_routing_preserves_scoped_clauses_and_rejects_stale_or_incomplete_answers(self):
        other = tasks.create(self.project, title="Other work", agent="local-check", role_version=tasks.role_pin(None))
        fact = "Keep the old field. "
        ask = "Why would the new parser stop early?"
        receipt = self.send("two-target", "steer", fact + ask, targets=[other["id"]], clauses=[
            dict(start=0, end=len(fact), kind="constraint", targets=[self.id]),
            dict(start=len(fact), end=len(fact + ask), kind="answer", targets=[other["id"]]),
        ])
        primary = self.plan()["task_inputs"]["messages"][0]
        sibling = self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=other["id"])
        self.assertEqual(primary["text"], fact)
        self.assertEqual(sibling["task_inputs"]["messages"][0]["text"], ask)
        other_view = task_routing.requirements(self.project, other["id"])
        self.assertEqual(other_view["requirements"][0]["message"], receipt["id"])
        requirement = other_view["requirements"][0]
        text = "The delimiter is missing and the parser returns early."
        span = dict(id=requirement["id"], version=requirement["version"], start=0, end=len(text))
        publish = dict(client_request="reply", revision=other_view["revision"], text=text,
                       steering_revision=other_view["steering_revision"])
        with self.assertRaisesRegex(Conflict, "inputs changed"):
            task_routing.publish_answer(self.project, other["id"], **dict(publish, steering_revision=0), parts=[span])
        with self.assertRaisesRegex(Conflict, "outstanding answers"):
            task_routing.publish_answer(self.project, other["id"], **publish, parts=[dict(span, version=7)])
        answer = task_routing.publish_answer(self.project, other["id"], **publish, parts=[span])
        parts = task_routing.requirements(self.project, other["id"])["requirements"]
        outcome = next(item["outcome"] for item in parts if item["id"] == span["id"])
        self.assertEqual(outcome["answer"], answer["id"])
        self.assertEqual(outcome["text"], answer["text"][span["start"]:span["end"]])
        self.assertEqual(answer, task_routing.publish_answer(self.project, other["id"], **publish, parts=[span]))
        other_now = self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=other["id"])
        self.assertEqual(other_now["task_inputs"]["messages"], [])
        self.assertEqual(self.plan()["task_inputs"]["messages"][0]["text"], fact)

    def test_narrow_answer_order_and_unpunctuated_status_classification(self):
        cases = (
            ("how status update, are we in 2f", {"answer"}, False),
            ("change the parser and explain why?", {"work", "answer"}, False),
            ("can you change the parser and explain why?", {"work", "answer"}, False),
            ("answer me first then add the parser test", {"work", "answer"}, True),
            ("u need to answer me first then add", {"work", "answer"}, True),
            ("You need to answer me first then add", {"work", "answer"}, True),
            ("explain first, then change the parser", {"work", "answer"}, True),
            ("tell me why first, add the test", {"work", "answer"}, True),
            ("explain first", {"answer"}, False),
            ("dont change the parser", {"constraint"}, False),
            ("don’t change the parser", {"constraint"}, False),
        )
        for text, kinds, ordered in cases:
            with self.subTest(text=text):
                clauses = task_routing.inferred_clauses(text)
                self.assertEqual({item["kind"] for item in clauses}, kinds)
                self.assertEqual([item["kind"] for item in clauses if item.get("before_work")],
                                 ["answer"] if ordered else [])
                self.assertTrue(all(text[item["start"]:item["end"]] == text for item in clauses))
        for kind, value in (("work", True), ("answer", False), ("answer", 1)):
            with self.assertRaisesRegex(ValueError, "Only an answer clause"):
                self.send("invalid-order", "steer", "Get details", clauses=[
                    dict(start=0, end=11, kind=kind, before_work=value)])

    def test_queued_answer_order_fences_existing_edit_and_permits_read_only_plan(self):
        ticket = self.fixture.assignment(profile="Delivery")
        seat = ticket["team"]["nodes"][1]
        seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        owner = tasks.create(self.project, title="Review fixture", agent=seat["id"],
                             role_version=tasks.assigned_role(self.project, ticket["id"], seat["id"]))
        identifier = owner["id"]
        report = dict(id="report", seat=seat["id"], kind="harness", instruction="Explain the fixture",
                      paths=["source.txt"])
        edit = dict(report, id="edit", kind="edit", write_paths=["source.txt"], instruction="Update the fixture")
        mock_cli(self, self.fixture.workspace)
        message = task_inbox.send(self.project, identifier, conversation=owner["conversation"],
                                  client_request="ordered", mode="queue",
                                  text="Tell me why first, then add the fixture change")
        old = self.fixture.preview(ticket, [edit], task=identifier)
        run = self.fixture.approve(old)
        queued = task_inbox.read_inbox(self.project, identifier, waiting=True)
        task_inbox.change_waiting(self.project, identifier, message=message["id"], version=1, action="promote",
                                  queue_revision=queued["queue_revision"])
        with self.assertRaisesRegex(Conflict, "outstanding answer marked before work"):
            self.fixture.preview(ticket, [edit], task=identifier)
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(tasks.dispatch_problem(db, run, old), task_routing.ANSWER_ORDER_PROBLEM)
            row = tasks.read(db, old["project"], identifier)
            for action in (dict(kind="edit", merge={}), dict(kind="harness", mcp={})):
                with self.assertRaisesRegex(Conflict, "outstanding answer marked before work"):
                    task_routing.require_answer_order(db, row, dict(jobs=[action]))
        self.assertEqual(journal.status(self.project, run)["jobs"]["edit"]["attempts"], [])
        self.assertTrue(self.fixture.preview(ticket, [report], task=identifier)["task_inputs"]["messages"])
        other = tasks.create(self.project, title="Unrelated fixture", agent=seat["id"],
                             role_version=tasks.assigned_role(self.project, ticket["id"], seat["id"]))
        self.assertTrue(self.fixture.preview(ticket, [edit], task=other["id"]))
        for key, text in (("another-answer", "Where are the fixture logs?"),
                          ("still-open", "How many fixtures passed?")):
            task_inbox.send(self.project, identifier, conversation=owner["conversation"],
                            client_request=key, mode="steer", text=text)
        view = task_routing.requirements(self.project, identifier)
        answer, = [part for part in view["requirements"] if part.get("before_work")]
        other_answer = next(part for part in view["requirements"] if part["text"] == "Where are the fixture logs?")
        reply = dict(id=identifier, revision=view["revision"], steering_revision=view["steering_revision"],
                     client_request="publish-other", text="See the fixture logs.", partial=True,
                     parts=[dict(id=other_answer["id"], version=other_answer["version"], start=0, end=21)])
        inbox_routes.perform(self.project, "answer", reply)
        with self.assertRaisesRegex(Conflict, "outstanding answer marked before work"):
            self.fixture.preview(ticket, [edit], task=identifier)
        view = task_routing.requirements(self.project, identifier)
        inbox_routes.perform(self.project, "answer", dict(reply, client_request="publish-first",
            steering_revision=view["steering_revision"], text="Keep the stable fixture.",
            parts=[dict(id=answer["id"], version=answer["version"], start=0, end=24)]))
        new = self.fixture.preview(ticket, [edit], task=identifier)
        self.assertNotEqual(self.fixture.approve(new), run)
        states = [(part["kind"], part["state"]) for part in
                  task_routing.requirements(self.project, identifier)["requirements"]]
        self.assertCountEqual(states, [("answer", "answered")] * 2 + [("answer", "open"), ("work", "open")])

    def test_partial_publication_closes_only_exact_subset_above_full_reply_limit(self):
        for index in range(5):
            prompts = [f"Question {index}-{part}?" for part in range(task_routing.MAX_CLAUSES)]
            cursor, clauses = 0, []
            for prompt in prompts:
                end = cursor + len(prompt)
                clause = dict(kind="answer", start=cursor, end=end)
                if index == 0 and not clauses:
                    clause["before_work"] = True
                clauses.append(clause)
                cursor = end + 1
            self.send(f"many-{index}", "steer", " ".join(prompts), clauses=clauses)
        page = task_routing.requirements(self.project, self.id)
        tail = task_routing.requirements(self.project, self.id, after=page["next_after"])
        questions = page["requirements"] + tail["requirements"]
        self.assertEqual(len(questions), 120)
        text = "The fixture preserves existing inputs."
        cited = [dict(id=item["id"], version=item["version"], start=0, end=len(text))
                 for item in questions[:task_routing.MAX_CLAUSES]]
        args = dict(revision=page["revision"], client_request="first-partial", text=text,
                    steering_revision=page["steering_revision"], parts=cited)
        with self.assertRaisesRegex(Conflict, "cover exactly"):
            task_routing.publish_answer(self.project, self.id, **args)
        with self.assertRaisesRegex(Conflict, "only exact outstanding"):
            task_routing.publish_answer(self.project, self.id, **dict(args, parts=[dict(cited[0], version=2)]), partial=True)
        parts_file = self.fixture.workspace / "reply-parts.json"
        parts_file.write_text(json.dumps(cited), encoding="utf-8")
        cli_args = ("answer", self.id, "--partial", "--revision", page["revision"],
                    "--steering-revision", str(page["steering_revision"]), "--client-request", args["client_request"],
                    "--text", text, "--parts", str(parts_file))
        receipt = self.cli(*cli_args)
        self.assertEqual(self.cli(*cli_args), receipt)
        self.assertTrue(receipt["partial"])
        current = task_routing.requirements(self.project, self.id)
        self.assertEqual([item["state"] for item in current["requirements"][:25]], ["answered"] * 24 + ["open"])
        remaining = [dict(id=item["id"], version=item["version"], start=0, end=len(text)) for item in questions[24:]]
        strict = task_routing.publish_answer(self.project, self.id, client_request="final-reply",
                                            revision=current["revision"], steering_revision=current["steering_revision"],
                                            text=text, parts=remaining)
        self.assertEqual(len(strict["parts"]), 96)
        self.assertTrue(all(item["state"] == "answered" for item in
                            task_routing.requirements(self.project, self.id)["requirements"]))

    def test_stale_supersession_stays_saved_and_real_supersession_frees_turn_space(self):
        text = "Keep the old representation."
        first = self.send("first", "steer", text, clauses=[dict(start=0, end=len(text), kind="constraint")])
        prior = task_routing.route_saved(self.project, self.id, first["id"])["requirements"][0]
        replacement = "Keep the replacement representation, except for saved clients."
        clause = dict(start=0, end=len(replacement), kind="constraint", replaces=dict(id=prior["id"], version=2))
        stale = self.send("stale", "steer", replacement, clauses=[clause])
        entry = self.inbox()["messages"][-1]
        self.assertEqual(entry["id"], stale["id"])
        self.assertEqual(entry["routing"], "pending")
        self.assertIn("targeted requirement changed", entry["routing_problem"])
        with self.assertRaisesRegex(Conflict, "waiting for its routing decision"):
            self.plan()
        task_inbox.change_waiting(self.project, self.id, message=stale["id"], version=1, action="withdraw")
        clause["replaces"]["version"] = 1
        accepted = self.send("replacement", "steer", replacement, clauses=[clause])
        with mock.patch.object(task_inbox, "MAX_TURN_MESSAGES", 1):
            current = self.plan()["task_inputs"]["messages"]
        self.assertEqual([(entry["id"], entry["text"]) for entry in current], [(accepted["id"], replacement)])
        self.assertEqual(self.inbox()["messages"][0]["state"], "resolved")
        report = task_routing.requirements(self.project, self.id)
        self.assertEqual([entry["state"] for entry in report["requirements"]], ["superseded", "open"])
        self.assertEqual(task_inbox.read_inbox(self.project, self.id, waiting=True)["messages"][0]["id"],
                         accepted["id"])

    def test_queued_replacement_has_no_effect_until_explicit_promotion(self):
        original = "Keep the current behavior."
        first = self.send("initial", "steer", original, clauses=[dict(start=0, end=len(original), kind="constraint")])
        prior = task_routing.route_saved(self.project, self.id, first["id"])["requirements"][0]
        replacement = "Preserve reviewed behavior with the compatibility adapter."
        second = self.send("later-correction", "queue", replacement, clauses=[
            dict(start=0, end=len(replacement), kind="constraint", replaces={"id":prior["id"], "version":1})])
        pending = self.inbox()
        self.assertEqual(pending["messages"][-1]["routing"], "pending")
        self.assertEqual(self.plan()["task_inputs"]["messages"][0]["id"], first["id"])
        promoted = task_inbox.change_waiting(self.project, self.id, message=second["id"], version=1,
                                             action="promote", queue_revision=pending["queue_revision"])
        self.assertEqual(promoted["message"]["routing"], "routed")
        self.assertEqual(self.plan()["task_inputs"]["messages"][0]["id"], second["id"])
        with self.assertRaisesRegex(Conflict, "already replaced"):
            task_inbox.change_waiting(self.project, self.id, message=second["id"], version=1,
                                      action="defer", queue_revision=promoted["queue_revision"])

    def test_scoped_edition_cannot_lose_its_latest_audience_map_or_replay_it(self):
        other = tasks.create(self.project, title="Second recipient", agent="local-check",
                             role_version=tasks.role_pin(None))
        original = "Document the behavior."
        initial = self.send("shared", "steer", original, targets=[other["id"]])
        left, right = "Update the original reader. ", "Check the independent writer."
        second = task_inbox.change_waiting(self.project, self.id, message=initial["id"], version=1, action="edit",
                                          text=left+right, clauses=[
                                              dict(start=0, end=len(left), kind="work", targets=[self.id]),
                                              dict(start=len(left), end=len(left+right), kind="work", targets=[other["id"]]),
                                          ])
        self.assertEqual(second["message"]["version"], 2)
        with self.assertRaisesRegex(Conflict, "explicit clause map"):
            task_inbox.change_waiting(self.project, self.id, message=initial["id"], version=2, action="edit",
                                      text="A change without the established audience map.")
        self.assertEqual(self.send("shared", "steer", original, targets=[other["id"]]), initial)
        self.assertEqual(self.plan()["task_inputs"]["messages"][0]["text"], left)
        with journal.connection(self.project, write=True) as db:
            db.execute("DELETE FROM task_requirement_edges WHERE project='.' AND task=? AND version=2", (self.id,))
        with self.assertRaisesRegex(Conflict, "approved source spans"):
            self.plan()

    def test_late_confirmation_does_not_restore_superseded_queue_item(self):
        ticket = self.fixture.assignment(profile="Delivery")
        seat = ticket["team"]["nodes"][1]
        seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        owner = tasks.create(self.project, title="Revision review", agent=seat["id"],
                             role_version=tasks.assigned_role(self.project, ticket["id"], seat["id"]))
        args = dict(conversation=owner["conversation"], mode="steer")
        text = "Keep the unchanged field."
        first = task_inbox.send(self.project, owner["id"], client_request="first", text=text,
                                clauses=[dict(start=0, end=len(text), kind="constraint")], **args)
        original = task_routing.route_saved(self.project, owner["id"], first["id"])["requirements"][0]
        mock_cli(self, self.fixture.workspace)
        plan = self.fixture.preview(ticket, [dict(id="report", seat=seat["id"], kind="harness",
                                                   instruction="Review the committed source", paths=["source.txt"])],
                                    task=owner["id"])
        run = self.fixture.approve(plan)
        _, admission = scheduler.start_run(self.project, self.project, run)
        job = plan["jobs"][0]
        attempt = scheduler.claim(self.project, run, plan, job, admission, project=self.project)
        self.assertEqual(scheduler.begin_work(self.project, attempt, job, admission), "running")
        proof = hashlib.sha256(task_inbox.prompt_input(plan, job).encode("utf-8")).hexdigest()
        with journal.transaction(self.project) as db:
            task_inbox.open_delivery(db, run, plan, job, attempt, proof)
            scheduler.registration.save_checkpoint(db, admission)
        text = "Keep the renamed field too."
        second = task_inbox.send(self.project, owner["id"], client_request="second", text=text,
                                 clauses=[dict(start=0, end=len(text), kind="constraint",
                                               replaces={key:original[key] for key in ("id", "version")})], **args)
        scheduler.finish(self.project, run, job["id"], attempt, "passed", {"task_prompt_sha256":proof}, None, admission)
        scheduler.close_run(self.project, run, "completed", admission)
        status = task_inbox.read_inbox(self.project, owner["id"])
        old, new = status["messages"]
        self.assertEqual((old["state"], old["delivery"], old["delivery_scope"]), ("resolved", "included", "historical"))
        self.assertEqual((new["id"], new["state"]), (second["id"], "waiting"))
        self.assertEqual(task_routing.requirements(self.project, owner["id"])["ready"][0]["covered_revision"], 0)

    def test_collection_receipts_are_separate_and_do_not_claim_delivery(self):
        from run_engine import message_groups

        first = self.send("chunk-a", "queue", "One constraint.", collect="batch-one")
        second = self.send("chunk-b", "queue", "A distinct question?", collect="batch-one")
        self.assertEqual(second, self.send("chunk-b", "queue", "A distinct question?", collect="batch-one"))
        with self.assertRaisesRegex(Conflict, "different accepted input"):
            self.send("chunk-b", "queue", "A distinct question?", collect="different-batch")
        page = task_inbox.read_inbox(self.project, self.id, waiting=True)
        self.assertEqual(page["steering_revision"], 0)
        self.assertEqual([item["id"] for item in page["messages"]], [first["id"], second["id"]])
        self.assertTrue(all(item["delivery_scope"] is None for item in page["messages"]))
        [group] = page["groups"]
        message_groups.use_together(self.project, self.id, approval=group["approval"])
        self.assertEqual([item["id"] for item in self.plan()["task_inputs"]["messages"]], [first["id"], second["id"]])
        self.assertTrue(all(item["delivery"] is None for item in self.inbox()["messages"]))


if __name__ == "__main__":
    unittest.main()
