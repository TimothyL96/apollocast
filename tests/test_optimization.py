"""G10: bounded advisory optimization, actual registry evidence and failure gates."""
import copy
import json
import sys
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import optimization as opt, research, planner, tasks
from team_builder import configurations, model
from team_builder.store import database, perform
from tests import test_research


def row(task, arm, outcome, claims=1, repeat=1):
    return dict(task=task, repeat=repeat, strategy=arm, feature=arm, profile=arm,
                activation_cap=2, order=int(arm == 'b'), outcome=outcome,
                claims=claims, admission_ms=0, run=task+'-'+arm+'-'+str(repeat))


class MethodTests(TestCase):
    def test_cluster_estimates_static_default_and_missing(self):
        rows = [row(str(i), a, int(a == 'b')) for i in range(5) for a in ('a', 'b')]
        fit = opt.estimates(rows, 5)
        self.assertEqual(fit['a']['probability'], 1/7)
        self.assertEqual(fit['b']['probability'], 6/7)
        self.assertEqual(fit['b']['resources']['admission_ms'], dict(known_tasks=5, mean=0))
        params = dict(default_profile=None, max_activations=2, preference='ordered')
        candidates = rows[:2]
        self.assertEqual(opt.rank(candidates, params, fit)[0][0]['strategy'], 'b')
        self.assertEqual(opt.rank(candidates, dict(params, default_profile='a'), fit)[1], 'explicit-user-default')
        incomplete = opt.estimates(rows+[row('0', 'b', None, None, repeat=2)], 5)
        self.assertEqual(incomplete['b']['complete_tasks'], 4)
        self.assertEqual(opt.rank(candidates, params, incomplete)[1], 'static-fallback-insufficient-matched-evidence')
        repeated = opt.estimates([row('one', 'a', 1, repeat=i) for i in range(1, 9)], 3)
        self.assertFalse(repeated['a']['eligible'])

    def test_heldout_gates_and_calibration(self):
        train = [row('train'+str(i), a, int(a=='b')) for i in range(5) for a in ('a', 'b')]
        policy = dict(parameters=dict(default_profile=None, max_activations=2, preference='ordered'),
                      minimum_tasks=5, estimates=opt.estimates(train, 5))
        held = [row('held'+str(i), a, int(a=='b')) for i in range(25) for a in ('a', 'b')]
        accepted = opt.assess(held, policy, .1)
        self.assertEqual(accepted['state'], 'eligible-for-reviewed-promotion')
        self.assertEqual(accepted['effect'], 1)
        self.assertAlmostEqual(accepted['brier'], 1/49)
        replay = opt.replay_comparators(held, policy, accepted['decisions'])
        self.assertEqual(replay['effect_vs_uniform'], .5)
        self.assertEqual(replay['claims_vs_uniform'], 0)
        self.assertEqual(replay['forecast']['admission_ms']['mean_absolute_error'], 0)
        duplicate_arm = held + [dict(held[0], run='another-run-for-a', variant='duplicate-a')]
        invalid = opt.assess(duplicate_arm, policy, .1)
        self.assertEqual(invalid['state'], 'insufficient-evidence')
        self.assertEqual(invalid['missing_blocks'], 1)
        self.assertEqual(invalid['complete_blocks'], 24)
        repeated = opt.replay_comparators(duplicate_arm, policy, invalid['decisions'])
        self.assertEqual(repeated['compared_blocks'], 24)
        self.assertEqual(repeated['missing_blocks'], [dict(task=held[0]['task'], repeat=held[0]['repeat'])])
        self.assertIsNone(opt.replay_comparators(held, policy, [])['interval95'])
        self.assertEqual(opt.assess(held[:4], policy, .1)['state'], 'insufficient-evidence')
        costly = copy.deepcopy(held); costly[1]['claims'] = 2
        self.assertEqual(opt.assess(costly, policy, .1)['state'], 'regression')
        missing = copy.deepcopy(held); missing[0]['outcome'] = None
        self.assertEqual(opt.assess(missing, policy, .1)['state'], 'insufficient-evidence')
        tied = [dict(x, outcome=1) for x in held]
        self.assertEqual(opt.assess(tied, policy, .1)['state'], 'insufficient-effect')


class OptimizationTests(TestCase):
    setUp = test_research.ResearchTests.setUp
    prepare = test_research.ResearchTests.prepare
    git = test_research.ResearchTests.git
    new_project = test_research.ResearchTests.new_project
    scope_job = test_research.ResearchTests.scope_job
    assignment = test_research.ResearchTests.assignment
    approve = test_research.ResearchTests.approve
    setup_matrix = test_research.ResearchTests.setup_matrix

    def test_portfolio_search_information_and_scope(self):
        scope, paths, task, suite, spec = self.setup_matrix()
        refs = [c['reference'] for c in spec['cells']]
        request = dict(task=task['id'], candidates=refs, max_activations=2)
        call = lambda action, args: research.perform(self.workspace, scope, action, args)
        result = call('recommend', request)
        self.assertEqual(result['selected']['reference'], refs[0], result)
        self.assertEqual(len(result['ranked']), 2)
        self.assertEqual(call('recommend', dict(request, override=refs[1]['run']))['selected']['reference'], refs[1])
        capped = call('recommend', dict(request, max_activations=1))
        self.assertEqual(len(capped['blocked']), 1)
        with self.assertRaises(ValueError):
            call('recommend', dict(request, max_activations=1, override=refs[1]['run']))
        native = call('recommend', dict(request, candidates=[dict(refs[0], route='native')]))
        self.assertIsNone(native['selected'])
        for method in ('static','focused','random'):
            search = dict(recommendation=request, budget=2, trials=2, method=method, seed=4)
            proposal = call('strategy-search', search)
            self.assertEqual(proposal, call('strategy-search', search))
            self.assertLessEqual(proposal['reserved_activations'], 2)
            self.assertIsNone(proposal['pareto'])
        args = dict(title='Allocation', recommendation=request, budget=2, trials=1, seed=4)
        preview = call('strategy-comparison', args)
        self.assertEqual(set(preview['preview']['methods']), {'static', 'focused', 'random'})
        for result_method in preview['preview']['methods'].values():
            self.assertEqual(result_method['reserved'] + result_method['remaining'], 2)
        with self.assertRaises(ValueError):
            call('strategy-comparison', dict(args, seed=2, approval=preview['id']))
        saved = call('strategy-comparison', dict(args, approval=preview['id']))
        self.assertEqual(saved['id'], preview['id'])
        with self.assertRaises(ValueError):
            research.perform(self.workspace, research.project_set(self.workspace), 'get', dict(id=saved['id']))
        info = dict(task=task['id'], actions=[dict(id='test',kind='targeted-test',reference=refs[0],benefit=[.6,.8]),
                    dict(id='repeat',kind='replicate',benefit=[.9,1]),dict(id='stop',kind='stop',benefit=[0,0])],
                    remaining_activations=2, protected_reserve=1, hard_requirement=False, claim_penalty=.1)
        self.assertEqual(call('information-value', info)['selected'], 'test')
        self.assertIsNone(call('information-value', dict(info,hard_requirement=True))['selected'])
        self.assertIsNone(call('information-value', dict(info,protected_reserve=2))['selected'])
        with self.assertRaises(ValueError):
            research.perform(self.workspace, research.project_set(self.workspace), 'recommend', request)
        self.assertIsNone(call('policy-status', {})['active'])
        with database(paths[1]) as db:
            configurations.retire(db, result['ranked'][1]['profile'])
        retired = call('recommend', request)
        self.assertEqual(len(retired['ranked']), 1)
        self.assertIn('retired', retired['blocked'][0]['reason'])
        owner = tasks.list_tasks(paths[0])['tasks'][0]
        paused = tasks.change(paths[0], owner["id"], "pause", revision=owner["revision"])
        revised = call('recommend', request)
        self.assertIsNone(revised['selected'])
        self.assertIn('paused', revised['blocked'][0]['reason'])
        tasks.change(paths[0], owner["id"], "resume", revision=paused["revision"])
        # A resume cannot silently restore the trial's original approval revision.
        self.assertIsNone(call('recommend', request)['selected'])

    def test_actual_fit_receipts_and_fallback(self):
        scope, paths, task, suite, spec = self.setup_matrix()
        call = lambda action,args: research.perform(self.workspace, scope, action, args)
        key = research.register(self.workspace, scope, spec, research.preview(self.workspace,scope,spec)['id'])['id']
        before = call('policy-fit', dict(experiments=[key], max_activations=2, minimum_tasks=3))
        self.assertTrue(all(not x['eligible'] and x['known']==0 for x in before['definition']['estimates'].values()))
        run = call('execute',dict(id=key,approval=key))
        self.assertTrue(all(x['task_outcome']=='pass' for x in run['rows']),run['rows'])
        info = dict(task=task['id'], actions=[dict(id='lookup', kind='query', reference=spec['cells'][0]['reference'],
                                                  benefit=[.3,.7])], remaining_activations=1, protected_reserve=1,
                    hard_requirement=False, claim_penalty=.1)
        choice = call('information-value', info)
        self.assertEqual(choice['selected'], 'lookup')
        self.assertTrue(choice['actions'][0]['receipt'])
        self.assertEqual(choice['actions'][0]['activation_cap'], 0)
        policy = call('policy-fit', dict(experiments=[key],max_activations=2,minimum_tasks=3))
        estimates = policy['definition']['estimates']
        self.assertEqual(len(estimates), 2)
        self.assertTrue(all(x['known']==x['complete_tasks']==1 and not x['eligible'] for x in estimates.values()), estimates)
        self.assertEqual(opt.checked_policy(self.workspace,scope,policy['id']),policy['definition'])
        with self.assertRaises(ValueError):
            opt.checked_policy(self.workspace,scope,before['id'])
        with self.assertRaises(ValueError):
            call('policy-evaluate',dict(policy=policy['id'],experiments=[key],smallest_effect=.1))
        # A legacy scheduler return with a real successful retained run is
        # still not controlled training evidence.
        first=run['launches'][0]
        with database(self.workspace) as db:
            db.execute('UPDATE '+research.LAUNCHES+' SET document=? WHERE experiment=? AND ordinal=0',
                       (json.dumps(dict(run=first['run'],status='scheduler-returned')),key))
        data=opt.dataset(self.workspace,scope,[key],'development')
        self.assertIsNone(data['rows'][0]['outcome'])
        self.assertIsNone(data['rows'][0]['claims'])
        with self.assertRaises(ValueError):
            opt.checked_policy(self.workspace,scope,policy['id'])
        with database(self.workspace) as db:
            db.execute('DELETE FROM '+research.LAUNCHES+' WHERE experiment=? AND ordinal=0',(key,))
        with self.assertRaises(ValueError):
            opt.checked_policy(self.workspace,scope,policy['id'])
        self.assertEqual(call('get',dict(id=policy['id'])),policy)
        with self.assertRaises(ValueError):
            research.perform(self.workspace,research.project_set(self.workspace),'get',dict(id=policy['id']))

    def test_task_source_withdrawal_blocks_policy_even_without_experiment_source(self):
        scope, _paths, task, _suite, spec = self.setup_matrix()
        call = lambda action, args: research.perform(self.workspace, scope, action, args)
        source = dict(title='Pinned fixture data', citation='Local benchmark fixture', date='2026-01-01',
                      status='checked', method='Fixture check', sample='Approved local source', comparator='Exact result',
                      route_settings='Local', resources='Fixture', findings='Checked result', limitations='Fixture only',
                      applicability='Local strategy replay')
        source_id = call('put', dict(kind='source', definition=source))['id']
        metadata = {k: v for k, v in task['definition'].items() if k not in ('signature', 'analysis_task', 'route', 'data')}
        task_id = call('put', dict(kind='task', definition=dict(metadata, source_version=source_id,
                       data_rights='Authorized local fixture replay')))['id']
        suite = call('put', dict(kind='suite', definition=dict(title='Source-qualified task', tier='smoke', tasks=[task_id])))['id']
        spec = dict(spec, suite=suite, cells=[dict(cell, task=task_id) for cell in spec['cells']])

        def register(draft):
            preview = call('preview', dict(spec=draft))
            saved = call('register', dict(spec=draft, approval=preview['id']))
            return saved['id'], preview['manifest']

        task_only, task_manifest = register(spec)
        both, _ = register(dict(spec, source_versions=[source_id]))
        self.assertNotIn('source_versions', task_manifest)
        for experiment in (task_only, both):
            inspected = call('inspect', dict(id=experiment))
            self.assertEqual([item['id'] for item in inspected['source_status']], [source_id])
            self.assertFalse(inspected['source_status'][0]['superseded'])
            opt.dataset(self.workspace, scope, [experiment], 'development')

        withdrawal = call('put', dict(kind='source', definition=dict(source, status='withdrawn', supersedes=source_id)))['id']
        inspected = call('inspect', dict(id=task_only))
        self.assertEqual(inspected['manifest'], task_manifest)
        [pin] = inspected['source_status']
        self.assertTrue(pin['superseded'])
        self.assertEqual(pin['successors'], [withdrawal])
        for experiment in (task_only, both):
            with self.assertRaisesRegex(ValueError, 'source is no longer eligible'):
                opt.dataset(self.workspace, scope, [experiment], 'development')
        with self.assertRaisesRegex(ValueError, 'task source is no longer eligible'):
            call('recommend', dict(task=task_id, candidates=[cell['reference'] for cell in spec['cells']], max_activations=2))

    def test_independent_development_and_heldout_registry_replay(self):
        paths = [self.project] + [self.new_project('independent-'+str(i)) for i in range(1, 8)]
        for path in paths[1:]:
            self.git(path, 'fetch', '--no-tags', str(self.project), 'HEAD')
            self.git(path, 'reset', '--hard', 'FETCH_HEAD')
        scope = research.project_set(self.workspace, tuple(paths))
        call = lambda action,args: research.perform(self.workspace,scope,action,args)
        cells = {'development': [], 'held-out': []}
        task_ids = {'development': [], 'held-out': []}
        for i,path in enumerate(paths):
            split = 'development' if i < 6 else 'held-out'
            ticket = perform(path,'create',dict(title='Independent goal '+str(i//2),criteria='Check approved paths',profile='Checks only'))
            with database(path) as db:
                profile = configurations.pin(db,ticket['team'])['id']
            jobs = [self.scope_job(path)]
            if i%2:
                jobs.append(self.scope_job(path,job='second',needs=['scope']))
            plan = planner.make_plan(path,ticket['id'],dict(jobs=jobs,work_contract=dict(max_activations=len(jobs)),configuration_version=profile))
            ref = dict(project=research.project_id(path),run=self.approve(plan,path),evaluator='scope')
            if i%2==0:
                task_ids[split].append(call('put',dict(kind='task',definition=dict(title='Goal '+str(i//2),reference=ref,split=split,domain='engineering',difficulty='simple',horizon='short',coupling='low',risk='low',tools='built-in')))['id'])
            cells[split].append(dict(task=task_ids[split][-1],repeat=1,variant='b' if i%2 else 'a',reference=ref))
        records = {}
        for split in cells:
            suite = call('put',dict(kind='suite',definition=dict(title=split,tier='held-out' if split=='held-out' else 'full',tasks=task_ids[split])))['id']
            spec = dict(version=1,title=split,question='Check replay only',suite=suite,design=dict(kind='paired',variants=[dict(id='a',label='a'),dict(id='b',label='b')],seed=4,repeats=1,smallest_effect=.1,order='balanced'),max_activations=12,cells=cells[split])
            preview=call('preview',dict(spec=spec))
            records[split]=call('register',dict(spec=spec,approval=preview['id']))['id']
        dev=records['development']; held=records['held-out']
        call('execute',dict(id=dev,approval=dev))
        policy=call('policy-fit',dict(experiments=[dev],max_activations=2,preference='economical',minimum_tasks=3,smallest_effect=.1))
        estimates=policy['definition']['estimates']
        self.assertEqual(len(estimates),2,estimates)
        self.assertTrue(all(v['eligible'] and v['complete_tasks']==3 for v in estimates.values()),estimates)
        request=dict(task=task_ids['held-out'][0],candidates=[c['reference'] for c in cells['held-out']],max_activations=2,preference='economical',policy=policy['id'])
        recommendation=call('recommend',request)
        self.assertEqual(recommendation['reason'],'experimental-smoothed-task-cluster-ranking',recommendation)
        self.assertEqual(recommendation['selected']['activation_cap'],1)
        call('execute',dict(id=held,approval=held))
        evaluation=call('policy-evaluate',dict(policy=policy['id'],experiments=[held],smallest_effect=.1))
        analysis=evaluation['definition']['analysis']
        self.assertEqual(analysis['state'],'insufficient-evidence')
        self.assertEqual(analysis['complete_blocks'],1)
        self.assertEqual(analysis['fallback_blocks'],0)
        self.assertEqual(analysis['effect'],0)
        self.assertIsNotNone(analysis['brier'])
        audit = call('policy-replay', dict(evaluation=evaluation['id']))
        self.assertEqual(audit['original_state'], 'insufficient-evidence')
        self.assertEqual(audit['compared_blocks'], 1)
        self.assertEqual(audit['choices'][0]['chosen'], analysis['decisions'][0]['learned'])
        self.assertEqual(audit['forecast']['claims']['observed_blocks'], 1)
        self.assertEqual(audit['effect_vs_uniform'], 0)
        with self.assertRaisesRegex(ValueError,'threshold'):
            call('policy-evaluate',dict(policy=policy['id'],experiments=[held],smallest_effect=.2))
        with self.assertRaisesRegex(ValueError,'promotion gates'):
            call('policy-promote',dict(evaluation=evaluation['id']))
        self.assertEqual(call('policy-status',{})['state'],'static')

    def test_reviewed_transition_approval_and_rollback(self):
        scope = research.project_set(self.workspace, (self.project,))
        project_id = research.project_id(self.project)
        call = lambda action,args: research.perform(self.workspace,scope,action,args)
        # Synthetic gate result tests the persistence/approval state machine only.
        key = 'a'*64
        with mock.patch.object(opt,'checked_evaluation',return_value=dict(projects=[project_id],policy='b'*64)):
            preview=call('policy-promote',dict(evaluation=key))
            self.assertFalse(preview['saved'])
            self.assertIsNone(call('policy-status',{})['active'])
            with self.assertRaises(ValueError):call('policy-promote',dict(evaluation=key,approval='0'*64))
            self.assertTrue(call('policy-promote',dict(evaluation=key,approval=preview['id']))['saved'])
            self.assertEqual(call('policy-status',{})['policy'],'b'*64)
        self.assertEqual(call('policy-status',{})['state'],'static-fallback-stale-or-unavailable-evidence')
        rollback=call('policy-rollback',{})
        self.assertTrue(call('policy-rollback',dict(approval=rollback['id']))['saved'])
        self.assertEqual(call('policy-status',{})['state'],'static')
        with database(self.workspace,read_only=True) as db:
            self.assertIsNone(configurations.default(db))

    def test_procedure_explicit_review_no_install(self):
        scope,paths,task,suite,spec=self.setup_matrix()
        team=model.preset(('coordinator',))
        team['nodes'][0]['instructions']='Inspect exact check results before reporting.'
        with database(paths[0]) as db:
            profile=configurations.pin(db,team)['id']
        call=lambda action,args:research.perform(self.workspace,scope,action,args)
        raw=dict(task=task['id'],project=research.project_id(paths[0]),profile=profile,seat='coordinator-1',conditions='Local test fixture only')
        preview=call('procedure-preview',raw)
        self.assertEqual(preview['preview']['state'],'unevaluated')
        with self.assertRaises(ValueError):call('procedure-register',dict(spec=raw,approval='0'*64))
        registered=call('procedure-register',dict(spec=raw,approval=preview['id']))
        self.assertEqual(registered['id'],preview['id'])
        review=call('procedure-review',dict(id=registered['id'],decision='retain-for-manual-review',reason='Needs unseen instruction-executing trial'))
        saved=call('procedure-review',dict(id=registered['id'],decision='retain-for-manual-review',reason='Needs unseen instruction-executing trial',approval=review['id']))
        self.assertEqual(saved['id'],review['id'])
        with database(paths[0],read_only=True) as db:
            self.assertIsNone(configurations.default(db))
