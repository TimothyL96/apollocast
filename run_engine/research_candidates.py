"""Read-only research observations of protected candidate runs.

This does not grant permission to run a native harness or a project check.
Historical execution is observational; matching an evaluator does not establish
controlled order, independence, or equal compute. All verdicts/receipts remain
owned by the ordinary review path.
"""
import json
from team_builder import configurations
from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import collective, contracts, foundation, journal, review

ROUTE = 'retained-candidate'
EVALUATOR = 'protected-candidate'


def eligible(plan):
    if ('work_contract' not in plan or not plan.get('delivery') or not plan.get('review', {}).get('delivery') or
            any(k in plan for k in ('amendment','delegation','managed_request','managed_reply','fresh_action')) or
            'managed_child_limit' in plan['work_contract'] or
            any(j.get('merge') or j.get('recheck') for j in plan['jobs'])):
        return False
    try:
        collective.evaluator_contract(plan)
        return True
    except (ValueError, KeyError, TypeError):
        return False


def pin(path, run, evaluator):
    validate(HASH, run, 'retained candidate run')
    if evaluator != EVALUATOR:
        raise ValueError('Retained candidates use the complete protected evaluator contract')
    identity=path.stat()
    workspace=journal.location(path)
    with journal.connection(workspace) as db, database(path,read_only=True) as project_db:
        db.execute('BEGIN')
        project_db.execute('BEGIN')
        plan=json.loads(journal.get_run(db,path,workspace,run)['plan'])
        contracts.require(plan)
        configurations.require_lineage(project_db,plan)
        if not eligible(plan):
            raise ValueError('Retained research needs an ordinary bounded combined-candidate plan with protected checks')
        approved=list(journal.matching_events(db,run,kind='plan-approved'))
        if len(approved)!=1:
            raise ValueError('Candidate plan approval is missing or ambiguous')
    evaluation=collective.evaluator_contract(plan)
    return dict(run=run,evaluator=evaluator,evaluator_pin=dict(protected_sha256=digest(evaluation)),
                revision=plan['commit'],initial_approval=approved[0]['id'],work_contract=plan['work_contract'],
                project_identity=[identity.st_dev,identity.st_ino],route=ROUTE,native_usage='retained-only-unqualified',
                configuration_lineage=plan.get('configuration_lineage'),
                runtime=dict(run_slots=plan['run_slots'],project_slots=plan['project_slots'],workspace_slots=plan['workspace_slots']),
                job_spec_sha256=digest(plan['jobs']))


def observation(path,item):
    run=item['run']
    evidence=foundation.read(path,run)
    workspace=journal.location(path)
    with journal.connection(workspace) as db, database(path,read_only=True) as project_db:
        db.execute('BEGIN');project_db.execute('BEGIN')
        row=journal.get_run(db,path,workspace,run)
        plan=json.loads(row['plan'])
        report=review.build_handoff(path,db,project_db,run,row,historical=True)
        handoff=report['handoff']
        required={c for criterion in collective.evaluator_contract(plan)['criteria'] for c in criterion['checks']}
        checks={}
        for (tree,check),receipt in collective.protected_observations(project_db,run,plan,report,fresh_only=True):
            checks.setdefault(check,[]).append(dict(tree=tree,**receipt))
        if evidence['through']!=(db.execute('SELECT max(cursor) FROM events WHERE run=?',(run,)).fetchone()[0] or 0):
            raise ValueError('Candidate journal changed during inspection')
    verified={key for key,values in checks.items() if len({v['disposition'] for v in values})==1}
    known_fail=any(v['disposition']=='fail' for values in checks.values() for v in values)
    conflicting=any(len({v['disposition'] for v in values})>1 for values in checks.values())
    task='unknown'
    if not report.get('superseded_by') and not conflicting:
        if known_fail:
            task='fail'
        elif required<=verified:
            task='pass'
    terminal=evidence['state'] in ('completed','failed','blocked','satisfied','cancelled') and evidence['outstanding']==0
    reserve=evidence['reservation']
    cap=(evidence.get('claim_replay')=='pass' and reserve['remaining']>=0 and
         reserve['remaining']>=reserve['protected_unstarted']+reserve.get('protected_verification',0)+reserve.get('protected_managed_children',0) and
         all(n<=item['work_contract']['max_attempts_per_job'] for n in reserve['by_job'].values()))
    required_claims=all(reserve['by_job'].get(key,0)>0 for key in item['work_contract']['required_jobs'])
    # A verified failing protected check is a task counterexample, not proof of
    # a broken harness. Missing/bad handoff evidence cannot become a mechanism pass.
    expected_failures={v['job']+': job failed' for values in checks.values() for v in values if v['disposition']=='fail'}
    expected_failures.update(c['id']+': criterion failed' for c in handoff['criteria'] if c['state']=='failed')
    unexplained=[issue for issue in handoff['issues'] if issue not in expected_failures]
    criteria=dict(claim_bound='pass' if cap else 'fail',retained_journal='pass' if evidence['coverage']=='complete' else 'unknown',
                  required_claims='pass' if required_claims else 'unknown',protected_evaluator='fail' if conflicting else 'pass' if required<=verified else 'unknown',
                  handoff_integrity='unknown' if unexplained or report.get('superseded_by') else 'pass' if terminal else 'unknown')
    mechanism='fail' if 'fail' in criteria.values() else 'pass' if terminal and all(v=='pass' for v in criteria.values()) else 'unknown'
    durations=[a['elapsed_ms'] for a in evidence['attempts']]
    candidate=handoff.get('delivery')
    verdict=report.get('verdict')
    return dict(repeat=item['repeat'],variant=item['variant'],run=run,state=evidence['state'],task_outcome=task,
                mechanism_outcome=mechanism,mechanism_criteria=criteria,evaluator_receipt=None,
                checkpoint=evidence['checkpoint'],issue='unverified-or-incomplete-handoff' if unexplained else None,
                claimed=evidence['claimed'],outstanding=evidence['outstanding'],usage=evidence['usage'],coverage=evidence['coverage'],
                admission_time=evidence['admission_time'],resource_observation=evidence['resource_observation'],
                through=evidence['through'],run_revision=evidence['revision'],participation=evidence['participation'],reservation=reserve,
                claim_duration_ms=sum(durations) if terminal and evidence['coverage']=='complete' and all(d is not None for d in durations) else None,
                claim_duration_basis='sum-of-claim-durations-not-wall-time',
                attempt_refs=[dict(id=a['id'],state=a['state'],last_event=a['last_event']) for a in evidence['attempts']],
                failure_class='task-failed' if task=='fail' else 'mechanism-failed' if mechanism=='fail' else 'incomplete-or-unknown' if task=='unknown' or mechanism=='unknown' else 'none',
                protected_checks=[dict(check=k,observations=values) for k,values in sorted(checks.items())],
                required_check_count=len(required),handoff=report['handoff_id'],candidate_tree=candidate['target'] if candidate else None,
                human_verdict=verdict['verdict'] if verdict else None,
                false_approval='observed' if verdict and verdict['verdict']=='approved' and task=='fail' else 'not-observed' if verdict and verdict['verdict']=='approved' and task=='pass' else 'unknown')
