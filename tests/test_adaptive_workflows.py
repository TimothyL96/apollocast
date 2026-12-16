"""Multi-stage bounded policies and councils through real claims and review."""
import copy
import json
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import collective, contracts, foundation, journal, review, scheduler, trace
from team_builder import model, runs
from team_builder.store import perform
from tests import test_quorum


class AdaptiveWorkflowTests(TestCase):
    # Reuse the no-account scheduler fixture without inheriting its test cases.
    for _name in ('setUp', 'prepare', 'git', 'new_project', 'assignment', 'approve',
                  'child', 'run_cli', 'plan', 'execute'):
        locals()[_name] = getattr(test_quorum.QuorumTests, _name)
    del _name

    def setup_policy(self):
        ticket = self.assignment()
        keys = ('fast', 'late', 'watch-a', 'watch-b', 'action', 'second', 'hold', 'supervisor')
        seats = [model.new_seat('worker', key, None) for key in keys]
        edges, observers = [], []
        for seat in seats:
            key = seat['id']
            seat['settings'] = dict(harness='codex', provider='chatgpt')
            seat['context'] = dict(version=1, mode='standard', inputs=['role_instructions'])
            if key in ('watch-a', 'watch-b', 'supervisor'):
                seat['custom_role'] = dict(label='Metadata observer', behaviors=['observe'])
                subjects = ['fast', 'late'] if key != 'supervisor' else ['watch-a']
                edges.extend(dict(id=f'{source}-{key}', kind='observe', source=source,
                                  target=key, pass_on='none') for source in subjects)
                observers.append(dict(seat=key, mode='advisory' if key != 'supervisor' else 'passive',
                                      cadence='live', events=['attempt-passed', 'attempt-failed'], limit=10))
        ticket['team'].update(nodes=seats, slots=3, next_id=9,
                              architecture=dict(version=1, groups=[], edges=edges, observers=observers))
        ticket = perform(self.project, 'update', ticket)
        def job(key, **fields):
            return dict(id=key, seat=key, kind='harness', instruction='FIXTURE-'+key, paths=[], **fields)
        advisors = [job(key, needs=['fast', 'late'], observe_jobs=['fast', 'late'],
                        observer_trigger=dict(events=['attempt-passed'], minimum=1)) for key in ('watch-a', 'watch-b')]
        spec = dict(jobs=[job('fast'), job('late'), *advisors,
                          job('action', needs=['fast', 'late', 'watch-a', 'watch-b'],
                              adaptive_gate=dict(kind='investigate', source='fast', watch=['late'],
                                                 minimum=2, events=['attempt-passed'], veto_events=['attempt-failed'],
                                                 council=dict(advisors=['watch-a', 'watch-b'], minimum_support=1))),
                          job('second', needs=['action'], adaptive_gate=dict(kind='escalate-fresh', source='action', events=['attempt-passed'])),
                          job('hold', needs=['second', 'fast'], adaptive_gate=dict(kind='investigate', source='second', watch=['fast'],
                              minimum=1, events=['attempt-failed'], veto_events=['attempt-passed'])),
                          job('supervisor', needs=['watch-a'], observe_jobs=['watch-a'],
                              observer_trigger=dict(events=['attempt-passed'], minimum=1))],
                    work_contract=dict(participation='adaptive', required_jobs=['fast', 'late'],
                                       max_activations=8, max_attempts_per_job=1),
                    review=dict(authors=['fast'], criteria=[dict(id='outcome', requested='Required report', evidence=['fast'])]))
        return ticket, spec

    def advice(self, plan, a='support', b='support'):
        result = {}
        for key, choice in (('watch-a', a), ('watch-b', b)):
            target = collective.advice_target(plan, next(j for j in plan['jobs'] if j['id'] == key))
            if choice == 'wrong-proposal':
                target['proposal'] = '0'*64
                choice = 'support'
            result[key] = json.dumps(dict(version=1, kind='adaptive-advice', action=target['action'],
                                          proposal=target['proposal'], recommendation=choice))
        return result

    def test_council_support_chains_reserved_actions_and_scoped_observation(self):
        ticket, spec = self.setup_policy()
        plan = self.plan(ticket, spec)
        contracts.require(plan)
        self.assertEqual(contracts.reservation(plan, {})['protected_actions'], 3)
        self.assertEqual(contracts.reservation(plan, {})['protected_observers'], 3)
        view = {job['id']: job for job in runs.plan_view(plan, full_text=True)['jobs']}
        self.assertEqual(view['action']['adaptive_gate'], spec['jobs'][4]['adaptive_gate'])
        run, result, prompts = self.execute(plan, late_wait=False, outputs=self.advice(plan, b='abstain'),
            readers=('watch-a','watch-b','action','second','hold','supervisor'))
        self.assertEqual(result['state'], 'completed', result)
        self.assertEqual(result['jobs']['hold']['state'], 'skipped')
        self.assertTrue(all(result['jobs'][key]['state'] == 'passed' for key in ('action','second','supervisor')))
        by_seat = {prompt['seat']:prompt for prompt in prompts}
        self.assertEqual(set(by_seat), {'watch-a','watch-b','action','second','supervisor'})
        self.assertEqual(by_seat['watch-a']['approved_advice'], collective.advice_target(plan, plan['jobs'][2]))
        self.assertNotIn('approved_advice', by_seat['supervisor'])
        worker = by_seat['action']['adaptive_origin']
        self.assertEqual(worker['council']['support'], 1)
        self.assertEqual(worker['watched'][0]['job'], 'late')
        self.assertNotIn('votes', worker['council'])
        self.assertNotIn('recommendation', json.dumps(by_seat['action']))
        self.assertNotIn('RESULT-', json.dumps(prompts))
        self.assertNotIn('watch-b', json.dumps(by_seat['supervisor']))
        self.assertEqual(by_seat['second']['adaptive_origin']['origin']['job'], 'action')
        self.assertEqual(foundation.read(self.project,run)['reservation']['claimed'], 7)
        handoff = review.inspect(self.project, run)['handoff']
        self.assertFalse(handoff['issues'], handoff['issues'])
        gate = handoff['jobs']['action']['adaptive_gate']
        self.assertTrue(gate['selected'])
        self.assertEqual([v['recommendation'] for v in gate['council']['votes']], ['support','abstain'])
        self.assertFalse(handoff['jobs']['hold']['adaptive_gate']['selected'])
        events = trace.read(self.project, run, limit=100)['events']
        traced, = [e['adaptive_gate'] for e in events if e['job']=='action' and 'adaptive_gate' in e]
        self.assertEqual(traced, gate)
        status = runs.read_status(self.project,run)
        pinned, = [e['details']['adaptive_gate'] for e in status['events'] if e['job']=='action' and 'adaptive_gate' in e['details']]
        self.assertEqual(pinned,gate)
        # A passing advice report without its exact dispatched prompt is not
        # an admissible vote, even if its proposal digest is valid.
        with journal.connection(journal.location(self.project),write=True) as db:
            dispatch=next(e for e in journal.matching_events(db,run,kind='attempt-dispatched') if e['job']=='watch-a')
            original=journal.encoded(dispatch)
            dispatch['details']['context_proof']['prompt_sha256']='0'*64
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(dispatch),dispatch['id']))
        self.assertTrue(any('action:' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))
        with journal.connection(journal.location(self.project),write=True) as db:
            db.execute('UPDATE events SET document=? WHERE id=?',(original,dispatch['id']))
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(e for e in journal.matching_events(db,run,kind='attempt-started') if e['job']=='action')
            event['details']['adaptive_gate']['council']['votes'][1]['recommendation'] = 'support'
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(any('action:' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))

    def test_dissent_bad_binding_and_no_support_hold_action(self):
        ticket, spec = self.setup_policy()
        for a,b,reason in [('support','oppose','opposing-advice'),('support','wrong-proposal','missing-or-invalid-advice'),
                            ('abstain','abstain','insufficient-support')]:
            with self.subTest(reason=reason):
                # Each distinct experimental outcome needs its own approved run.
                variant = copy.deepcopy(spec)
                variant['review']['criteria'][0]['requested'] = 'Required report: '+reason
                plan = self.plan(ticket, variant)
                run, result, prompts = self.execute(plan, late_wait=False, outputs=self.advice(plan,a,b), readers=('action','second','hold'))
                self.assertEqual(result['state'], 'completed', result)
                self.assertEqual(prompts, [])
                self.assertTrue(all(result['jobs'][key]['state']=='skipped' for key in ('action','second','hold')))
                handoff = review.inspect(self.project,run)['handoff']
                self.assertFalse(handoff['issues'], handoff['issues'])
                self.assertEqual(handoff['jobs']['action']['adaptive_gate']['council']['reason'], reason)
                self.assertEqual(foundation.read(self.project,run)['reservation']['claimed'], 5)
                if b == 'oppose':
                    attempt = handoff['jobs']['watch-b']['attempt']
                    (scheduler.attempt_path(self.project,run,attempt)/'candidate.txt').write_text('tampered',encoding='utf-8')
                    self.assertTrue(any('action:' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))

    def test_veto_and_unavailable_advisor_hold_without_spending_new_claims(self):
        ticket,spec=self.setup_policy()
        spec['jobs'][4]['adaptive_gate']['minimum']=1
        spec['jobs'][4]['adaptive_gate']['source']='late'
        spec['jobs'][4]['adaptive_gate']['watch']=['fast']
        spec['jobs'][3]['observer_trigger']['minimum']=2
        plan=self.plan(ticket,spec)
        run,result,prompts=self.execute(plan,fail_fast=True,late_wait=False,outputs=self.advice(plan),readers=('action','second'))
        self.assertEqual(result['state'],'failed',result)
        self.assertEqual(prompts,[])
        gate=review.inspect(self.project,run)['handoff']['jobs']['action']['adaptive_gate']
        self.assertEqual(gate['vetoed'],['fast'])
        self.assertEqual(gate['council']['reason'],'missing-or-invalid-advice')
        self.assertFalse(gate['selected'])
        self.assertEqual(result['jobs']['watch-b']['state'],'skipped')
        self.assertEqual(result['jobs']['action']['state'],'skipped')

    def test_windowed_observer_and_action_pin_prompt_pressure_and_settlement_order(self):
        ticket, spec = self.setup_policy()
        gate = dict(metric="prompt_bytes", minimum=1, window=1)
        spec["jobs"][2]["observer_trigger"].update(event_window=1, resource_gate=gate)
        spec["jobs"][4]["adaptive_gate"].update(event_window=1, minimum=1, resource_gate=gate)
        plan = self.plan(ticket, spec)
        run, result, prompts = self.execute(plan, late_wait=False, outputs=self.advice(plan),
                                            readers=("action", "watch-a"))
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(len(prompts), 2)
        self.assertNotIn("RESULT-", json.dumps(prompts))
        handoff = review.inspect(self.project, run)["handoff"]
        self.assertFalse(handoff["issues"])
        with journal.connection(journal.location(self.project), write=True) as db:
            latest = [e for e in journal.matching_events(db, run, kind="attempt-passed")
                      if e["job"] in ("fast", "late")][-1]
            for key, field in (("watch-a", "observer_trigger"), ("action", "adaptive_gate")):
                proof = handoff["jobs"][key][field]
                self.assertEqual(proof["considered"], [latest["job"]])
                self.assertEqual(proof["matched"], proof["considered"])
                self.assertEqual(proof["resource"]["observations"][0]["terminal"], latest["id"])
                self.assertGreater(proof["resource"]["value"], 0)
            dispatch, = journal.matching_events(db, run, attempt=latest["attempt"], kind="attempt-dispatched")
            del dispatch["details"]["context_proof"]
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(dispatch), dispatch["id"]))
            held = collective.stage_decision(db, run, plan["jobs"][2], project=self.project, plan=plan)
            self.assertFalse(held["selected"])
            self.assertEqual(held["resource"]["reason"], "missing-measurement")
        self.assertTrue(any("watch-a:" in issue for issue in review.inspect(self.project, run)["handoff"]["issues"]))

    def test_recent_success_cannot_hide_earlier_veto(self):
        ticket, spec = self.setup_policy()
        ticket["team"]["slots"] = 1
        ticket = perform(self.project, "update", ticket)
        spec["jobs"][4]["adaptive_gate"].update(source="late", watch=["fast"], minimum=1, event_window=1)
        plan = self.plan(ticket, spec)
        run, result, _ = self.execute(plan, fail_fast=True, late_wait=False, outputs=self.advice(plan))
        gate = review.inspect(self.project, run)["handoff"]["jobs"]["action"]["adaptive_gate"]
        self.assertEqual(gate["matched"], ["late"])
        self.assertEqual(gate["vetoed"], ["fast"])
        self.assertEqual(result["jobs"]["action"]["state"], "skipped")

    def test_invalid_council_and_conditional_hard_dependencies_refused(self):
        ticket,spec=self.setup_policy()
        changes=[]
        for value in (0, True, 3):
            bad=copy.deepcopy(spec);bad['jobs'][2]['observer_trigger']['event_window']=value;changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][4]['adaptive_gate']['event_window']=1;changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][4]['adaptive_gate']['council']['minimum_support']=3;changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][4]['adaptive_gate']['watch']=['fast'];changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][4]['needs'].remove('watch-b');changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][3]['seat']='watch-a';changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][4]['adaptive_gate']['veto_events']=['attempt-passed'];changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][0]['needs']=['second'];changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][1]['needs']=['hold'];changes.append(bad)
        bad=copy.deepcopy(spec);bad['work_contract']['max_activations']=7;changes.append(bad)
        bad=copy.deepcopy(spec);bad['review']['authors'].append('action');changes.append(bad)
        bad=copy.deepcopy(spec);bad['jobs'][3]['observe_jobs']=['fast'];bad['jobs'][3]['needs']=['fast'];changes.append(bad)
        for item in changes:
            with self.subTest(spec=item),self.assertRaises(ValueError):
                self.plan(ticket,item)
