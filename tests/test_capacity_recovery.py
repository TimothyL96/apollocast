"""Synthetic scheduler integration coverage for capacity and recovery."""
from unittest import TestCase, mock

from run_engine import contracts, journal, process, recovery, scheduler
from tests import test_quorum, test_run_engine


class CapacityRecoveryTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    setup_plan = test_quorum.QuorumTests.setup_plan
    plan = test_quorum.QuorumTests.plan

    def test_native_slot_survives_cancel_and_unknown_recovery(self):
        ticket, spec = self.setup_plan()
        spec['work_contract'].update(max_native_parallel=1, max_native_activations=5)
        plan = self.plan(ticket, spec)
        run = self.approve(plan)
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project, workspace, run)
        fast, late = (next(j for j in plan['jobs'] if j['id'] == key) for key in ('fast', 'late'))
        attempt = scheduler.claim(workspace, run, plan, fast, admission, project=self.project)
        self.assertIsNotNone(attempt)
        self.assertEqual(scheduler.begin_work(workspace, attempt, fast, admission), 'running')
        self.assertIsNone(scheduler.claim(workspace, run, plan, late, admission, project=self.project))
        revision = journal.status(self.project, run)['revision']
        cancel = recovery.control(self.project, run, 'cancel-slot', revision=revision, job='fast', dispatch=False)
        self.assertEqual(cancel['control']['outcome'], 'accepted')
        scheduler.finish(workspace, run, 'fast', attempt, 'lease-unconfirmed', {}, 'Fixture exit unknown', admission)
        self.assertIsNone(scheduler.claim(workspace, run, plan, late, admission, project=self.project))
        scheduler.close_run(workspace, run, 'interrupted', admission)
        with mock.patch.object(process, 'owner_state', return_value='stopped'), \
             mock.patch.object(process, 'attempt_stopped', return_value=False) as stopped:
            unknown = recovery.control(self.project, run, 'recover', revision=journal.status(self.project, run)['revision'], dispatch=False)
            self.assertEqual(unknown['control']['outcome'], 'unknown')
            self.assertEqual(unknown['jobs']['fast']['state'], 'lease-unconfirmed')
            stopped.return_value = True
            settled = recovery.control(self.project, run, 'recover', revision=unknown['revision'], dispatch=False)
        self.assertEqual(settled['jobs']['fast']['state'], 'cancelled')
        with journal.connection(workspace) as db:
            self.assertEqual(contracts.counts(db, run)['fast'], 1)
        resumed = recovery.control(self.project, run, 'resume', revision=settled['revision'], dispatch=False)
        self.assertEqual(resumed['control']['outcome'], 'accepted')
        plan, admission = scheduler.start_run(self.project, workspace, run)
        self.assertIsNotNone(scheduler.claim(workspace, run, plan, late, admission, project=self.project))
        scheduler.close_run(workspace, run, 'interrupted', admission)

    def test_failed_work_retry_cannot_consume_verification_reserve(self):
        from run_engine import planner

        ticket = self.assignment()
        work = self.scope_job(job='work')
        self.project.joinpath('source.txt').write_text('changed', encoding='utf-8')
        self.git(self.project, 'add', 'source.txt')
        self.git(self.project, 'commit', '-qm', 'change fixture')
        work['input'].update(head=self.git(self.project, 'rev-parse', 'HEAD'), allowed=['fixture.json'])
        check = self.scope_job(job='check', needs=['work'])
        spec = dict(jobs=[work, check], work_contract=dict(participation='minimum',
                    required_jobs=['work', 'check'], max_activations=3, max_attempts_per_job=2,
                    verification_reserve={'check': 2}))
        plan = planner.make_plan(self.project, ticket['id'], spec)
        run = self.approve(plan)
        result = scheduler.execute(self.project, run)
        self.assertEqual(result['jobs']['work']['state'], 'failed')
        with journal.connection(journal.location(self.project)) as db:
            outcome, reason, _ = recovery.retry_plan(db, run, plan, 'work')
            self.assertEqual(outcome, 'rejected')
            self.assertIn('protected reserve', reason)
            self.assertEqual(contracts.counts(db, run)['work'], 1)
