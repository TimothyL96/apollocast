"""Real scheduler and review with deterministic, no-account report fixtures."""
import copy
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import adapters, contracts, foundation, journal, planner, process, quorum, review, scheduler, trace
from team_builder import model, plan_drafts
from team_builder.store import perform
from tests import test_run_engine


class QuorumTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve

    def setup_plan(self, minimum=1):
        ticket = self.assignment()
        seats = [model.new_seat('worker', key, None) for key in ('fast', 'late', 'bad', 'reader', 'required')]
        for seat in seats:
            seat['settings'] = dict(harness='codex', provider='chatgpt')
            seat['context'] = dict(version=1, mode='standard', inputs=['role_instructions', 'dependency_outputs'])
        edges = [dict(id='share-'+key, kind='share', source=key, target='reader', pass_on='full-authorized')
                 for key in ('fast', 'late', 'bad')]
        ticket['team'].update(nodes=seats, slots=4, next_id=6, architecture=dict(version=1, groups=[], edges=edges))
        ticket = perform(self.project, 'update', ticket)
        def job(key, **extra):
            return dict(id=key, seat=key, kind='harness', instruction='FIXTURE-'+key, paths=[], **extra)
        members = ['fast', 'late', 'bad']
        spec = dict(jobs=[job('fast'), job('late'), job('bad'), job('required'), job('reader',
                    needs=members+['required'], disclose=members, quorum=dict(members=members, minimum=minimum))],
                    review=dict(authors=['reader'], criteria=[dict(id='outcome', requested='Read selected evidence', evidence=['reader'])]),
                    work_contract=dict(participation='minimum', required_jobs=['reader', 'required'], max_activations=5, max_attempts_per_job=1))
        return ticket, spec

    def plan(self, ticket, spec):
        return planner.make_plan(self.project, ticket['id'], spec, workspace_slots=4, project_slots=4, allow_unready=True)

    def execute(self, plan, *, fail_fast=False, late_wait=True, fail_required=False, outputs=None):
        run = self.approve(plan)
        release_late = threading.Event()
        observed = []
        def adapter(seat, *, prompt, cwd, output_path, **kwargs):
            supplied = json.loads(prompt.split('\n\n')[-1])
            return SimpleNamespace(kind='codex', version='fixture', requested={}, confirmed={},
                permission_profile='fixture', capture_stdout=False, supplied=supplied, seat=seat['id'])
        def execute(invocation, *, output, stdout, started, **options):
            self.assertTrue(started())
            key = invocation.supplied["job"].split("FIXTURE-", 1)[-1]
            if key == 'reader':
                observed.append(invocation.supplied)
                release_late.set()
            if key == 'late' and late_wait:
                self.assertTrue(release_late.wait(8), 'Continuation must be dispatched before the late worker settles')
            if key == 'bad' or (key == 'fast' and fail_fast) or (key == 'required' and fail_required):
                return 'failed', 'fixture failed'
            output.write_text((outputs or {}).get(key, 'RESULT-'+key), encoding='utf-8')
            return 'passed', None
        notices = {j['id']: {'ready': True} for j in plan['jobs']}
        with mock.patch.object(planner, 'readiness', return_value=notices), \
                mock.patch('run_engine.preparation.readiness', return_value=notices), \
                mock.patch.object(adapters, 'prepare_adapter', side_effect=adapter), \
                mock.patch.object(process, 'execute', side_effect=execute):
            status = scheduler.execute(self.project, run)
        return run, status, observed

    def test_early_quorum_pins_only_selected_content_and_review(self):
        ticket, spec = self.setup_plan()
        draft = plan_drafts.save(self.project, ticket['id'], ticket['revision'], 0, spec)
        self.assertEqual(draft['spec'], spec)
        plan = self.plan(ticket, spec)
        contracts.require(plan)
        self.assertEqual(contracts.reservation(plan, {})['protected_quorum'], 3)
        run, result, observed = self.execute(plan)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['jobs']['bad']['state'], 'failed')
        self.assertEqual(len(observed), 1)
        self.assertEqual([d['job'] for d in observed[0]['dependencies']], ['fast'])
        self.assertNotIn('RESULT-late', json.dumps(observed))
        events = trace.read(self.project, run, limit=100)['events']
        claims = [event for event in events if 'quorum' in event]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]['quorum']['selected'][0]['job'], 'fast')
        self.assertLess(claims[0]['cursor'], next(e['cursor'] for e in events if e['kind']=='attempt-passed' and e['job']=='late'))
        self.assertFalse(review.inspect(self.project, run)['handoff']['issues'])
        scoped = foundation.scoped(self.project, run, 'reader', query='RESULT', include_archive=True)
        self.assertEqual({entry['job']: entry['status'] for entry in scoped['handoffs']},
                         {'fast':'verified-retained', 'late':'not-selected-by-quorum', 'bad':'not-selected-by-quorum'})
        self.assertNotIn('RESULT-late', json.dumps(scoped))
        # An altered selection cannot make a late report part of the approved prompt.
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(e for e in journal.matching_events(db, run, kind='attempt-started') if e['job']=='reader')
            event['details']['quorum']['selected'][0]['job'] = 'late'
            db.execute('UPDATE events SET document=? WHERE id=?', (journal.encoded(event), event['id']))
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, 'reader', query='RESULT')

    def test_unreachable_quorum_and_failed_hard_dependency_block(self):
        ticket, spec = self.setup_plan(minimum=3)
        run, result, observed = self.execute(self.plan(ticket, spec), late_wait=False)
        self.assertEqual(result['jobs']['reader']['state'], 'blocked')
        self.assertFalse(observed)
        self.assertNotEqual(result['state'], 'completed')
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])
        spec['jobs'][-1]['quorum']['minimum'] = 1
        run, result, observed = self.execute(self.plan(ticket, spec), late_wait=False, fail_required=True)
        self.assertEqual(result['jobs']['reader']['state'], 'blocked')
        self.assertFalse(observed)
        self.assertNotEqual(result['state'], 'completed')

    def test_invalid_thresholds_required_members_and_reserves(self):
        ticket, spec = self.setup_plan()
        invalid = []
        for field in (dict(minimum=0), dict(minimum=True), dict(minimum=4), dict(members=['fast','fast']), dict(members=['missing'])):
            candidate = copy.deepcopy(spec); candidate['jobs'][-1]['quorum'].update(field); invalid.append(candidate)
        for field in (dict(max_activations=4), dict(max_attempts_per_job=2), dict(required_jobs=['reader','required','fast'])):
            candidate = copy.deepcopy(spec); candidate['work_contract'].update(field); invalid.append(candidate)
        candidate = copy.deepcopy(spec); del candidate['work_contract']; invalid.append(candidate)
        candidate = copy.deepcopy(spec); candidate['review']['authors'].append('fast'); invalid.append(candidate)
        candidate = copy.deepcopy(spec); candidate['jobs'][3]['needs']=['fast']; invalid.append(candidate)
        candidate = copy.deepcopy(spec); candidate['jobs'][1]['seat']='fast'; invalid.append(candidate)
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                self.plan(ticket, candidate)
        self.assertEqual(quorum.state(spec['jobs'][-1], dict(fast='passed',late='running',bad='failed',required='passed'))[0], 'ready')
        self.assertEqual(quorum.state(spec['jobs'][-1], dict(fast='passed',late='running',bad='failed',required='failed'))[0], 'blocked')

    def request_plan(self):
        ticket, spec = self.setup_plan()
        seats = ticket['team']['nodes']
        ticket['team']['nodes'] = [seat for seat in seats if seat['id'] != 'required']
        ticket['team']['slots'] = 1  # No idle requester may hold the only slot.
        members = ['fast', 'late', 'bad']
        ticket['team']['architecture']['edges'] = [
            dict(id=kind+'-'+key, kind=kind, source='reader' if kind=='request' else key,
                 target=key if kind=='request' else 'reader', pass_on='full-authorized')
            for key in members for kind in ('request', 'reply')]
        ticket = perform(self.project, 'update', ticket)
        for job in spec['jobs'][:3]:
            job.update(needs=['required'], disclose=['required'], routes={'required':dict(kind='request')}, request_gate='required')
        spec['jobs'][3]['seat'] = 'reader'
        spec['jobs'][-1]['routes'] = {key:dict(kind='reply',request='required') for key in members}
        return ticket, spec

    def test_preapproved_request_and_declined_slots_are_correlated(self):
        ticket, spec = self.request_plan()
        plan = self.plan(ticket, spec)
        run, result, observed = self.execute(plan, late_wait=False, outputs={'required':json.dumps(dict(version=1,requests=['fast'],report='Need only fast'))})
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['jobs']['late']['state'], 'skipped')
        self.assertEqual(result['jobs']['bad']['state'], 'skipped')
        self.assertEqual([d['job'] for d in observed[0]['dependencies']], ['fast'])
        handoff = review.inspect(self.project, run)['handoff']
        self.assertFalse(handoff['issues'], handoff['issues'])
        traced = [event for event in trace.read(self.project, run, limit=100)['events'] if 'request_gate' in event]
        self.assertEqual({event['job']:event['request_gate']['selected'] for event in traced}, {'fast':True,'late':False,'bad':False})
        self.assertTrue(handoff['jobs']['fast']['request_gate']['selected'])
        self.assertFalse(handoff['jobs']['late']['request_gate']['selected'])
        scoped = foundation.scoped(self.project, run, 'late', query='Need only fast', include_archive=True)
        self.assertEqual(scoped['handoffs'][0]['status'], 'not-selected-by-request')
        self.assertNotIn('Need only fast', json.dumps(scoped['handoffs']))
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(e for e in journal.matching_events(db, run, kind='job-skipped') if e['job']=='late')
            event['details']['request_gate']['selected'] = True
            db.execute('UPDATE events SET document=? WHERE id=?', (journal.encoded(event), event['id']))
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])

    def test_invalid_request_or_declined_quorum_fails_closed(self):
        ticket, spec = self.request_plan()
        plan = self.plan(ticket, spec)
        for raw in ('{"version":1,"requests":["unknown"],"report":"x"}',
                    '{"version":1,"version":1,"requests":["fast"],"report":"x"}',
                    '{"version":1,"requests":[],"report":"nothing needed"}'):
            with self.subTest(raw=raw):
                run, result, observed = self.execute(plan, late_wait=False, outputs={'required':raw})
                self.assertNotEqual(result['state'], 'completed')
                self.assertEqual(result['jobs']['reader']['state'], 'blocked')
                self.assertFalse(observed)
                self.assertFalse(any(state['state']=='passed' for key,state in result['jobs'].items() if key in ('fast','late','bad')))
        invalid = copy.deepcopy(spec)
        del invalid['jobs'][0]['routes']
        with self.assertRaises(ValueError):
            self.plan(ticket, invalid)
