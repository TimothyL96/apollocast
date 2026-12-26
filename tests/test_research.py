"""G09 no-paid registry/experiment vertical slices on the actual scheduler."""
import copy
import json
import sys
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import foundation, journal, planner, research, research_metrics, scheduler, trials, trace
from team_builder import configurations
from team_builder.store import database
from tests import test_run_engine
from tool_catalog.checks import digest


class ResearchMetricsTests(TestCase):
    def row(self, task, repeat, variant, outcome, claims=1):
        return dict(task=task, repeat=repeat, variant=variant, task_outcome=outcome,
                    mechanism_outcome='pass' if outcome!='unknown' else 'unknown', claimed=claims,
                    coverage='complete', state='completed' if outcome!='unknown' else 'approved', outstanding=0,
                    claim_duration_ms=1 if outcome!='unknown' else None, failure_class='none' if outcome=='pass' else 'task-failed',
                    usage={'tokens':{'coverage':'complete'},'cost':{'coverage':'unknown'}})

    def test_known_pair_clusters_missingness_and_pareto(self):
        design=dict(kind='paired',variants=[{'id':'a'},{'id':'b'}],seed=7,repeats=2,smallest_effect=.1)
        rows=[self.row(t,r,v,outcome) for t,r,outcomes in [('t1',1,['fail','pass']),('t1',2,['fail','pass']),('t2',1,['pass','fail']),('t2',2,['unknown','pass'])] for v,outcome in zip(('a','b'),outcomes)]
        result=research_metrics.summarize({'design':design},rows)
        paired=result['contrasts'][0]
        self.assertEqual((paired['tasks'],paired['repeat_blocks'],paired['missing_pairs'],paired['effect']),(2,3,1,0))
        self.assertEqual(paired['interval95'],[-1,1])
        self.assertFalse(result['pareto']['eligible'])
        self.assertEqual(result['variants'][0]['known'],3)
        self.assertEqual(result['selected_vs_oracle']['oracle_pass'],3)
        self.assertEqual(result['variants'][1]['pass_at_k'][1]['estimate'],1)

    def test_factorial_complete_blocks_and_single_cluster_uncertainty(self):
        design=dict(kind='factorial-2x2',variants=[{'id':str(i),'levels':[i//2,i%2]} for i in range(4)],factors=['a','b'],seed=1,repeats=1,smallest_effect=.2)
        rows=[self.row('t',1,str(i),'pass' if i==3 else 'fail') for i in range(4)]
        result=research_metrics.summarize({'design':design},rows)
        self.assertEqual(result['factorial']['effect'],1)
        self.assertIsNone(result['factorial']['interval95'])
        self.assertEqual(result['pareto']['variants'],['3'])
        rows[2]=self.row('t',1,'2','unknown')
        self.assertIsNone(research_metrics.summarize({'design':design},rows)['factorial']['effect'])


    def test_multi_arm_bounds_and_elapsed_measurement(self):
        design=dict(kind='multi-arm',variants=[{'id':v} for v in ('a','b','c')],seed=7,repeats=1,smallest_effect=.1)
        rows=[self.row('t',1,v,outcome,claims) for v,outcome,claims in [('a','pass',2),('b','fail',1),('c','unknown',0)]]
        for row in rows[:2]:
            row['admission_time']=dict(coverage='complete',total_ms=0 if row['variant']=='b' else 25)
        rows[2]['admission_time']=dict(coverage='partial',total_ms=None)
        result=research_metrics.summarize({'design':design,'execution_mode':'approved-local-check'},rows)
        b,c=result['contrasts']
        self.assertEqual(b['effect'],-1)
        self.assertEqual(c['all_planned_effect_bounds'],[-1,0])
        self.assertEqual(b['resource_differences']['admission_ms']['effect'],-25)
        self.assertEqual(c['resource_differences']['admission_ms']['missing_pairs'],1)
        self.assertEqual(result['variants'][1]['admission_ms'],dict(known=1,mean=0))
        self.assertFalse(result['time_pareto']['eligible'])
        for invalid in (rows[:-1],rows+[rows[0]]):
            with self.assertRaises(ValueError):research_metrics.summarize({'design':design},invalid)


class ResearchTests(TestCase):
    setUp=test_run_engine.RunEngineTests.setUp
    prepare=test_run_engine.RunEngineTests.prepare
    git=test_run_engine.RunEngineTests.git
    new_project=test_run_engine.RunEngineTests.new_project
    scope_job=test_run_engine.RunEngineTests.scope_job
    assignment=test_run_engine.RunEngineTests.assignment
    approve=test_run_engine.RunEngineTests.approve
    child=test_run_engine.RunEngineTests.child

    def setup_matrix(self, factorial=False, repeats=1):
        count=(4 if factorial else 2)*repeats
        paths=[self.project]+[self.new_project('research-'+str(i)) for i in range(1,count)]
        for path in paths[1:]:
            self.git(path,'fetch','--no-tags',str(self.project),'HEAD')
            self.git(path,'reset','--hard','FETCH_HEAD')
        scope=research.project_set(self.workspace,tuple(paths))
        refs=[]
        for i,path in enumerate(paths):
            ticket=self.assignment(path)
            with database(path) as db:
                version=configurations.pin(db,ticket['team'])['id']
            jobs=[self.scope_job(path)]
            if i%(4 if factorial else 2):
                jobs.append(self.scope_job(path,job='second',needs=['scope']))
            plan=planner.make_plan(path,ticket['id'],dict(jobs=jobs,work_contract=dict(max_activations=len(jobs)),configuration_version=version))
            run=self.approve(plan,path)
            refs.append(dict(project=research.project_id(path),run=run,evaluator='scope'))
        task=research.put(self.workspace,scope,'task',dict(title='Fixture',reference=refs[0],split='development',domain='engineering',difficulty='simple',horizon='short',coupling='low',risk='low',tools='built-in'))
        suite=research.put(self.workspace,scope,'suite',dict(title='Full fixture',tier='full' if factorial else 'smoke',tasks=[task['id']]))
        variants=[dict(id='v'+str(i),label='Variant '+str(i),**({'levels':[i//2,i%2]} if factorial else {})) for i in range(4 if factorial else 2)]
        spec=dict(version=1,title='Private title to omit from export',question='Private question to omit',suite=suite['id'],
                  design=dict(kind='factorial-2x2' if factorial else 'paired',variants=variants,seed=3,repeats=repeats,smallest_effect=.1,order='balanced',**({'factors':['Factor A','Factor B']} if factorial else {})),
                  max_activations=count*2,cells=[dict(task=task['id'],repeat=i//len(variants)+1,variant=variants[i%len(variants)]['id'],reference=ref) for i,ref in enumerate(refs)])
        return scope,paths,task,suite,spec

    def test_registered_exact_factorial_execution_replay_export_and_reuse(self):
        scope,paths,task,suite,spec=self.setup_matrix(factorial=True)
        self.assertEqual(research.discovery(self.workspace,scope,{'project':research.project_id(paths[0])})['runs'][0]['evaluators'],['scope'])
        preview=research.preview(self.workspace,scope,spec)
        self.assertEqual(preview['manifest']['cells'][0]['variant'],'v3')
        self.assertEqual(preview['manifest']['reserved_activations'],7)
        with self.assertRaisesRegex(ValueError,'changed'):
            research.register(self.workspace,scope,dict(spec,question='different'),preview['id'])
        registered=research.register(self.workspace,scope,spec,preview['id'])
        self.assertEqual(registered['id'],preview['id'])
        blueprint=research.perform(self.workspace,scope,'blueprint',{'id':registered['id']})
        self.assertFalse(blueprint['approved'])
        self.assertEqual(blueprint['draft']['design'],preview['manifest']['design'])
        self.assertFalse(any('reference' in cell or 'run' in cell for cell in blueprint['draft']['cells']))
        retained=research.inspect(self.workspace,scope,registered['id'])
        self.assertTrue(all(row['claimed']==0 and row['task_outcome']=='unknown' for row in retained['rows']))
        self.assertFalse(retained['execution_requested'])
        denied=research.project_set(self.workspace,(paths[0],))
        for operation in ('get','inspect','export','blueprint'):
            with self.assertRaisesRegex(ValueError,'explicitly exposed'):
                research.perform(self.workspace,denied,operation,{'id':registered['id']})
        with self.assertRaises(ValueError):
            research.execute_experiment(self.workspace,scope,registered['id'],'0'*64)
        result=research.execute_experiment(self.workspace,scope,registered['id'],registered['id'])
        self.assertEqual(len(result['rows']),4)
        self.assertTrue(all(r['task_outcome']==r['mechanism_outcome']=='pass' for r in result['rows']),result['rows'])
        self.assertEqual(sum(r['claimed'] for r in result['rows']),7)
        self.assertEqual(result['analysis']['factorial']['effect'],0)
        self.assertEqual(result['analysis']['pareto']['variants'],['v0'])
        self.assertEqual(result['rows'],research.inspect(self.workspace,scope,registered['id'])['rows'])
        self.assertEqual(result['launches'],research.inspect(self.workspace,scope,registered['id'])['launches'])
        self.assertTrue(all(r['status']=='scheduler-returned' for r in result['launches']))
        sub=research.put(self.workspace,scope,'suite',dict(title='Pinned subset',tier='representative',tasks=[task['id']],parent=suite['id']))
        sensitivity=research.subset(self.workspace,scope,registered['id'],sub['id'])
        self.assertEqual((sensitivity['subset_cells'],sensitivity['full_cells']),(4,4))
        self.assertTrue(all(c['difference']==0 for c in sensitivity['comparisons']))
        with self.assertRaisesRegex(ValueError,'exact full'):
            research.subset(self.workspace,scope,registered['id'],suite['id'])
        exported=research.export(self.workspace,scope,registered['id'])
        for secret in ('Private title','Private question',str(self.workspace),'Factor A','source.txt'):
            self.assertNotIn(secret,json.dumps(exported))
        run=result['rows'][0]['run']
        reuse=research.reuse(self.workspace,scope,registered['id'],run)
        self.assertFalse(reuse['saved'])
        with self.assertRaises(ValueError):
            research.reuse(self.workspace,scope,registered['id'],run,'0'*64)
        self.assertTrue(research.reuse(self.workspace,scope,registered['id'],run,reuse['id'])['saved'])
        with database(self.workspace,read_only=True) as db:
            self.assertIsNone(configurations.default(db))
            self.assertTrue(configurations.selectable(db,reuse['preview']['profile']))
        with self.assertRaises(ValueError):
            research.execute_experiment(self.workspace,scope,registered['id'],registered['id'])
        # A retained replay checks the frozen plan, not the current draft/HEAD.
        self.git(paths[0],'commit','--allow-empty','-qm','unrelated later source')
        self.assertEqual(result['rows'],research.inspect(self.workspace,scope,registered['id'])['rows'])

    def test_competing_start_cannot_be_attributed_to_experiment(self):
        scope, paths, task, suite, spec = self.setup_matrix()
        key = research.register(self.workspace, scope, spec,
                                research.preview(self.workspace, scope, spec)['id'])['id']
        manifest = research.manifest_for(self.workspace, key)
        first = manifest['cells'][0]
        path = research.project_for(scope, first['project'])
        original = journal.require_workspace_registration
        competed = []

        def racing_registration(workspace):
            # Competing ordinary Start after initial read, before admission.
            if not competed:
                competed.append(first['run'])
                self.assertEqual(scheduler.execute(path, first['run'])['state'], 'completed')
            return original(workspace)

        with mock.patch.object(journal, 'require_workspace_registration', side_effect=racing_registration):
            result = research.execute_experiment(self.workspace, scope, key, key)
        self.assertEqual(result['dispatch_coverage']['verified_initial_dispatches'], 0)
        self.assertEqual(result['launches'], [dict(ordinal=0, run=first['run'], status='dispatch-refused-or-failed')])
        self.assertEqual(result['rows'][0]['retained_outcome'], dict(task='pass', mechanism='pass'))
        self.assertEqual(result['rows'][0]['task_outcome'], 'unknown')
        self.assertEqual(result['rows'][1]['claimed'], 0)
        self.assertTrue(all(v['known']==0 and v['claims']['known']==0 for v in result['analysis']['variants']))
        self.assertEqual(journal.status(path, first['run'])['state'], 'completed')
        self.assertEqual(scheduler.execute(path, first['run'])['state'], 'completed')
        with self.assertRaisesRegex(ValueError, 'fresh initial'):
            scheduler.execute_initial_trial(path, first['run'], expected=first['initial_approval'],
                                            trial=trials.dispatch_key(key, 0, first['run']))

    def test_dispatch_binding_replay_and_legacy_receipts(self):
        scope, paths, task, suite, spec = self.setup_matrix()
        key = research.register(self.workspace, scope, spec,
                                research.preview(self.workspace, scope, spec)['id'])['id']
        result = research.execute_experiment(self.workspace, scope, key, key)
        self.assertEqual(result['dispatch_coverage']['verified_initial_dispatches'], 2)
        first = result['launches'][0]
        original = {k:v for k,v in first.items() if k!='ordinal'}
        exported = research.export(self.workspace, scope, key)
        self.assertEqual(exported['design']['smallest_effect'], spec['design']['smallest_effect'])
        self.assertEqual(exported['environment'], result['manifest']['environment'])
        self.assertEqual(exported['launches'], result['launches'])
        first_path=research.project_for(scope,result['manifest']['cells'][0]['project'])
        event=next(e for e in trace.read(first_path,first['run'],limit=100)['events'] if e['id']==first['start'])
        self.assertEqual(event['trial_dispatch'],first['trial'])
        self.assertNotIn('pid',event)
        self.assertNotIn('owner',event)
        for changed, expected in ((dict(run=first['run'], status='scheduler-returned'), 'legacy-unbound-dispatch'),
                                  (dict(original, trial='0'*64), 'dispatch-evidence-changed'),
                                  (dict(original, settlement='e-'+'0'*32), 'dispatch-evidence-changed')):
            with database(self.workspace) as db:
                db.execute('UPDATE '+research.LAUNCHES+' SET document=? WHERE experiment=? AND ordinal=0',
                           (json.dumps(changed),key))
            replay = research.inspect(self.workspace, scope, key)
            self.assertEqual(replay['rows'][0]['dispatch_evidence'], expected)
            self.assertEqual(replay['rows'][0]['task_outcome'], 'unknown')
            self.assertEqual(replay['rows'][0]['retained_outcome']['task'], 'pass')
            self.assertEqual(replay['dispatch_coverage']['verified_initial_dispatches'], 1)
            self.assertNotEqual(replay['record_sha256'], result['record_sha256'])
        # The sanitized export must never carry an arbitrary string as an event ID.
        with database(self.workspace) as db:
            db.execute('UPDATE '+research.LAUNCHES+' SET document=? WHERE experiment=? AND ordinal=0',
                       (json.dumps(dict(original, settlement='unvalidated-value')),key))
        with self.assertRaisesRegex(ValueError, 'Invalid dispatch journal event'):
            research.export(self.workspace, scope, key)
        with database(self.workspace) as db:
            db.execute('UPDATE '+research.LAUNCHES+' SET document=? WHERE experiment=? AND ordinal=0',
                       (json.dumps(original),key))
        self.assertEqual(research.inspect(self.workspace, scope, key)['rows'], result['rows'])
        # A new journal revision cannot be counted as the earlier settlement.
        cell=result['manifest']['cells'][0]
        path=research.project_for(scope,cell['project'])
        with journal.connection(journal.location(path),write=True) as db:
            journal.event(db,cell['run'],'run-recovered',reason='fixture: changed retained revision')
        replay=research.inspect(self.workspace,scope,key)
        self.assertEqual(replay['rows'][0]['dispatch_evidence'],'dispatch-evidence-changed')
        self.assertEqual(replay['rows'][0]['task_outcome'],'unknown')

    def test_registry_source_versions_split_and_scope_refusals(self):
        scope,paths,task,suite,spec=self.setup_matrix()
        source=dict(title='Reference',citation='Example research identifier',date='2026-01-01',status='checked',method='method',sample='sample',comparator='comparison',route_settings='unknown',resources='unknown',findings='finding',limitations='limited',applicability='fixture only')
        original=research.put(self.workspace,scope,'source',source)
        withdrawal=dict(source,status='withdrawn',supersedes=original['id'])
        newer=research.put(self.workspace,scope,'source',withdrawal)
        self.assertEqual(newer,research.put(self.workspace,scope,'source',withdrawal))
        with self.assertRaisesRegex(ValueError,'successor'):
            research.put(self.workspace,scope,'source',dict(withdrawal,status='reproduced'))
        rows={r['id']:r for r in research.discovery(self.workspace,scope,{})['versions']}
        self.assertTrue(rows[original['id']]['superseded'])
        self.assertFalse(rows[newer['id']]['retained_evidence_eligible'])
        raw={k:v for k,v in task['definition'].items() if k not in ('signature','analysis_task','route','data')}
        with self.assertRaisesRegex(ValueError,'another split'):
            research.put(self.workspace,scope,'task',dict(raw,split='held-out',title='Leaky alias'))
        with self.assertRaisesRegex(ValueError,'held-out'):
            research.put(self.workspace,scope,'suite',dict(title='Leak',tier='held-out',tasks=[task['id']]))
        for changed in (dict(spec,max_activations=1),dict(spec,contrast='adaptive'),dict(spec,cells=spec['cells'][:1])):
            with self.assertRaises(ValueError):research.preview(self.workspace,scope,changed)
        repeated=copy.deepcopy(spec);repeated['cells'][1]['reference']=repeated['cells'][0]['reference']
        with self.assertRaisesRegex(ValueError,'independent'):
            research.preview(self.workspace,scope,repeated)
        self.assertTrue(all(foundation.read(path,cell['reference']['run'])['claimed']==0 for path,cell in zip(paths,spec['cells'])))

    def test_repeat_policy_and_tamper_refusal(self):
        scope,paths,task,suite,spec=self.setup_matrix(repeats=2)
        preview=research.preview(self.workspace,scope,spec)
        self.assertEqual(len(preview['manifest']['cells']),4)
        registered=research.register(self.workspace,scope,spec,preview['id'])
        with database(self.workspace) as db:
            changed=dict(registered);changed.pop('id');changed['definition']['max_activations']+=1
            db.execute('UPDATE research_versions SET document=? WHERE id=?',(json.dumps(changed),registered['id']))
        with self.assertRaisesRegex(ValueError,'changed'):
            research.inspect(self.workspace,scope,registered['id'])


    def test_multi_arm_screening_exact_dispatch_and_source_provenance(self):
        from team_builder.store import perform
        paths=[self.project]+[self.new_project('screen-'+str(i)) for i in range(1,6)]
        for path in paths[1:]:
            self.git(path,'fetch','--no-tags',str(self.project),'HEAD')
            self.git(path,'reset','--hard','FETCH_HEAD')
        scope=research.project_set(self.workspace,tuple(paths))
        refs=[]
        for i,path in enumerate(paths):
            ticket=perform(path,'create',dict(title='Task '+str(i//3),criteria='Verify approved paths',profile='Checks only'))
            plan=planner.make_plan(path,ticket['id'],dict(jobs=[self.scope_job(path)],work_contract=dict(max_activations=1)))
            refs.append(dict(project=research.project_id(path),run=self.approve(plan,path),evaluator='scope'))
        tasks=[research.put(self.workspace,scope,'task',dict(title='Task '+str(i),reference=refs[i*3],split='development',domain='engineering',difficulty='simple',horizon='short',coupling='low',risk='low',tools='built-in'))['id'] for i in range(2)]
        suite=research.put(self.workspace,scope,'suite',dict(title='Full suite',tier='full',tasks=tasks))['id']
        subset=research.put(self.workspace,scope,'suite',dict(title='Screen',tier='focused',tasks=tasks[:1],parent=suite))['id']
        source=dict(title='Private source',citation='Private citation',date='2026-01-01',status='checked',method='method',sample='sample',comparator='comparison',route_settings='unknown',resources='unknown',findings='finding',limitations='limited',applicability='fixture only')
        ref=research.put(self.workspace,scope,'source',source)['id']
        spec=dict(version=1,title='Screened three-arm trial',question='Fixture only',suite=suite,screening_suite=subset,source_versions=[ref],comparison_basis='matched-activation-allowance',design=dict(kind='multi-arm',variants=[dict(id=v,label=v) for v in ('a','b','c')],seed=0,repeats=1,order='balanced',smallest_effect=.1,selected_variant='b'),max_activations=3,cells=[dict(task=tasks[i//3],repeat=1,variant=('a','b','c')[i%3],reference=r) for i,r in enumerate(refs)])
        pre=research.preview(self.workspace,scope,spec)
        self.assertEqual(pre['manifest']['reserved_activations'],3)
        self.assertEqual(pre['manifest']['screening']['full_matrix_activations'],6)
        for changed in (dict(spec,screening_suite=suite),dict(spec,max_activations=2),dict(spec,source_versions=[ref,ref])):
            with self.assertRaises(ValueError):research.preview(self.workspace,scope,changed)
        key=research.register(self.workspace,scope,spec,pre['id'])['id']
        before=research.inspect(self.workspace,scope,key)
        with self.assertRaises(ValueError):research.execute_experiment(self.workspace,research.project_set(self.workspace,tuple(paths[:3])),key,key)
        result=research.execute_experiment(self.workspace,scope,key,key)
        self.assertEqual(result['dispatch_coverage']['scheduler_returned'],3)
        self.assertEqual(len(result['rows']),6)
        self.assertTrue(all(r['claimed']==1 and r['task_outcome']=='pass' for r in result['rows'] if r['screening_selected']))
        self.assertTrue(all(r['claimed']==0 and r['task_outcome']=='unknown' for r in result['rows'] if not r['screening_selected']))
        self.assertEqual(result['analysis']['variants'][0]['unknown'],1)
        self.assertEqual(result['screening_analysis']['variants'][0]['unknown'],0)
        self.assertEqual(result['screening_analysis']['selected_vs_oracle']['selected'],'b')
        with self.assertRaisesRegex(ValueError,'changed'):research.perform(self.workspace,scope,'export',dict(id=key,expect_record=before['record_sha256']))
        self.assertEqual(research.perform(self.workspace,scope,'inspect',dict(id=key,expect_record=result['record_sha256']))['rows'],result['rows'])
        research.put(self.workspace,scope,'source',dict(source,status='withdrawn',supersedes=ref))
        exported=research.export(self.workspace,scope,key)
        self.assertTrue(exported['source_versions'][0]['superseded'])
        self.assertNotIn('Private source',json.dumps(exported))
        with self.assertRaises(ValueError):research.execute_experiment(self.workspace,scope,key,key)

    def test_matched_activation_allowance_refuses_unequal_caps(self):
        scope,paths,task,suite,spec=self.setup_matrix()
        with self.assertRaisesRegex(ValueError,'equal frozen caps'):
            research.preview(self.workspace,scope,dict(spec,comparison_basis='matched-activation-allowance'))
        self.assertTrue(all(foundation.read(path,cell['reference']['run'])['claimed']==0 for path,cell in zip(paths,spec['cells'])))

    def test_composed_profile_provenance_copy(self):
        from team_builder import model
        with database(self.project) as db:
            base=configurations.pin(db,model.architecture_preset([('solo','Solo',('report',),None,'Fixture')]))['id']
            preview=configurations.compose(db,[base,base],slots=2)
            composed=configurations.compose(db,[base,base],slots=2,approval=preview['id'])['profile']
            documents=research.reuse_documents(db,composed)
            self.assertIn(base,documents)
            self.assertNotIn(base,configurations.component_ids(db,composed))
        with database(self.workspace) as db:
            for key,doc in documents.items():
                self.assertEqual(configurations.put(db,doc['kind'],doc['definition'])['id'],key)
            self.assertEqual(research.reuse_documents(db,composed),documents)
            self.assertIsNone(configurations.default(db))
            configurations.retire(db,base)
            with self.assertRaisesRegex(ValueError,'retired'):research.reuse_documents(db,composed)


class RetainedResearchTests(TestCase):
    from tests.test_collective_completion import CandidateLifecycleTests as Fixture
    setUp = Fixture.setUp
    git = Fixture.git
    candidate = Fixture.candidate

    def test_retained_candidate_comparison_never_launches_or_claims_controlled_order(self):
        from unittest import mock
        from run_engine import research_candidates, scheduler
        (self.project / "merge-check.py").write_text("from pathlib import Path\nassert 'export=33' in Path('table.txt').read_text()\n", encoding="utf-8")
        self.git("add", "merge-check.py")
        self.git("commit", "-qm", "Protected research fixture")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        first = self.project
        second = self.area / "second"
        self.git("clone", "-q", "--no-hardlinks", str(first), str(second))
        (second / ".orchestrate" / "runs").mkdir(parents=True)
        real = planner.make_plan
        def bounded(path, assignment, spec, **kwargs):
            return real(path, assignment, dict(spec, work_contract=dict(max_activations=len(spec['jobs']))), **kwargs)
        refs = []
        with mock.patch.object(planner, 'make_plan', side_effect=bounded):
            for path in (first, second):
                self.project = path
                run, _ = self.candidate('table.txt', 'page=25\nexport=33\n')
                refs.append(dict(project=research.project_id(path), run=run, evaluator=research_candidates.EVALUATOR, route=research_candidates.ROUTE))
        self.project = first
        scope=research.project_set(first,(second,))
        task=research.put(first,scope,'task',dict(title='Candidate fixture',reference=refs[0],split='development',domain='engineering',difficulty='simple',horizon='short',coupling='low',risk='low',tools='protected'))
        suite=research.put(first,scope,'suite',dict(title='Candidate suite',tier='smoke',tasks=[task['id']]))
        spec=dict(version=1,title='Candidate comparison',question='Compare retained trees',suite=suite['id'],contrast='retained-candidate',design=dict(kind='paired',variants=[dict(id='a',label='A'),dict(id='b',label='B')],seed=0,repeats=1,order='balanced',smallest_effect=.1),max_activations=4,cells=[dict(task=task['id'],repeat=1,variant=variant,reference=ref) for variant,ref in zip(('a','b'),refs)])
        from run_engine import selection
        with mock.patch.object(planner, 'make_plan', side_effect=bounded):
            alternative, _ = self.candidate('table.txt', 'page=25\nexport=26\n', expected_state="failed")
        pool = [refs[0]['run'], alternative]
        policy = dict(method='evidence-only')
        decision = selection.preview(first, pool, policy)['id']
        selection.save(first, pool, policy, approval=decision)
        competing = dict(spec, measure_mechanisms=True, cells=[dict(spec['cells'][0], decision=decision), spec['cells'][1]])
        with self.assertRaisesRegex(ValueError, 'allowance'):
            research.preview(first, scope, competing)
        competing['max_activations'] = 6
        with self.assertRaisesRegex(ValueError, 'descriptive'):
            research.preview(first, scope, dict(competing, comparison_basis='matched-activation-allowance'))
        pool_preview = research.preview(first, scope, competing)
        comparison = research.register(first, scope, competing, pool_preview['id'])
        measured = research.export(first, scope, comparison['id'])
        selected, = [r for r in measured['rows'] if 'choice_result' in r]
        self.assertEqual((selected['task_outcome'], selected['claimed'], measured['reserved_activations']), ('pass', 4, 6))
        self.assertEqual(selected['choice_result']['best_observed'], 'pass')
        self.assertFalse(selected['choice_result']['abstained'])
        self.assertEqual([r['task'] for r in selected['choice_result']['members']], ['pass', 'fail'])
        self.assertEqual(selected['mechanism_observation']['selection_events'], 1)
        self.assertIsNone(selected['claim_duration_ms'])
        self.assertNotIn('table.txt', json.dumps(measured))
        pre=research.preview(first,scope,spec)
        registered=research.register(first,scope,spec,pre['id'])
        with mock.patch.object(scheduler,'execute_initial_trial',side_effect=AssertionError('retained route must never start')):
            result=research.inspect(first,scope,registered['id'])
            self.assertEqual(result['manifest']['execution_mode'],'retained-only')
            self.assertIn('past execution not randomized',result['manifest']['order_evidence'])
            self.assertTrue(all(row['task_outcome']=='pass' and row['protected_checks'] for row in result['rows']),result['rows'])
            self.assertFalse(result['execution_requested'])
            with self.assertRaisesRegex(ValueError,'read-only'):
                research.execute_experiment(first,scope,registered['id'],registered['id'])
        with journal.connection(journal.location(first),write=True) as db:
            event=next(e for e in journal.matching_events(db,refs[0]['run'],kind='attempt-passed') if e['job']=='edit')
            original=journal.encoded(event)
            event['kind']='attempt-failed'
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        tampered=research.inspect(first,scope,registered['id'])
        self.assertEqual(tampered['rows'][0]['mechanism_outcome'],'fail')
        self.assertEqual(tampered['rows'][0]['mechanism_criteria']['claim_bound'],'fail')
        with journal.connection(journal.location(first),write=True) as db:
            db.execute('UPDATE events SET document=? WHERE id=?',(original,event['id']))
