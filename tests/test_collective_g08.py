"""G08 continuation: exact pressure/status evidence, composition and recovery."""
import copy
import json
import subprocess
import time
from unittest import TestCase, mock

from run_engine import (adapters, candidate_lifecycle as life, collective, foundation, journal,
                        planner, process, quorum, review, scheduler)
from team_builder import configurations, runs
from team_builder.store import database, perform
from tool_catalog.checks import digest
from tests import test_typed_replies, test_adaptive_workflows, test_collective_completion


class AvailabilityTests(TestCase):
    for name in ('setUp','prepare','git','new_project','assignment','approve','child','run_cli','setup_plan',
                 'request_plan','plan','execute','setup_typed','request','response'):
        locals()[name] = getattr(test_typed_replies.TypedReplyTests, name)
    del name

    def test_available_selection_waits_and_replays_exclusions(self):
        ticket,spec=self.setup_typed()
        spec['jobs'][3]['max_requests'] = 2
        spec['jobs'][-1]['quorum'].update(selection='reported-available',timeout_seconds=60)
        plan=self.plan(ticket,spec)
        outputs=dict(required=self.request({'fast':'First question','late':'Second question'}),
                     fast=self.response(plan,'fast','First question','unknown','PRIVATE EXCLUDED'),
                     late=self.response(plan,'late','Second question','available','Proposed answer'))
        run,result,prompts=self.execute(plan,late_wait=False,outputs=outputs,readers=('reader',))
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual([item['job'] for item in prompts[0]['dependencies']],['late'])
        self.assertNotIn('PRIVATE EXCLUDED',json.dumps(prompts))
        self.assertEqual(prompts[0]['quorum_selection'],'reported-available')
        handoff=review.inspect(self.project,run)['handoff']
        self.assertFalse(handoff['issues'],handoff['issues'])
        with journal.connection(journal.location(self.project)) as db:
            attempt=result['jobs']['reader']['attempts'][0]['id']
            proof=quorum.proof(db,run,plan['jobs'][-1],attempt)
            self.assertEqual([(item['job'],item['status']) for item in proof['considered']],[('fast','unknown'),('late','available')])
        graph=collective.inspect(self.project,run)['execution']
        self.assertEqual(graph['observed']['coverage'],'complete')
        self.assertTrue(any(item['source']=='fast' and item['target']=='reader' and item['ordering']=='optional-quorum' for item in graph['planned']['edges']))
        self.assertEqual({item['origin']['job'] for item in graph['observed']['exchanges'] if item['recipient']['job']=='reader'}, {'late'})
        self.assertNotIn('PRIVATE EXCLUDED',json.dumps(graph))
        self.assertEqual(foundation.read(self.project,run)['reservation']['claimed'],4)
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='attempt-passed') if e['job']=='fast')
            event['details']['typed_reply']['status']='available'
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(review.inspect(self.project,run)['handoff']['issues'])
        self.assertEqual(collective.inspect(self.project,run)['execution']['observed']['coverage'],'partial')
        with self.assertRaises(ValueError): foundation.scoped(self.project,run,'reader')

    def test_available_selection_abstains_on_unavailable(self):
        ticket,spec=self.setup_typed()
        spec['jobs'][-1]['quorum']['selection']='reported-available'
        invalid=copy.deepcopy(spec);del invalid['jobs'][-1]['quorum']['reply_format']
        with self.assertRaises(ValueError):self.plan(ticket,invalid)
        plan=self.plan(ticket,spec)
        run,result,prompts=self.execute(plan,late_wait=False,outputs=dict(required=self.request({'fast':'Only question'}),
             fast=self.response(plan,'fast','Only question','denied','No source')),readers=('reader',))
        self.assertEqual(result['jobs']['reader']['state'],'blocked',result)
        self.assertFalse(prompts)
        self.assertEqual(result['jobs']['fast']['state'],'passed')


class PressureAndCompositionTests(TestCase):
    for name in ('setUp','prepare','git','new_project','assignment','approve','child','run_cli','plan','execute','setup_policy','advice'):
        locals()[name] = getattr(test_adaptive_workflows.AdaptiveWorkflowTests, name)
    del name

    def test_bound_investigator_and_observer_keep_separate_inputs(self):
        ticket, spec = self.setup_policy()
        seats = {seat["id"]: seat for seat in ticket["team"]["nodes"]}
        seats["fast"]["custom_role"] = dict(label="Probe", binding="investigate", behaviors=["report"])
        seats["watch-a"]["custom_role"]["binding"] = "observe"
        ticket = perform(self.project, "update", ticket)
        plan = self.plan(ticket, spec)
        output = self.advice(plan)
        output["fast"] = "PRIVATE_INVESTIGATION_RESULT"
        run, state, prompts = self.execute(plan, late_wait=False, outputs=output, readers=("watch-a", "fast"))
        self.assertEqual(state["state"], "completed", state)
        self.assertNotIn("PRIVATE_INVESTIGATION_RESULT", json.dumps(prompts))
        execution = collective.inspect(self.project, run)["execution"]
        roles = {edge["target"]: edge["relation"] for edge in execution["views"]["assignment"]["edges"]}
        self.assertEqual(roles["job:fast"], "investigate")
        self.assertEqual(roles["job:watch-a"], "observe")
        self.assertNotIn("PRIVATE_INVESTIGATION_RESULT", json.dumps(execution))
        self.assertFalse(collective.inspect(self.project, run, observer="watch-a").get("execution"))

    def test_measured_pressure_holds_missing_usage_and_replays_elapsed(self):
        ticket,spec=self.setup_policy()
        spec['jobs'][2]['observer_trigger']['resource_gate']=dict(metric='dispatch_elapsed_ms',minimum=1)
        spec['jobs'][4]['adaptive_gate']['resource_gate']=dict(metric='dispatch_elapsed_ms',minimum=1)
        spec['jobs'][5]['adaptive_gate']['resource_gate']=dict(metric='reported_input_tokens',minimum=1)
        invalid=copy.deepcopy(spec);invalid['jobs'][2]['observer_trigger']['resource_gate']['minimum']=True
        with self.assertRaises(ValueError):self.plan(ticket,invalid)
        plan=self.plan(ticket,spec)
        run,result,prompts=self.execute(plan,late_wait=False,outputs=self.advice(plan,b='abstain'),
             readers=('watch-a','action','second'),on_active=lambda run,key:time.sleep(.02) if key in ('fast','late') else None)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['jobs']['action']['state'],'passed')
        self.assertEqual(result['jobs']['second']['state'],'skipped')
        handoff=review.inspect(self.project,run)['handoff']
        self.assertFalse(handoff['issues'],handoff['issues'])
        pressure=handoff['jobs']['action']['adaptive_gate']['resource']
        self.assertTrue(pressure['selected']);self.assertEqual(pressure['coverage'],'complete')
        self.assertEqual({item['job'] for item in pressure['observations']},{'fast','late'})
        self.assertEqual(handoff['jobs']['second']['adaptive_gate']['resource']['coverage'],'unknown')
        self.assertIsNone(handoff['jobs']['second']['adaptive_gate']['resource']['value'])
        worker=next(p for p in prompts if p['seat']=='action')['adaptive_origin']['resource']
        self.assertNotIn('observations',worker)
        self.assertEqual(worker['value'],pressure['value'])
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='attempt-started') if e['job']=='action')
            event['details']['adaptive_gate']['resource']['value']+=1
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(any('action:' in issue for issue in review.inspect(self.project,run)['handoff']['issues']))

    def test_adaptive_stage_holds_above_observed_range(self):
        ticket, spec = self.setup_policy()
        gate = dict(metric="reported_input_tokens", minimum=1, maximum=4)
        spec["jobs"][4]["adaptive_gate"]["resource_gate"] = gate
        for invalid in (True, 0, 1000000001):
            gate["maximum"] = invalid
            with self.assertRaises(ValueError):
                self.plan(ticket, spec)
        gate["maximum"] = 4
        plan = self.plan(ticket, spec)
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=3))] for key in ("fast", "late")}
        run, result, prompts = self.execute(plan, late_wait=False, outputs=self.advice(plan, b="abstain"),
                                            telemetry=telemetry, readers=())
        self.assertEqual(result["jobs"]["action"]["state"], "skipped")
        proof = review.inspect(self.project, run)["handoff"]["jobs"]["action"]["adaptive_gate"]["resource"]
        self.assertEqual(proof["value"], 6)
        self.assertFalse(proof["selected"])

    def test_rolling_measurements_use_settlement_order_and_stop_without_progress(self):
        ticket, spec = self.setup_policy()
        gate = dict(metric="reported_input_tokens", minimum=1, window=1, minimum_drop=2)
        spec["jobs"][4]["adaptive_gate"]["resource_gate"] = gate
        for change in (dict(window=2), dict(window=True), dict(minimum_drop=0)):
            invalid = copy.deepcopy(spec)
            invalid["jobs"][4]["adaptive_gate"]["resource_gate"].update(change)
            with self.assertRaises(ValueError):
                self.plan(ticket, invalid)
        plan = self.plan(ticket, spec)
        telemetry = {key: [dict(type="turn.completed", usage=dict(input_tokens=5))] for key in ("fast", "late")}
        run, result, _ = self.execute(plan, late_wait=False, outputs=self.advice(plan), telemetry=telemetry)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(result["jobs"]["action"]["attempts"], [])
        handoff = review.inspect(self.project, run)["handoff"]
        self.assertFalse(handoff["issues"], handoff["issues"])
        proof = handoff["jobs"]["action"]["adaptive_gate"]["resource"]
        self.assertEqual((proof["value"], proof["previous"], proof["reason"]), (5, 5, "insufficient-reduction"))
        events = [dict(id="old"), dict(id="new")]
        entries = [dict(terminal="new", value=3), dict(terminal="old", value=5)]
        self.assertTrue(collective.window_decision(gate, entries, events)["selected"])
        self.assertFalse(collective.window_decision(gate, entries, events[::-1])["selected"])
        entries[0]["value"] = None
        self.assertEqual(collective.window_decision(gate, entries, events)["coverage"], "unknown")
        with self.assertRaises(ValueError):
            collective.window_decision(gate, entries, events[:1])

    def test_reported_tokens_preserve_known_zero_and_hold_unreported_fields(self):
        ticket,spec=self.setup_policy()
        spec['jobs'][2]['observer_trigger']['resource_gate']=dict(metric='reported_input_tokens',minimum=5)
        spec['jobs'][4]['adaptive_gate']['resource_gate']=dict(metric='reported_input_tokens',minimum=5,maximum=5)
        spec['jobs'][5]['adaptive_gate']['resource_gate']=dict(metric='reported_output_tokens',minimum=1)
        plan=self.plan(ticket,spec)
        telemetry={key:[dict(type='turn.completed',usage=dict(input_tokens=value))] for key,value in [('fast',0),('late',5),('action',2)]}
        run,result,prompts=self.execute(plan,late_wait=False,outputs=self.advice(plan,b='abstain'),telemetry=telemetry,readers=('action',))
        self.assertEqual(result['state'],'completed',result)
        handoff=review.inspect(self.project,run)['handoff']
        self.assertFalse(handoff['issues'],handoff['issues'])
        pressure=handoff['jobs']['action']['adaptive_gate']['resource']
        self.assertEqual(pressure['value'],5)
        self.assertEqual([item['value'] for item in pressure['observations']],[0,5])
        self.assertEqual(result['jobs']['action']['state'],'passed')
        self.assertEqual(result['jobs']['second']['state'],'skipped')
        self.assertEqual(handoff['jobs']['second']['adaptive_gate']['resource']['coverage'],'unknown')

    def test_opt_in_composition_executes_independent_population_contracts(self):
        ticket,source=self.setup_policy()
        spec=dict(jobs=copy.deepcopy(source['jobs'][:2]),work_contract=dict(participation='exact',max_activations=2,max_attempts_per_job=1),
                  review=dict(authors=['fast'],criteria=[dict(id='outcome',requested='Required report',evidence=['fast'])]))
        with database(self.project) as db:
            base=configurations.pin(db,ticket['team'])
            spec["preservation"] = dict(jobs=["fast"], max_captures=1, fallback="settlement")
            saved=configurations.put(db,'workflow',dict(participation='exact',max_attempts_per_job=1,spec=spec))
            version=configurations.put(db,'profile',dict(team=base['definition']['team'],workflow=saved['id']))['id']
            result=configurations.compose(db,[version,version],slots=2,include_workflows=True)
            self.assertFalse(result['saved'])
            self.assertEqual(result['workflow']['spec']['work_contract']['max_activations'],4)
            self.assertEqual(len(result['workflow']['spec']['review']['criteria']),2)
            self.assertEqual(result["workflow"]["spec"]["preservation"], dict(
                jobs=[c["jobs"]["fast"] for c in result["components"]], max_captures=2, fallback="settlement"))
            reduced = copy.deepcopy(spec)
            reduced["preservation"]["jobs"].append("late")
            small = configurations.put(db,"workflow",dict(participation="exact",max_attempts_per_job=1,spec=reduced))
            profile = configurations.put(db,"profile",dict(team=base["definition"]["team"],workflow=small["id"]))
            with self.assertRaisesRegex(ValueError, "contested"):
                configurations.compose(db,[profile["id"],version],slots=2,include_workflows=True)
            for component in result['components']:
                prefix=component['population']
                self.assertTrue(all(key.startswith(prefix) for key in component['jobs'].values()))
            with self.assertRaises(ValueError):configurations.compose(db,[version,version],slots=2,approval=result['id'])
            composed=configurations.compose(db,[version,version],slots=2,include_workflows=True,approval=result['id'])
            team,workflow=configurations.restore(db,composed['profile'])
            self.assertEqual(workflow,result['workflow'])
            conditional=configurations.put(db,'workflow',dict(participation='adaptive',max_attempts_per_job=1,spec=source))
            conditional_profile=configurations.put(db,'profile',dict(team=base['definition']['team'],workflow=conditional['id']))['id']
            ordered = copy.deepcopy(source)
            ordered["series"] = dict(jobs=["action","second"], max_activations=1)
            stored = configurations.put(db,"workflow",dict(participation="adaptive",max_attempts_per_job=1,spec=ordered))
            policy = configurations.put(db,"profile",dict(team=base["definition"]["team"],workflow=stored["id"]))
            mix = configurations.compose(db,[policy["id"],version],slots=2,include_workflows=True)
            self.assertEqual(mix["workflow"]["spec"]["series"]["jobs"],
                             [mix["components"][0]["jobs"][job] for job in ["action","second"]])
            with self.assertRaisesRegex(ValueError, "Independent series"):
                configurations.compose(db,[policy["id"],policy["id"]],slots=2,include_workflows=True)
            remapped=configurations.compose(db,[conditional_profile,conditional_profile],slots=2,include_workflows=True)
            for component in remapped['components']:
                prefix=component['population'];jobs={job['id']:job for job in remapped['workflow']['spec']['jobs']}
                action=jobs[component['jobs']['action']]
                self.assertTrue(all(key.startswith(prefix) for key in action['adaptive_gate']['council']['advisors']))
                self.assertTrue(all(key.startswith(prefix) for key in action['needs']))
        ticket['team']=team;ticket=perform(self.project,'update',ticket)
        preview=configurations.workflow_preview(self.project,ticket['id'],ticket['revision'],composed['profile'])
        run,state,prompts=self.execute(preview['plan'],late_wait=False,readers=('fast','late'))
        self.assertEqual(state['state'],'completed',state)
        self.assertEqual(len(prompts),4)
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])
        self.assertEqual({key:limits['max_activations'] for key,limits in preview['plan']['work_contract']['group_limits'].items()}, {'population-1':2,'population-2':2})


class RecoveryTests(TestCase):
    setUp = test_collective_completion.CandidateLifecycleTests.setUp
    git = test_collective_completion.CandidateLifecycleTests.git
    candidate = test_collective_completion.CandidateLifecycleTests.candidate

    def _recovery_pair(self):
        (self.project/'merge-check.py').write_text("from pathlib import Path\nassert Path('table.txt').read_text().startswith('page=25')\n",encoding='utf-8')
        self.git('add','merge-check.py');self.git('commit','-qm','Pin recovery check');self.base=self.git('rev-parse','HEAD').strip().decode()
        good,_=self.candidate('table.txt','page=25\nexport=33\n')
        bad,_=self.candidate('table.txt','page=99\nexport=33\n',expected_state='failed')
        return good,bad

    def test_retained_decision_binds_order_eligibility_and_active_checkpoints(self):
        from run_engine import selection
        good,bad=self._recovery_pair()
        other,_=self.candidate('table.txt','page=25\nexport=44\n')
        pool=[bad,good,other]
        refs=[]
        for run in pool[1:]:
            key=life.preview(self.project,run,'capture')['id']
            life.save(self.project,run,'capture',approval=key)
            refs.append(dict(run=run,checkpoint=key))

        def save(policy):
            key=selection.preview(self.project,pool,policy)['id']
            selection.save(self.project,pool,policy,approval=key)
            return key

        request=dict(checkpoints=refs,recheck=True,rollback_from=bad)
        with self.assertRaises(ValueError):
            runs.perform(self.project,'candidate-merge',dict(id=bad,**request))
        request['recovery_decision']=save(dict(method='evidence-only'))
        with self.assertRaisesRegex(ValueError,'abstained'):
            runs.perform(self.project,'candidate-merge',dict(id=bad,**request))
        request['recovery_decision']=save(dict(method='preference',ballots=[
            dict(source='a'*64,voter='judge',ranking=[other],veto=[])]))
        with self.assertRaises(ValueError):
            runs.perform(self.project,'candidate-merge',dict(request,id=bad,checkpoints=refs[::-1]))
        preview=runs.perform(self.project,'candidate-merge',dict(id=bad,**request))
        self.assertEqual(preview['recovery']['selected'],refs[1])
        frozen=life.freeze(self.project,dict(request,approval=preview['id']))
        self.assertEqual(life.reconstruct(self.project,frozen)[0],preview)
        parent=refs[1]['checkpoint']
        prune=life.preview(self.project,other,'prune',parent=parent)
        life.save(self.project,other,'prune',parent=parent,approval=prune['id'])
        with self.assertRaises(ValueError):
            life.reconstruct(self.project,frozen)

    def test_retained_recovery_rechecks_exact_tree_and_refuses_stale_pool(self):
        good,bad=self._recovery_pair()
        checkpoint=life.preview(self.project,good,'capture');life.save(self.project,good,'capture',approval=checkpoint['id'])
        refs=[dict(run=good,checkpoint=checkpoint['id'])]
        preview=runs.perform(self.project,'candidate-merge',dict(id=bad,checkpoints=refs,recheck=True,rollback_from=bad))
        proposed = runs.perform(self.project, "action-proposal", dict(id=bad, kind="rollback", options={}))
        self.assertEqual(proposed["preview"], preview)
        self.assertTrue(proposed["requires_new_plan"])
        execution = checkpoint["snapshot"]["execution"]
        self.assertGreaterEqual(execution["charged_attempts"], 2)
        self.assertTrue(execution["checks"])
        self.assertEqual(preview["parents"][0]["snapshot"]["execution"], execution)
        best = review.progress_receipt(self.project, good)
        failed = review.progress_receipt(self.project, bad)
        self.assertEqual(best["state"], "checks-passed")
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(preview["recovery"]["failed_handoff"], failed["handoff"])
        self.assertEqual(preview["recovery"]["failed_tree"], failed["candidate_tree"])
        self.assertEqual(preview["target"], best["candidate_tree"])
        self.assertFalse(preview['exportable']);self.assertIsNone(preview['edit']['blocked'])
        self.assertEqual(preview['recovery']['selected'],refs[0]);self.assertEqual(len(preview['recovery']['counterexamples']),1)
        with self.assertRaises(ValueError):life.merge_preview(self.project,refs,recheck=True,rollback_from=good)
        request=dict(checkpoints=refs,recheck=True,rollback_from=bad,approval=preview['id'])
        ticket=perform(self.project,'create',dict(title='Improve two independent settings',criteria='Keep both settings valid',profile='Delivery'))
        for seat in ticket['team']['nodes']:
            if seat['id']=='reviewer-4':seat['tools']=['merge-fixture@1.0.0']
        ticket=perform(self.project,'update',ticket)
        edit=dict(id='replay',kind='edit',seat='worker-2',instruction='Reconstruct retained candidate',paths=preview['edit']['write_paths'],write_paths=preview['edit']['write_paths'],new_paths=preview['edit']['new_paths'],merge=request)
        check=dict(id='check',kind='tool',seat='reviewer-4',instruction='Verify exact candidate',tool='merge-fixture@1.0.0',candidate=True,input={},needs=['replay'])
        spec=dict(jobs=[edit,check],review=dict(authors=['replay'],reviewer='reviewer-4',criteria=[dict(id='valid',requested='Both settings valid',evidence=['check'])]))
        plan=planner.make_plan(self.project,ticket['id'],spec);new=digest(plan);journal.save_approval(self.project,plan,new)
        def observe(argv, *, cwd, started, **opts):
            self.assertTrue(started());result=subprocess.run(argv,cwd=cwd,env=opts['env'],capture_output=True,timeout=10,check=False)
            return dict(state='exit',exit_status=result.returncode,output_bytes=len(result.stdout)+len(result.stderr),stdout=result.stdout.decode(),stderr=result.stderr.decode())
        with mock.patch.object(adapters,'prepare_adapter',side_effect=AssertionError('No native regeneration')),mock.patch.object(process,'observe',side_effect=observe):
            status=scheduler.execute(self.project,new)
        self.assertEqual(status['state'],'completed',status)
        self.assertEqual(review.inspect(self.project,new)['handoff']['delivery']['target'],preview['target'])
        self.assertEqual(review.inspect(self.project,bad)['handoff']['state'],'failed')
        rebuilt = review.progress_receipt(self.project, new)
        self.assertEqual(rebuilt["state"], "checks-passed")
        self.assertEqual(rebuilt["candidate_tree"], best["candidate_tree"])
        self.assertNotEqual(rebuilt["checks"][0]["evidence"][0]["attempt"], best["checks"][0]["evidence"][0]["attempt"])
        self.assertEqual(review.progress_receipt(self.project, good, expected=best["id"]), best)
        self.assertEqual(review.progress_receipt(self.project, bad, expected=failed["id"]), failed)
        pruned=life.preview(self.project,good,'prune',parent=checkpoint['id']);life.save(self.project,good,'prune',parent=checkpoint['id'],approval=pruned['id'])
        with self.assertRaises(ValueError):life.require_current(self.project,plan)
