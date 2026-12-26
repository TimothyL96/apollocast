"""G09 local research registry, controlled manifests and retained comparisons.

Uses the existing project database, approved plans, scheduler and receipts.
Only the bounded built-in local-check route is eligible for new execution.
Explicit project sets are authority, not filesystem discovery or credentials.
"""
import json
import math
import platform
import sys
from datetime import date
from random import Random

from team_builder import configurations
from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import contracts, journal, planner, registration, research_calibration, research_candidates, research_metrics, research_modes, research_procedures, scheduler, trials, trace

VERSION = 1
MAX_CELLS = 32
MAX_PROJECTS = 64
MAX_DOCUMENT = 192 * 1024
MAX_RECORDS = 2048
TABLE = 'research_versions'
STARTS = 'research_execution_intents'
LAUNCHES = 'research_dispatch_receipts'
# G10 records use this same immutable project registry.
KINDS = ('source', 'task', 'suite', 'experiment', 'strategy-policy', 'policy-evaluation',
         'policy-transition', 'search-comparison', 'procedure-candidate', 'procedure-review', research_calibration.KIND)
TIERS = ('smoke', 'representative', 'focused', 'full', 'held-out')
ACTIONS = {'blueprint', 'replay-input', 'catalogue', 'get', 'put', 'preview', 'register', 'execute', 'inspect', 'export', 'reuse', 'subset',
           'recommend', 'policy-fit', 'policy-evaluate', 'policy-status', 'policy-promote', 'policy-rollback',
           'strategy-search', 'strategy-comparison', 'policy-replay', 'information-value', 'procedure-preview', 'procedure-register', 'procedure-review'} | research_calibration.ACTIONS | research_procedures.ACTIONS
CONTRASTS = (
    ('local-check', 'Controlled built-in check fixtures', 'eligible'),
    ('retained-candidate', 'Existing protected engineering candidates', 'read-only-observational'),
    ('minimal-guided-collective', 'Model-directed solo, guided solo and collective', 'blocked-native-trial-route; descriptive retained comparisons only'),
    ('native-continuous-fresh', 'Native continuous versus fresh', 'blocked-native-trial-route'),
    ('native-delegation', 'Native built-in delegation versus managed teams', 'blocked-native-trial-route'),
    ('model-effort-cost', 'Model, effort, time and spending comparisons', 'blocked-native-resource-qualification'),
    ('replication-disclosure', 'Replication/disclosure factorial', 'blocked-qualified-collective-trial-route'),
    ('context-memory', 'Cold/native/structured/proactive context and memory transfer', 'blocked-qualified-collective-trial-route'),
    ('handoff-observer', 'Handoff, intelligence placement and observer/selector ablation', 'blocked-qualified-collective-trial-route'),
    ('adaptive', 'Fixed versus adaptive coordination', 'blocked-qualified-collective-trial-route'),
    ('judge-rubric', 'Judge order and rubric', 'blocked-qualified-collective-trial-route'),
)


def fields(value, required, optional=(), label='research request'):
    planner.known_fields(value, required, optional, label)


def text(value, label, maximum=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or '\x00' in value:
        raise ValueError('Invalid ' + label)
    return value


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Invalid ' + label)
    return value


def choice(value, options, label):
    if value not in options:
        raise ValueError('Invalid ' + label)
    return value


def project_id(path):
    identity = path.stat()
    return digest(dict(path=registration.key_for(path), identity=[identity.st_dev, identity.st_ino]))


def project_set(root, included=()):
    if len(included) >= MAX_PROJECTS:
        raise ValueError('Research project set exceeds its limit')
    result = {}
    for path in (root, *included):
        if path.resolve(strict=True) != path or not path.is_dir():
            raise ValueError('Research requires explicitly selected canonical project directories')
        journal.checked_state(path)
        result[project_id(path)] = path
    return result


def project_for(projects, key):
    validate(HASH, key, 'research project reference')
    if key not in projects:
        raise ValueError('This trial project is not in the explicitly exposed project set')
    path = projects[key]
    if path.resolve(strict=True) != path or project_id(path) != key:
        raise ValueError('Research project identity changed')
    return path


def get(db, key, kind=None):
    validate(HASH, key, 'research version')
    row = db.execute('SELECT document FROM ' + TABLE + ' WHERE id=?', (key,)).fetchone() if configurations.exists(db, TABLE) else None
    if row is None:
        raise ValueError('Unknown research version')
    doc = json.loads(row[0])
    if digest(doc) != key or doc.get('version') != VERSION or doc.get('kind') not in KINDS or (kind and doc['kind'] != kind):
        raise ValueError('Research version changed or wrong kind')
    return dict(id=key, **doc)


def body(db, key, kind):
    return get(db, key, kind)['definition']


def store(db, kind, definition):
    doc = dict(version=VERSION, kind=kind, definition=definition)
    key = digest(doc)
    db.execute('CREATE TABLE IF NOT EXISTS ' + TABLE + ' (id TEXT PRIMARY KEY, document TEXT NOT NULL)')
    if not db.execute('SELECT 1 FROM ' + TABLE + ' WHERE id=?', (key,)).fetchone() and db.execute('SELECT count(*) FROM ' + TABLE).fetchone()[0] >= MAX_RECORDS:
        raise ValueError('Research registry has reached its record limit')
    db.execute('INSERT OR IGNORE INTO ' + TABLE + ' VALUES (?,?)', (key, json.dumps(doc, sort_keys=True)))
    if get(db, key) != dict(id=key, **doc):
        raise ValueError('Research version collision')
    return dict(id=key, **doc)


def source_successors(db, key):
    if not configurations.exists(db, TABLE):
        return []
    successors = []
    for (identifier,) in db.execute('SELECT id FROM ' + TABLE):
        doc = get(db, identifier)
        if doc['kind'] == 'source' and doc['definition'].get('supersedes') == key:
            successors.append(identifier)
    return sorted(successors)


def catalogue(db, *, after=None, limit=50):
    if after is not None:
        validate(HASH, after, 'research page cursor')
    integer(limit, 'page limit', 1, 100)
    ids = db.execute('SELECT id FROM ' + TABLE + ' WHERE id>? ORDER BY id LIMIT ?', (after or '', limit+1)).fetchall() if configurations.exists(db, TABLE) else []
    rows = [get(db, row[0]) for row in ids[:limit]]
    successors = set()
    if configurations.exists(db, TABLE):
        for (key,) in db.execute('SELECT id FROM ' + TABLE):
            doc = get(db, key)
            if doc['kind'] == 'source' and doc['definition'].get('supersedes'):
                successors.add(doc['definition']['supersedes'])
    return dict(versions=[dict(id=row['id'], kind=row['kind'], label=row['definition'].get('title', row['definition'].get('question', row['kind'])),
                               **(dict(status=row['definition']['status'], superseded=row['id'] in successors,
                                      retained_evidence_eligible=row['id'] not in successors and row['definition']['status'] in ('checked','reproduced'),
                                      status_origin='operator-entered') if row['kind']=='source' else {})) for row in rows],
                next_after=rows[-1]['id'] if len(ids)>limit else None)


def source_definition(db, raw):
    fields(raw, ('title', 'citation', 'date', 'status', 'method', 'sample', 'comparator', 'route_settings',
                 'resources', 'findings', 'limitations', 'applicability'), ('supersedes', 'license'), 'research source')
    for key in raw:
        if key not in ('supersedes', 'date', 'status'):
            text(raw[key], key, 4000)
    try:
        if date.fromisoformat(raw['date']).isoformat() != raw['date']:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError('Source date must be YYYY-MM-DD') from None
    choice(raw['status'], ('reported', 'checked', 'reproduced', 'contradicted', 'withdrawn', 'superseded'), 'source status')
    if 'supersedes' in raw:
        body(db, raw['supersedes'], 'source')
        # No two successors for one record. Immutable old records remain inspectable.
        for (key,) in db.execute('SELECT id FROM ' + TABLE):
            doc = get(db, key)
            if doc['kind'] == 'source' and doc['definition'].get('supersedes') == raw['supersedes'] and doc['definition'] != dict(raw, evidence_origin='operator-entered; not automatically verified'):
                raise ValueError('Source already has a successor; extend its latest version')
    return dict(raw, evidence_origin='operator-entered; not automatically verified')


def pin(projects, raw, *, current):
    fields(raw, ('project', 'run', 'evaluator'), ('route',), label='trial reference')
    path = project_for(projects, raw['project'])
    route=choice(raw.get('route','local-catalog'),('local-catalog',research_candidates.ROUTE),'research route')
    pinned = (research_candidates.pin(path,raw['run'],raw['evaluator']) if route==research_candidates.ROUTE else
              trials.pin(path, raw['run'], raw['evaluator'], current=current, extended=True))
    lineage = pinned['configuration_lineage']
    if lineage:
        # The approved run retains actual instructions. Registry/export need only references.
        pinned['configuration_lineage'] = dict(profile=lineage['profile'], components=lineage['components'],
                                               team_sha256=lineage['team_sha256'], workflow_sha256=digest(lineage['workflow']))
    return dict(project=raw['project'], **pinned)


def task_signature(item):
    return dict(revision=item['revision'], goal_sha256=item['work_contract']['goal_sha256'], evaluator_pin=item['evaluator_pin'])


def task_definition(db, projects, raw):
    fields(raw, ('title', 'reference', 'split', 'domain', 'difficulty', 'horizon', 'coupling', 'risk', 'tools'),
           ('task_family', 'source_version', 'data_rights'), label='benchmark task')
    for key in ('title', 'domain', 'difficulty', 'horizon', 'coupling', 'risk', 'tools'):
        text(raw[key], key, 160)
    choice(raw['split'], ('development', 'held-out'), 'benchmark split')
    if 'task_family' in raw:
        validate(KEY, raw['task_family'], 'benchmark task family')
    if 'source_version' in raw:
        source = body(db, raw['source_version'], 'source')
        if source['status'] in ('withdrawn', 'contradicted', 'superseded') or source_successors(db, raw['source_version']):
            raise ValueError('A benchmark cannot claim authorization through an ineligible source')
        if 'data_rights' not in raw:
            raise ValueError('Pin the authorization scope for sourced benchmark data')
    if 'data_rights' in raw:
        text(raw['data_rights'], 'benchmark data rights and allowed purpose', 600)
    frozen = pin(projects, raw['reference'], current=False)
    signature = task_signature(frozen)
    # Prevent the same benchmark identity appearing in both splits under a new name.
    if configurations.exists(db, TABLE):
        for (key,) in db.execute('SELECT id FROM ' + TABLE):
            doc = get(db, key)
            if doc['kind'] != 'task':
                continue
            old = doc['definition']
            same_display_independent_task = all(old['signature'][k] == signature[k] for k in ('revision','goal_sha256'))
            same_family = 'task_family' in raw and old.get('task_family') == raw['task_family']
            if (same_display_independent_task or same_family) and old['split'] != raw['split']:
                raise ValueError('The same task/evaluator or declared task family is already registered in another split')
            if old['signature'] == signature:
                if any(old.get(k) != raw[k] for k in ('domain','difficulty','horizon','coupling','risk','tools')):
                    raise ValueError('The same task already has different stratification metadata')
    return dict(raw, signature=signature, analysis_task=digest(signature), route=frozen['route'], data='operator-selected-local-fixture' if frozen['route']=='local-catalog' else 'operator-selected-retained-candidate')


def suite_definition(db, raw):
    fields(raw, ('title', 'tier', 'tasks'), ('parent',), 'benchmark suite')
    text(raw['title'], 'suite title', 160)
    tier = choice(raw['tier'], TIERS, 'suite tier')
    keys = raw['tasks']
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_CELLS:
        raise ValueError('A suite needs one to 32 pinned tasks')
    tasks = [body(db, key, 'task') for key in keys]
    if len({t['analysis_task'] for t in tasks}) != len(tasks):
        raise ValueError('Suite repeats cannot be duplicate benchmark identities')
    split = 'held-out' if tier == 'held-out' else 'development'
    if len({t['route'] for t in tasks}) != 1:
        raise ValueError('A suite cannot mix local-check and protected-candidate evaluation routes')
    if any(t['split'] != split for t in tasks):
        raise ValueError('Development and held-out membership cannot be mixed')
    if 'parent' in raw:
        parent = body(db, raw['parent'], 'suite')
        if parent['tier'] not in ('full', 'held-out') or parent['split'] != split or not set(keys) <= set(parent['tasks']):
            raise ValueError('Subset must belong to its pinned full suite in the same split')
    return dict(raw, split=split, member_count=len(tasks), route=tasks[0]['route'])


def put(root, projects, kind, raw):
    if kind not in ('source', 'task', 'suite'):
        raise ValueError('Use exact preview/registration for experiments')
    with database(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if kind == 'source':
            definition = source_definition(db, raw)
        elif kind == 'task':
            definition = task_definition(db, projects, raw)
        else:
            definition = suite_definition(db, raw)
        return store(db, kind, definition)


def design_definition(raw):
    fields(raw, ('kind','variants','seed','repeats','smallest_effect','order'), ('factors','selected_variant'), 'experiment design')
    kind = choice(raw['kind'], ('paired', 'multi-arm', 'factorial-2x2'), 'design type')
    choice(raw['order'], ('balanced','randomized'), 'order method')
    integer(raw['seed'], 'order seed', 0, 2**32-1)
    integer(raw['repeats'], 'repeats per task', 1, 8)
    effect = raw['smallest_effect']
    if type(effect) not in (int,float) or not math.isfinite(effect) or not 0 < effect <= 1:
        raise ValueError('Smallest worthwhile effect must be in (0, 1]')
    variants = raw['variants']
    if not isinstance(variants, list) or len(variants) not in ({'paired': (2,), 'multi-arm': (3,4), 'factorial-2x2': (4,)}[kind]):
        raise ValueError('Design needs two paired, three or four multi-arm, or four factorial variants')
    for item in variants:
        fields(item, ('id','label'), ('levels',) if kind=='factorial-2x2' else ('mode',) if kind=='multi-arm' else (), 'variant')
        validate(KEY, item['id'], 'variant ID')
        text(item['label'], 'variant label', 160)
        if kind=='factorial-2x2' and (not isinstance(item.get('levels'), list) or len(item['levels'])!=2 or
                                     any(type(x) is not int or x not in (0,1) for x in item['levels'])):
            raise ValueError('Factorial variants need two binary levels')
    if len({v['id'] for v in variants})!=len(variants):
        raise ValueError('Variant IDs must be distinct')
    research_modes.design(variants, kind)
    if kind=='factorial-2x2':
        if (not isinstance(raw.get('factors'), list) or len(raw['factors'])!=2 or
                len({text(f,'factor name',80) for f in raw['factors']})!=2 or
                len({tuple(v['levels']) for v in variants})!=4):
            raise ValueError('Factorial design requires two distinct factors and every cell')
    elif 'factors' in raw:
        raise ValueError('Factors apply only to factorial designs')
    if raw.get('selected_variant', variants[0]['id']) not in [v['id'] for v in variants]:
        raise ValueError('Unknown predeclared selected variant')
    return dict(raw, selected_variant=raw.get('selected_variant', variants[0]['id']))


def freeze(root, projects, spec):
    fields(spec, ('version','title','question','suite','design','cells','max_activations'),
           ('contrast','comparison_basis','screening_suite','source_versions','measure_mechanisms'), 'experiment')
    integer(spec['version'],'experiment version',1,1)
    text(spec['title'],'experiment title',160)
    text(spec['question'],'experiment question')
    if spec.get('contrast','local-check') not in ('local-check','retained-candidate'):
        raise ValueError('Selected scientific contrast has no eligible execution route; see the contrast catalogue')
    design = design_definition(spec['design'])
    if 'measure_mechanisms' in spec and type(spec['measure_mechanisms']) is not bool:
        raise ValueError('measure_mechanisms must be true or false')
    with database(root, read_only=True) as db:
        suite = body(db,spec['suite'],'suite')
        tasks = {key:body(db,key,'task') for key in suite['tasks']}
        screening = None
        if 'screening_suite' in spec:
            selected = body(db,spec['screening_suite'],'suite')
            if (suite['tier']!='full' or selected['tier'] not in ('smoke','representative','focused') or
                    selected.get('parent')!=spec['suite'] or not set(selected['tasks']) < set(tasks)):
                raise ValueError('Screening requires a strict pinned development subset of this full suite')
            screening = set(selected['tasks'])
        sources = None
        if 'source_versions' in spec:
            versions = spec['source_versions']
            if not isinstance(versions,list) or not 1<=len(versions)<=32:
                raise ValueError('Select one to 32 attributed research source versions')
            sources = [dict(id=key,status=body(db,key,'source')['status']) for key in versions]
            if len({x['id'] for x in sources})!=len(sources):
                raise ValueError('Duplicate research source version')
    route=suite['route']
    observational=route==research_candidates.ROUTE
    if screening is not None and observational:
        raise ValueError('Manual screening dispatch is only eligible for fresh local checks')
    basis=choice(spec.get('comparison_basis','descriptive'),('descriptive','matched-activation-allowance'),'comparison basis')
    if spec.get('contrast','local-check') != ('retained-candidate' if observational else 'local-check'):
        raise ValueError('Experiment route must match its pinned suite')
    expected = {(task,repeat,v['id']) for task in tasks for repeat in range(1,design['repeats']+1) for v in design['variants']}
    if len(expected)>MAX_CELLS or not isinstance(spec['cells'],list) or len(spec['cells'])!=len(expected):
        raise ValueError('Every task/repeat/variant cell is required; maximum 32 cells')
    rows, seen, paths, identities, runs = {}, set(), [], set(), set()
    for raw in spec['cells']:
        fields(raw,('task','repeat','variant','reference'),('decision',),label='experiment cell')
        validate(HASH,raw['task'],'task version'); validate(KEY,raw['variant'],'variant ID')
        integer(raw['repeat'],'repeat',1,8)
        key=(raw['task'],raw['repeat'],raw['variant'])
        if key not in expected or key in seen:
            raise ValueError('Unexpected or repeated experiment cell')
        seen.add(key)
        item=pin(projects,raw['reference'],current=not observational)
        if item['route']!=route:
            raise ValueError('Experiment cell uses a different evaluator route')
        path=project_for(projects,item['project'])
        identity=tuple(item['project_identity'])
        if identity in identities or item['run'] in runs or any(path in p.parents or p in path.parents for p in paths):
            raise ValueError('Each repeat/cell needs an independent non-nested project and approved run')
        identities.add(identity); paths.append(path); runs.add(item['run'])
        task=tasks[raw['task']]
        if task_signature(item)!=task['signature']:
            raise ValueError('Trial differs from the pinned task/source/goal/evaluator')
        variant = next(candidate for candidate in design['variants'] if candidate['id'] == raw['variant'])
        mode = variant.get('mode')
        if 'decision' in raw:
            if not observational or mode not in (None, 'competing-solutions') or basis != 'descriptive':
                raise ValueError('A saved choice requires a descriptive retained-candidate comparison')
            item['choice'] = research_modes.retained_choice(path, item, raw['decision'])
            for member in item['choice']['members'][1:]:
                if member['run'] in runs:
                    raise ValueError('A candidate cannot participate in more than one cell')
                runs.add(member['run'])
        elif mode == 'competing-solutions' and observational:
            raise ValueError('Choose a saved candidate decision for the retained competing arm')
        rows[key]=dict(task=raw['task'], repeat=raw['repeat'], variant=raw['variant'], **item,
                       **({'mode_evidence':research_modes.plan_evidence(path,item,mode)} if mode else {}),
                       **({'harness_pin':trials.harness_pin(path,item['run'])}
                          if not observational and (mode or spec.get('measure_mechanisms')) else {}))
    if 'mode' in design['variants'][0]:
        research_modes.check_matching(rows.values())
    # Repeats of a named variant must not silently change its frozen job policy
    # within a task. Plan job IDs/seat settings are included in the spec hash.
    for task in tasks:
        for v in design['variants']:
            group=[rows[(task,r,v['id'])] for r in range(1,design['repeats']+1)]
            if len({digest(dict(job=x['job_spec_sha256'], contract=x['work_contract'], runtime=x['runtime'],
                                profile=x['configuration_lineage'],
                                competition=([x['choice']['method'], [p['policy'] for p in x['choice']['members']]]
                                             if 'choice' in x else None))) for x in group})!=1:
                raise ValueError('A variant changes its frozen execution policy between repeats')
    ordered=[]
    rng=Random(design['seed'])
    for i,(task,repeat) in enumerate((t,r) for t in sorted(tasks) for r in range(1,design['repeats']+1)):
        variants=[v['id'] for v in design['variants']]
        if design['order']=='randomized':
            rng.shuffle(variants)
        else:
            shift=(i+design['seed'])%len(variants)
            variants=variants[shift:]+variants[:shift]
        ordered.extend(rows[(task,repeat,v)] for v in variants)
    if basis=='matched-activation-allowance':
        for task in tasks:
            for repeat in range(1,design['repeats']+1):
                if len({rows[(task,repeat,v['id'])]['work_contract']['max_activations'] for v in design['variants']})!=1:
                    raise ValueError('Matched activation allowance requires equal frozen caps within every block')
    def allowance(cell):
        if 'choice' in cell:
            return sum(member['cap'] for member in cell['choice']['members'])
        return cell['work_contract']['max_activations']
    full_reserved=sum(allowance(x) for x in ordered)
    reserved=sum(allowance(x) for x in ordered if screening is None or x['task'] in screening)
    integer(spec['max_activations'],'experiment activation allowance',reserved,MAX_CELLS*contracts.MAX_ACTIVATIONS)
    return dict(version=VERSION,title=spec['title'],question=spec['question'],suite=spec['suite'],
                tier=suite['tier'],split=suite['split'],design=design,contrast=spec.get('contrast','local-check'),cells=ordered,
                execution_mode='retained-only' if observational else 'approved-local-check',
                suite_parent=suite.get('parent'), task_metadata={key:{k:t[k] for k in ('domain','difficulty','horizon','coupling','risk','tools')} for key,t in tasks.items()},
                max_activations=spec['max_activations'],reserved_activations=reserved,
                endpoint='joint-task-and-mechanism-pass',missingness='retain-every-cell; unknown is not zero or pass',
                analysis_unit='benchmark-task-cluster; repeats nested within task',
                data='operator-selected-retained-candidate' if observational else 'operator-selected-local-fixture',
                native_qualification='not-established' if observational else 'not-applicable',
                order_evidence='display-order-only; past execution not randomized' if observational else 'declared sequential dispatch order',
                environment=dict(system=platform.system(),python=list(sys.version_info[:3])),
                compute_matching='activation allowance only; equal compute not established',
                **({'measure_mechanisms':True} if spec.get('measure_mechanisms') or 'mode' in design['variants'][0] else {}),
                **({'comparison_basis':basis} if 'comparison_basis' in spec else {}),
                **({'screening':dict(suite=spec['screening_suite'],tasks=sorted(screening),full_matrix_activations=full_reserved,
                                     policy='manual-one-shot-complete-blocks; no automatic elimination or continuation')} if screening is not None else {}),
                **({'source_versions':sources} if sources is not None else {}))


def preview(root, projects, spec):
    manifest=freeze(root,projects,spec)
    return dict(id=digest(dict(version=VERSION,kind='experiment',definition=manifest)),manifest=manifest,registered=False)


def register(root,projects,spec,approval):
    validate(HASH,approval,'experiment approval')
    result=preview(root,projects,spec)
    if approval!=result['id']:
        raise ValueError('Experiment changed; review the exact preview again')
    with database(root) as db:
        return store(db,'experiment',result['manifest'])


def manifest_for(root,key):
    with database(root,read_only=True) as db:
        return body(db,key,'experiment')


def checked_cell(projects,item,*,current):
    ref={k:item[k] for k in ('project','run','evaluator','route')}
    if pin(projects,ref,current=current)!={k:v for k,v in item.items()
                                          if k not in ('task','repeat','variant','mode_evidence','harness_pin','choice')}:
        raise ValueError('Retained research cell pin changed')
    path=project_for(projects,item['project'])
    if 'choice' in item and research_modes.retained_choice(path, item, item['choice']['decision']) != item['choice']:
        raise ValueError('Retained choice changed')
    if 'mode_evidence' in item and research_modes.plan_evidence(path, item, item['mode_evidence']['mode'])!=item['mode_evidence']:
        raise ValueError('Retained execution-mode pin changed')
    if 'harness_pin' in item and trials.harness_pin(path,item['run'])!=item['harness_pin']:
        raise ValueError('Retained harness comparison pin changed')
    return path


def selected_for_dispatch(manifest,item):
    return 'screening' not in manifest or item['task'] in manifest['screening']['tasks']


def inspect(root,projects,key):
    manifest=manifest_for(root,key)
    rows=[]
    # Authorization refusal is not a missing result. First check every project
    # before reading any journal, so a partial workspace cannot leak other runs.
    for item in manifest['cells']:
        project_for(projects,item['project'])
    for item in manifest['cells']:
        path=checked_cell(projects,item,current=False)
        row=research_candidates.observation(path,item) if item['route']==research_candidates.ROUTE else trials.observation(path,item,extended=True)
        if 'choice' in item:
            row = research_modes.choice_row(path, item, row, manifest.get('measure_mechanisms'))
        elif manifest.get('measure_mechanisms'):
            row['mechanism_observation'] = research_modes.observation(path, item, row)
        selected=selected_for_dispatch(manifest,item)
        rows.append(dict(task=item['task'],project=item['project'],**row,
                         **({'screening_selected':selected} if 'screening' in manifest else {})))
    with database(root,read_only=True) as db:
        requested=bool(configurations.exists(db,STARTS) and db.execute('SELECT 1 FROM '+STARTS+' WHERE id=?',(key,)).fetchone())
        launches=[]
        if configurations.exists(db,LAUNCHES):
            for ordinal, document in db.execute('SELECT ordinal,document FROM '+LAUNCHES+' WHERE experiment=? ORDER BY ordinal',(key,)):
                receipt=json.loads(document,object_pairs_hook=trace.unique_fields)
                if not isinstance(receipt,dict) or not 0<=ordinal<len(manifest['cells']) or receipt.get('run')!=manifest['cells'][ordinal]['run'] or not selected_for_dispatch(manifest,manifest['cells'][ordinal]) or receipt.get('status') not in ('dispatch-requested','scheduler-returned','dispatch-refused-or-failed'):
                    raise ValueError('Research dispatch receipt changed')
                # Old receipts remain inspectable, but only a bound start and
                # settlement can contribute to controlled evidence.
                allowed = {'run','status','trial','start','settlement'}
                if (set(receipt)-allowed or not {'run','status'} <= set(receipt) or
                        (set(receipt) != {'run','status'} and (set(receipt) != allowed or receipt['status']!='scheduler-returned'))):
                    raise ValueError('Research dispatch receipt has unexpected fields')
                if set(receipt)==allowed:
                    validate(HASH,receipt['trial'],'trial dispatch')
                    for field in ('start','settlement'):
                        if not trace.bounded_id(receipt[field]) or not receipt[field].startswith('e-'):
                            raise ValueError('Invalid dispatch journal event')
                launches.append(dict(ordinal=ordinal,**receipt))
        source_status=[]
        source_pins={pin['id']:pin['status'] for pin in manifest.get('source_versions',[])}
        for task_id in sorted({cell['task'] for cell in manifest['cells']}):
            task_source=body(db,task_id,'task').get('source_version')
            if task_source and task_source not in source_pins:
                source_pins[task_source]=body(db,task_source,'source')['status']
        successors_by_source={}
        if source_pins:
            for (source_key,) in db.execute('SELECT id FROM '+TABLE):
                doc=get(db,source_key)
                if doc['kind']=='source' and doc['definition'].get('supersedes') in source_pins:
                    successors_by_source.setdefault(doc['definition']['supersedes'],[]).append(source_key)
        for source_id, status in source_pins.items():
            source_doc=body(db,source_id,'source')
            if source_doc['status']!=status:
                raise ValueError('Pinned source status changed')
            successors=sorted(successors_by_source.get(source_id,[]))
            source_status.append(dict(id=source_id,status=status,superseded=bool(successors),successors=successors,
                                      origin='operator-entered; not independently verified'))
    dispatched={r['ordinal'] for r in launches if r['status']=='scheduler-returned'}
    if manifest['execution_mode']=='approved-local-check':
        by_ordinal={r['ordinal']:r for r in launches}
        for ordinal,row in enumerate(rows):
            status=trials.dispatch_status(key,ordinal,row,by_ordinal.get(ordinal),requested)
            row['dispatch_evidence']=status
            if status!='verified-initial-dispatch':
                # Keep the retained observation inspectable, but it is not an
                # outcome of the declared controlled dispatch. Do not let an
                # independently started or later retried run improve the fit.
                row['retained_outcome']=dict(task=row['task_outcome'],mechanism=row['mechanism_outcome'])
                row['task_outcome']=row['mechanism_outcome']='unknown'
                row['failure_class']='unattributed-dispatch'
                if 'mechanism_observation' in row:
                    row['retained_mechanism_observation'] = row.pop('mechanism_observation')
    verified=sum(row.get('dispatch_evidence')=='verified-initial-dispatch' for row in rows)
    result=dict(id=key,manifest=manifest,execution_requested=requested,launches=launches,rows=rows,
                dispatch_coverage=dict(selected=sum(selected_for_dispatch(manifest,x) for x in manifest['cells']),
                                       scheduler_returned=len(dispatched),verified_initial_dispatches=verified,full_matrix=len(rows),
                                       meaning='bound initial dispatch and current settlement; not proof of statistical independence or causal effects'),
                source_status=source_status,
                analysis=research_metrics.summarize(manifest,rows),record_sha256=digest(rows))
    if 'screening' in manifest:
        result['screening_analysis']=research_metrics.summarize(manifest,[r for r in rows if r['screening_selected']])
    return result


def execute_experiment(root,projects,key,approval):
    if key!=approval:
        raise ValueError('Execution requires the exact registered experiment digest')
    manifest=manifest_for(root,key)
    if manifest['execution_mode']!='approved-local-check':
        raise ValueError('Retained candidate experiments are read-only; research cannot launch native or project-check execution')
    if manifest['environment']!=dict(system=platform.system(),python=list(sys.version_info[:3])):
        raise ValueError('Experiment environment changed; prepare a fresh manifest')
    # Scope checks cover even cells not selected for this screening dispatch.
    for item in manifest['cells']:
        project_for(projects,item['project'])
    for item in manifest['cells']:
        selected=selected_for_dispatch(manifest,item)
        path=checked_cell(projects,item,current=selected)
        if not selected:
            continue
        with journal.connection(journal.location(path)) as db:
            db.execute('BEGIN')
            row=journal.get_run(db,path,journal.location(path),item['run'])
            scheduler.fresh_trial(db,item['run'],row,item['initial_approval'])
            if 'harness_pin' in item:
                trials.fresh_harness(db,item['run'])
    # Explicit, durable one-shot intent. A crash leaves inspectable partial rows;
    # no automatic resume or silent rerun can spend the experiment again.
    with database(root) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS '+STARTS+' (id TEXT PRIMARY KEY)')
        if db.execute('SELECT 1 FROM '+STARTS+' WHERE id=?',(key,)).fetchone():
            raise ValueError('Experiment execution was already requested; inspect or prepare fresh runs')
        db.execute('INSERT INTO '+STARTS+' VALUES (?)',(key,))
        db.execute('CREATE TABLE IF NOT EXISTS '+LAUNCHES+' (experiment TEXT NOT NULL, ordinal INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(experiment,ordinal))')
    def receipt(ordinal, item, status, **binding):
        with database(root) as db:
            db.execute('INSERT INTO '+LAUNCHES+' VALUES (?,?,?) ON CONFLICT(experiment,ordinal) DO UPDATE SET document=excluded.document',(key,ordinal,json.dumps(dict(run=item['run'],status=status,**binding))))
    for ordinal,item in enumerate(manifest['cells']):
        if not selected_for_dispatch(manifest,item):
            continue
        receipt(ordinal,item,'dispatch-requested')
        try:
            path=checked_cell(projects,item,current=True)
            binding=scheduler.execute_initial_trial(path,item['run'],expected=item['initial_approval'],
                                                    trial=trials.dispatch_key(key,ordinal,item['run']),
                                                    **({'harness_trial':True} if 'harness_pin' in item else {}))
            receipt(ordinal,item,'scheduler-returned',**binding)
            with journal.connection(journal.location(path)) as db:
                state=journal.get_run(db,path,journal.location(path),item['run'])['state']
            if state=='cancelled':
                break
        except (ValueError,OSError):
            receipt(ordinal,item,'dispatch-refused-or-failed')
            # Do not launch further work after an unexpected refusal.
            break
    return inspect(root,projects,key)


def subset(root,projects,key,suite_id):
    """Evaluate pinned subset membership on the SAME retained full rows.

    This is sensitivity, not a new independent experiment or a full-suite pass.
    """
    result=inspect(root,projects,key)
    manifest=result['manifest']
    with database(root,read_only=True) as db:
        suite=body(db,suite_id,'suite')
    if manifest['tier'] not in ('full','held-out') or suite.get('parent')!=manifest['suite']:
        raise ValueError('Subset must pin this exact full or held-out experiment suite')
    selected=set(suite['tasks'])
    rows=[row for row in result['rows'] if row['task'] in selected]
    if {row['task'] for row in rows}!=selected:
        raise ValueError('Subset is missing its full experiment rows')
    analysis=research_metrics.summarize(manifest,rows)
    comparisons=[]
    for small,full in zip(analysis['contrasts'],result['analysis']['contrasts']):
        comparisons.append(dict(treatment=small['treatment'],subset_tasks=small['tasks'],full_tasks=full['tasks'],subset_effect=small['effect'],full_effect=full['effect'],difference=small['effect']-full['effect'] if small['effect'] is not None and full['effect'] is not None else None))
    return dict(experiment=key,suite=suite_id,subset_cells=len(rows),full_cells=len(result['rows']),record_sha256=result['record_sha256'],comparisons=comparisons,analysis=analysis,meaning='same-full-observations sensitivity; not independent validation or a full-suite pass')


def sanitized_analysis(analysis):
    return {**analysis,
            'factorial':{k:v for k,v in analysis['factorial'].items() if k!='factors'} if analysis['factorial'] else None,
            'strata':[dict({k:v for k,v in row.items() if k!='label'}, label_sha256=digest(row['label'])) for row in analysis['strata']]}


def export(root,projects,key):
    record=inspect(root,projects,key)
    manifest=record['manifest']
    # Deliberately omit titles, questions, paths, instructions, profile contents,
    # raw output and provider identifiers. Retain only digest/metric evidence.
    return dict(version=VERSION,id=key,suite=manifest['suite'],tier=manifest['tier'],split=manifest['split'],
                design=dict(kind=manifest['design']['kind'],variants=[{key:v[key] for key in ('id','levels','mode') if key in v}
                                                                     for v in manifest['design']['variants']],
                            repeats=manifest['design']['repeats'],seed=manifest['design']['seed'],order=manifest['design']['order'],
                            smallest_effect=manifest['design']['smallest_effect'],
                            **({'selected_variant':manifest['design']['selected_variant']} if 'selected_variant' in manifest['design'] else {})),
                environment=manifest['environment'],
                execution_mode=manifest['execution_mode'],order_evidence=manifest['order_evidence'],
                max_activations=manifest['max_activations'],reserved_activations=manifest['reserved_activations'],
                record_sha256=record['record_sha256'],analysis=sanitized_analysis(record['analysis']),
                **({'comparison_basis':manifest['comparison_basis']} if 'comparison_basis' in manifest else {}),
                **({'screening':manifest['screening'],'screening_analysis':sanitized_analysis(record['screening_analysis'])} if 'screening' in manifest else {}),
                **({'source_versions':record['source_status']} if 'source_versions' in manifest else {}),
                dispatch_coverage=record['dispatch_coverage'], launches=record['launches'],
                rows=[{k:row[k] for k in ('task','repeat','variant','run','state','task_outcome','mechanism_outcome','mechanism_criteria',
                      'evaluator_receipt','checkpoint','claimed','outstanding','coverage','through','run_revision','claim_duration_ms','failure_class',
                      'protected_checks','required_check_count','handoff','candidate_tree','human_verdict','false_approval',
                      'admission_time','resource_observation','screening_selected','dispatch_evidence','retained_outcome','initial_dispatch',
                      'mechanism_observation','retained_mechanism_observation','choice_result') if k in row} for row in record['rows']],
                data=manifest['data'],sanitized='no free text, paths, prompts, raw reports or credentials; stable local evidence identifiers retained')


def reuse_documents(db,version):
    """Include transitive composition provenance, in dependency order.

    Existing profile lineage pins its own materialized components; source
    composition versions are additionally required to reconstruct the exact
    provenance. Do not silently strip it or reactivate retired components.
    """
    documents, visiting, visited = {}, set(), set()
    def visit(profile):
        if profile in visiting:
            raise ValueError('Cyclic profile composition provenance')
        if profile in visited:
            return
        if len(visited)+len(visiting)>=128:
            raise ValueError('Composition provenance exceeds reuse limit')
        visiting.add(profile)
        components=configurations.selectable(db,profile)
        definition=configurations.body(db,profile,'profile')
        for source in definition.get('composition',{}).get('versions',[]):
            visit(source)
        if configurations.normalize(db,'profile',definition)!=definition:
            raise ValueError('Profile composition changed')
        for kind in ('role','agent','team','workflow','profile'):
            for key in sorted(k for k,v in components.items() if v==kind):
                documents.setdefault(key,configurations.get(db,key,kind))
        if len(documents)>2048:
            raise ValueError('Profile reuse exceeds component limit')
        visiting.remove(profile);visited.add(profile)
    visit(version)
    return documents


def reuse(root,projects,key,run,approval=None):
    manifest=manifest_for(root,key)
    for cell in manifest['cells']:
        project_for(projects,cell['project'])
    item=next((cell for cell in manifest['cells'] if cell['run']==run),None)
    if item and 'choice' in item:
        raise ValueError('A candidate pool has no single reusable profile. Choose an individual run in a separate comparison.')
    if not item or not item['configuration_lineage']:
        raise ValueError('Select an exact experiment cell with a saved configuration lineage')
    path=checked_cell(projects,item,current=False)
    version=item['configuration_lineage']['profile']
    with database(path,read_only=True) as db:
        db.execute('BEGIN')
        components=configurations.selectable(db,version)
        if components!=item['configuration_lineage']['components']:
            raise ValueError('Configuration lineage changed')
        documents=reuse_documents(db,version)
    proof=dict(experiment=key,run=run,profile=version,components=components,destination=project_id(root),
               exclusions=['credentials','local grants','default promotion','assignment scope'])
    if set(documents)!=set(components):
        proof['composition_provenance']={k:v['kind'] for k,v in documents.items() if k not in components}
    result=dict(id=digest(proof),preview=proof,saved=False)
    if approval is not None:
        if approval!=result['id']:
            raise ValueError('Reuse preview changed')
        with database(root) as db:
            db.execute('BEGIN IMMEDIATE')
            for key,doc in documents.items():
                created=configurations.put(db,doc['kind'],doc['definition'])
                if created['id']!=key or configurations.retired(db,key):
                    raise ValueError('Copied configuration differs or is retired in destination')
            if reuse_documents(db,version)!=documents:
                raise ValueError('Copied composition provenance differs')
        result['saved']=True
    return result


def discovery(root,projects,args):
    from team_builder.runs import run_list
    with database(root,read_only=True) as db:
        result=catalogue(db,after=args.get('after'),limit=args.get('limit',50))
    selected=args.get('project')
    result['projects']=[dict(id=key,name=path.name or path.anchor) for key,path in projects.items()]
    result['contrasts']=[dict(id=k,label=label,status=status) for k,label,status in CONTRASTS]
    if selected is not None:
        path=project_for(projects,selected)
        page=run_list(path,dict(limit=50,**({'before':args['before']} if 'before' in args else {})))
        items=[]
        for run in page['runs']:
            with journal.connection(journal.location(path)) as db:
                plan=json.loads(journal.get_run(db,path,journal.location(path),run['id'])['plan'])
            try:
                scheduler.require_trial_plan(plan)
                eligible=True
            except ValueError:
                eligible=False
            retained=research_candidates.eligible(plan)
            items.append(dict(**run,eligible=eligible or retained,route=research_candidates.ROUTE if retained else 'local-catalog',
                              evaluators=[research_candidates.EVALUATOR] if retained else [j['id'] for j in plan['jobs']] if eligible else [],
                              profile=plan.get('configuration_lineage',{}).get('profile')))
        result.update(runs=items,next_before=page['next_before'])
    return result


def blueprint(root, projects, key):
    """Restore the question and design without replaying an approval or reusing trials."""
    manifest = manifest_for(root, key)
    for cell in manifest['cells']:
        project_for(projects, cell['project'])
    fields = ('version','title','question','suite','design','contrast','comparison_basis','max_activations','measure_mechanisms')
    draft = {name:manifest[name] for name in fields if name in manifest}
    if 'source_versions' in manifest:
        draft['source_versions'] = [item['id'] for item in manifest['source_versions']]
    if 'screening' in manifest:
        draft['screening_suite'] = manifest['screening']['suite']
    draft['cells'] = [{name:cell[name] for name in ('task','variant','repeat')} for cell in manifest['cells']]
    return dict(parent=key, design_sha256=digest(draft), draft=draft, approved=False,
                required='Choose distinct eligible runs, preview, register and approve separately')


def perform(root,projects,action,args):
    if not isinstance(args,dict) or len(json.dumps(args,allow_nan=False).encode('utf-8'))>MAX_DOCUMENT:
        raise ValueError('Research requires a bounded JSON object')
    if action=='blueprint':
        fields(args,('id',))
        return blueprint(root,projects,args['id'])
    if action=='replay-input':
        from . import input_replay
        return input_replay.compare(args)
    if action in research_calibration.ACTIONS:
        return research_calibration.perform(root, projects, action, args)
    if action=='catalogue':
        fields(args,(),('after','limit','project','before')); return discovery(root,projects,args)
    if action=='get':
        fields(args,('id',))
        with database(root,read_only=True) as db:
            doc=get(db,args['id'])
        if doc['kind']=='experiment':
            for cell in doc['definition']['cells']:
                project_for(projects,cell['project'])
        elif doc['kind']=='task':
            project_for(projects,doc['definition']['reference']['project'])
        elif doc['kind'] not in ('source', 'suite'):
            from . import optimization
            optimization.scope(projects,doc['definition'])
        return doc
    if action=='put':
        fields(args,('kind','definition')); return put(root,projects,args['kind'],args['definition'])
    if action=='preview':
        fields(args,('spec',)); return preview(root,projects,args['spec'])
    if action=='register':
        fields(args,('spec','approval')); return register(root,projects,args['spec'],args['approval'])
    if action=='execute':
        fields(args,('id','approval')); return execute_experiment(root,projects,args['id'],args['approval'])
    if action in ('inspect','export'):
        fields(args,('id',),('expect_record',))
        result=(inspect if action=='inspect' else export)(root,projects,args['id'])
        if 'expect_record' in args:
            validate(HASH,args['expect_record'],'expected research record')
            if result['record_sha256']!=args['expect_record']:
                raise ValueError('Retained research observations changed; inspect the new record explicitly')
        return result
    if action=='subset':
        fields(args,('id','suite')); return subset(root,projects,args['id'],args['suite'])
    if action=='reuse':
        fields(args,('id','run'),('approval',)); return reuse(root,projects,args['id'],args['run'],args.get('approval'))
    from . import optimization
    if action in optimization.ACTIONS:
        return optimization.perform(root, projects, action, args)
    raise ValueError('Unknown research operation')


def configure(parser,_command):
    from pathlib import Path
    parser.add_argument('action',choices=sorted(ACTIONS))
    parser.add_argument('--file',default='-',help='operation JSON object or -')
    parser.add_argument('--include-project',type=Path,action='append',default=[],help='explicit independent trial project; repeat as needed')


def execute(args,project):
    from team_builder.app import read_document
    included=tuple(path.resolve(strict=True) for path in args.include_project)
    print(json.dumps(perform(project,project_set(project,included),args.action,read_document(args.file,limit=MAX_DOCUMENT)),indent=2))
    return 0
