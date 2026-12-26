"""Real scheduler and review with deterministic, no-account report fixtures."""
import copy
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import adapters, contracts, foundation, journal, planner, process, quorum, recovery, review, scheduler, trace
from tests.codex_fixture import mock_invocation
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
    child = test_run_engine.RunEngineTests.child
    run_cli = test_run_engine.RunEngineTests.run_cli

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

    def execute(self, plan, *, fail_fast=False, late_wait=True, fail_required=False, outputs=None, readers=("reader",), expire_after=None, on_active=None, before_start=None, observe_cancel=None, telemetry=None):
        run = self.approve(plan)
        if before_start:
            before_start(run)
        release_late = threading.Event()
        observed = []
        # Drive the durable UTC clock with explicit lifecycle barriers rather
        # than races against slow CI hosts. The actual scheduler and journal
        # still admit and finish every attempt normally.
        hard_passed, optional_started, expired_recorded = (threading.Event() for _ in range(3))
        baseline = datetime.now(timezone.utc)
        def clock():
            return (baseline + timedelta(seconds=2 if hard_passed.is_set() and optional_started.is_set() else 0)).isoformat(timespec="milliseconds")
        original_finish, original_close = scheduler.finish, quorum.close_expired
        def finish(workspace, run, job, attempt, state, result, reason, admission):
            original_finish(workspace, run, job, attempt, state, result, reason, admission)
            if job == "required" and state == "passed":
                hard_passed.set()
        def close(*args):
            closed = original_close(*args)
            expired_recorded.set()
            return closed
        def adapter(seat, *, prompt, cwd, output_path, **kwargs):
            supplied = json.loads(prompt.split('\n\n')[-1])
            return SimpleNamespace(kind='codex', version='fixture', requested={}, confirmed={},
                permission_profile='fixture', capture_stdout=False, supplied=supplied, seat=seat['id'])
        def execute(invocation, *, output, stdout, started, **options):
            self.assertTrue(started())
            key = invocation.supplied["job"].split("FIXTURE-", 1)[-1]
            if on_active:
                on_active(run, key)
            if observe_cancel:
                outcome = observe_cancel(key, options["cancel"])
                if outcome is not None:
                    return outcome
            if key in readers:
                observed.append(invocation.supplied)
                release_late.set()
            if key == 'late' and late_wait:
                self.assertTrue(release_late.wait(8), 'Continuation must be dispatched before the late worker settles')
            if expire_after is not None and key in ("fast", "late", "bad"):
                if expire_after == "any" or expire_after == key:
                    optional_started.set()
                self.assertTrue(expired_recorded.wait(20), "Logical deadline must close before a late result returns")
            if key == 'bad' or (key == 'fast' and fail_fast) or (key == 'required' and fail_required):
                return 'failed', 'fixture failed'
            for event in (telemetry or {}).get(key, []):
                stdout(json.dumps(event).encode("utf-8") + b"\n")
            output.write_text((outputs or {}).get(key, 'RESULT-'+key), encoding='utf-8')
            return 'passed', None
        notices = {j['id']: {'ready': True} for j in plan['jobs']}
        from contextlib import ExitStack
        with ExitStack() as stack:
            if expire_after is not None:
                stack.enter_context(mock.patch.object(journal, "timestamp", side_effect=clock))
                stack.enter_context(mock.patch.object(scheduler, "finish", side_effect=finish))
                stack.enter_context(mock.patch.object(quorum, "close_expired", side_effect=close))
            stack.enter_context(mock.patch.object(planner, 'readiness', return_value=notices))
            stack.enter_context(mock.patch('run_engine.preparation.readiness', return_value=notices))
            stack.enter_context(mock.patch.object(adapters, 'prepare_adapter', side_effect=mock_invocation(adapter)))
            stack.enter_context(mock.patch.object(process, 'execute', side_effect=execute))
            status = scheduler.execute(self.project, run)
        return run, status, observed

    def test_filtered_graph_handoffs_replay_only_selected_content(self):
        ticket, _ = self.setup_plan()
        edges = ticket["team"]["architecture"]["edges"]
        policies = {"fast": "custom", "late": "minimal", "bad": "assignment-only"}
        for edge in edges:
            edge["pass_on"] = policies[edge["source"]]
            if edge["source"] == "fast":
                edge["report_fields"] = ["answer"]
            if edge["source"] == "bad":
                edge["source"] = "required"
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id=k, seat=k, kind="harness", instruction="FIXTURE-" + k, paths=[])
                for k in ("fast", "late", "required", "reader")]
        jobs[-1].update(needs=["fast","late","required"], disclose=["fast","late","required"])
        spec = dict(jobs=jobs, work_contract=dict(max_activations=4),
                    review=dict(authors=["reader"], criteria=[dict(id="answer", requested="Answer", evidence=["reader"])]))
        run, result, observed = self.execute(self.plan(ticket, spec), late_wait=False,
            outputs={"fast": '{"answer":"visible","private":"secret"}'})
        self.assertEqual(result["state"], "completed", result)
        delivered = {d["job"]:json.loads(d["content"]) for d in observed[0]["dependencies"]}
        self.assertEqual(delivered, {"fast":{"answer":"visible"}, "late":{"state":"passed"}})
        self.assertNotIn("secret", json.dumps(observed))
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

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

    def test_shared_request_capacity_reassigns_flexible_slots(self):
        jobs = dict(a=dict(max_requests=1), b=dict(max_requests=1),
                    first=dict(quorum=dict(members=["a1", "b1"], minimum=1)),
                    second=dict(quorum=dict(members=["a2"], minimum=1)),
                    a1=dict(request_gate="a"), b1=dict(request_gate="b"), a2=dict(request_gate="a"))
        quorum.validate_request_capacity(jobs)
        jobs["third"] = dict(quorum=dict(members=["a3", "b3"], minimum=1))
        jobs.update(a3=dict(request_gate="a"), b3=dict(request_gate="b"))
        with self.assertRaisesRegex(ValueError, "unreachable"):
            quorum.validate_request_capacity(jobs)
        for invalid in (0, True, 4):
            jobs["a"]["max_requests"] = invalid
            with self.assertRaisesRegex(ValueError, "approved targets"):
                quorum.validate_request_capacity(jobs)

    def test_request_limit_rejects_overflow_before_any_recipient_runs(self):
        ticket, spec = self.request_plan()
        spec["jobs"][3]["max_requests"] = 1
        spec["jobs"][-1]["quorum"]["minimum"] = 2
        with self.assertRaisesRegex(ValueError, "unreachable"):
            self.plan(ticket, spec)
        spec["jobs"][-1]["quorum"]["minimum"] = 1
        plan = self.plan(ticket, spec)
        report = json.dumps(dict(version=1, requests=["fast", "late"], report="Two requests"))
        run, result, prompts = self.execute(plan, late_wait=False, outputs={"required": report}, readers=("required",))
        self.assertEqual(prompts[0]["max_requests"], 1)
        self.assertEqual(result["jobs"]["required"]["state"], "failed")
        for key in ("fast", "late", "bad"):
            self.assertFalse(result["jobs"][key]["attempts"])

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

    def test_addressed_requests_are_private_and_exact(self):
        ticket, spec = self.request_plan()
        for job in spec['jobs'][:3]:
            job['request_payload'] = 'addressed'
        invalid = copy.deepcopy(spec)
        del invalid['jobs'][0]['request_payload']
        with self.assertRaises(ValueError):
            self.plan(ticket, invalid)
        invalid = copy.deepcopy(spec)
        invalid['jobs'][0]['retrieval_query'] = 'question'
        with self.assertRaises(ValueError):
            self.plan(ticket, invalid)
        plan = self.plan(ticket, spec)
        from team_builder import runs
        preview = {job['id']: job for job in runs.plan_view(plan, full_text=True)['jobs']}
        self.assertEqual(preview['fast']['request_payload'], 'addressed')
        self.assertEqual(preview['fast']['request_gate'], 'required')
        self.assertEqual(preview['reader']['quorum'], spec['jobs'][-1]['quorum'])
        raw = json.dumps(dict(version=2, requests=[dict(job='fast', message='QUESTION-FAST'),
                                                     dict(job='late', message='QUESTION-LATE')],
                              report='PRIVATE GENERAL REPORT'))
        run, result, observed = self.execute(plan, late_wait=False, readers=('fast', 'late', 'reader'),
                                             outputs={'required': raw})
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['jobs']['bad']['state'], 'skipped')
        by_job = {value['job']:value for value in observed}
        for key in ('fast', 'late'):
            entry, = by_job['FIXTURE-'+key]['dependencies']
            message = 'QUESTION-'+key.upper()
            self.assertEqual(entry['content'], message)
            self.assertEqual(entry['selection'], 'addressed-request')
            scoped = foundation.scoped(self.project, run, key, query='QUESTION', include_archive=True)
            self.assertIn(message, json.dumps(scoped))
            self.assertNotIn('PRIVATE GENERAL REPORT', json.dumps(scoped))
            self.assertNotIn('QUESTION-'+('late' if key=='fast' else 'fast').upper(), json.dumps(scoped))
        self.assertFalse(review.inspect(self.project, run)['handoff']['issues'])
        events = trace.read(self.project, run, limit=100)['events']
        for key in ('fast','late'):
            gate, = [event['request_gate'] for event in events if event['job']==key and 'request_gate' in event]
            self.assertEqual(gate['format'], 'addressed-v2')
            self.assertEqual(gate['message_sha256'], quorum.message_digest('QUESTION-'+key.upper())['message_sha256'])
            handoff, = [item for event in events if event['job']==key for item in event.get('handoffs',[])
                        if item['phase']=='dispatched' and item['kind']=='addressed-request']
            self.assertEqual(handoff['sha256'], gate['message_sha256'])
            self.assertEqual(handoff['bytes'], gate['message_bytes'])
        for invalid in ([dict(job='unknown', message='x')], [dict(job='fast', message='x')]*2,
                        [dict(job='fast', message='x'*1025)], [dict(job='fast', message=' ')],
                        [dict(job='fast', message='x', extra=True)]):
            with self.assertRaises(ValueError):
                quorum.request_selection(json.dumps(dict(version=2, requests=invalid, report='x')).encode(),
                                         ['fast','late'], addressed=True)
        with self.assertRaises(ValueError):
            quorum.request_selection(b'{"version":2,"requests":[{"job":"fast","message":"\\ud800"}],"report":"x"}',
                                     ['fast'], addressed=True)
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(e for e in journal.matching_events(db, run, kind='attempt-started') if e['job']=='fast')
            event['details']['request_gate']['message_sha256'] = '0'*64
            db.execute('UPDATE events SET document=? WHERE id=?', (journal.encoded(event), event['id']))
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, 'fast', query='QUESTION')

    def test_nested_private_populations_delayed_sharing_and_two_observers(self):
        ticket = self.assignment()
        seats = [model.new_seat('worker', key, parent) for key, parent in (
            ('left-lead', None), ('left-worker', 'left-lead'), ('right-lead', None),
            ('right-worker', 'right-lead'), ('local-watch', None), ('global-watch', None))]
        for seat in seats:
            seat['settings'] = dict(harness='codex', provider='chatgpt')
            observing = seat['id'].endswith('watch')
            seat['context'] = dict(version=1, mode='standard', inputs=[] if observing else ['role_instructions','dependency_outputs'])
            seat['custom_role'] = dict(label='Observer' if observing else 'Investigator', behaviors=['observe' if observing else 'report'])
        groups = [dict(id='population', label='Population', parent=None, members=[]),
                  dict(id='left-team', label='Private left team', parent='population', members=['left-lead','left-worker']),
                  dict(id='right-team', label='Private right team', parent='population', members=['right-lead','right-worker'])]
        edges = [dict(id=key, kind='share', source=source, target=target, pass_on='full-authorized')
                 for key,source,target in [('left-local','left-worker','left-lead'),
                     ('right-local','right-worker','right-lead'),('cross-branch','right-lead','left-lead')]]
        edges += [dict(id='watch-'+key, kind='observe', source=group, target=key+'-watch', pass_on='none')
                  for key,group in [('local','left-team'),('global','population')]]
        observers = [dict(seat=key+'-watch', mode='advisory', cadence='live', events=['attempt-passed'],limit=20)
                     for key in ('local','global')]
        ticket['team'].update(nodes=seats, slots=3, next_id=7,
                              architecture=dict(version=1, groups=groups, edges=edges, observers=observers))
        ticket = perform(self.project, 'update', ticket)
        def job(key, seat, **extra):
            return dict(id=key,seat=seat,kind='harness',instruction='FIXTURE-'+key,paths=[],**extra)
        jobs = [job('left-private','left-worker'),job('right-private','right-worker'),
                job('left-summary','left-lead',needs=['left-private'],disclose=['left-private']),
                job('right-summary','right-lead',needs=['right-private'],disclose=['right-private']),
                job('combine','left-lead',needs=['left-summary','right-summary'],disclose=['left-summary','right-summary']),
                job('local-observe','local-watch',needs=['left-summary'],observe_jobs=['left-summary']),
                job('global-observe','global-watch',needs=['left-summary','right-summary'],observe_jobs=['left-summary','right-summary'])]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=len(jobs), max_attempts_per_job=1),
                    review=dict(authors=['combine'],criteria=[dict(id='consolidation',requested='Share only summaries',evidence=['combine'])]))
        invalid = copy.deepcopy(spec)
        invalid['jobs'][3]['needs'].append('left-private')
        invalid['jobs'][3]['disclose'].append('left-private')
        with self.assertRaises(ValueError):
            self.plan(ticket, invalid)
        invalid = copy.deepcopy(spec)
        invalid['jobs'][-2]['needs'].append('right-summary')
        invalid['jobs'][-2]['observe_jobs'].append('right-summary')
        with self.assertRaises(ValueError):
            self.plan(ticket, invalid)
        plan = self.plan(ticket, spec)
        run, result, prompts = self.execute(plan, late_wait=False, readers=tuple(job['id'] for job in jobs), outputs={
            'left-private':'LEFT PRIVATE','right-private':'RIGHT PRIVATE',
            'left-summary':'LEFT SHARED','right-summary':'RIGHT SHARED'})
        self.assertEqual(result['state'],'completed',result)
        prompts = {entry['job'].replace('FIXTURE-',''):entry for entry in prompts}
        self.assertNotIn('dependencies',prompts['left-private'])
        self.assertNotIn('dependencies',prompts['right-private'])
        self.assertEqual([d['content'] for d in prompts['left-summary']['dependencies']],['LEFT PRIVATE'])
        self.assertEqual([d['content'] for d in prompts['right-summary']['dependencies']],['RIGHT PRIVATE'])
        self.assertEqual({d['content'] for d in prompts['combine']['dependencies']},{'LEFT SHARED','RIGHT SHARED'})
        for name,expected in [('local-observe',{'left-summary'}),('global-observe',{'left-summary','right-summary'})]:
            self.assertEqual(set(prompts[name]['observer_metadata']['jobs']),expected)
            self.assertNotIn('dependencies',prompts[name])
            self.assertNotIn(' PRIVATE',json.dumps(prompts[name]))
            self.assertNotIn(' SHARED',json.dumps(prompts[name]))
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])
        records = trace.read(self.project,run,limit=100)['events']
        self.assertEqual(len({event['attempt'] for event in records if event['kind']=='attempt-started'}),len(jobs))
        scoped = foundation.scoped(self.project,run,'combine',query='PRIVATE',include_archive=True)
        self.assertNotIn('LEFT PRIVATE',json.dumps(scoped))
        self.assertNotIn('RIGHT PRIVATE',json.dumps(scoped))

    def test_conditional_observers_use_exact_settled_metadata_and_skip_without_claim(self):
        ticket = self.assignment()
        seats = [model.new_seat('worker', key, None) for key in ('fast', 'bad', 'observer-a', 'observer-b')]
        for seat in seats:
            seat['settings'] = dict(harness='codex', provider='chatgpt')
            watching = seat['id'].startswith('observer')
            seat['context'] = dict(version=1,mode='standard',inputs=[] if watching else ['role_instructions'])
            seat['custom_role'] = dict(label='Watch' if watching else 'Investigate',behaviors=['observe' if watching else 'report'])
        edges = [dict(id='watch-'+key+'-'+observer,kind='observe',source=key,target=observer,pass_on='none')
                 for key in ('fast','bad') for observer in ('observer-a','observer-b')]
        policies = [dict(seat=key,mode='advisory',cadence='live',events=['attempt-failed'] if key == 'observer-a' else ['attempt-passed','attempt-failed'],limit=10)
                    for key in ('observer-a','observer-b')]
        ticket['team'].update(nodes=seats,slots=3,next_id=5,architecture=dict(version=1,groups=[],edges=edges,observers=policies))
        ticket=perform(self.project,'update',ticket)
        def job(key,**extra):
            return dict(id=key,seat=key,kind='harness',instruction='FIXTURE-'+key,paths=[],**extra)
        jobs=[job('fast'),job('bad'),job('observer-a',needs=['fast','bad'],observe_jobs=['fast','bad'],observer_trigger=dict(events=['attempt-failed'],minimum=1)),
              job('observer-b',needs=['fast','bad'],observe_jobs=['fast','bad'],observer_trigger=dict(events=['attempt-failed'],minimum=2))]
        spec=dict(jobs=jobs,work_contract=dict(participation='minimum',required_jobs=['fast','bad'],max_activations=4,max_attempts_per_job=1),
                  review=dict(authors=['fast'],criteria=[dict(id='result',requested='Check result',evidence=['fast'])]))
        invalid=copy.deepcopy(spec);invalid['work_contract']['max_activations']=3
        with self.assertRaises(ValueError): self.plan(ticket,invalid)
        invalid=copy.deepcopy(spec);invalid['jobs'][2]['observer_trigger']['events']=['attempt-cancelled']
        with self.assertRaises(ValueError): self.plan(ticket,invalid)
        plan=self.plan(ticket,spec)
        self.assertEqual(contracts.reservation(plan,{})['protected_observers'],2)
        run,status,prompts=self.execute(plan,late_wait=False,readers=('observer-a','observer-b'))
        self.assertEqual(status['state'],'failed')
        self.assertEqual(status['jobs']['observer-a']['state'],'passed')
        self.assertEqual(status['jobs']['observer-b']['state'],'skipped')
        self.assertEqual(len(prompts),1)
        self.assertNotIn('dependencies',prompts[0]);self.assertNotIn('RESULT-fast',json.dumps(prompts))
        self.assertEqual(prompts[0]['observer_metadata']['trigger']['matched'],['bad'])
        self.assertNotIn('sources',prompts[0]['observer_metadata']['trigger'])
        self.assertNotIn('attempt-passed',json.dumps(prompts[0]['observer_metadata']))
        events=trace.read(self.project,run,limit=100)['events']
        self.assertEqual({e['job']:e['observer_trigger']['selected'] for e in events if 'observer_trigger' in e},{'observer-a':True,'observer-b':False})
        handoff=review.inspect(self.project,run)['handoff']
        self.assertFalse(any('observer' in issue for issue in handoff['issues']),handoff['issues'])
        self.assertTrue(any('bad:' in issue for issue in handoff['issues']))
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='job-skipped') if e['job']=='observer-b')
            event['details']['observer_trigger']['matched']=['fast']
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(any('observer-b:' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))
        # A threshold that is not reached in an otherwise successful run never
        # turns a skipped observer into missing required review evidence.
        spec['jobs'][1]['instruction']='FIXTURE-all-good'
        run,status,prompts=self.execute(self.plan(ticket,spec),late_wait=False,readers=('observer-a','observer-b'))
        self.assertEqual(status['state'],'completed',status)
        self.assertEqual(prompts,[])
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])

    def test_one_shot_adaptive_actions_share_reserved_run_and_keep_origin_failure(self):
        ticket=self.assignment()
        keys=('fast','bad','replica','investigator','reassign','escalate','unused')
        seats=[model.new_seat('worker',key,None) for key in keys]
        for seat in seats:
            seat['settings']=dict(harness='codex',provider='chatgpt')
            seat['context']=dict(version=1,mode='standard',inputs=['role_instructions'])
        ticket['team'].update(nodes=seats,slots=4,next_id=8,architecture=dict(version=1,groups=[],edges=[]))
        ticket=perform(self.project,'update',ticket)
        def job(key,source=None,kind=None,events=None,instruction=None):
            item=dict(id=key,seat=key,kind='harness',instruction=instruction or 'FIXTURE-'+key,paths=[])
            if source: item.update(needs=[source],adaptive_gate=dict(kind=kind,source=source,events=events))
            return item
        jobs=[job('fast'),job('bad'),job('replica','fast','replicate',['attempt-passed'],instruction='FIXTURE-fast'),
              job('investigator','bad','investigate',['attempt-failed']),job('reassign','bad','reassign-settled',['attempt-failed']),
              job('escalate','bad','escalate-fresh',['attempt-failed']),job('unused','fast','investigate',['attempt-failed'])]
        spec=dict(jobs=jobs,work_contract=dict(participation='adaptive',required_jobs=['fast','bad'],max_activations=7,max_attempts_per_job=1),
                  review=dict(authors=['fast'],criteria=[dict(id='result',requested='Check result',evidence=['fast'])]))
        invalid=copy.deepcopy(spec);invalid['jobs'][2]['instruction']='Widen task'
        with self.assertRaises(ValueError): self.plan(ticket,invalid)
        invalid=copy.deepcopy(spec);invalid['jobs'][4]['adaptive_gate']['events']=['attempt-passed']
        with self.assertRaises(ValueError): self.plan(ticket,invalid)
        invalid=copy.deepcopy(spec);invalid['work_contract']['max_activations']=6
        with self.assertRaises(ValueError): self.plan(ticket,invalid)
        plan=self.plan(ticket,spec)
        self.assertEqual(contracts.reservation(plan,{})['protected_actions'],5)
        run,status,prompts=self.execute(plan,late_wait=False,readers=('fast','investigator','reassign','escalate','unused'))
        self.assertEqual(status['state'],'failed')
        self.assertEqual(status['jobs']['unused']['state'],'skipped')
        self.assertEqual(status['jobs']['bad']['state'],'failed')
        for key in ('replica','investigator','reassign','escalate'):
            self.assertEqual(status['jobs'][key]['state'],'passed')
        adaptive=[prompt['adaptive_origin'] for prompt in prompts if 'adaptive_origin' in prompt]
        self.assertEqual({item['kind'] for item in adaptive},{'replicate','investigate','reassign-settled','escalate-fresh'})
        self.assertNotIn('RESULT-fast',json.dumps(adaptive))
        self.assertTrue(all('dependencies' not in prompt for prompt in prompts))
        records=trace.read(self.project,run,limit=100)['events']
        self.assertEqual(sum('adaptive_metadata' in event for event in records),4)
        self.assertEqual(sum('adaptive_gate' in event for event in records),5)
        self.assertFalse(any('threshold' in issue or 'adaptive' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))
        self.assertEqual(foundation.read(self.project,run)['reservation']['claimed'],6)
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='attempt-dispatched') if e['job']=='investigator')
            event['details']['adaptive_metadata']='0'*64
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(any('investigator: approved context proof' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))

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

    def test_two_round_requests_share_one_bounded_run(self):
        ticket, spec = self.request_plan()
        second = []
        for key in ("fast", "late"):
            second.append(dict(id=key+"2", seat=key, kind="harness", instruction="FIXTURE-"+key+"2", paths=[],
                               needs=["reader"], disclose=["reader"], request_gate="reader", routes={"reader":dict(kind="request")}))
        second.append(dict(id="reader2", seat="reader", kind="harness", instruction="FIXTURE-reader2", paths=[],
                           needs=["reader", "fast2", "late2"], disclose=["fast2", "late2"],
                           quorum=dict(members=["fast2", "late2"], minimum=1),
                           routes={key+"2":dict(kind="reply", request="reader") for key in ("fast", "late")}))
        spec["jobs"].extend(second)
        spec["work_contract"].update(required_jobs=["required", "reader", "reader2"], max_activations=8)
        spec["review"] = dict(authors=["reader2"], criteria=[dict(id="outcome", requested="Two exact replies", evidence=["reader2"])])
        plan = self.plan(ticket, spec)
        run, result, observed = self.execute(plan, late_wait=False, readers=("reader", "reader2"), outputs={
            "required":json.dumps(dict(version=1, requests=["fast"], report="Round one")),
            "reader":json.dumps(dict(version=1, requests=["late2"], report="Round two"))})
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(result["jobs"]["fast2"]["state"], "skipped")
        self.assertEqual([[dep["job"] for dep in value["dependencies"]] for value in observed], [["fast"], ["late2"]])
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(sum(contracts.counts(db, run).values()), 5)
            first_job = next(job for job in plan["jobs"] if job["id"] == "fast")
            second_job = next(job for job in plan["jobs"] if job["id"] == "late2")
            self.assertNotEqual(first_job["graph_routes"]["required"]["correlation"], second_job["graph_routes"]["reader"]["correlation"])

    def test_durable_deadline_excludes_late_replies_and_preserves_mandatory_jobs(self):
        ticket, spec = self.setup_plan()
        spec["jobs"][-1]["quorum"]["timeout_seconds"] = 1
        plan = self.plan(ticket, spec)
        run, result, observed = self.execute(plan, late_wait=False, expire_after="fast")
        self.assertFalse(observed)
        self.assertEqual(result["jobs"]["required"]["state"], "passed")
        self.assertEqual(result["jobs"]["fast"]["state"], "passed")
        self.assertEqual(result["jobs"]["reader"]["state"], "blocked")
        self.assertNotEqual(result["state"], "completed")
        events = trace.read(self.project, run, limit=100)["events"]
        event, = [entry for entry in events if "quorum_timeout" in entry]
        self.assertEqual(event["quorum_timeout"]["selected"], [])
        self.assertLess(event["cursor"], next(entry["cursor"] for entry in events if entry["kind"] == "attempt-passed" and entry["job"] == "fast"))
        handoff = review.inspect(self.project, run)["handoff"]
        self.assertEqual(handoff["jobs"]["reader"]["quorum_timeout"], event["quorum_timeout"])
        self.assertTrue(handoff["issues"])
        from run_engine import recovery
        refused = recovery.control(self.project, run, "retry", revision=journal.status(self.project, run)["revision"], job="reader", dispatch=False)
        self.assertEqual(refused["control"]["outcome"], "rejected")
        self.assertIn("fresh approved plan", refused["control"]["reason"])
        scoped = foundation.scoped(self.project, run, "reader", query="RESULT", include_archive=True)
        self.assertNotIn("RESULT-fast", json.dumps(scoped))
        with journal.connection(journal.location(self.project), write=True) as db:
            raw = next(e for e in journal.matching_events(db, run, kind="job-blocked") if e["job"] == "reader")
            raw["details"]["quorum_timeout"]["deadline"]["expires_at"] = raw["at"]
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(raw), raw["id"]))
        self.assertIn("reader: approved quorum timeout could not be verified", review.inspect(self.project, run)["handoff"]["issues"])

    def test_deadline_validates_bounds_and_preserves_old_contract(self):
        ticket, spec = self.setup_plan()
        for invalid in (0, True, 1801, 1.5, "2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                candidate = copy.deepcopy(spec)
                candidate["jobs"][-1]["quorum"]["timeout_seconds"] = invalid
                self.plan(ticket, candidate)
        spec["jobs"][-1]["quorum"]["timeout_seconds"] = 60
        run, result, observed = self.execute(self.plan(ticket, spec))
        self.assertEqual(result["state"], "completed")
        self.assertEqual(len(observed), 1)
        claim, = [e for e in trace.read(self.project, run, limit=100)["events"] if "quorum" in e]
        window = claim["quorum"]["deadline"]
        self.assertEqual((datetime.fromisoformat(window["expires_at"]) - datetime.fromisoformat(window["opened_at"])).total_seconds(), 60)
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])

    def test_expired_request_does_not_admit_other_pending_slots(self):
        ticket, spec = self.request_plan()
        spec["jobs"][-1]["quorum"]["timeout_seconds"] = 1
        plan = self.plan(ticket, spec)
        run, result, observed = self.execute(plan, late_wait=False, expire_after="any", outputs={
            "required":json.dumps(dict(version=1, requests=["fast", "late", "bad"], report="Bounded window"))})
        self.assertFalse(observed)
        members = {"fast", "late", "bad"}
        admitted = {key for key in members if result["jobs"][key]["attempts"]}
        self.assertEqual(len(admitted), 1, result)
        for key in members - admitted:
            self.assertEqual(result["jobs"][key]["state"], "blocked")
        traced = trace.read(self.project, run, limit=100)["events"]
        closed = [event for event in traced if "quorum_closed" in event]
        self.assertEqual({event["job"] for event in closed}, members - admitted)
        handoff = review.inspect(self.project, run)["handoff"]
        for event in closed:
            self.assertEqual(handoff["jobs"][event["job"]]["quorum_closed"], event["quorum_closed"])
        self.assertTrue(handoff["issues"])

    def test_optional_group_backpressure_does_not_block_independent_work(self):
        ticket, spec = self.setup_plan()
        spec['jobs'][-1]['quorum']['max_parallel'] = 1
        plan = self.plan(ticket, spec)
        independent = threading.Event()
        observed_queue = []
        def active(run, key):
            if key == 'fast':
                from team_builder import runs
                view = runs.read_status(self.project, run)
                observed_queue.append(view['jobs']['late']['queue'])
                self.assertTrue(independent.wait(15), 'Unrelated required job must not be blocked by a full optional group')
            if key == 'required':
                independent.set()
        run, result, _ = self.execute(plan, late_wait=False, on_active=active)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(observed_queue, [dict(reason='quorum-capacity', waiting_for=['fast'])])
        events = trace.read(self.project, run, limit=100)['events']
        start = {e['job']: e['cursor'] for e in events if e['kind'] == 'attempt-started'}
        terminal = {e['job']: e['cursor'] for e in events if e['kind'] in ('attempt-passed','attempt-failed')}
        self.assertLess(start['required'], terminal['fast'])
        order = sorted(('fast','late','bad'), key=start.get)
        for prior, following in zip(order, order[1:]):
            self.assertLess(terminal[prior], start[following])
        self.assertFalse(review.inspect(self.project, run)['handoff']['issues'])
        with journal.connection(journal.location(self.project), write=True) as db:
            a = next(e for e in journal.matching_events(db, run, kind='attempt-passed') if e['job']=='fast')
            b = next(e for e in journal.matching_events(db, run, kind='attempt-started') if e['job']=='late')
            first, second = [db.execute('SELECT cursor FROM events WHERE id=?',(e['id'],)).fetchone()[0] for e in (a,b)]
            db.execute('UPDATE events SET cursor=-1 WHERE id=?',(a['id'],))
            db.execute('UPDATE events SET cursor=? WHERE id=?',(first,b['id']))
            db.execute('UPDATE events SET cursor=? WHERE id=?',(second,a['id']))
        self.assertTrue(any('occupancy' in e for e in review.inspect(self.project, run)['handoff']['issues']))

    def test_nested_resource_caps_protect_claims_and_nonstarvation(self):
        from team_builder import runs
        ticket, spec = self.setup_plan()
        ticket['team']['architecture']['groups'] = [
            dict(id='population', label='Population', parent=None, members=['reader']),
            dict(id='workers', label='Workers', parent='population', members=['fast','late','bad'])]
        ticket = perform(self.project, 'update', ticket)
        spec['work_contract']['group_limits'] = dict(population=dict(max_activations=4),
                                                     workers=dict(max_activations=3,max_parallel=1))
        plan = self.plan(ticket, spec)
        self.assertEqual(plan['work_contract']['group_limits']['population']['jobs'], ['bad','fast','late','reader'])
        self.assertEqual(plan['work_contract']['group_limits']['workers']['jobs'], ['bad','fast','late'])
        contracts.require(plan)
        for group, cap in [('population',3),('workers',2),('missing',1)]:
            invalid = copy.deepcopy(spec)
            invalid['work_contract']['group_limits'][group] = dict(max_activations=cap)
            with self.assertRaises(ValueError):
                self.plan(ticket,invalid)
        altered = copy.deepcopy(plan)
        altered['work_contract']['group_limits']['population']['jobs'].remove('fast')
        with self.assertRaises(ValueError):
            contracts.require(altered)
        independent = threading.Event()
        observed = []
        def active(run, key):
            if key in ('fast','late','bad') and not observed:
                view = runs.read_status(self.project,run)
                pending = [j for j in ('fast','late','bad') if j != key]
                observed.append([view['jobs'][j]['queue'] for j in pending])
                self.assertTrue(independent.wait(15))
            if key == 'required':
                independent.set()
        run, result, _ = self.execute(plan, late_wait=False, on_active=active)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(observed, [[dict(reason='subtree-capacity', waiting_for=['workers'])]*2])
        resource = foundation.read(self.project,run)['reservation']['groups']
        self.assertEqual(resource['population']['claimed'],4)
        self.assertEqual(resource['workers']['claimed'],3)
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])
        with journal.connection(journal.location(self.project),write=True) as db:
            # Reorder a worker terminal after the next worker's claim.
            events = list(journal.matching_events(db,run))
            starts = [e for e in events if e['kind']=='attempt-started' and e['job'] in ('fast','late','bad')]
            a = next(e for e in events if e['attempt']==starts[0]['attempt'] and e['kind'] in ('attempt-passed','attempt-failed'))
            b = starts[1]
            first,second = [db.execute('SELECT cursor FROM events WHERE id=?',(e['id'],)).fetchone()[0] for e in (a,b)]
            db.execute('UPDATE events SET cursor=-1 WHERE id=?',(a['id'],))
            db.execute('UPDATE events SET cursor=? WHERE id=?',(first,b['id']))
            db.execute('UPDATE events SET cursor=? WHERE id=?',(second,a['id']))
        self.assertTrue(any('nested resource' in e for e in review.inspect(self.project,run)['handoff']['issues']))

    def test_nested_group_reserves_retries_and_protected_children(self):
        ticket, spec = self.setup_plan()
        ticket['team']['architecture']['groups'] = [dict(id='population', label='Population', parent=None, members=['fast','late','bad','reader']),
            dict(id='inner',label='Inner',parent='population',members=[])]
        ticket['team']['architecture']['groups'][0]['members'].remove('fast')
        ticket['team']['architecture']['groups'][1]['members'] = ['fast']
        ticket = perform(self.project, 'update', ticket)
        # Remove optional quorum semantics so the approved retry limits are usable.
        spec['jobs'][-1].pop('quorum')
        spec['work_contract'] = dict(max_activations=8,max_attempts_per_job=2,
            managed_child_limit=2,managed_child_max_depth=2,
            group_limits=dict(population=dict(max_activations=5),inner=dict(max_activations=1)))
        plan = self.plan(ticket,spec)
        self.assertEqual(contracts.reservation(plan,{})['discretionary'],1)
        self.assertIsNone(contracts.admission_problem(plan,{},['fast','reader']))
        self.assertIn('inner',contracts.admission_problem(plan,{'fast':1},['fast']))
        used = {key:1 for key in ('fast','late','bad','reader','required')}
        self.assertIsNone(contracts.admission_problem(plan,used,['late']))
        used['late']=2
        self.assertIn('protected reserve',contracts.admission_problem(plan,used,['required']))
        self.assertEqual(contracts.group_parallel_wait(plan,{'fast':'lease-unconfirmed'},'late'),None)
        invalid = copy.deepcopy(spec)
        invalid['work_contract']['managed_child_limit']=4
        with self.assertRaises(ValueError): self.plan(ticket,invalid)

    def test_withdraw_selected_queued_request_and_reconstruct_proof(self):
        ticket, spec = self.request_plan()
        ticket['team']['slots'] = 4
        ticket = perform(self.project, 'update', ticket)
        spec['jobs'][-1]['quorum']['max_parallel'] = 1
        for item in spec['jobs'][:3]:
            item['request_payload'] = 'addressed'
        plan = self.plan(ticket, spec)
        controls = []
        def active(run, key):
            if key != 'fast':
                return
            from team_builder import runs
            def withdraw(job, revision=None):
                status = runs.read_status(self.project, run)
                return runs.perform(self.project, 'control', dict(id=run, action='withdraw', revision=revision or status['revision'], job=job))['control']
            status = runs.read_status(self.project, run)
            self.assertTrue(status['jobs']['late']['withdrawable'])
            self.assertNotIn('withdrawable', status['jobs']['fast'])
            for denied in ('fast','reader','bad'):
                self.assertEqual(withdraw(denied)['outcome'], 'rejected')
            accepted = withdraw('late')
            self.assertEqual(accepted['outcome'], 'accepted')
            self.assertEqual(withdraw('late', status['revision']), accepted)
            self.assertEqual(accepted['withdrawal']['request_gate']['message_sha256'], quorum.message_digest('PRIVATE-LATE')['message_sha256'])
            # Readiness may have been calculated just before withdrawal. The
            # scheduler's later write must not overwrite the terminal control.
            workspace = journal.location(self.project)
            old_states = {k:v['state'] for k,v in status['jobs'].items()}
            list(scheduler.eligible(workspace, run, old_states,
                 {j['id']:j for j in plan['jobs']}, set(),
                 {'late':{'ready':False,'reason':'stale readiness'}}, plan=plan))
            self.assertEqual(journal.status(self.project,run)['jobs']['late']['state'],'cancelled')
            controls.append(accepted)
        raw = json.dumps(dict(version=2,requests=[dict(job='fast',message='PRIVATE-FAST'),dict(job='late',message='PRIVATE-LATE')],report='PRIVATE-REPORT'))
        run, result, _ = self.execute(plan, late_wait=False, outputs={'required':raw}, on_active=active)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(len(controls), 1)
        self.assertEqual(result['jobs']['late']['state'], 'cancelled')
        self.assertFalse(result['jobs']['late']['attempts'])
        info = review.inspect(self.project, run)['handoff']
        self.assertFalse(info['issues'], info['issues'])
        self.assertEqual(info['jobs']['late']['quorum_withdrawal'], controls[0]['withdrawal'])
        traced = trace.read(self.project, run, limit=100)['events']
        self.assertTrue(any(event.get('quorum_withdrawal') == controls[0]['withdrawal'] for event in traced))
        self.assertNotIn('PRIVATE-LATE', json.dumps(traced))
        self.assertNotIn('PRIVATE-LATE', json.dumps(foundation.scoped(self.project,run,'late',query='PRIVATE',include_archive=True)))
        with journal.connection(journal.location(self.project), write=True) as db:
            db.execute("UPDATE controls SET response='{}' WHERE run=? AND action='withdraw' AND job='late' AND expected=?",
                       (run, next(e['details']['expected'] for e in journal.matching_events(db,run,kind='control-accepted') if e['details']['action']=='withdraw')))
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])

    def test_withdraw_before_start_cannot_waive_required_threshold(self):
        ticket, spec = self.setup_plan(minimum=3)
        plan = self.plan(ticket, spec)
        def before(run):
            status = journal.status(self.project, run)
            stale = recovery.control(self.project, run, 'withdraw', revision='e-'+'0'*32,job='late',dispatch=False)
            self.assertEqual(stale['control']['outcome'],'rejected')
            result = self.run_cli(run,'--withdraw','late','--revision',status['revision'])
            self.assertEqual(result['control']['outcome'],'accepted')
        run, result, observed = self.execute(plan,late_wait=False,before_start=before)
        self.assertEqual(result['jobs']['reader']['state'],'blocked')
        self.assertNotEqual(result['state'],'completed')
        self.assertFalse(observed)
        self.assertEqual(result['jobs']['late']['state'],'cancelled')
        for cap in (0,4,True,1.5,'1'):
            candidate = copy.deepcopy(spec)
            candidate['jobs'][-1]['quorum']['max_parallel'] = cap
            with self.subTest(cap=cap), self.assertRaises(ValueError):
                self.plan(ticket,candidate)

    def test_cancel_active_request_retains_charge_rejects_late_candidate_and_replays(self):
        from team_builder import runs
        ticket, spec = self.request_plan()
        for job in spec['jobs'][:3]:
            job['request_payload'] = 'addressed'
        plan = self.plan(ticket, spec)
        recorded, observed = [], []

        def active(run, key):
            if key != 'fast':
                return
            status = runs.read_status(self.project, run)
            self.assertTrue(status['jobs']['fast']['cancellable_slot'])
            self.assertNotIn('cancellable_slot', status['jobs']['late'])
            args = dict(id=run, action='cancel-slot', job='fast', revision=status['revision'])
            for denied in ('reader', 'late', 'required'):
                self.assertEqual(runs.perform(self.project, 'control', dict(args, job=denied))['control']['outcome'], 'rejected')
            self.assertEqual(runs.perform(self.project, 'control', dict(args, revision='e-'+'0'*32))['control']['outcome'], 'rejected')
            accepted = runs.perform(self.project, 'control', args)['control']
            self.assertEqual(accepted['outcome'], 'accepted', accepted)
            self.assertEqual(runs.perform(self.project, 'control', args)['control'], accepted)
            pending = runs.read_status(self.project, run)
            self.assertEqual(pending['state'], 'running')
            self.assertEqual(pending['jobs']['fast']['state'], 'running')
            self.assertTrue(pending['jobs']['fast']['cancellation_pending'])
            self.assertNotIn('cancellable_slot', pending['jobs']['fast'])
            self.assertEqual(pending['capacity']['run']['active'], 1)
            self.assertEqual(runs.perform(self.project, 'control', dict(args, revision=pending['revision']))['control']['outcome'], 'rejected')
            self.assertEqual(accepted['slot_cancellation']['attempt'], pending['jobs']['fast']['attempts'][0]['id'])
            self.assertEqual(accepted['slot_cancellation']['request_gate']['message_sha256'], quorum.message_digest('PRIVATE-FAST')['message_sha256'])
            recorded.append(accepted)

        def poll(key, cancel):
            observed.append((key, cancel()))
            # Return a successful report even after cancellation to exercise
            # the atomic finish/cancellation race, not just cooperative polling.

        raw = json.dumps(dict(version=2, requests=[dict(job='fast', message='PRIVATE-FAST'),
                          dict(job='late', message='PRIVATE-LATE')], report='PRIVATE-REPORT'))
        run, result, prompts = self.execute(plan, late_wait=False, outputs={'required':raw}, on_active=active, observe_cancel=poll)
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(len(recorded), 1)
        self.assertIn(('fast', True), observed)
        self.assertIn(('late', False), observed)
        self.assertEqual(result['jobs']['fast']['state'], 'cancelled')
        self.assertNotIn('candidate', result['jobs']['fast']['attempts'][0]['result'])
        self.assertEqual([item['job'] for item in prompts[0]['dependencies']], ['late'])
        self.assertNotIn('RESULT-fast', json.dumps(prompts))
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(contracts.counts(db,run)['fast'], 1)
        proof = dict(event=recorded[0]['event'], **recorded[0]['slot_cancellation'])
        handoff = review.inspect(self.project, run)['handoff']
        self.assertFalse(handoff['issues'], handoff['issues'])
        self.assertEqual(handoff['jobs']['fast']['slot_cancellation'], proof)
        traced = trace.read(self.project, run, limit=100)['events']
        self.assertEqual([event['kind'] for event in traced if event.get('slot_cancellation') == proof],
                         ['control-accepted','attempt-cancelled'])
        self.assertNotIn('PRIVATE-FAST', json.dumps(traced))
        self.assertNotIn('RESULT-fast', json.dumps(foundation.scoped(self.project,run,'reader',query='RESULT',include_archive=True)))
        with journal.connection(journal.location(self.project), write=True) as db:
            db.execute("UPDATE controls SET response='{}' WHERE run=? AND action='cancel-slot' AND job='fast' AND expected=?",
                       (run, next(e['details']['expected'] for e in journal.matching_events(db,run,kind='control-accepted') if e['details']['action']=='cancel-slot')))
        self.assertTrue(review.inspect(self.project, run)['handoff']['issues'])
        self.assertFalse(any(event.get('slot_cancellation') for event in trace.read(self.project,run,limit=100)['events']))

    def test_cancel_active_slot_cli_cannot_lower_threshold(self):
        ticket, spec = self.request_plan()
        plan = self.plan(ticket, spec)
        controls = []
        def active(run, key):
            if key == 'fast':
                revision = journal.status(self.project,run)['revision']
                control = self.run_cli(run,'--cancel-slot','fast','--revision',revision)['control']
                self.assertEqual(control['outcome'], 'accepted', control)
                controls.append(control)
        def poll(key, cancel):
            if key == 'fast':
                self.assertTrue(cancel())
                return 'cancelled', 'fixture verified exit'
        raw = json.dumps(dict(version=1,requests=['fast'],report='Only one requested slot'))
        run, result, prompts = self.execute(plan, late_wait=False, outputs={'required':raw}, on_active=active, observe_cancel=poll)
        self.assertEqual(len(controls), 1)
        self.assertEqual(result['jobs']['fast']['state'], 'cancelled')
        self.assertEqual(result['jobs']['reader']['state'], 'blocked')
        self.assertFalse(prompts)
        self.assertNotEqual(result['state'], 'completed')
        self.assertTrue(review.inspect(self.project,run)['handoff']['issues'])

    def test_active_cancellation_cannot_release_unconfirmed_process_lease(self):
        ticket, spec = self.request_plan()
        plan = self.plan(ticket, spec)
        controls = []
        def active(run, key):
            if key == 'fast':
                revision = journal.status(self.project,run)['revision']
                control = recovery.control(self.project,run,'cancel-slot',revision=revision,job='fast',dispatch=False)['control']
                self.assertEqual(control['outcome'], 'accepted', control)
                controls.append(control)
        def poll(key, cancel):
            if key == 'fast':
                self.assertTrue(cancel())
                raise process.ContainmentLost('fixture unconfirmed process exit')
        raw = json.dumps(dict(version=1,requests=['fast','late'],report='Request two slots'))
        run, result, prompts = self.execute(plan,late_wait=False,outputs={'required':raw},on_active=active,observe_cancel=poll)
        self.assertEqual(len(controls),1)
        self.assertEqual(result['state'],'interrupted')
        self.assertEqual(result['jobs']['fast']['state'],'lease-unconfirmed')
        self.assertFalse(result['jobs']['late']['attempts'])
        self.assertFalse(prompts)
        from team_builder import runs
        status = runs.read_status(self.project,run)
        self.assertEqual(status['capacity']['run']['active'],1)
        self.assertTrue(status['jobs']['fast']['cancellation_pending'])
        self.assertNotIn('cancellable_slot',status['jobs']['fast'])
        # An intent is inspectable, but not a false terminal cancellation.
        traced = trace.read(self.project,run,limit=100)['events']
        self.assertEqual([event['kind'] for event in traced if event.get('slot_cancellation')], ['control-accepted'])

    def test_active_cancellation_survives_recovery_and_requires_proven_exit(self):
        ticket, spec = self.setup_plan()
        plan = self.plan(ticket, spec)
        run = self.approve(plan)
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project, workspace, run)
        job = next(item for item in plan['jobs'] if item['id'] == 'fast')
        attempt = scheduler.claim(workspace,run,plan,job,admission,project=self.project)
        self.assertIsNotNone(attempt)
        scheduler.begin_work(workspace,attempt,job,admission)
        revision = journal.status(self.project,run)['revision']
        control = recovery.control(self.project,run,'cancel-slot',revision=revision,job='fast',dispatch=False)['control']
        self.assertEqual(control['outcome'],'accepted')
        scheduler.finish(workspace,run,'fast',attempt,'lease-unconfirmed',{},'Fixture ownership uncertain',admission)
        scheduler.close_run(workspace,run,'interrupted',admission)
        current = journal.status(self.project,run)
        with mock.patch.object(process,'owner_state',return_value='stopped'), mock.patch.object(process,'attempt_stopped',return_value=False) as exited:
            unknown = recovery.control(self.project,run,'recover',revision=current['revision'],dispatch=False)
            self.assertEqual(unknown['control']['outcome'],'unknown')
            self.assertEqual(unknown['jobs']['fast']['state'],'lease-unconfirmed')
            exited.return_value = True
            settled = recovery.control(self.project,run,'recover',revision=unknown['revision'],dispatch=False)
        self.assertEqual(settled['state'],'paused')
        self.assertEqual(settled['jobs']['fast']['state'],'cancelled')
        self.assertEqual(settled['jobs']['late']['state'],'pending')
        with journal.connection(workspace) as db:
            terminal, = journal.matching_events(db,run,attempt=attempt,kind='attempt-cancelled')
            self.assertEqual(quorum.cancelled_attempt_proof(self.project,db,run,plan,job,terminal),
                             dict(event=control['event'],**control['slot_cancellation']))
            self.assertEqual(contracts.counts(db,run)['fast'],1)
        events = trace.read(self.project,run,limit=100)['events']
        self.assertEqual([e['kind'] for e in events if e.get('slot_cancellation')],['control-accepted','attempt-cancelled'])

    @skipUnless(os.name == 'posix' and process.available(), 'trusted POSIX lifecycle')
    def test_active_slot_cancellation_through_supervised_local_process(self):
        from concurrent.futures import ThreadPoolExecutor
        ticket, spec = self.request_plan()
        for job in spec['jobs']:
            job['timeout_seconds'] = 15
        plan = self.plan(ticket,spec)
        run = self.approve(plan)
        heartbeat = self.workspace / 'optional-heartbeat'
        raw = json.dumps(dict(version=1,requests=['fast','late'],report='Two authorized requests'))
        def adapter(seat, *, prompt, cwd, output_path, **kwargs):
            supplied = json.loads(prompt.split('\n\n')[-1])
            key = supplied['job'].split('FIXTURE-',1)[-1]
            if key == 'fast':
                script = ('import pathlib,sys,time,subprocess\n'
                          'sys.stdin.read()\n'
                          'pathlib.Path(sys.argv[1]).write_text("unaccepted early report")\n'
                          'child = "import pathlib,sys,time\\np=pathlib.Path(sys.argv[1])\\nfor i in range(300):\\n p.write_text(str(i)); time.sleep(.05)"\n'
                          'subprocess.Popen([sys.executable,"-I","-c",child,sys.argv[2]])\n'
                          'time.sleep(15)')
                argv = [sys.executable,'-I','-c',script,str(output_path),str(heartbeat)]
            else:
                script = 'import pathlib,sys; sys.stdin.read(); pathlib.Path(sys.argv[1]).write_text(sys.argv[2],encoding="utf-8")'
                argv = [sys.executable,'-I','-c',script,str(output_path),raw if key == 'required' else 'RESULT-'+key]
            # No native harness account or credentials: only the real supervised
            # lifecycle around this disposable local Python fixture is exercised.
            env = {k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','TMP','TEMP','HOME','LANG')}
            return SimpleNamespace(kind='codex',version='fixture',requested={},confirmed={},permission_profile='fixture',
                                   capture_stdout=False,argv=argv,cwd=cwd,env=env,stdin=prompt)
        notices = {job['id']:{'ready':True} for job in plan['jobs']}
        with mock.patch.object(adapters,'prepare_adapter',side_effect=mock_invocation(adapter)), \
                mock.patch.object(planner,'readiness',return_value=notices), \
                mock.patch('run_engine.preparation.readiness',return_value=notices), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(scheduler.execute,self.project,run)
            deadline = time.monotonic()+10
            while not heartbeat.exists() and time.monotonic()<deadline and not future.done():
                time.sleep(.05)
            self.assertTrue(heartbeat.exists(), 'Supervised optional descendant did not start')
            current = journal.status(self.project,run)
            attempt = current['jobs']['fast']['attempts'][0]['id']
            control = recovery.control(self.project,run,'cancel-slot',revision=current['revision'],job='fast',dispatch=False)['control']
            self.assertEqual(control['outcome'],'accepted',control)
            result = future.result(timeout=25)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['jobs']['fast']['state'],'cancelled')
        self.assertEqual(result['jobs']['late']['state'],'passed')
        with journal.connection(journal.location(self.project)) as db:
            evidence = db.execute('SELECT evidence FROM attempts WHERE id=?',(attempt,)).fetchone()[0]
        self.assertTrue(process.attempt_stopped(attempt,evidence))
        last = heartbeat.stat().st_mtime_ns
        time.sleep(.2)
        self.assertEqual(heartbeat.stat().st_mtime_ns,last)
        self.assertNotIn('candidate',result['jobs']['fast']['attempts'][0]['result'])
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])

    def test_cancel_before_native_dispatch_does_not_launch_or_refund(self):
        ticket, spec = self.setup_plan()
        plan = self.plan(ticket,spec)
        run = self.approve(plan)
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project,workspace,run)
        job = next(item for item in plan['jobs'] if item['id']=='fast')
        attempt = scheduler.claim(workspace,run,plan,job,admission,project=self.project)
        self.assertIsNotNone(attempt)
        self.assertEqual(scheduler.begin_work(workspace,attempt,job,admission),'running')
        revision = journal.status(self.project,run)['revision']
        accepted = recovery.control(self.project,run,'cancel-slot',revision=revision,job='fast',dispatch=False)['control']
        self.assertEqual(accepted['outcome'],'accepted')
        with mock.patch.object(process,'valid_attempt_evidence',return_value=True):
            self.assertFalse(scheduler.dispatch_started(workspace,run,job,attempt,admission,{}))
        scheduler.finish(workspace,run,'fast',attempt,'deferred',{},'Fixture declined dispatch',admission)
        with journal.connection(workspace) as db:
            self.assertEqual(contracts.counts(db,run)['fast'],1)
            self.assertFalse(list(journal.matching_events(db,run,attempt=attempt,kind='attempt-dispatched')))
            terminal, = journal.matching_events(db,run,attempt=attempt,kind='attempt-cancelled')
            self.assertEqual(quorum.cancelled_attempt_proof(self.project,db,run,plan,job,terminal)['event'],accepted['event'])
        scheduler.close_run(workspace,run,'paused',admission)
        self.assertEqual(journal.status(self.project,run)['jobs']['fast']['state'],'cancelled')
