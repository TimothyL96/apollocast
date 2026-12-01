"""Descriptive, task-clustered analysis of exact retained research trial rows.

No inference from unobserved values, and no assertion that a labelled factor
is the only causal difference. Standard-library, deterministic bootstrap.
"""
from collections import Counter, defaultdict
from math import comb, fsum
from random import Random


def binary(row):
    task, mechanism = row['task_outcome'], row['mechanism_outcome']
    if task not in ('pass', 'fail') or mechanism not in ('pass', 'fail'):
        return None
    return int(task == mechanism == 'pass')


def average(values):
    return fsum(values) / len(values) if values else None


def clustered(values, seed):
    """Each task is one cluster; repeats never inflate independent N."""
    means = [average(values[key]) for key in sorted(values)]
    result = dict(tasks=len(means), repeat_blocks=sum(map(len, values.values())),
                  effect=average(means), interval95=None, method='equal-task-weighted-descriptive')
    if len(means) >= 2:
        rng = Random(seed)
        samples = sorted(average([rng.choice(means) for _ in means]) for _ in range(2000))
        result.update(interval95=[samples[49], samples[1949]], method='task-cluster-percentile-bootstrap-2000')
    return result


def summarize(manifest, rows):
    design = manifest['design']
    variants = [v['id'] for v in design['variants']]
    baseline = variants[0]
    blocks = defaultdict(dict)
    for row in rows:
        blocks[(row['task'], row['repeat'])][row['variant']] = row
    summary = []
    for variant in variants:
        group = [row for row in rows if row['variant'] == variant]
        joint = Counter(row['task_outcome'] + '/' + row['mechanism_outcome'] for row in group)
        known = [binary(row) for row in group if binary(row) is not None]
        by_task = defaultdict(list)
        for row in group:
            by_task[row['task']].append(binary(row))
        complete_tasks = [values for values in by_task.values() if None not in values]
        claims = [row['claimed'] for row in group if row['coverage'] == 'complete' and
                  row['state'] in ('completed', 'failed') and row['outstanding'] == 0]
        durations = [row['claim_duration_ms'] for row in group if row['claim_duration_ms'] is not None]
        estimates=[]
        for k in range(1,design['repeats']+1):
            values=[1-(comb(len(v)-sum(v),k)/comb(len(v),k) if len(v)-sum(v)>=k else 0)
                    for v in complete_tasks if len(v)>=k]
            estimates.append(dict(k=k,task_count=len(values),estimate=average(values)))
        summary.append(dict(variant=variant, planned=len(group), known=len(known), unknown=len(group)-len(known),
                            joint=dict(sorted(joint.items())), joint_pass=sum(known),
                            observed_pass_rate=average(known), all_planned_pass_lower_bound=sum(known)/len(group),
                            all_planned_pass_upper_bound=(sum(known)+len(group)-len(known))/len(group),
                            complete_tasks=len(complete_tasks), task_count=len(by_task),
                            repeat_any_pass=sum(any(values) for values in complete_tasks),
                            repeat_all_pass=sum(all(values) for values in complete_tasks),
                            repeat_interpretation='observed-any/all plus exchangeable-repeat pass@k estimator; independence not established',
                            pass_at_k=estimates,
                            failures=dict(Counter(row['failure_class'] for row in group)),
                            false_approval=dict(Counter(row.get('false_approval','not-applicable') for row in group)),
                            claims=dict(known=len(claims), mean=average(claims)),
                            claim_duration_ms=dict(known=len(durations), mean=average(durations)),
                            telemetry=dict(tokens=dict(Counter(r['usage']['tokens']['coverage'] for r in group)),
                                           cost=dict(Counter(r['usage']['cost']['coverage'] for r in group))),
                            native_cost='reported-coverage-only' if manifest.get('execution_mode')=='retained-only' else 'not-applicable', actual_wall_time='unknown'))
    contrasts = []
    for variant in variants[1:]:
        samples = defaultdict(list)
        pairs = 0
        for (task, _repeat), block in sorted(blocks.items()):
            a, b = binary(block[baseline]), binary(block[variant])
            if a is not None and b is not None:
                samples[task].append(b-a)
                pairs += 1
        contrasts.append(dict(baseline=baseline, treatment=variant, planned_pairs=len(blocks),
                              missing_pairs=len(blocks)-pairs, **clustered(samples, design['seed'])))
    factorial = None
    if design['kind'] == 'factorial-2x2':
        cells = {tuple(v['levels']): v['id'] for v in design['variants']}
        samples = defaultdict(list)
        for (task, _repeat), block in sorted(blocks.items()):
            values = {levels: binary(block[key]) for levels, key in cells.items()}
            if None not in values.values():
                samples[task].append(values[(1,1)]-values[(1,0)]-values[(0,1)]+values[(0,0)])
        factorial = dict(factors=design['factors'], planned_blocks=len(blocks),
                         **clustered(samples, design['seed']))
    # Only complete, comparable blocks, and only observed activation claims.
    # No rank using incomplete resources or unmatched tasks.
    eligible = [v for v in summary if v['known'] == v['planned'] == v['claims']['known']]
    pareto = []
    if len(eligible) == len(summary):
        for v in eligible:
            if not any(w['observed_pass_rate'] >= v['observed_pass_rate'] and
                       w['claims']['mean'] <= v['claims']['mean'] and
                       (w['observed_pass_rate'] > v['observed_pass_rate'] or w['claims']['mean'] < v['claims']['mean'])
                       for w in eligible):
                pareto.append(v['variant'])
    selected=design.get('selected_variant',baseline)
    complete_blocks=[block for block in blocks.values() if all(binary(row) is not None for row in block.values())]
    selected_wins=sum(binary(block[selected]) for block in complete_blocks)
    oracle_wins=sum(max(binary(row) for row in block.values()) for block in complete_blocks)
    strata=[]
    for dimension in ('domain','difficulty','horizon','coupling','risk','tools'):
        values=defaultdict(list)
        for row in rows:
            label=manifest.get('task_metadata',{}).get(row['task'],{}).get(dimension,'unknown')
            values[(label,row['variant'])].append(row)
        for (label,variant),group in sorted(values.items()):
            known=[binary(row) for row in group if binary(row) is not None]
            strata.append(dict(dimension=dimension,label=label,variant=variant,planned=len(group),known=len(known),
                               tasks=len({row['task'] for row in group}),joint_pass=sum(known),observed_pass_rate=average(known)))
    return dict(primary='joint-task-and-mechanism-pass', variants=summary, contrasts=contrasts,
                factorial=factorial, strata=strata, selected_vs_oracle=dict(selected=selected,complete_blocks=len(complete_blocks),
                    planned_blocks=len(blocks),selected_pass=selected_wins,oracle_pass=oracle_wins,
                    meaning='descriptive hindsight ceiling, not a selection policy'), pareto=dict(variants=pareto, metric='joint-pass/observed-claims',
                eligible=len(eligible) == len(summary)), smallest_worthwhile_effect=design['smallest_effect'],
                causal_status='observational; historical order, isolation and configuration effect not established' if manifest.get('execution_mode')=='retained-only' else 'descriptive; controlled task/evaluator and order do not establish isolated causal effects',
                matched_compute='not-established', generalization='no native or held-out superiority claim')
