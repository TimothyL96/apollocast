from datetime import datetime, timedelta, timezone
import unittest
from unittest import mock

from run_engine import journal, recovery, scheduler, task_continuity, task_schedule, tasks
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
        before = task_schedule.status(self.project, self.task)
        preview = task_schedule.configure(self.project, self.task, **args)
        with self.assertRaisesRegex(Conflict, "recurrence changed"):
            task_schedule.configure(self.project, self.task, approval="0" * 64, **args)
        self.assertEqual(task_schedule.status(self.project, self.task), before)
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

    def use_legacy_occurrence_schema(self):
        with journal.transaction(journal.location(self.project)) as db:
            db.execute("ALTER TABLE execution_log.task_occurrences RENAME TO occurrence_fixture")
            db.execute("CREATE TABLE execution_log.task_occurrences (id TEXT PRIMARY KEY, schedule TEXT NOT NULL "
                       "REFERENCES task_schedules(id), version INTEGER NOT NULL, due TEXT NOT NULL, state TEXT NOT NULL, "
                       "run TEXT REFERENCES execution(id), document TEXT NOT NULL, UNIQUE(schedule,due))")
            db.execute("INSERT INTO task_occurrences SELECT * FROM occurrence_fixture")
            db.execute("DROP TABLE execution_log.occurrence_fixture")

    def test_revised_legacy_schedule_replaces_an_unstarted_occurrence(self):
        self.create()
        first, = task_schedule.tick(self.project, self.task)["occurrences"]
        job = self.fixture.scope_job()
        run = self.fixture.approve(self.fixture.preview(self.assignment, [job], task=self.task, occurrence=first["id"]))
        self.use_legacy_occurrence_schema()
        # Old records are still readable and ticking is safe before configuration migrates them.
        old, = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(old, dict(first, state="approved", run=run))

        self.create(dict(self.rule, grace_seconds=600))
        superseded, replacement = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(superseded, dict(old, state="superseded"))
        self.assertEqual(replacement["utc_due"], old["utc_due"])
        self.assertEqual(replacement["version"], 2)
        self.assertNotEqual(replacement["id"], old["id"])
        self.assertIsNone(replacement["run"])
        self.assertEqual(replacement["state"], "approval-needed")
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"], [superseded, replacement])
        with self.assertRaisesRegex(ValueError, "no longer current"):
            scheduler.execute(self.project, run)
        status = journal.status(self.project, run)
        self.assertEqual(status["jobs"]["scope"]["attempts"], [])
        replacement_plan = self.fixture.preview(self.assignment, [job], task=self.task, occurrence=replacement["id"])
        with self.assertRaisesRegex(Conflict, "already has an unstarted or paused approval"):
            self.fixture.approve(replacement_plan)
        recovery.control(self.project, run, "cancel", revision=status["revision"])
        replacement_run = self.fixture.approve(replacement_plan)
        self.assertEqual(journal.status(self.project, replacement_run)["jobs"]["scope"]["attempts"], [])
        self.assertEqual(scheduler.execute(self.project, replacement_run)["state"], "completed")
        self.assertEqual(task_schedule.status(self.project, self.task)["occurrences"],
                         [superseded, dict(replacement, run=replacement_run, state="started")])

    def test_first_due_tick_migrates_a_schedule_already_revised_by_the_old_release(self):
        self.create()
        first, = task_schedule.tick(self.project, self.task)["occurrences"]
        self.use_legacy_occurrence_schema()
        with mock.patch.object(task_schedule, "initialize"):
            revised = self.create(dict(self.rule, grace_seconds=600))
        self.assertEqual(revised["schedule"]["cursor"], 0)
        old = dict(first, state="superseded")
        self.assertEqual(task_schedule.status(self.project, self.task)["occurrences"], [old])
        with journal.connection(journal.location(self.project)) as db:
            self.assertFalse(any(index["name"] == "task_occurrences_slot"
                                 for index in db.execute("PRAGMA index_list(task_occurrences)")))

        checked = task_schedule.tick(self.project, self.task)
        history, replacement = checked["occurrences"]
        self.assertEqual(history, old)
        self.assertEqual(checked["schedule"]["cursor"], 1)
        self.assertEqual(replacement["utc_due"], first["utc_due"])
        self.assertEqual((replacement["version"], replacement["state"], replacement["run"]), (2, "approval-needed", None))
        self.assertEqual(task_schedule.tick(self.project, self.task), checked)

    def test_revised_schedule_does_not_replay_a_started_slot(self):
        self.create()
        first, = task_schedule.tick(self.project, self.task)["occurrences"]
        job = self.fixture.scope_job()
        old_run = self.fixture.approve(self.fixture.preview(self.assignment, [job], task=self.task, occurrence=first["id"]))
        self.assertEqual(scheduler.execute(self.project, old_run)["state"], "completed")
        self.create(dict(self.rule, grace_seconds=600))
        spent = dict(first, state="started", run=old_run)
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"], [spent])
        self.assertEqual(task_schedule.tick(self.project, self.task)["occurrences"], [spent])
        with self.assertRaisesRegex(Conflict, "no longer current"):
            self.fixture.preview(self.assignment, [job], task=self.task, occurrence=first["id"])
        self.now += timedelta(days=1)
        history, next_due = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(history, spent)
        self.assertEqual((next_due["version"], next_due["ordinal"], next_due["state"]), (2, 2, "approval-needed"))

    def test_pending_occurrence_follows_changes_to_its_blocker(self):
        from team_builder.task_routes import perform

        self.create()
        due, = task_schedule.tick(self.project, self.task)["occurrences"]
        for reason in ("Waiting for a dependency", "Waiting for an updated dependency", None):
            revision = tasks.get_task(self.project, self.task)["revision"]
            if reason:
                task_continuity.wait_control(self.project, self.task, revision=revision, operation="set",
                                             reason=reason, next_action="Review the dependency")
            else:
                task_continuity.wait_control(self.project, self.task, revision=revision, operation="clear")
            current, = task_schedule.tick(self.project, self.task)["occurrences"]
            self.assertEqual(current, dict(due, state="held" if reason else "approval-needed", blocker=reason))
        attention, = perform(self.project, "attention", {})["items"]
        self.assertEqual(attention["reason"], due["local_due"] + " · approval needed")

    def test_expiry_requires_a_utc_date_and_time(self):
        for expires in ("2030-01-02Z", "2030-01-02+01:00Z", "2030-01-02T10:00+01:00Z"):
            with self.subTest(expires=expires):
                with self.assertRaisesRegex(ValueError, "UTC timestamp"):
                    task_schedule.normalize(dict(self.rule, expires_at=expires))

    def test_fractional_expiry_while_paused_and_clock_rollback_after_review(self):
        expires = "2030-01-01T10:00:00.500000Z"
        configured = self.create(dict(self.rule, expires_at=expires))
        self.assertEqual(configured["schedule"]["document"]["rule"]["expires_at"], expires)
        self.now += timedelta(milliseconds=400)
        due, = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(due["state"], "approval-needed")
        self.assertEqual(due["observed_at"], "2030-01-01T10:00:00.400000Z")
        revision = tasks.get_task(self.project, self.task)["revision"]
        task_schedule.control(self.project, self.task, revision=revision, operation="pause")
        self.now += timedelta(milliseconds=100)
        expired, = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(expired, dict(due, state="expired"))

        self.now -= timedelta(milliseconds=100)
        self.create(dict(self.rule, expires_at=expires))
        historical, current = task_schedule.tick(self.project, self.task)["occurrences"]
        self.assertEqual(historical, expired)
        self.assertEqual(current["state"], "missed")
        self.assertEqual(current["observed_at"], expires)
        with self.assertRaisesRegex(Conflict, "no longer current"):
            self.fixture.preview(self.assignment, [self.fixture.scope_job()], task=self.task, occurrence=current["id"])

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
