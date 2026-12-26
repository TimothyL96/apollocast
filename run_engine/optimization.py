"""G10: bounded, inspectable advice over the existing Research Lab registry.

No operation in this module dispatches work, modifies a plan, grants authority,
or changes the profile default. Exact-policy matching is intentionally narrow:
unknown applicability must fall back rather than extrapolate across routes.
"""
import json
import math
import platform
import sys
from collections import defaultdict
from random import Random

from team_builder import configurations
from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import journal, research as r, research_metrics as metrics, research_procedures, tasks

VERSION = 1
KINDS = ('strategy-policy', 'policy-evaluation', 'policy-transition', 'search-comparison', 'procedure-candidate', 'procedure-review')
ACTIONS = {'recommend', 'policy-fit', 'policy-evaluate', 'policy-status', 'policy-promote', 'policy-rollback',
           'strategy-search', 'strategy-comparison', 'policy-replay', 'information-value', 'procedure-preview', 'procedure-register', 'procedure-review'} | research_procedures.ACTIONS
ACTIVE = 'research_active_policy'
MAX_EXPERIMENTS = 8
MAX_CANDIDATES = 8
METADATA = ('domain', 'difficulty', 'horizon', 'coupling', 'risk', 'tools')


def bounded_ids(values, label, maximum):
    if not isinstance(values, list) or not 1 <= len(values) <= maximum:
        raise ValueError('Invalid ' + label)
    for key in values:
        validate(HASH, key, label)
    if len(set(values)) != len(values):
        raise ValueError('Duplicate ' + label)
    return values


def number(value, label, low=0, high=1):
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError('Invalid ' + label)
    return value


def scope(projects, definition):
    for key in definition['projects']:
        r.project_for(projects, key)


def document(root, projects, key, kind):
    with database(root, read_only=True) as db:
        value = r.body(db, key, kind)
    scope(projects, value)
    return value


def save(root, kind, value):
    with database(root) as db:
        return r.store(db, kind, value)


def task(root, projects, key):
    with database(root, read_only=True) as db:
        db.execute('BEGIN')
        item = r.body(db, key, 'task')
        r.project_for(projects, item['reference']['project'])
        source = item.get('source_version')
        if source:
            status = r.body(db, source, 'source')['status']
            if status in ('withdrawn', 'contradicted', 'superseded') or r.source_successors(db, source):
                raise ValueError('The benchmark task source is no longer eligible')
    return item


def strategy(cell):
    """Exact configuration, job policy (including task-specific inputs), route
    and resource contract. Never pool merely because variant labels match."""
    lineage = cell.get('configuration_lineage')
    if not lineage:
        return None
    return digest(dict(version=VERSION, lineage=lineage, route=cell['route'],
                       job_policy=cell['job_spec_sha256'], runtime=cell['runtime'],
                       contract={k: v for k, v in cell['work_contract'].items() if k != 'goal_sha256'}))


def environment():
    return dict(system=platform.system(), python=list(sys.version_info[:3]))


def features(metadata, cell, env):
    return digest(dict(metadata={k: metadata[k] for k in METADATA},
                       strategy=strategy(cell), evaluator=cell['evaluator'], evaluator_pin=cell['evaluator_pin'], environment=env))


def active_profile(projects, cell):
    lineage = cell.get('configuration_lineage')
    if not lineage:
        raise ValueError('An exact saved profile version is required')
    with database(r.project_for(projects, cell['project']), read_only=True) as db:
        configurations.selectable(db, lineage['profile'])


def parameters(root, args):
    preference = r.choice(args.get('preference', 'ordered'), ('ordered', 'economical'), 'strategy preference')
    cap = r.integer(args['max_activations'], 'strategy activation cap', 1, r.contracts.MAX_ACTIVATIONS)
    with database(root, read_only=True) as db:
        default = configurations.default(db)
    return dict(preference=preference, max_activations=cap, default_profile=default)


def portfolio(root, projects, task_id, references, params):
    target = task(root, projects, task_id)
    if not isinstance(references, list) or not 1 <= len(references) <= MAX_CANDIDATES:
        raise ValueError('Choose one to eight exact approved strategy plans')
    for ref in references:
        r.fields(ref, ('project', 'run', 'evaluator'), ('route',), 'strategy plan reference')
        r.project_for(projects, ref['project'])
        validate(HASH, ref['run'], 'strategy run')
    if len({(x['project'], x['run']) for x in references}) != len(references):
        raise ValueError('Duplicate strategy plan')
    result = []
    for i, ref in enumerate(references):
        entry = dict(reference=ref, order=i, eligible=False)
        try:
            if ref.get('route', 'local-catalog') != 'local-catalog':
                raise ValueError('No qualified new native or retained execution route')
            cell = r.pin(projects, ref, current=True)
            if r.task_signature(cell) != target['signature']:
                raise ValueError('Source, goal or protected evaluator differs from benchmark')
            active_profile(projects, cell)
            path = r.project_for(projects, cell['project'])
            workspace = journal.location(path)
            with journal.connection(workspace) as db:
                db.execute('BEGIN')
                row = journal.get_run(db, path, workspace, cell['run'])
                plan = json.loads(row['plan'])
                stale = tasks.dispatch_problem(db, cell['run'], plan)
                if stale:
                    raise ValueError(stale)
                if (row['state'] != 'approved' or journal.revision(db, cell['run']) != cell['initial_approval']
                        or r.contracts.counts(db, cell['run']) or journal.superseded_by(db, cell['run'])
                        or row['owner'] is not None or journal.dispatch_intent(db, cell['run'], row['state'], cell['initial_approval'])):
                    raise ValueError('Strategy plan must be fresh and exactly approved')
            readiness = r.planner.readiness(plan, path)
            if not all(report['ready'] for report in readiness.values()):
                raise ValueError('A frozen local job is not currently ready')
            entry.update(profile=cell['configuration_lineage']['profile'], strategy=strategy(cell),
                         feature=features(target, cell, environment()), activation_cap=cell['work_contract']['max_activations'],
                         initial_approval=cell['initial_approval'])
            if entry['activation_cap'] > params['max_activations']:
                raise ValueError('Frozen allowance exceeds requested cap')
            entry['eligible'] = True
        except (OSError, ValueError) as exc:
            entry['reason'] = str(exc)
        result.append(entry)
    return result


def record_evidence(root, projects, key):
    data = r.inspect(root, projects, key)
    # Bind dispatch, current source status, and observation rows, not just the
    # result's convenient row digest. All remain inspectable in Research Lab.
    pin = digest(dict(record=data['record_sha256'], launches=data['launches'],
                      requested=data['execution_requested'], source_status=data['source_status']))
    return data, pin


def dataset(root, projects, ids, split, *, smallest_effect=None):
    records, rows, task_ids, project_ids, run_ids, used_projects = [], [], set(), set(), set(), set()
    for key in bounded_ids(ids, 'experiment versions', MAX_EXPERIMENTS):
        data, evidence = record_evidence(root, projects, key)
        manifest = data['manifest']
        if (manifest['split'] != split or manifest['execution_mode'] != 'approved-local-check'
                or 'screening' in manifest or (split == 'held-out' and manifest['tier'] != 'held-out')):
            raise ValueError('Use complete local-check experiments from the requested independent split, not screens or retained comparisons')
        if smallest_effect is not None and manifest['design']['smallest_effect'] != smallest_effect:
            raise ValueError('Held-out design must pin the policy evaluation effect threshold')
        if any(s['superseded'] or s['status'] not in ('checked', 'reproduced') for s in data['source_status']):
            raise ValueError('An attributed source is no longer eligible')
        # A second registry alias for the same task must not inflate sample N.
        tasks = {cell['task']: digest(r.task_signature(cell)) for cell in manifest['cells']}
        if set(tasks.values()) & task_ids:
            raise ValueError('Task clusters cannot be reused across selected experiments')
        task_ids.update(tasks.values())
        order = {v['id']: i for i, v in enumerate(manifest['design']['variants'])}
        dispatched = {receipt['ordinal'] for receipt in data['launches'] if receipt['status'] == 'scheduler-returned'}
        for i, (cell, row) in enumerate(zip(manifest['cells'], data['rows'])):
            # Include every row; duplicate executions or projects are not new observations.
            physical = tuple(cell['project_identity'])
            if physical in used_projects or cell['run'] in run_ids:
                raise ValueError('Experiment evidence reuses a run or independent project')
            used_projects.add(physical); run_ids.add(cell['run']); project_ids.add(cell['project'])
            profile = cell.get('configuration_lineage')
            if profile:
                active_profile(projects, cell)
            criteria = row['mechanism_criteria']
            verified = (data['execution_requested'] and i in dispatched and row.get('dispatch_evidence')=='verified-initial-dispatch' and row['coverage'] == 'complete' and row['outstanding'] == 0
                        and row['state'] in ('completed', 'failed') and bool(row['evaluator_receipt'])
                        and criteria['journal-claim-bound'] == 'pass' and criteria['verified-local-evaluator'] == 'pass')
            rows.append(dict(task=tasks[cell['task']], task_version=cell['task'], repeat=cell['repeat'], variant=cell['variant'],
                             order=order[cell['variant']], strategy=strategy(cell), feature=features(manifest['task_metadata'][cell['task']], cell, manifest['environment']),
                             profile=profile['profile'] if profile else None, activation_cap=cell['work_contract']['max_activations'],
                             outcome=metrics.binary(row) if verified else None,
                             claims=metrics.resource_value(row, 'claims') if verified else None,
                             admission_ms=metrics.resource_value(row, 'admission_ms') if verified else None,
                             experiment=key, run=cell['run']))
        records.append(dict(id=key, evidence=evidence))
    return dict(records=records, rows=rows, tasks=sorted(task_ids), projects=sorted(project_ids),
                project_identities=[list(x) for x in sorted(used_projects)])


def interval(mean, n, width=1):
    # Conservative bound conditional on independent task clusters, not on repeats.
    radius = width * math.sqrt(math.log(40) / (2 * n))
    lo = 0 if width == 1 else -1
    return [max(lo, mean-radius), min(1, mean+radius)]


def estimates(rows, minimum):
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row['strategy'] is not None:
            groups[row['feature']][row['task']].append(row)
    results = {}
    for key, clusters in sorted(groups.items()):
        all_rows = [row for group in clusters.values() for row in group]
        complete = [group for group in clusters.values() if all(x['outcome'] is not None for x in group)]
        n = len(complete)
        means = [metrics.average([x['outcome'] for x in group]) for group in complete]
        mean = metrics.average(means)
        resources = {}
        for resource in ('claims', 'admission_ms'):
            known = [group for group in complete if all(x[resource] is not None for x in group)]
            resources[resource] = dict(known_tasks=len(known), mean=metrics.average([
                metrics.average([x[resource] for x in group]) for group in known]))
        results[key] = dict(tasks=len(clusters), complete_tasks=n, planned=len(all_rows),
                            known=sum(x['outcome'] is not None for x in all_rows), observed=mean,
                            probability=(sum(means)+1)/(n+2) if n else None,
                            interval95=interval(mean, n) if n else None, resources=resources,
                            eligible=n >= minimum and n == len(clusters) and resources['claims']['known_tasks'] == n)
    return results


def rank(candidates, params, fitted=None, override=None):
    eligible = [dict(c) for c in candidates if c.get('eligible', True)]
    for c in eligible:
        c['estimate'] = fitted.get(c['feature']) if fitted is not None else None
    if params['preference'] == 'economical':
        eligible.sort(key=lambda c: (c['activation_cap'], c['order']))
    else:
        eligible.sort(key=lambda c: c['order'])
    reason = 'static-preference' if eligible else 'none-eligible'
    if fitted is not None and eligible:
        if all(c['estimate'] and c['estimate']['eligible'] for c in eligible):
            eligible.sort(key=lambda c: (-c['estimate']['probability'],
                                         c['estimate']['resources']['claims']['mean'] if params['preference'] == 'economical' else 0,
                                         c['order']))
            reason = 'experimental-smoothed-task-cluster-ranking'
        else:
            reason = 'static-fallback-insufficient-matched-evidence'
    if params['default_profile'] and any(c['profile'] == params['default_profile'] for c in eligible):
        eligible.sort(key=lambda c: c['profile'] != params['default_profile'])
        reason = 'explicit-user-default'
    if override is not None:
        validate(HASH, override, 'strategy override run')
        if not any(c['reference']['run'] == override for c in eligible):
            raise ValueError('Override is not eligible')
        eligible.sort(key=lambda c: c['reference']['run'] != override)
        reason = 'explicit-user-override'
    return eligible, reason


def fit(root, projects, args):
    r.fields(args, ('experiments', 'max_activations'), ('preference', 'minimum_tasks', 'smallest_effect'))
    params = parameters(root, args)
    minimum = r.integer(args.get('minimum_tasks', 5), 'minimum independent tasks', 3, 64)
    data = dataset(root, projects, args['experiments'], 'development')
    return dict(algorithm='laplace-smoothed-equal-task-clusters-v1', parameters=params, minimum_tasks=minimum,
                records=data['records'], projects=data['projects'], tasks=data['tasks'],
                project_identities=data['project_identities'],
                smallest_effect=number(args.get('smallest_effect', .1), 'smallest effect', .01, 1),
                estimates=estimates(data['rows'], minimum),
                authority='experimental-only; exact local-check advice; no execution or default change')


def checked_policy(root, projects, key):
    policy = document(root, projects, key, 'strategy-policy')
    current = dataset(root, projects, [item['id'] for item in policy['records']], 'development')
    if current['records'] != policy['records'] or estimates(current['rows'], policy['minimum_tasks']) != policy['estimates']:
        raise ValueError('Training evidence changed; refit and review')
    return policy


def assess(rows, policy, smallest_effect):
    """Replay decisions on complete held-out blocks, using only fitted data.
    Deliberately conservative: no cherry-picking, no hidden missing-data benefit.
    """
    blocks = defaultdict(list)
    for row in rows:
        blocks[(row['task'], row['repeat'])].append(row)
    paired, claim_deltas, errors = defaultdict(list), defaultdict(list), defaultdict(list)
    decisions, missing, fallback, regressions = [], 0, 0, 0
    for (task_id, repeat), block in sorted(blocks.items()):
        pool = [x for x in block if x['strategy'] and x['activation_cap'] <= policy['parameters']['max_activations']]
        static, _ = rank(pool, policy['parameters'])
        learned, reason = rank(pool, policy['parameters'], policy['estimates'])
        if (not static or not learned or len(pool) < 2 or len({x['strategy'] for x in pool}) != len(block)
                or any(x['outcome'] is None or x['claims'] is None for x in block)):
            missing += 1
            continue
        a, b = static[0], learned[0]
        if reason != 'experimental-smoothed-task-cluster-ranking':
            fallback += 1
        delta = b['outcome'] - a['outcome']
        paired[task_id].append(delta)
        claim_deltas[task_id].append(b['claims'] - a['claims'])
        regressions += int(delta < 0 or b['claims'] > a['claims'])
        for x in learned:
            if x['estimate'] and x['estimate']['eligible']:
                errors[task_id].append((x['estimate']['probability']-x['outcome'])**2)
        decisions.append(dict(task=task_id, repeat=repeat, static=a['run'], learned=b['run'], reason=reason,
                              effect=delta, claims_delta=b['claims']-a['claims']))
    n = len(paired)
    effect = metrics.average([metrics.average(v) for v in paired.values()])
    bounds = interval(effect, n, width=2) if n else None
    brier = metrics.average([metrics.average(v) for v in errors.values()])
    known = n >= policy['minimum_tasks'] and not missing and not fallback and brier is not None
    state = ('insufficient-evidence' if not known else 'regression' if regressions else
             'eligible-for-reviewed-promotion' if bounds[0] >= smallest_effect else 'insufficient-effect')
    return dict(state=state, tasks=n, planned_blocks=len(blocks), complete_blocks=len(decisions), missing_blocks=missing,
                fallback_blocks=fallback, regressions=regressions, effect=effect, interval95=bounds,
                mean_claim_delta=metrics.average([metrics.average(v) for v in claim_deltas.values()]),
                brier=brier, smallest_effect=smallest_effect, decisions=decisions,
                limitations='Independent task clusters assumed; retained local policy replay, not a randomized policy deployment or native result')


def replay_comparators(rows, policy, decisions):
    """Replay verified choices against every distinct strategy in the same task and repeat."""
    blocks = defaultdict(list)
    for row in rows:
        blocks[(row['task'], row['repeat'])].append(row)
    selected = {(d['task'], d['repeat']): d for d in decisions}
    records, omitted = [], []
    outcomes, work = defaultdict(list), defaultdict(list)
    errors = {k: defaultdict(list) for k in ('claims', 'admission_ms')}
    for key, block in sorted(blocks.items()):
        task_id, repeat = key
        choice = selected.get(key)
        if (choice is None or len({r['strategy'] for r in block}) != len(block)
                or any(r['outcome'] is None or r['claims'] is None for r in block)):
            omitted.append(dict(task=task_id, repeat=repeat))
            continue
        lookup = {r['run']: r for r in block}
        chosen = lookup[choice['learned']]
        static = lookup[choice['static']]
        # Direct expectation avoids a second optimizer and a lucky seed.
        expected = metrics.average([r['outcome'] for r in block])
        expected_claims = metrics.average([r['claims'] for r in block])
        outcomes[task_id].append(chosen['outcome'] - expected)
        work[task_id].append(chosen['claims'] - expected_claims)
        forecast = policy['estimates'].get(chosen['feature'])
        if forecast and forecast['eligible']:
            for name in errors:
                estimate = forecast['resources'][name]
                if (estimate['known_tasks'] == forecast['complete_tasks'] and
                        estimate['mean'] is not None and chosen[name] is not None):
                    errors[name][task_id].append(abs(estimate['mean'] - chosen[name]))
        records.append(dict(task=task_id, repeat=repeat, chosen=chosen['run'], reason=choice['reason'],
                            choices=len(block), static=static['run'], chosen_pass=chosen['outcome'],
                            static_pass=static['outcome'], random_pass=expected, random_claims=expected_claims,
                            chosen_claims=chosen['claims'], static_claims=static['claims']))
    def mean(groups):
        return metrics.average([metrics.average(values) for values in groups.values()])
    effect = mean(outcomes)
    return dict(tasks=len(outcomes), planned_blocks=len(blocks), compared_blocks=len(records),
                missing_blocks=omitted, choices=records, effect_vs_uniform=effect, claims_vs_uniform=mean(work),
                interval95=interval(effect, len(outcomes), width=2) if outcomes else None,
                forecast={key: dict(task_clusters=len(group), observed_blocks=sum(map(len, group.values())),
                                    mean_absolute_error=mean(group)) for key, group in errors.items()},
                scope='Retrospective local checks, one uniform draw over distinct eligible strategies per block. '
                      'Task clusters receive equal weight. Missing or duplicate strategies cannot support a comparison.',
                authority='Descriptive only. No change to promotion, defaults or execution.')


def evaluation_inputs(root, projects, policy_id, experiments, smallest_effect):
    policy = checked_policy(root, projects, policy_id)
    if number(smallest_effect, 'smallest effect', .01, 1) != policy['smallest_effect']:
        raise ValueError('Evaluation threshold differs from fitted policy')
    data = dataset(root, projects, experiments, 'held-out', smallest_effect=smallest_effect)
    if (set(data['tasks']) & set(policy['tasks']) or set(data['projects']) & set(policy['projects']) or
            {tuple(x) for x in data['project_identities']} & {tuple(x) for x in policy['project_identities']}):
        raise ValueError('Held-out observations must not reuse training tasks or projects')
    return policy, data


def evaluate(root, projects, policy_id, experiments, smallest_effect, *, replay=None):
    policy, data = evaluation_inputs(root, projects, policy_id, experiments, smallest_effect)
    if replay is not None:
        replay.update(policy=policy, rows=data['rows'])
    return dict(policy=policy_id, records=data['records'], projects=sorted(set(data['projects']) | set(policy['projects'])),
                analysis=assess(data['rows'], policy, smallest_effect))


def current_evaluation(root, projects, key, *, replay=None):
    value = document(root, projects, key, 'policy-evaluation')
    actual = evaluate(root, projects, value['policy'], [x['id'] for x in value['records']],
                      value['analysis']['smallest_effect'], replay=replay)
    if actual != value:
        raise ValueError('Held-out evidence changed; re-evaluate')
    return value


def checked_evaluation(root, projects, key):
    value = current_evaluation(root, projects, key)
    if value['analysis']['state'] != 'eligible-for-reviewed-promotion':
        raise ValueError('Held-out policy has not passed promotion gates')
    return value


def active(db):
    row = db.execute('SELECT id FROM '+ACTIVE+' WHERE singleton=1').fetchone() if configurations.exists(db, ACTIVE) else None
    return row[0] if row else None


def status(root, projects):
    with database(root, read_only=True) as db:
        key = active(db)
    if key is None:
        return dict(active=None, policy=None, state='static')
    try:
        transition = document(root, projects, key, 'policy-transition')
        if transition['evaluation'] is None:
            return dict(active=key, policy=None, state='static')
        result = checked_evaluation(root, projects, transition['evaluation'])
        return dict(active=key, policy=result['policy'], state='reviewed-local-policy')
    except (OSError, ValueError) as exc:
        return dict(active=key, policy=None, state='static-fallback-stale-or-unavailable-evidence', reason=str(exc))


def transition(root, projects, args, rollback=False):
    r.fields(args, () if rollback else ('evaluation',), ('approval',))
    with database(root, read_only=True) as db:
        previous = active(db)
    # Rollback is always permitted to static advice; it never changes defaults.
    if rollback:
        if previous is None:
            raise ValueError('No promoted recommendation to roll back')
        prior = document(root, projects, previous, 'policy-transition')
        target = prior['rollback_to']
        restored = document(root, projects, target, 'policy-transition') if target else None
        evaluation = restored['evaluation'] if restored else None
        rollback_to = restored['rollback_to'] if restored else None
        if evaluation is not None:
            try:
                checked_evaluation(root, projects, evaluation)
            except (OSError, ValueError):
                evaluation = None
        project_ids = prior['projects']
    else:
        evaluation = args['evaluation']
        project_ids = checked_evaluation(root, projects, evaluation)['projects']
        rollback_to = previous
    value = dict(previous=previous, rollback_to=rollback_to, evaluation=evaluation, projects=project_ids,
                 action='rollback' if rollback else 'promote', authority='recommendation-only; no profile default change')
    key = digest(dict(version=r.VERSION, kind='policy-transition', definition=value))
    if 'approval' not in args:
        return dict(id=key, preview=value, saved=False)
    if args['approval'] != key:
        raise ValueError('Policy transition changed; review the exact preview')
    with database(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if active(db) != previous:
            raise ValueError('Active policy changed; review again')
        record = r.store(db, 'policy-transition', value)
        db.execute('CREATE TABLE IF NOT EXISTS '+ACTIVE+' (singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO '+ACTIVE+' VALUES (1,?)', (record['id'],))
    return dict(id=key, saved=True, state=status(root, projects))


def recommend(root, projects, args):
    r.fields(args, ('task', 'candidates', 'max_activations'), ('preference', 'policy', 'override'))
    params = parameters(root, args)
    policy_id = args.get('policy')
    state = 'static'
    fitted = None
    if policy_id == 'promoted':
        current = status(root, projects)
        policy_id, state = current['policy'], current['state']
    if policy_id is not None:
        try:
            policy = checked_policy(root, projects, policy_id)
            if policy['parameters'] == params:
                fitted = policy['estimates']; state = 'experimental' if args.get('policy') != 'promoted' else state
            else:
                state = 'static-fallback-parameter-change'
        except (OSError, ValueError):
            state = 'static-fallback-stale-or-unavailable-evidence'
    candidates = portfolio(root, projects, args['task'], args['candidates'], params)
    ranked, reason = rank(candidates, params, fitted, args.get('override'))
    return dict(selected=ranked[0] if ranked else None, ranked=ranked, blocked=[x for x in candidates if not x['eligible']],
                reason=reason, policy_state=state, policy=policy_id, parameters=params,
                authority='advice only; ordinary preview/approval/Start still required')


def search(root, projects, args, *, snapshot=None):
    r.fields(args, ('recommendation', 'budget', 'trials'), ('method', 'seed'))
    result = snapshot if snapshot is not None else recommend(root, projects, args['recommendation'])
    cap = r.integer(args['budget'], 'search activation allowance', 1, MAX_CANDIDATES*r.contracts.MAX_ACTIVATIONS)
    maximum = r.integer(args['trials'], 'search trial count', 1, MAX_CANDIDATES)
    method = r.choice(args.get('method', 'focused'), ('focused', 'static', 'random'), 'search policy')
    seed = r.integer(args.get('seed', 0), 'search seed', 0, 2**32-1)
    # Distinct strategies, not duplicate plans or names. Keep a diverse first
    # pass over profiles; all candidates remain available for explicit choice.
    candidates = list(result['ranked'])
    if method == 'static':
        by_strategy = {c['reference']['run']: c for c in candidates}
        static, _ = rank(candidates, result['parameters'], override=args['recommendation'].get('override'))
        candidates = [by_strategy[c['reference']['run']] for c in static]
    if method == 'random':
        Random(seed).shuffle(candidates)
    seen, unique = set(), []
    for c in candidates:
        if c['strategy'] not in seen:
            unique.append(c)
            seen.add(c['strategy'])
    if method == 'focused':
        profiles, first, rest = set(), [], []
        for c in unique:
            (rest if c['profile'] in profiles else first).append(c)
            profiles.add(c['profile'])
        unique = first + rest
    selected, remaining = [], cap
    for c in unique:
        if len(selected) < maximum and c['activation_cap'] <= remaining:
            selected.append(c)
            remaining -= c['activation_cap']
    known = [c for c in unique if c['estimate'] and c['estimate']['eligible']]
    def dominates(a, b):
        p, q = a['estimate'], b['estimate']
        x, y = p['probability'], q['probability']
        m, n = p['resources']['claims']['mean'], q['resources']['claims']['mean']
        return x >= y and m <= n and (x > y or m < n)
    pareto = [c['strategy'] for c in known if not any(dominates(other, c) for other in known)] if unique and len(known) == len(unique) else None
    return dict(method=method, seed=seed, selected=selected, remaining_activations=remaining,
                reserved_activations=cap-remaining, unselected=[c for c in unique if c not in selected],
                blocked=result['blocked'], pareto=pareto, policy_state=result['policy_state'],
                authority='proposed allocation only; use exact Research Lab registration and separate Start; no automatic elimination')


def compare_search(root, projects, args):
    """Freeze one eligibility snapshot. Never charge the same candidate three times."""
    r.fields(args, ('title', 'recommendation', 'budget', 'trials', 'seed'), ('approval',))
    config = {k: args[k] for k in ('recommendation', 'budget', 'trials', 'seed')}
    proposal = config['recommendation']
    snapshot = recommend(root, projects, proposal)
    target = task(root, projects, proposal['task'])
    if target['split'] != 'development':
        raise ValueError('Use a development task for configuration search')
    if not snapshot['ranked']:
        raise ValueError('No fresh approved eligible strategy to compare')
    selections = {}
    for method in ('focused', 'static', 'random'):
        allocation = search(root, projects, dict(config, method=method), snapshot=snapshot)
        selections[method] = dict(runs=[c['reference']['run'] for c in allocation['selected']],
                                  reserved=allocation['reserved_activations'],
                                  remaining=allocation['remaining_activations'])
    value = dict(title=r.text(args['title'], 'comparison title', 160), config=config, methods=selections,
                 policy=snapshot['policy'], policy_state=snapshot['policy_state'],
                 candidates=[{k: c[k] for k in ('reference', 'initial_approval', 'strategy', 'feature',
                              'profile', 'activation_cap', 'estimate')} for c in snapshot['ranked']],
                 excluded=[dict(reference=c['reference'], reason=c['reason']) for c in snapshot['blocked']],
                 pareto=allocation['pareto'],
                 projects=sorted({x['project'] for x in proposal['candidates']} | {target['reference']['project']}),
                 authority='Allocation comparison only. Separate experiment approval required. No outcome inferred.')
    key = digest(dict(version=r.VERSION, kind='search-comparison', definition=value))
    if 'approval' not in args:
        return dict(id=key, preview=value, saved=False)
    if args['approval'] != key:
        raise ValueError('Search allocation changed. Review the current comparison.')
    return save(root, 'search-comparison', value)


def inspect_action(projects, target, reference, kind):
    """Read existing authorized evidence or propose a human escalation. No model or tool call."""
    from . import tasks
    cell = r.pin(projects, reference, current=False)
    if r.task_signature(cell) != target['signature']:
        raise ValueError('The action targets a different task or evaluator')
    path = r.project_for(projects, cell['project'])
    if cell['route'] != 'local-catalog':
        raise ValueError('Only approved local observations can inform discretionary actions')
    if kind == 'query':
        evidence = r.trials.observation(path, dict(cell, repeat=1, variant='observed'), extended=True)
        receipt = evidence['evaluator_receipt']
        return dict(eligible=bool(receipt), activation_cap=0, receipt=receipt, revision=evidence['run_revision'],
                    reason='Inspect the retained evaluator receipt' if receipt else 'No valid receipt to inspect')
    workspace = journal.location(path)
    with journal.connection(workspace) as db:
        db.execute('BEGIN')
        run = cell['run']
        record = journal.get_run(db, path, workspace, run)
        result = dict(activation_cap=0, revision=journal.revision(db, run), state=record['state'],
                      eligible=False, reason='No current blocker for human review')
        if kind == 'escalate':
            link = tasks.linked(db, run)
            if link:
                owner = tasks.read(db, link['project'], link['task'])
                if owner['active_run'] == run and (owner['state'] != 'active' or
                        record['state'] in ('paused', 'interrupted', 'failed') or tasks.dispatch_problem(db, run)):
                    result.update(eligible=True, reason='Open the current blocker for human review')
        return result


def information_value(root, projects, args):
    r.fields(args, ('task', 'actions', 'remaining_activations', 'protected_reserve', 'hard_requirement', 'claim_penalty'))
    remaining = r.integer(args['remaining_activations'], 'remaining activations', 0, r.contracts.MAX_ACTIVATIONS)
    reserve = r.integer(args['protected_reserve'], 'protected reserve', 0, remaining)
    if type(args['hard_requirement']) is not bool:
        raise ValueError('Hard requirement must be explicit')
    penalty = number(args['claim_penalty'], 'activation penalty')
    if not isinstance(args['actions'], list) or not 1 <= len(args['actions']) <= MAX_CANDIDATES:
        raise ValueError('Choose one to eight discretionary action proposals')
    target = task(root, projects, args['task'])
    if target['split'] != 'development':
        raise ValueError('Use development tasks for discretionary decisions')
    rows, seen = [], set()
    for action in args['actions']:
        r.fields(action, ('id', 'kind', 'benefit'), ('reference', 'prior'))
        r.validate(r.KEY, action['id'], 'action ID')
        if action['id'] in seen:
            raise ValueError('Duplicate action ID')
        seen.add(action['id'])
        kind = r.choice(action['kind'], ('targeted-test', 'query', 'restart', 'replicate', 'escalate', 'stop'), 'information action')
        benefit = action['benefit']
        if benefit is not None:
            if not isinstance(benefit, list) or len(benefit) != 2:
                raise ValueError('Benefit must be a declared interval or null')
            low, high = [number(x, 'declared decision benefit') for x in benefit]
            if low > high:
                raise ValueError('Reversed benefit interval')
        row = dict(id=action['id'], kind=kind, declared_benefit=benefit, eligible=False, score=None)
        if 'prior' in action and kind not in ('replicate', 'restart'):
            raise ValueError('A prior run applies only to a replication or restart')
        if 'reference' in action and kind == 'stop':
            raise ValueError('A stop proposal has no plan reference')
        if kind == 'targeted-test' or kind in ('replicate', 'restart') and 'reference' in action:
            if 'reference' not in action:
                raise ValueError('Targeted test needs an approved local plan reference')
            params = dict(max_activations=max(1, remaining-reserve))
            candidate = portfolio(root, projects, args['task'], [action['reference']], params)[0]
            row.update(candidate=candidate, activation_cap=candidate.get('activation_cap'))
            row['eligible'] = candidate['eligible'] and candidate['activation_cap'] <= remaining-reserve
            if not row['eligible']:
                row['reason'] = candidate.get('reason', 'Protected reserve would be consumed')
            elif kind != 'targeted-test':
                if 'prior' not in action:
                    raise ValueError('A fresh repeat needs an exact prior run')
                prior = r.pin(projects, action['prior'], current=False)
                if (prior['route'] != 'local-catalog' or prior['project'] == action['reference']['project']
                        or r.task_signature(prior) != target['signature'] or strategy(prior) != candidate['strategy']):
                    raise ValueError('Choose an independent project and a matching local strategy')
                evidence = r.trials.observation(r.project_for(projects, prior['project']),
                                                dict(prior, repeat=1, variant='prior'), extended=True)
                if not evidence['evaluator_receipt'] or evidence['outstanding'] or evidence['coverage'] != 'complete':
                    row.update(eligible=False, reason='Prior receipt or settlement is incomplete')
                elif kind == 'restart' and evidence['task_outcome'] != 'fail':
                    row.update(eligible=False, reason='A fresh restart needs a failed task result')
                else:
                    row.update(prior_receipt=evidence['evaluator_receipt'], reason='Fresh independent local repeat')
        elif kind in ('query', 'escalate') and 'reference' in action:
            row.update(inspect_action(projects, target, action['reference'], kind))
        elif kind == 'stop':
            row.update(eligible=not args['hard_requirement'], activation_cap=0,
                       reason='Advisory abstention only; cannot terminate required work')
        else:
            row['reason'] = 'Needs a fresh approved reference or retained evidence'
        if args['hard_requirement']:
            row.update(eligible=False, reason='Resolve the hard requirement using ordinary protected controls first')
        if row['eligible'] and benefit is not None:
            row['score'] = benefit[0] - penalty*row['activation_cap']
        rows.append(row)
    ranked = sorted((x for x in rows if x['eligible'] and x['score'] is not None and x['score'] > 0), key=lambda x: (-x['score'], x['id']))
    return dict(selected=ranked[0]['id'] if ranked else None, actions=rows,
                state='experimental-declared-utility' if ranked else 'abstain-manual-or-rule-fallback',
                discretionary_activations=remaining-reserve,
                authority='operator-declared benefit and reserve; not measured information gain, admission, or permission to stop')


def procedure_preview(root, projects, args):
    if "lesson" in args:
        r.fields(args, ('task', 'project', 'conditions', 'lesson', 'roles', 'sources', 'counterexamples'), ('prior',))
        target = task(root, projects, args['task'])
        if target['split'] != 'development':
            raise ValueError('Procedure learning requires development evidence')
        return research_procedures.preview(root, projects, args, target, {key:target[key] for key in METADATA})
    r.fields(args, ('task', 'project', 'profile', 'seat', 'conditions'), ('prior',))
    target = task(root, projects, args['task'])
    if target['split'] != 'development':
        raise ValueError('Procedure extraction requires development scope, not held-out tasks')
    path = r.project_for(projects, args['project'])
    r.text(args['conditions'], 'procedure applicability', 2000)
    with database(path, read_only=True) as db:
        configurations.selectable(db, args['profile'])
        profile = configurations.body(db, args['profile'], 'profile')
        team = configurations.body(db, profile['team'], 'team')
        member = next((x for x in team['nodes'] if x['id'] == args['seat']), None)
        if member is None:
            raise ValueError('Procedure source seat does not exist')
        agent = configurations.body(db, member['agent'], 'agent')
        role = configurations.body(db, agent['role'], 'role')
        if not role['instructions'].strip():
            raise ValueError('No reusable source procedure instructions')
    value = dict(task=args['task'], project=args['project'], profile=args['profile'], seat=args['seat'], role=agent['role'],
                 conditions=args['conditions'], metadata={k:target[k] for k in METADATA},
                 projects=sorted({args['project'], target['reference']['project']}), prior=args.get('prior'),
                 state='unevaluated', origin='explicit extraction from existing scoped role instructions; not observed learning',
                 evaluation='blocked: local-check fixtures do not execute role instructions; independent qualified procedure contrasts required')
    if args.get('prior'):
        prior = document(root, projects, args['prior'], 'procedure-candidate')
        if prior['metadata'] != value['metadata']:
            raise ValueError('Prior procedure has different applicability metadata')
        value['projects'] = sorted(set(value['projects']) | set(prior['projects']))
    return dict(id=digest(dict(version=r.VERSION, kind='procedure-candidate', definition=value)),
                preview=value, instructions=role['instructions'], saved=False)


def procedure_review(root, projects, args):
    r.fields(args, ('id', 'decision', 'reason'), ('approval',))
    candidate = document(root, projects, args['id'], 'procedure-candidate')
    if candidate['origin'] == research_procedures.ORIGIN:
        return research_procedures.review(root, projects, args)
    decision = r.choice(args['decision'], ('reject', 'retire', 'retain-for-manual-review'), 'procedure decision')
    value = dict(candidate=args['id'], decision=decision, reason=r.text(args['reason'], 'review rationale'),
                 projects=candidate['projects'], authority='review only; no profile, skill, permission or global instruction change')
    key = digest(dict(version=r.VERSION, kind='procedure-review', definition=value))
    if 'approval' not in args:
        return dict(id=key, preview=value, saved=False)
    if args['approval'] != key:
        raise ValueError('Procedure review changed; review the exact preview')
    return save(root, 'procedure-review', value)


def perform(root, projects, action, args):
    if action == 'recommend':
        return recommend(root, projects, args)
    if action == 'policy-fit':
        return save(root, 'strategy-policy', fit(root, projects, args))
    if action == 'policy-evaluate':
        r.fields(args, ('policy', 'experiments', 'smallest_effect'))
        return save(root, 'policy-evaluation', evaluate(root, projects, args['policy'], args['experiments'], args['smallest_effect']))
    if action == 'policy-replay':
        r.fields(args, ('evaluation',))
        replay = {}
        checked = current_evaluation(root, projects, args['evaluation'], replay=replay)
        return dict(evaluation=args['evaluation'], original_state=checked['analysis']['state'],
                    **replay_comparators(replay['rows'], replay['policy'], checked['analysis']['decisions']))
    if action == 'policy-status':
        r.fields(args, ())
        return status(root, projects)
    if action in ('policy-promote', 'policy-rollback'):
        return transition(root, projects, args, rollback=action == 'policy-rollback')
    if action == 'strategy-comparison':
        return compare_search(root, projects, args)
    if action == 'strategy-search':
        return search(root, projects, args)
    if action == 'information-value':
        return information_value(root, projects, args)
    if action == 'procedure-preview':
        return procedure_preview(root, projects, args)
    if action == 'procedure-register':
        r.fields(args, ('spec', 'approval'))
        preview = procedure_preview(root, projects, args['spec'])
        if preview['id'] != args['approval']:
            raise ValueError('Procedure changed; review the exact preview')
        return save(root, 'procedure-candidate', preview['preview'])
    if action == 'procedure-review':
        return procedure_review(root, projects, args)
    if action in research_procedures.ACTIONS:
        return research_procedures.perform(root, projects, action, args)
    raise ValueError('Unknown optimization operation')
