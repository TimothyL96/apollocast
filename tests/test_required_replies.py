"""A named evidence source cannot be replaced by a faster optional reply."""
import json
from unittest import TestCase

from run_engine import collective, foundation, journal, quorum, review, trace
from tests import test_typed_replies


class NamedReplyTests(TestCase):
    for name in ("setUp", "prepare", "git", "new_project", "assignment", "approve", "child", "run_cli",
                 "setup_plan", "request_plan", "plan", "execute", "setup_typed", "request", "response"):
        locals()[name] = getattr(test_typed_replies.TypedReplyTests, name)
    del name

    def configuration(self):
        ticket, spec = self.setup_typed()
        spec["jobs"][-1]["quorum"].update(selection="reported-available", required_available=["late"])
        spec["jobs"][3]["max_requests"] = 2
        return ticket, spec

    def outputs(self, plan, status="available"):
        return dict(required=self.request({"fast": "Earlier question", "late": "Check exception"}),
                    fast=self.response(plan, "fast", "Earlier question", "available", "EXCLUDED SOURCE"),
                    late=self.response(plan, "late", "Check exception", status, "EXCEPTION EVIDENCE"))

    def test_named_source_survives_faster_reply_and_replay(self):
        plan = self.plan(*self.configuration())
        run, result, prompts = self.execute(plan, late_wait=False, outputs=self.outputs(plan),
                                            readers=("reader", "required"))
        self.assertEqual(result["state"], "completed", result)
        requester, reader = prompts
        self.assertEqual(requester["required_available_targets"], ["late"])
        self.assertEqual(reader["required_available"], ["late"])
        self.assertEqual([item["job"] for item in reader["dependencies"]], ["late"])
        self.assertIn("EXCEPTION EVIDENCE", json.dumps(reader))
        self.assertNotIn("EXCLUDED SOURCE", json.dumps(reader))
        self.assertNotIn("PRIVATE requester", json.dumps(reader))
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        view = foundation.scoped(self.project, run, "reader", query="EXCLUDED")
        self.assertEqual(view["matches_returned"], 0)
        graph = collective.inspect(self.project, run)["execution"]["observed"]
        self.assertEqual({item["origin"]["job"] for item in graph["exchanges"]
                          if item["recipient"]["job"] == "reader"}, {"late"})
        events = trace.read(self.project, run, limit=100)["events"]
        first = next(event["cursor"] for event in events if event["kind"] == "attempt-passed"
                     and event["job"] == "fast")
        replay = trace.read(self.project, run, through=first)["summary"]
        self.assertEqual(next(item["waiting_for"] for item in replay["waiting"] if item["job"] == "reader"), ["late"])
        proof = next(event["quorum"] for event in events if "quorum" in event)
        self.assertEqual([item["job"] for item in proof["considered"]], ["fast", "late"])
        self.assertEqual([item["job"] for item in proof["selected"]], ["late"])
        self.assertEqual(proof["required_available"], ["late"])
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(item for item in journal.matching_events(db, run, kind="attempt-started")
                         if item["job"] == "reader")
            event["details"]["quorum"]["required_available"] = ["fast"]
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        self.assertTrue(review.inspect(self.project, run)["handoff"]["issues"])
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "reader")

    def test_denied_or_omitted_named_reply_does_not_fall_back(self):
        for status in ("denied", "omitted"):
            with self.subTest(status=status):
                plan = self.plan(*self.configuration())
                outputs = self.outputs(plan, "denied")
                if status == "omitted":
                    outputs["required"] = self.request({"fast": "Earlier question"})
                _, result, prompts = self.execute(plan, late_wait=False, outputs=outputs)
                self.assertEqual(result["jobs"]["reader"]["state"], "blocked", result)
                self.assertFalse(result["jobs"]["reader"]["attempts"])
                self.assertFalse(prompts)

    def test_deadline_closes_named_wait_without_fabricating_availability(self):
        ticket, spec = self.configuration()
        spec["jobs"][-1]["quorum"]["timeout_seconds"] = 1
        plan = self.plan(ticket, spec)
        run, result, prompts = self.execute(plan, late_wait=False, outputs=self.outputs(plan),
                                            expire_after="any")
        self.assertFalse(prompts)
        self.assertEqual(result["jobs"]["reader"]["state"], "blocked", result)
        events = trace.read(self.project, run, limit=100)["events"]
        proof = next(event["quorum_timeout"] for event in events if "quorum_timeout" in event)
        self.assertEqual(proof["required_available"], ["late"])
        self.assertEqual(proof["selected"], [])

    def test_invalid_names_and_shared_capacity(self):
        ticket, spec = self.configuration()
        q = spec["jobs"][-1]["quorum"]
        for bad in ([], ["unknown"], ["fast", "late"], [None], "fast", ["late", "late"]):
            q["required_available"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Required available"):
                self.plan(ticket, spec)
        q["required_available"] = ["late"]
        del q["selection"]
        with self.assertRaisesRegex(ValueError, "Required available"):
            self.plan(ticket, spec)
        jobs = dict(a=dict(max_requests=1), b=dict(max_requests=1),
                    first=dict(quorum=dict(members=["a1", "b1"], minimum=1, required_available=["a1"])),
                    second=dict(quorum=dict(members=["a2", "b2"], minimum=1)),
                    a1=dict(request_gate="a"), a2=dict(request_gate="a"),
                    b1=dict(request_gate="b"), b2=dict(request_gate="b"))
        quorum.validate_request_capacity(jobs)
        jobs["second"]["quorum"]["required_available"] = ["a2"]
        with self.assertRaisesRegex(ValueError, "cannot cover"):
            quorum.validate_request_capacity(jobs)
