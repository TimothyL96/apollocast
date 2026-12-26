import unittest

from run_engine import amendment, journal, planner, review, scheduler, task_inbox, tasks
from team_builder.store import Conflict
from tests import test_run_engine
from tool_catalog.checks import digest


class TaskAmendmentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.assignment = self.fixture.assignment()
        stable = self.fixture.scope_job(job="stable")
        changed = self.fixture.scope_job(job="affected")
        self.spec = dict(jobs=[stable, changed], review=dict(
            authors=["stable", "affected"], criteria=[
                dict(id="compatibility", requested="Check the fixture", evidence=["stable", "affected"])]))
        plan = planner.make_plan(self.project, self.assignment["id"], self.spec)
        self.run = self.fixture.approve(plan)
        result = scheduler.execute(self.project, self.run)
        self.assertEqual(result["state"], "completed")
        self.assertNotIn("task", result["plan"])
        self.task = tasks.get_task(self.project, result["task"]["approval"]["id"])
        self.args = dict(handoff=review.inspect(self.project, self.run)["handoff_id"],
                         spec=dict(self.spec, jobs=[stable, dict(changed, instruction="Check the revised requirement")]))

    def test_late_steering_invalidates_older_amendment_and_keeps_unchanged_check(self):
        early = amendment.perform(self.project, self.run, **self.args)
        correction = task_inbox.send(self.project, self.task["id"], conversation=self.task["conversation"],
                                     client_request="late", mode="steer", text="Retain the compatibility check.")
        amended = review.inspect(self.project, self.run)
        self.assertTrue(any("steering changed" in issue for issue in amended["handoff"]["issues"]))
        with self.assertRaisesRegex(Conflict, "handoff changed"):
            amendment.perform(self.project, self.run, **self.args)
        self.args["handoff"] = amended["handoff_id"]
        with self.assertRaisesRegex(Conflict, "amendment changed"):
            amendment.perform(self.project, self.run, approval=early["digest"], **self.args)
        current = amendment.perform(self.project, self.run, **self.args)
        approved = amendment.perform(self.project, self.run, approval=current["digest"], **self.args)
        successor = journal.status(self.project, approved["successor"])
        self.assertEqual(successor["task"]["approval"]["id"], self.task["id"])
        self.assertEqual(successor["plan"]["task_inputs"]["messages"][0]["id"], correction["id"])
        self.assertEqual(successor["jobs"]["stable"]["state"], "passed")
        self.assertEqual(successor["jobs"]["stable"]["origin"]["run"], self.run)
        self.assertEqual(successor["jobs"]["affected"]["state"], "pending")
        self.assertEqual(successor["jobs"]["affected"]["attempts"], [])
        completed = scheduler.execute(self.project, successor["id"])
        self.assertEqual(completed["state"], "completed")
        evidence = review.inspect(self.project, successor["id"])["handoff"]["jobs"]["stable"]
        self.assertEqual(evidence["origin"]["run"], self.run)
        self.assertIsNotNone(evidence["observation"])

    def test_old_review_cannot_amend_under_replacement_owner(self):
        transfer_args = dict(revision=self.task["revision"], options=dict(
            agent="replacement", role_version=digest("replacement"), rationale="Use the new approved owner"))
        proposed = tasks.change(self.project, self.task["id"], "transfer", **transfer_args)
        tasks.change(self.project, self.task["id"], "transfer", approval=proposed["digest"], **transfer_args)
        report = review.inspect(self.project, self.run)
        self.assertIn("This approval no longer belongs to the current task owner", report["handoff"]["issues"])
        self.args["handoff"] = report["handoff_id"]
        with self.assertRaisesRegex(Conflict, "fresh task plan"):
            amendment.perform(self.project, self.run, **self.args)

    def test_reordered_steering_invalidates_a_completed_tool_review(self):
        task = self.task["id"]
        first, second = [task_inbox.send(
            self.project, task, conversation=self.task["conversation"], client_request=key,
            mode="steer", text=text)
            for key, text in (("primary", "Keep the first output."), ("secondary", "Keep the second output."))]
        plan = planner.make_plan(self.project, self.assignment["id"], self.spec, task=task)
        self.assertEqual([item["id"] for item in plan["task_inputs"]["messages"]], [first["id"], second["id"]])
        run = self.fixture.approve(plan)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        original = review.inspect(self.project, run)
        self.assertFalse(original["handoff"]["issues"])
        handoff = original["handoff_id"]
        review.decide(self.project, run, handoff=handoff, verdict="approved", by="Fixture reviewer", note="Verified.")
        self.assertTrue(review.inspect(self.project, run, export_handoff=handoff))

        for action in ("defer", "promote"):
            inbox = task_inbox.read_inbox(self.project, task, waiting=True)
            task_inbox.change_waiting(self.project, task, message=first["id"], version=1, action=action,
                                      queue_revision=inbox["queue_revision"])
        current = planner.make_plan(self.project, self.assignment["id"], self.spec, task=task)
        self.assertEqual([(item["id"], item["version"]) for item in current["task_inputs"]["messages"]],
                         [(second["id"], 1), (first["id"], 1)])
        amended = review.inspect(self.project, run)
        self.assertTrue(any("steering changed" in issue for issue in amended["handoff"]["issues"]))
        with self.assertRaisesRegex(ValueError, "current approved"):
            review.inspect(self.project, run, export_handoff=handoff)
