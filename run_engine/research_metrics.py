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


def attributed(row):
    # Retained-only and legacy metric fixtures without a dispatch field are
    # descriptive observations. Local controlled rows must carry a binding.
    return row.get('dispatch_evidence', 'verified-initial-dispatch') == 'verified-initial-dispatch'


def resource_value(row, metric):
    # No aggregate for unsettled or partially retained executions, even if
    # individual values have been reported. Zero is distinct from unknown.
    if not attributed(row):
        return None
    if row['coverage']!='complete' or row['outstanding']!=0 or row['state'] not in ('completed','failed','blocked','satisfied','cancelled'):
        return None
    if metric=='claims':
        return row['claimed']
    if metric=='claim_duration_ms':
        return row['claim_duration_ms']
    if metric=='admission_ms':
        timing=row.get('admission_time',{})
        return timing.get('total_ms') if timing.get('coverage')=='complete' else None
    raise ValueError('Unknown resource metric')


def missing_bounds(blocks, weights):
    # Worst/best possible effect across ALL planned task clusters, retaining
    # the repeat weights within each task. No imputation in the point estimate.
    bounds=defaultdict(list)
    for (task,_repeat),block in blocks.items():
        low=high=0
        for variant,weight in weights.items():
            value=binary(block[variant])
            if value is None:
                low+=min(0,weight); high+=max(0,weight)
            else:
                low+=weight*value; high+=weight*value
        bounds[task].append((low,high))
    return [average([average([b[i] for b in values]) for values in bounds.values()]) for i in (0,1)]


def summarize(manifest, rows):
    design = manifest['design']
    variants = [v['id'] for v in design['variants']]
    baseline = variants[0]
    blocks = defaultdict(dict)
    for row in rows:
        block=blocks[(row['task'], row['repeat'])]
        if row['variant'] not in variants or row['variant'] in block:
            raise ValueError('Duplicate or unknown research observation')
        block[row['variant']]=row
    if not blocks or any(set(block)!=set(variants) for block in blocks.values()):
        raise ValueError('Analysis requires all planned variant rows, including unknowns')
    repeats=defaultdict(set)
    for task,repeat in blocks:
        repeats[task].add(repeat)
    if any(rs!=set(range(1,design['repeats']+1)) for rs in repeats.values()):
        raise ValueError('Analysis requires every planned repeat for each task')
    summary = []
    for variant in variants:
        group = [row for row in rows if row['variant'] == variant]
        joint = Counter(row['task_outcome'] + '/' + row['mechanism_outcome'] for row in group)
        known = [binary(row) for row in group if binary(row) is not None]
        by_task = defaultdict(list)
        for row in group:
            by_task[row['task']].append(binary(row))
        complete_tasks = [values for values in by_task.values() if None not in values]
        resources={metric:[value for row in group for value in [resource_value(row,metric)] if value is not None]
                   for metric in ('claims','claim_duration_ms','admission_ms')}
        claims=resources['claims']; durations=resources['claim_duration_ms']
        token_fields=defaultdict(Counter)
        for row in group:
            for field,report in row.get('resource_observation',{}).get('fields',{}).items():
                token_fields[field][report['coverage'] if attributed(row) else 'unknown']+=1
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
                            admission_ms=dict(known=len(resources['admission_ms']),mean=average(resources['admission_ms'])),
                            token_field_coverage={k:dict(v) for k,v in sorted(token_fields.items())},
                            telemetry=dict(tokens=dict(Counter(r['usage']['tokens']['coverage'] if attributed(r) else 'unknown' for r in group)),
                                           cost=dict(Counter(r['usage']['cost']['coverage'] if attributed(r) else 'unknown' for r in group))),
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
        metrics={}
        for metric in ('claims','claim_duration_ms','admission_ms'):
            differences=defaultdict(list)
            for (task,_repeat),block in sorted(blocks.items()):
                a,b=resource_value(block[baseline],metric),resource_value(block[variant],metric)
                if a is not None and b is not None:
                    differences[task].append(b-a)
            metrics[metric]=clustered(differences,design['seed'])
            metrics[metric]['missing_pairs']=len(blocks)-metrics[metric]['repeat_blocks']
        mechanism_differences = {}
        if manifest.get('measure_mechanisms'):
            for field in ('dependency_handoffs','included_input_versions','selection_events','attempts'):
                available = defaultdict(list)
                for (task,_repeat),block in sorted(blocks.items()):
                    a = block[baseline].get('mechanism_observation',{}).get(field)
                    b = block[variant].get('mechanism_observation',{}).get(field)
                    if a is not None and b is not None:
                        available[task].append(b-a)
                estimate = clustered(available,design['seed'])
                mechanism_differences[field] = dict(estimate, missing_pairs=len(blocks)-estimate['repeat_blocks'])
        contrasts.append(dict(baseline=baseline, treatment=variant, planned_pairs=len(blocks),
                              missing_pairs=len(blocks)-pairs, all_planned_effect_bounds=missing_bounds(blocks,{baseline:-1,variant:1}),
                              resource_differences=metrics, **clustered(samples, design['seed']),
                              **({'mechanism_differences':mechanism_differences} if mechanism_differences else {})))
    factorial = None
    if design['kind'] == 'factorial-2x2':
        cells = {tuple(v['levels']): v['id'] for v in design['variants']}
        weights={
            'interaction':{key:1 if levels[0]==levels[1] else -1 for levels,key in cells.items()},
            'factor_0':{key:0.5 if levels[0] else -0.5 for levels,key in cells.items()},
            'factor_1':{key:0.5 if levels[1] else -0.5 for levels,key in cells.items()}}
        effects={}
        for name,weight in weights.items():
            samples=defaultdict(list)
            for (task,_repeat),block in sorted(blocks.items()):
                values={key:binary(block[key]) for key in weight}
                if None not in values.values():
                    samples[task].append(sum(weight[k]*v for k,v in values.items()))
            estimate=clustered(samples,design['seed'])
            effects[name]=dict(**estimate,missing_blocks=len(blocks)-estimate['repeat_blocks'],all_planned_effect_bounds=missing_bounds(blocks,weight))
        factorial = dict(factors=design['factors'], planned_blocks=len(blocks),
                         **effects['interaction'],main_effects=[effects['factor_0'],effects['factor_1']])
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
    # Local admission intervals are comparable only as measured elapsed
    # scheduler time for local fixtures, not historical native time.
    timed=manifest.get('execution_mode')=='approved-local-check' and all(v['known']==v['planned']==v['admission_ms']['known'] for v in summary)
    time_pareto=[]
    if timed:
        for v in summary:
            if not any(w['observed_pass_rate']>=v['observed_pass_rate'] and w['admission_ms']['mean']<=v['admission_ms']['mean'] and
                       (w['observed_pass_rate']>v['observed_pass_rate'] or w['admission_ms']['mean']<v['admission_ms']['mean']) for w in summary):
                time_pareto.append(v['variant'])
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
                time_pareto=dict(eligible=timed,variants=time_pareto,metric='joint-pass/local-admission-ms',meaning='descriptive local scheduler elapsed time; not equal compute'),
                comparison_basis=manifest.get('comparison_basis','descriptive'),
                causal_status='observational; historical order, isolation and configuration effect not established' if manifest.get('execution_mode')=='retained-only' else 'descriptive; pinned tasks/evaluators and declared order do not establish isolated causal effects',
                matched_compute='not-established', generalization='no native or held-out superiority claim')
