from datetime import datetime, timedelta, timezone
import unittest
from unittest import mock

from run_engine import journal, scheduler, task_schedule, tasks
from team_builder.store import Conflict
from tests import test_run_engine


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.assignment = self.fixture.assignment()
        self.task = tasks.create(self.project, title="Scheduled source check", agent="local-check",
                                 role_version=tasks.role_pin(None))["id"]
        self.now = datetime(2030, 1, 1, 10, tzinfo=timezone.utc)
        clock = mock.patch.object(task_schedule, "local_now", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.rule = dict(local_start="2030-01-01T10:00", time_zone="UTC", expires_at="2030-01-05T10:00:00Z",
                         interval_days=1, max_occurrences=3, missed="skip", grace_seconds=300)

    def create(self, rule=None):
        revision = tasks.get_task(self.project, self.task)["revision"]
        args = dict(revision=revision, rule=rule or self.rule)
        preview = task_schedule.configure(self.project, self.task, **args)
        self.assertIsNone(task_schedule.status(self.project, self.task)["schedule"])
        with self.assertRaisesRegex(Conflict, "recurrence changed"):
            task_schedule.configure(self.project, self.task, approval="0" * 64, **args)
        return task_schedule.configure(self.project, self.task, approval=preview["digest"], **args)

    def test_project_attention_resolves_a_due_occurrence_without_dispatch(self):
        from team_builder.task_routes import perform
        self.create()
        def listing():
            return perform(self.project, "attention", {})["items"]
        self.assertEqual(listing(), [])
        due = task_schedule.tick(self.project, self.task)["occurrences"][0]
        self.assertEqual(listing()[0]["occurrence"], due["id"])
        self.assertEqual(listing()[0]["action"], "occurrence")
        plan = self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=self.task, occurrence=due["id"])
        run = self.fixture.approve(plan)
        self.assertEqual(listing()[0]["run"], run)
        self.assertEqual(listing()[0]["action"], "inspect")
        self.assertEqual(listing()[0]["assignment"], self.assignment["id"])
        self.assertEqual(journal.status(self.project, run)["jobs"]["scope"]["attempts"], [])
        self.now += timedelta(days=1, hours=1)
        task_schedule.tick(self.project, self.task)
        self.assertIn("missed", listing()[0]["reason"])
        self.assertFalse(perform(self.fixture.new_project("elsewhere"), "attention", {})["items"])

    def test_due_approval_and_start_are_separate_and_recheck_schedule_state(self):
        configured = self.create()
        self.assertEqual(configured["occurrences"], [])
        first = task_schedule.tick(self.project, self.task)["occurrences"][0]
        self.assertEqual(first["state"], "approval-needed")
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"], [first])
        job = self.fixture.scope_job()
        plan = self.fixture.preview(self.assignment, [job], task=self.task, occurrence=first["id"])
        run = self.fixture.approve(plan)
        self.assertEqual(journal.status(self.project, run)["jobs"]["scope"]["attempts"], [])
        paused = task_schedule.control(self.project, self.task, revision=tasks.get_task(self.project, self.task)["revision"],
                                       operation="pause")
        with self.assertRaisesRegex(ValueError, "occurrence is paused"):
            scheduler.execute(self.project, run)
        task_schedule.control(self.project, self.task, revision=paused["revision"], operation="resume")
        result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"][0]["state"], "started")
        changed = self.fixture.preview(self.assignment, [dict(job, instruction="Another check")], task=self.task,
                                       occurrence=first["id"])
        with self.assertRaisesRegex(Conflict, "different run approval"):
            self.fixture.approve(changed)

    def test_missed_expiry_clock_rollback_and_owner_change_hold(self):
        self.create(dict(self.rule, missed="keep-latest"))
        self.now += timedelta(days=2, minutes=6)
        revision = tasks.get_task(self.project, self.task)["revision"]
        tasks.change(self.project, self.task, "restart", revision=revision)
        due = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual([item["state"] for item in due], ["missed", "missed", "held"])
        self.assertIn("owner", due[-1]["blocker"])
        self.now -= timedelta(days=1)
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"], due)
        self.now += timedelta(days=4)
        final = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(len(final), 3)
        self.assertEqual(final[-1]["state"], "expired")

    def test_iana_fold_occurs_once_and_gap_is_visible_when_database_available(self):
        try:
            task_schedule.zone("America/New_York")
        except ValueError:
            self.skipTest("IANA database unavailable on this host")
        normal = dict(self.rule, time_zone="America/New_York", local_start="2030-11-03T01:30")
        local, due, exists = task_schedule.calendar_due(normal, 0)
        self.assertTrue(exists)
        self.assertEqual((local, task_schedule.utc_text(due)), ("2030-11-03T01:30", "2030-11-03T05:30:00Z"))
        gap = dict(normal, local_start="2030-03-10T02:30")
        self.assertFalse(task_schedule.calendar_due(gap, 0)[-1])
