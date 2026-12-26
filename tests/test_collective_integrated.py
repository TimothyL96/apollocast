"""Integrated G08: independent composition, reviewed questions, exact rechecks."""
import copy
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from contextlib import closing
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import (adapters, candidate_lifecycle as life, delegation, journal, managed_requests,
                        planner, policy, process, review, scheduler, selection, trace)
from tests.codex_fixture import mock_invocation
from team_builder import configurations, model, plan_drafts, runs
from team_builder.store import perform, database
from tests import test_run_engine, test_collective_completion, test_collective_followup, test_adaptive_workflows
from tool_catalog.checks import digest
from tool_catalog.registry import manage


class CompositionTests(TestCase):
    def test_versioned_subgraphs_reopen_and_remap_without_authority(self):
        with closing(sqlite3.connect(':memory:')) as db:
            team = copy.deepcopy(model.GRAPH_PRESETS['Graph / Bounded hybrid'])
            team['nodes'][0]['tools'] = ['change-scope@1.0.0']
            team['nodes'][0]['scope'] = 'PRIVATE_SCOPE'
            pinned = configurations.pin(db, team)['id']
            result = configurations.compose(db, [pinned, pinned], slots=2)
            self.assertFalse(result['saved'])
            self.assertEqual(len(result['team']['nodes']), 2 * len(team['nodes']))
            self.assertNotIn('PRIVATE_SCOPE', json.dumps(result))
            self.assertTrue(all(not node['tools'] and not node['scope'] for node in result['team']['nodes']))
            for edge in result['team']['architecture']['edges']:
                self.assertEqual(edge['source'].split('-')[1], edge['target'].split('-')[1])
            self.assertEqual(len(result['team']['architecture']['observers']), 2 * len(team['architecture']['observers']))
            self.assertEqual(model.validate_team(result['team']), result['team'])
            with self.assertRaises(ValueError):
                configurations.compose(db, [pinned, pinned], slots=1, approval=result['id'])
            saved = configurations.compose(db, [pinned, pinned], slots=2, approval=result['id'])
            reopened, _ = configurations.restore(db, saved['profile'])
            self.assertEqual(configurations.signature(reopened), configurations.signature(result['team']))
            configurations.retire(db, pinned)
            with self.assertRaises(ValueError):
                configurations.compose(db, [pinned, pinned], slots=2)
            self.assertEqual(configurations.signature(configurations.restore(db, saved['profile'])[0]), configurations.signature(reopened))


class AddressedManagedTests(TestCase):
    for name in ('setUp','prepare','git','new_project','assignment','approve','child'):
        locals()[name] = getattr(test_run_engine.RunEngineTests, name)
    del name

    def test_reviewed_addressed_child_prompt_and_tamper(self):
        ticket = self.assignment()
        seats = [model.new_seat('worker', key, None) for key in ('origin','target')]
        for seat in seats:
            seat['settings'] = dict(harness='codex',provider='chatgpt')
            seat['context'] = dict(version=1,mode='standard',inputs=['role_instructions'])
        ticket['team'].update(nodes=seats,next_id=3,architecture=dict(version=1,groups=[],edges=[
            dict(id='request',kind='request',source='origin',target='target',pass_on='targeted'),
            dict(id='reply',kind='reply',source='target',target='origin',pass_on='full-authorized')]))
        ticket = perform(self.project,'update',ticket)
        question = 'Find the value for one permitted fixture field.'
        report = dict(version=2,kind='task',correlation='question-1',assignment=ticket['id'],target='target',recipient='origin',job='answer',question=question)
        prompts = []
        def adapter(seat, *, prompt, **kw):
            supplied = json.loads(prompt.split('\n\n')[-1]); prompts.append(supplied)
            return SimpleNamespace(kind='codex',version='fixture',requested={},confirmed={},permission_profile='fixture',capture_stdout=False,
                                   content=json.dumps(report) if supplied['job']=='Ask' else 'A bounded answer')
        def execute(invocation, *, output, started, **kw):
            self.assertTrue(started());output.write_text(invocation.content,encoding='utf-8');return 'passed',None
        def spec(key,seat,instruction):
            return dict(jobs=[dict(id=key,seat=seat,kind='harness',paths=[],instruction=instruction)],
                        review=dict(authors=[key],criteria=[dict(id='result',requested='Review answer',evidence=[key])]))
        def ready(plan, project):return {job['id']:dict(ready=True) for job in plan['jobs']}
        with mock.patch.object(planner,'readiness',side_effect=ready), mock.patch('run_engine.preparation.readiness',side_effect=lambda project,plan,**kw:ready(plan,project)), mock.patch.object(adapters,'prepare_adapter',side_effect=mock_invocation(adapter)), mock.patch.object(process,'execute',side_effect=execute):
            root_spec=spec('ask','origin','Ask');root_spec['work_contract']=dict(max_activations=2,max_attempts_per_job=1,managed_child_limit=1)
            root=self.approve(planner.make_plan(self.project,ticket['id'],root_spec,allow_unready=True))
            plan_drafts.save(self.project,ticket['id'],ticket['revision'],0,spec('answer','target','Answer the permitted fixture question'))
            params=dict(requester='origin',target='target',recipient='origin',ttl=900,managed_source=dict(run=root,job='ask'),request_kind='request',addressed_request=True,admit_on_collect=True)
            pin=delegation.issue(self.project,ticket['id'],**params)
            grant=delegation.issue(self.project,ticket['id'],**params,approval=pin['digest'])['grant']['id']
            with self.assertRaises(ValueError):managed_requests.collect(self.project,grant)
            result=scheduler.execute(self.project,root);self.assertEqual(result['state'],'completed',result)
            h=review.inspect(self.project,root);review.decide(self.project,root,handoff=h['handoff_id'],verdict='approved',by='Operator',note='Review exact question')
            preview=managed_requests.collect(self.project,grant)
            self.assertEqual(preview['proposal']['question']['text'],question)
            with self.assertRaises(ValueError):managed_requests.collect(self.project,grant,approval='0'*64)
            saved=managed_requests.collect(self.project,grant,approval=preview['id'])
            child=saved['child']['id'];self.assertFalse(saved['execution_started'])
            self.assertEqual(scheduler.execute(self.project,child)['state'],'completed')
            self.assertEqual(prompts[-1]['managed_question']['text'],question)
            self.assertEqual(prompts[-1]['job'],'Answer the permitted fixture question')
            self.assertNotIn('managed_question',prompts[0])
            self.assertFalse(review.inspect(self.project,child)['handoff']['issues'])
            event=next(e for e in trace.read(self.project,child,limit=100)['events'] if 'managed_question' in e)
            self.assertNotIn(question,json.dumps(event));self.assertEqual(event['managed_question']['message_sha256'],preview['proposal']['question']['message_sha256'])
            attempt=result['jobs']['ask']['attempts'][0]['id'];path=scheduler.attempt_path(self.project,root,attempt)/'candidate.txt'
            raw=path.read_bytes();path.write_bytes(raw+b' ')
            with self.assertRaises(ValueError):managed_requests.collect(self.project,grant)
            path.write_bytes(raw)


    def test_reviewed_fanout_uses_independent_templates_and_root_allowance(self):
        ticket=self.assignment()
        seats=[model.new_seat('worker',key,None) for key in ('origin','one','two','three','unselected')]
        edges=[]
        for seat in seats:
            seat['settings']=dict(harness='codex',provider='chatgpt')
            seat['context']=dict(version=1,mode='standard',inputs=['role_instructions'])
            if seat['id']!='origin':
                key=seat['id'];edges.extend([dict(id='ask-'+key,kind='request',source='origin',target=key,pass_on='targeted'),
                    dict(id='reply-'+key,kind='reply',source=key,target='origin',pass_on='full-authorized')])
        ticket['team'].update(nodes=seats,next_id=6,architecture=dict(version=1,groups=[],edges=edges))
        ticket=perform(self.project,'update',ticket)
        report=dict(version=3,assignment=ticket['id'],recipient='origin',requests=[dict(kind='task',correlation='ask-'+key,
            target=key,job='answer-'+key,question='PRIVATE_QUESTION_'+key) for key in ('one','two','three')])
        prompts=[]
        def adapter(seat,*,prompt,**kw):
            supplied=json.loads(prompt.split('\n\n')[-1]);prompts.append(supplied)
            return SimpleNamespace(kind='codex',version='fixture',requested={},confirmed={},permission_profile='fixture',capture_stdout=False,
                                   content=json.dumps(report) if supplied['job']=='Ask' else 'A bounded answer')
        def execute(invocation,*,output,started,**kw):
            self.assertTrue(started());output.write_text(invocation.content,encoding='utf-8');return 'passed',None
        def spec(key,seat,instruction):
            return dict(jobs=[dict(id=key,seat=seat,kind='harness',paths=[],instruction=instruction)],
                        review=dict(authors=[key],criteria=[dict(id='result',requested='Review answer',evidence=[key])]))
        def ready(plan,project):return {job['id']:dict(ready=True) for job in plan['jobs']}
        with mock.patch.object(planner,'readiness',side_effect=ready),mock.patch('run_engine.preparation.readiness',side_effect=lambda project,plan,**kw:ready(plan,project)),mock.patch.object(adapters,'prepare_adapter',side_effect=mock_invocation(adapter)),mock.patch.object(process,'execute',side_effect=execute):
            root_spec=spec('ask','origin','Ask');root_spec['work_contract']=dict(max_activations=3,max_attempts_per_job=1,managed_child_limit=2,managed_child_max_parallel=1,
                claim_before="2099-01-01T00:00:00Z")
            root=self.approve(planner.make_plan(self.project,ticket['id'],root_spec,allow_unready=True))
            def grant(key):
                params=dict(requester='origin',target=key,recipient='origin',ttl=900,managed_source=dict(run=root,job='ask'),
                            request_kind='request',addressed_request=True,admit_on_collect=True,request_template=spec('answer-'+key,key,'Answer '+key))
                pin=delegation.issue(self.project,ticket['id'],**params)
                self.assertNotIn('request_template',pin['scope']);self.assertIn('fanout_template_sha256',pin['scope'])
                return delegation.issue(self.project,ticket['id'],**params,approval=pin['digest'])['grant']['id']
            grants={key:grant(key) for key in ('one','two','three','unselected')}
            self.assertEqual(scheduler.execute(self.project,root)['state'],'completed')
            h=review.inspect(self.project,root);review.decide(self.project,root,handoff=h['handoff_id'],verdict='approved',by='Operator',note='Review selected targets')
            with self.assertRaisesRegex(ValueError,'did not select'):managed_requests.collect(self.project,grants['unselected'])
            children=[]
            for key in ('one','two'):
                preview=managed_requests.collect(self.project,grants[key]);self.assertEqual(preview['proposal']['question']['text'],'PRIVATE_QUESTION_'+key)
                saved=managed_requests.collect(self.project,grants[key],approval=preview['id']);child=saved['child']['id'];children.append(child)
                self.assertEqual(scheduler.execute(self.project,child)['state'],'completed')
                with journal.connection(journal.location(self.project)) as db:
                    start = next(iter(journal.matching_events(db,child,kind="attempt-started")))
                    self.assertEqual(start["details"]["claim_window"]["before"], root_spec["work_contract"]["claim_before"])
                self.assertEqual(prompts[-1]['managed_question']['text'],'PRIVATE_QUESTION_'+key)
                self.assertFalse(review.inspect(self.project,child)['handoff']['issues'])
                for other in ('one','two','three'):
                    if other!=key:self.assertNotIn('PRIVATE_QUESTION_'+other,json.dumps(prompts[-1]))
            with self.assertRaisesRegex(ValueError,'allowance exhausted'):managed_requests.collect(self.project,grants['three'])
            self.assertEqual(len(set(children)),2)
            preview=managed_requests.collect(self.project,grants['one'])
            self.assertEqual(managed_requests.collect(self.project,grants['one'],approval=preview['id'])['child']['id'],children[0])
            # Revoking an admitted grant does not refund its reservation or
            # allow re-collection of the same exact source correlation.
            delegation.revoke(self.project,grants['one'])
            self.assertFalse(review.inspect(self.project,children[0])['handoff']['issues'])
            inbox=managed_requests.inbox(self.project,root)
            self.assertEqual(len([e for e in inbox['entries'] if e['admitted']]),2)
            self.assertNotIn('PRIVATE_QUESTION_',json.dumps(inbox))


class AdjudicationTests(TestCase):
    setUp = test_collective_completion.CandidateLifecycleTests.setUp
    git = test_collective_completion.CandidateLifecycleTests.git
    candidate = test_collective_completion.CandidateLifecycleTests.candidate

    def test_exact_reconstruction_and_fresh_distinguishing_evidence(self):
        (self.project/'merge-check.py').write_text("from pathlib import Path\nassert Path('table.txt').read_text().startswith('page=25')\n",encoding='utf-8')
        (self.project/'distinguish.py').write_text("from pathlib import Path\nassert 'export=33' in Path('table.txt').read_text()\n",encoding='utf-8')
        self.git('add','merge-check.py','distinguish.py');self.git('commit','-qm','Pin original and distinguishing checks');self.base=self.git('rev-parse','HEAD').strip().decode()
        a,_=self.candidate('table.txt','page=25\nexport=33\n');b,_=self.candidate('query.txt','normalize=true\n')
        ref='distinguish@1.0.0';definition=dict(ref=ref,description='Check export behavior',commit=self.base,script='distinguish.py',paths=['table.txt'],limits=dict(timeout_seconds=10,output_bytes=4096,work_bytes=65536,work_entries=16))
        pin=manage(self.project,'prepare-project',dict(definition=definition));manage(self.project,'approve',dict(digest=digest(pin['tool'])))
        def recheck(run):
            checkpoint=life.preview(self.project,run,'capture');life.save(self.project,run,'capture',approval=checkpoint['id'])
            refs=[dict(run=run,checkpoint=checkpoint['id'])]
            preview=runs.perform(self.project,'candidate-merge',dict(id=run,checkpoints=refs,recheck=True))
            ticket=perform(self.project,'create',dict(title='Improve two independent settings',criteria='Keep both settings valid',profile='Delivery'))
            for seat in ticket['team']['nodes']:
                if seat['id']=='reviewer-4':seat['tools']=['merge-fixture@1.0.0',ref]
            ticket=perform(self.project,'update',ticket)
            edit=dict(id='replay',kind='edit',seat='worker-2',instruction='Reconstruct exact candidate',paths=preview['edit']['write_paths'],write_paths=preview['edit']['write_paths'],new_paths=preview['edit']['new_paths'],merge=dict(checkpoints=refs,approval=preview['id'],recheck=True))
            checks=[dict(id=key,kind='tool',seat='reviewer-4',instruction='Verify exact candidate',tool=tool,candidate=True,input={},needs=['replay']) for key,tool in [('check','merge-fixture@1.0.0'),('extra',ref)]]
            spec=dict(jobs=[edit,*checks],review=dict(authors=['replay'],reviewer='reviewer-4',criteria=[dict(id='valid',requested='Both settings valid',evidence=['check']),dict(id='extra',requested='Export 33',evidence=['extra'])]))
            invalid=copy.deepcopy(spec);invalid['review']['criteria'].pop(0)
            with self.assertRaises(ValueError):planner.make_plan(self.project,ticket['id'],invalid)
            plan=planner.make_plan(self.project,ticket['id'],spec);new=digest(plan);journal.save_approval(self.project,plan,new)
            def observe(argv, *, cwd, started, **opts):
                self.assertTrue(started());result=subprocess.run(argv,cwd=cwd,env=opts['env'],capture_output=True,timeout=10,check=False)
                return dict(state='exit',exit_status=result.returncode,output_bytes=len(result.stdout)+len(result.stderr),stdout=result.stdout.decode(),stderr=result.stderr.decode())
            with mock.patch.object(adapters,'prepare_adapter',side_effect=AssertionError('No native regeneration')),mock.patch.object(process,'observe',side_effect=observe):
                status=scheduler.execute(self.project,new)
            handoff=review.inspect(self.project,new)['handoff']
            self.assertIsNotNone(handoff['delivery'], (status,handoff))
            self.assertEqual(handoff['delivery']['target'],preview['target'])
            return new,status
        # Freeze a deliberately wrong majority before acquiring the extra check.
        votes = [dict(voter=key, ranking=[run], veto=[], source=digest(key))
                 for key, run in (("first", b), ("second", b), ("minority", a))]
        preference = dict(method="majority", ballots=votes)
        parent = selection.preview(self.project, [a, b], preference)
        self.assertEqual(parent["outcome"]["selected_runs"], [b])
        selection.save(self.project, [a, b], preference, approval=parent["id"])
        first,passed=recheck(a);second,failed=recheck(b)
        self.assertEqual(passed['state'],'completed',passed);self.assertEqual(failed['state'],'failed',failed)
        request=dict(method='distinguishing-checks',investigations=[first,second]);decision=selection.preview(self.project,[a,b],request)
        self.assertEqual(decision['outcome']['selected_runs'],[a],decision)
        self.assertEqual(len(decision['outcome']['distinguishing_matrix']),4)
        extra = next(slot["check"] for slot in decision["outcome"]["distinguishing_matrix"]
                     if any(item["job"] == "extra" for item in slot["observations"]))
        fact = dict(id="export", check=extra, minimum_runs=1)
        args = dict(id=a, alternatives=[b], policy=dict(request, required_facts=[fact]))
        scoped = runs.perform(self.project, "candidate-decision", args)
        self.assertEqual(scoped["outcome"]["selected_runs"], [a])
        runs.perform(self.project, "candidate-decision", dict(args, approval=scoped["id"]))
        self.assertTrue(selection.load(self.project, a, scoped["id"])["current"])
        repeat = dict(request, required_facts=[dict(fact, minimum_runs=2)], assess_parent=True, escalation="use-checks")
        pending = selection.preview(self.project, [a, b], repeat, parent=parent["id"])["outcome"]
        self.assertIsNone(pending["selected_tree"])
        self.assertIsNone(pending["parent_assessment"]["oracle_success"])
        self.assertEqual(len(pending["evidence_requests"]), 2)
        saved=selection.save(self.project,[a,b],request,approval=decision['id']);self.assertTrue(selection.load(self.project,a,saved['id'])['current'])
        with self.assertRaises(ValueError):selection.preview(self.project,[a,b],dict(request,excluded=[b]))
        assessment = dict(request, assess_parent=True)
        for invalid in (None, saved["id"]):
            with self.assertRaises(ValueError):
                selection.preview(self.project, [a, b], assessment, parent=invalid)
        agreed = selection.preview(self.project, [a, b], assessment, parent=parent["id"])
        audit = agreed["outcome"]["parent_assessment"]
        self.assertIs(audit["oracle_success"], True)
        self.assertIs(audit["selected_success"], False)
        self.assertEqual(audit["checked_tree"], decision["outcome"]["selected_tree"])
        self.assertEqual(agreed["outcome"]["reason"], "abstain-unconfirmed-preference")
        self.assertIsNone(agreed["outcome"]["selected_tree"])
        assessment.update(escalation="use-checks")
        checked = selection.preview(self.project, [a, b], assessment, parent=parent["id"])
        self.assertEqual(checked["outcome"]["selected_runs"], [a])
        selection.save(self.project, [a, b], assessment, parent=parent["id"], approval=checked["id"])
        self.assertTrue(selection.load(self.project, a, checked["id"])["current"])
        veto = dict(preference, ballots=[dict(votes[0], veto=[a]), *votes[1:]],
                    required_voters=["first"], veto_voters=["first"])
        objection = selection.preview(self.project, [a, b], veto)
        selection.save(self.project, [a, b], veto, approval=objection["id"])
        held = selection.preview(self.project, [a, b], assessment, parent=objection["id"])
        self.assertEqual(held["outcome"]["reason"], "abstain-mandatory-veto")
        self.assertEqual(held["outcome"]["vetoed_trees"], [audit["checked_tree"]])
        self.assertIsNone(held["outcome"]["selected_tree"])
        # Damage the supplementary candidate's canonical edit; missing evidence cannot become a pass.
        from run_engine import edits
        attempt=failed['jobs']['replay']['attempts'][0]['id'];path=scheduler.attempt_path(self.project,second,attempt)/edits.PATCH
        path.write_bytes(path.read_bytes()+b'tampered\n')
        self.assertFalse(selection.load(self.project,a,saved['id'])['current'])
        self.assertFalse(selection.load(self.project,a,scoped['id'])['current'])
        self.assertIsNone(selection.preview(self.project,[a,b],request)['outcome']['selected_tree'])
        self.assertFalse(selection.load(self.project, a, checked["id"])["current"])
        incomplete = selection.preview(self.project, [a, b], assessment, parent=parent["id"])
        audit = incomplete["outcome"]["parent_assessment"]
        self.assertIsNone(audit["selected_success"])
        self.assertIsNone(audit["oracle_success"])
        self.assertEqual(audit["coverage"], "unknown")
        self.assertIsNone(incomplete["outcome"]["selected_tree"])


class OscillationTests(TestCase):
    def test_bounded_cycle_detection_and_noncycle(self):
        self.assertEqual(policy.failure_cycle(['a','b','a','b'],2),2)
        self.assertEqual(policy.failure_cycle(['a','b','c','a','b','c'],3),3)
        self.assertIsNone(policy.failure_cycle(['a','a','a','a'],4))
        self.assertIsNone(policy.failure_cycle(['a','b','a','c'],4))


class PortableWorkflowTests(TestCase):
    for name in ('setUp','prepare','git','new_project','assignment','approve','child','run_cli','plan','execute','setup_policy','advice'):
        locals()[name] = getattr(test_adaptive_workflows.AdaptiveWorkflowTests, name)
    del name

    def test_saved_conditional_workflow_executes_exact_version(self):
        ticket,spec=self.setup_policy()
        with database(self.project) as db:
            base=configurations.pin(db,ticket['team'])
            workflow=dict(participation='adaptive',max_attempts_per_job=1,spec=spec)
            denied=copy.deepcopy(workflow);denied['spec']['jobs'][0]['paths']=['source.txt']
            with self.assertRaises(ValueError):configurations.put(db,'workflow',denied)
            denied=copy.deepcopy(workflow);denied['spec']['jobs'][0]['mcp']={}
            with self.assertRaises(ValueError):configurations.put(db,'workflow',denied)
            saved=configurations.put(db,'workflow',workflow)
            version=configurations.put(db,'profile',dict(team=base['definition']['team'],workflow=saved['id']))['id']
        with self.assertRaises(ValueError):
            plan_drafts.perform(self.project,'plan-draft-profile-workflow',dict(assignment=ticket['id'],revision=ticket['revision']+1,version_id=version))
        result=plan_drafts.perform(self.project,'plan-draft-profile-workflow',dict(assignment=ticket['id'],revision=ticket['revision'],version_id=version))
        self.assertFalse(result['started']);self.assertFalse(result['approved'])
        self.assertEqual(result['spec'],dict(spec,configuration_version=version))
        altered=copy.deepcopy(result['spec']);altered['jobs'][0]['instruction']+=' changed'
        with self.assertRaisesRegex(ValueError,'Pinned workflow specification changed'):
            planner.make_plan(self.project,ticket['id'],altered,allow_unready=True)
        plan=result['plan']
        run,state,prompts=self.execute(plan,late_wait=False,outputs=self.advice(plan,b='abstain'),readers=('action','second','hold'))
        self.assertEqual(state['state'],'completed',state)
        self.assertEqual(state['jobs']['second']['state'],'passed')
        self.assertEqual(state['jobs']['hold']['state'],'skipped')
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])
        with database(self.project) as db:
            configurations.retire(db,saved['id'])
        with self.assertRaises(ValueError):
            configurations.workflow_preview(self.project,ticket['id'],ticket['revision'],version)
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])


class OscillationLifecycleTests(TestCase):
    for name in ('setUp','prepare','git','new_project','assignment','approve','child','scope_job','run_cli'):
        locals()[name] = getattr(test_collective_followup.RetryPolicyTests, name)
    del name

    def test_actual_retry_controller_stops_after_alternating_failures(self):
        from run_engine import recovery
        ticket=self.assignment()
        before=self.git(self.project,'rev-parse','HEAD')
        (self.project/'source.txt').write_text('changed fixture',encoding='utf-8')
        self.git(self.project,'add','source.txt');self.git(self.project,'commit','-qm','Change fixture')
        jobs=[self.scope_job(job=key) for key in ('a','b')]
        for job in jobs:job['input'].update(base=before,allowed=['fixture.json'])
        spec=dict(jobs=jobs,work_contract=dict(max_activations=6,max_attempts_per_job=3),
                  retry_policy=dict(mode='rule',jobs=['a','b'],max_retries=4,repeat_failure_limit=3,cycle_window=2))
        invalid=copy.deepcopy(spec);invalid['retry_policy']['cycle_window']=1
        with self.assertRaises(ValueError):planner.make_plan(self.project,ticket['id'],invalid)
        run=self.approve(planner.make_plan(self.project,ticket['id'],spec))
        state=scheduler.execute(self.project,run);self.assertEqual(state['state'],'failed')
        failures=[event['job'] for event in state['events'] if event['kind']=='attempt-failed']
        self.assertEqual(set(failures),{'a','b'})
        for key in failures:
            view=policy.inspect(self.project,run);self.assertIsNotNone(view['action'])
            result=recovery.control(self.project,run,'retry',revision=view['revision'],job=key)
            self.assertEqual(result['control']['outcome'],'accepted',result)
            self.assertEqual(result['state'],'failed')
        stopped=policy.inspect(self.project,run)
        self.assertIsNone(stopped['action']);self.assertEqual(stopped['oscillation']['period'],2)
        self.assertEqual(stopped['used_steps'],2)
        self.assertIn('oscillation circuit breaker',stopped['reason'])
