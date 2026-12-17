"""Freeze scoped JVM navigation in the same plan as the report consuming it."""
import json
import os
import shutil
from team_builder.mcp_sources import _open_local
from team_builder.store import database
from tool_catalog.checks import digest
from . import intellij, scip, source

BACKENDS = {'scip': scip, 'intellij': intellij}
OPERATIONS = ('definitions', 'references', 'implementations', 'callers', 'symbols')
EXCLUSIVE = ('mcp', 'native_skill', 'retrieval_query', 'acceptance', 'managed_reply',
             'request_payload', 'fresh_action', 'observe_jobs', 'adaptive_gate', 'quorum')


def inventory(project):
    try:
        commit = source.head(project)
    except ValueError:
        missing = dict(available=False, reason='Open a Git project with a committed revision first.',
                       revision=None, operations=[])
        return dict(commit=None, scip=missing, intellij=missing.copy())
    sources = {key: backend.inventory(project, commit) for key, backend in BACKENDS.items()}
    sources['intellij']['launcher_on_path'] = any(shutil.which(name) for name in ('idea', 'idea64'))
    return dict(commit=commit, **sources)


def defaults(settings, seats):
    if not isinstance(settings, dict) or set(settings) - {'team', 'members'}:
        raise ValueError('Invalid navigation defaults')
    members = settings.get('members', {})
    if not isinstance(members, dict) or set(members) - set(seats) or any(
            v not in ('off', *BACKENDS) for v in [settings.get('team', 'off'), *members.values()]):
        raise ValueError('Choose a supported navigation default and existing team members.')


def _scope(project, commit, files, request, backend):
    paths = [f['path'] for f in files]
    if not 1 <= len(paths) <= 64 or not isinstance(request, dict) or sum(map(len, paths)) > 16384:
        raise ValueError('Select one to 64 committed input files for navigation.')
    keys = {'operation', 'path', 'line', 'column'}
    if backend == 'intellij':
        keys.add('symbol')
    if (set(request) != keys or request['operation'] not in OPERATIONS or request['path'] not in paths
            or any(type(request[k]) is not int or not 1 <= request[k] <= 1000000 for k in ('line', 'column'))):
        raise ValueError('Choose an operation and a one-based position inside an approved file.')
    if backend == 'intellij' and (not isinstance(request['symbol'], str) or not 1 <= len(request['symbol']) <= 256):
        raise ValueError('Specify the IntelliJ symbol to search.')
    entry = next(item for item in files if item['path'] == request['path'])
    lines = source.contents(project, entry).decode().split('\n')
    if request['line'] > len(lines) or request['column'] > len(lines[request['line'] - 1].encode('utf-16-le')) // 2:
        raise ValueError('Position outside the committed source line.')
    status = BACKENDS[backend].inventory(project, commit)
    if not status['available'] or request['operation'] not in status['operations']:
        raise ValueError('Navigation source or operation unavailable. Check the binding or explicitly turn it off.')
    return dict(backend=backend, revision=status['revision'], commit=commit, request=request,
                files_sha256=digest(files), limit=24,
                inspection_scope='project' if request['operation'] == 'callers' else 'selected files', **({'identity': status['identity']} if 'identity' in status else {}))


def _bounded(project, files, result):
    hits = result['hits']
    if not isinstance(hits, list) or len(hits) > 24:
        raise ValueError('Navigation result exceeds the approved scope.')
    by_path = {item['path']: item for item in files}
    lengths = {}
    for hit in hits:
        if not isinstance(hit, dict) or set(hit) != {'path', 'line'} or hit['path'] not in by_path:
            raise ValueError('Navigation returned an unapproved path.')
        path = hit['path']
        if hit['line'] is None and result['coverage'] == 'file-only':
            continue
        if path not in lengths:
            lengths[path] = source.contents(project, by_path[path]).count(b'\n') + 1
        if type(hit['line']) is not int or not 1 <= hit['line'] <= lengths[path]:
            raise ValueError('Navigation returned an invalid location.')
    if result['coverage'] not in ('unknown', 'file-only', 'partial', 'ambiguous', 'no-match', 'unresolved', 'truncated'):
        raise ValueError('Unknown navigation coverage.')
    provenance = result.get('provenance', {})
    return dict(coverage=result['coverage'], hits=hits, missing_documents=result.get('missing_documents'),
                provenance={k: provenance[k] for k in ('server_version', 'schema_sha256') if k in provenance})


def inspect_ide(project, args):
    """The only network path. Preview, approval, replay and Start never query an IDE."""
    if args['approved'] is not True or args['commit'] != source.head(project):
        raise ValueError('Confirm the current commit and one IntelliJ query.')
    commit = args['commit']
    files = source.manifest(project, source.tree(project, commit), args['paths'])
    binding = _scope(project, commit, files, args['request'], 'intellij')
    if args['revision'] != binding['revision']:
        raise ValueError('The IntelliJ binding changed. Inspect available sources again.')
    if binding['inspection_scope'] == 'project' and args.get('project_scope') != binding['revision']:
        raise ValueError('Authorize a project-wide IDE search for this snapshot or select a symbol query.')
    result = intellij.query(project, commit, [f['path'] for f in files], args['request'], binding['revision'],
                            project_scope=args.get('project_scope'))
    evidence = dict(binding=binding, result=_bounded(project, files, result))
    if len(json.dumps(evidence)) > 65536:
        raise ValueError('Select a smaller navigation scope.')
    key = digest(evidence)
    with database(project) as db:
        db.execute('CREATE TABLE IF NOT EXISTS navigation_evidence (id TEXT PRIMARY KEY, record TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO navigation_evidence VALUES (?,?)', (key, json.dumps(evidence)))
        db.execute('DELETE FROM navigation_evidence WHERE rowid NOT IN '
                   '(SELECT rowid FROM navigation_evidence ORDER BY rowid DESC LIMIT 256)')
    return dict(id=key, **evidence['result'])


def freeze(project, db, commit, job, raw, seat, settings):
    selection = raw['navigation']
    if not isinstance(selection, dict) or set(selection) - {'backend', 'request', 'delivery', 'evidence'}:
        raise ValueError('Invalid navigation selection.')
    backend = selection.get('backend', settings.get('members', {}).get(job['seat'], settings.get('team', 'off')))
    delivery = selection.get('delivery', 'managed')
    if (backend not in tuple(BACKENDS) or job['kind'] != 'harness' or any(k in raw for k in EXCLUSIVE)
            or delivery not in ('managed', 'mcp') or
            (delivery == 'mcp' and (seat['effective'].get('harness') != 'codex' or seat.get('tools')))):
        raise ValueError('Use an ordinary report with navigation enabled. MCP delivery requires a tool-free Codex seat.')
    binding = _scope(project, commit, job['files'], selection.get('request'), backend)
    if backend == 'scip':
        if 'evidence' in selection:
            raise ValueError('Remove the previous IDE selection.')
        result = scip.query(project, commit, [f['path'] for f in job['files']], binding['request'], binding['revision'])
    else:
        key = selection.get('evidence')
        row = None
        if isinstance(key, str) and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='navigation_evidence'").fetchone():
            row = db.execute('SELECT record FROM navigation_evidence WHERE id=?', (key,)).fetchone()
        evidence = json.loads(row[0]) if row else {}
        if digest(evidence) != key or evidence.get('binding') != binding:
            raise ValueError('Inspect this exact IntelliJ query and file selection before preview.')
        result = evidence['result']
    payload = dict(binding=binding, delivery=delivery, result=_bounded(project, job['files'], result))
    if len(json.dumps(payload)) > 65536:
        raise ValueError('Select a smaller navigation scope.')
    return dict(payload, sha256=digest(payload))


def require_current(project, plan, job):
    if 'navigation' not in job:
        return
    nav = job['navigation']
    binding = nav['binding']
    commit = plan['commit']
    if (source.head(project) != commit or binding['commit'] != commit or
            binding['files_sha256'] != digest(job['files']) or
            nav['sha256'] != digest({k: v for k, v in nav.items() if k != 'sha256'}) or
            binding['revision'] != BACKENDS[binding['backend']].inventory(project, commit)['revision']):
        raise ValueError('The navigation source or approved scope changed. Preview and approve again.')


def stage(root, nav):
    directory = root / 'mcp'
    directory.mkdir(mode=0o700)
    with (directory / 'navigation.json').open('x', encoding='ascii') as output:
        json.dump({k: v for k, v in nav.items() if k != 'sha256'}, output)
    return dict(mcp_root=directory, navigation_digest=nav['sha256'])


class Delivery:
    """Require a single matching completion as well as an independent local audit."""
    def __init__(self, nav):
        self.nav = nav
        self.valid = False
        self.calls = 0

    def observe(self, event):
        from . import adapters, native_mcp
        from tool_catalog.mcp import wire_name
        item = event.get('item') if isinstance(event, dict) else None
        if (not isinstance(item, dict) or event.get('type') != 'item.completed'
                or item.get('type') != 'mcp_tool_call'):
            return
        self.calls += 1
        result = item.get('result')
        expected = [dict(type='text', text=json.dumps(self.nav['result']))]
        self.valid = (self.calls == 1 and native_mcp._known_item_id(item.get('id'))
                      and item.get('tool') == wire_name('navigation@1.0.0')
                      and item.get('server') == adapters.MCP_SERVER and item.get('status') == 'completed'
                      and item.get('arguments') == dict(sha256=self.nav['sha256']) and not item.get('error')
                      and isinstance(result, dict) and result.get('content') == expected)


def observed(root, nav):
    try:
        with os.fdopen(_open_local(root / 'mcp' / 'navigation.audit'), 'rb') as stream:
            return stream.read(128).splitlines() == [nav['sha256'].encode('ascii')]
    except (OSError, ValueError):
        return False


def receipt(job):
    nav = job['navigation']
    return dict(sha256=nav['sha256'], backend=nav['binding']['backend'], operation=nav['binding']['request']['operation'],
                delivery=nav['delivery'], coverage=nav['result']['coverage'], locations=len(nav['result']['hits']),
                missing_documents=nav['result'].get('missing_documents'), cost=None)
