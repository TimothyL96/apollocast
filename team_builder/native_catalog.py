"""Consented native metadata fallback. No process, credential or content import.

Native catalog commands that expose raw config or start/connect extensions are
not discovery. These source-specific projections are deliberately partial.
"""
import json
import os
import re
import sqlite3
import stat
import uuid
from pathlib import Path
from typing import NamedTuple

from run_engine import capabilities, registration
from tool_catalog.checks import digest
from . import guidance_paths, mcp_inventory, mcp_sources as ms
from .projects import identity
from .run_evidence import TOKEN
from .store import Conflict

LIMIT = 128
LABEL = re.compile(r'[A-Za-z0-9_.@+:-]{1,128}\Z')
MODEL = re.compile(r'[A-Za-z0-9_.@+:/-]{1,128}\Z')
REQUESTS = {'native-catalog': (), 'native-catalog-inspect': ('source', 'approved'),
            'native-catalog-forget': ('source', 'revision'),
            'native-catalog-compare': ('left', 'right'),
            'native-catalog-group': ('connections', 'approved'),
            'native-catalog-ungroup': ('group',)}


class Source(NamedTuple):
    id: str
    harness: str
    scope: str
    label: str
    format: str


SOURCES = {s.id: s for s in (
    Source('codex-user-settings', 'codex', 'user', '~/.codex/config.toml', 'toml'),
    Source('codex-home-settings', 'codex', 'user', '$CODEX_HOME/config.toml', 'toml'),
    Source('codex-project-settings', 'codex', 'project', '.codex/config.toml', 'toml'),
    Source('claude-user-settings', 'claude', 'user', '~/.claude/settings.json', 'json'),
    Source('claude-home-settings', 'claude', 'user', '$CLAUDE_CONFIG_DIR/settings.json', 'json'),
    Source('claude-project-settings', 'claude', 'project', '.claude/settings.json', 'json'),
    Source('claude-local-settings', 'claude', 'local', '.claude/settings.local.json', 'json'),
    Source('opencode-user-settings', 'opencode', 'user', '~/.config/opencode/opencode.json', 'json'),
    Source('opencode-xdg-settings', 'opencode', 'user', '$XDG_CONFIG_HOME/opencode/opencode.json', 'json'),
    Source('opencode-project-settings', 'opencode', 'project', 'opencode.json', 'json'),
    Source('opencode-project-directory-settings', 'opencode', 'project', '.opencode/opencode.json', 'json'),
    Source('opencode-user-jsonc', 'opencode', 'user', '~/.config/opencode/opencode.jsonc', 'jsonc'),
    Source('opencode-xdg-jsonc', 'opencode', 'user', '$XDG_CONFIG_HOME/opencode/opencode.jsonc', 'jsonc'),
    Source('opencode-project-jsonc', 'opencode', 'project', 'opencode.jsonc', 'jsonc'),
    Source('opencode-project-directory-jsonc', 'opencode', 'project', '.opencode/opencode.jsonc', 'jsonc'),
    Source('codex-project-guidance', 'codex', 'project', '.', 'guidance'),
    Source('codex-user-guidance', 'codex', 'user', '~/.codex', 'guidance'),
    Source('codex-home-guidance', 'codex', 'user', '$CODEX_HOME/.', 'guidance'),
    Source('codex-user-shared-skills', 'codex', 'user', '~/.agents', 'guidance'),
    Source('claude-project-guidance', 'claude', 'project', '.', 'guidance'),
    Source('claude-user-guidance', 'claude', 'user', '~/.claude', 'guidance'),
    Source('claude-home-guidance', 'claude', 'user', '$CLAUDE_CONFIG_DIR/.', 'guidance'),
    Source('copilot-project-guidance', 'copilot', 'project', '.', 'guidance'),
    Source('copilot-user-guidance', 'copilot', 'user', '~/.copilot', 'guidance'),
    Source('copilot-user-shared-skills', 'copilot', 'user', '~/.agents', 'guidance'),
    Source('cline-project-guidance', 'cline', 'project', '.', 'guidance'),
    Source('cline-user-guidance', 'cline', 'user', '~/.cline', 'guidance'),
    Source('opencode-project-guidance', 'opencode', 'project', '.', 'guidance'),
    Source('opencode-user-guidance', 'opencode', 'user', '~/.config/opencode', 'guidance'),
)}


def sources():
    return [s for s in SOURCES.values() if not s.label.startswith('$') or
            bool(os.environ.get(s.label.split('/')[0][1:]))]


def source_path(project, source):
    if source.label.startswith('~/'):
        return Path.home() / source.label[2:]
    if source.label.startswith('$'):
        variable, suffix = source.label[1:].split('/', 1)
        value = os.environ.get(variable)
        if not value:
            raise ms.Unavailable()
        return Path(value) / suffix
    return project / source.label


def safe_label(value, *, model=False):
    # These are declared identifiers, never arbitrary names, URLs, paths, or
    # credential fields. Reject common token spellings even in an ID field.
    pattern = MODEL if model else LABEL
    if (not isinstance(value, str) or not pattern.fullmatch(value) or
            '://' in value or value.lower().startswith(('/', '.', 'sk-', 'ghp_', 'github_pat_')) or
            '..' in value or '\\' in value or TOKEN.search(value)):
        return None
    return value


class Projection:
    def __init__(self):
        self.records = {}
        self.partial = False

    def add(self, kind, name, **fields):
        if name is None:
            self.partial = True
            return
        key = (kind, name)
        if key in self.records or len(self.records) >= LIMIT:
            raise ms.Unavailable()
        self.records[key] = dict(kind=kind, name=name, **fields)

    def result(self):
        return sorted(self.records.values(), key=lambda item: (item['kind'], item['name']))


class CodexCatalog(ms.TomlScanner):
    """Reuse the bounded TOML scanner, changing only the selected projection.

    Unknown key values are streamed past, not materialized. Only the explicit
    model/provider selection, provider/plugin IDs and policy presence are read.
    """
    ROOTS = ('model', 'model_provider', 'model_reasoning_effort', 'model_providers', 'plugins', 'apps',
             'approval_policy', 'sandbox_mode', 'model_instructions_file', 'model_catalog_json')
    MAPS = {'model_providers': 'provider', 'plugins': 'plugin', 'apps': 'connector'}

    def __init__(self, stream):
        super().__init__(stream, None, None)
        self.projection = Projection()
        self.roots = {}
        for field in self.ROOTS:
            key = self.fingerprint()
            key.update(field.encode('ascii'))
            self.roots[key.digest()] = field
        self.fields = {}
        for field in ('enabled', 'tools'):
            key = self.fingerprint()
            key.update(field.encode('ascii'))
            self.fields[key.digest()] = field

    def key(self, parent):
        # The shared scanner supplies the bounded key decoder. Its dynamic
        # token alphabet is extended only for this projection, not MCP.
        tool = bool(parent and len(parent) == 3 and parent[0] == 'apps' and parent[2] == 'tools')
        if tool or parent and len(parent) == 1 and parent[0] in self.MAPS:
            key, selected = super().key(ms.TOML_ROOT, catalog=True, connector_tool=tool)
            label = safe_label(selected[-1], model=tool) if selected else None
            if not label or tool and parent[1] == '_default':
                self.projection.partial = True
                return key, None
            return key, parent + (label,)
        key, _ = super().key(None)
        if parent == () and key in self.roots:
            return key, (self.roots[key],)
        field = self.fields.get(key)
        if parent and len(parent) == 2 and parent[0] in ('plugins', 'apps') and field == 'enabled':
            return key, parent + (field,)
        if parent and parent[0] == 'apps' and ((len(parent) == 2 and field == 'tools') or
                                              (len(parent) == 4 and field == 'enabled')):
            return key, parent + (field,)
        return key, None

    def record_key(self, path):
        if path == ('apps', '_default'):
            return 'setting', 'apps._default'
        if len(path) == 4:
            return 'connector-tool', path[1] + '/' + path[3]
        return self.MAPS[path[0]], path[1]

    def mark_table(self, selected, *, array=False):
        if selected is None:
            return
        if array:
            raise ms.Unavailable()
        if len(selected) in (2, 4) and selected[0] in self.MAPS:
            self.projection.add(*self.record_key(selected), enabled=None, declaration='table')
        elif selected[-1] == 'enabled':
            self.projection.partial = True

    def assignment(self, table, depth=0, pending=None):
        parts = self.key_path(table.selected)
        parent = self.descend(table, parts[:-1], pending=pending, dotted=True)
        key, selected = parts[-1]
        if key in parent.children:
            raise ms.Unavailable()
        parent.children[key] = None
        self.expect(61)
        self.spaces()
        if selected and len(selected) == 1 and selected[0] not in self.MAPS:
            field = selected[0]
            if field in ('model', 'model_provider', 'model_reasoning_effort') and self.peek() in (34, 39):
                value = safe_label(self.string(limit=128), model=field == 'model')
                if field == 'model_reasoning_effort' and value not in ('none', 'minimal', 'low', 'medium', 'high', 'xhigh'):
                    value = None
                kind = {'model': 'model-selection', 'model_provider': 'provider-selection', 'model_reasoning_effort': 'setting'}[field]
                self.projection.add(kind, value if field != 'model_reasoning_effort' else field,
                                    **({'value': value} if field == 'model_reasoning_effort' else {}), declaration='configured')
                return
            if field in ('approval_policy', 'sandbox_mode', 'model_instructions_file', 'model_catalog_json'):
                self.projection.add('setting', field, declaration='present')
            else:
                self.projection.partial = True
            self.value(None, depth)
            return
        if selected and len(selected) in (3, 5) and selected[-1] == 'enabled':
            value = self.bare() if self.peek() in (102, 116) else None
            if value is None:
                self.projection.partial = True
            else:
                record = self.projection.records.get(self.record_key(selected[:-1]))
                if record is not None:
                    record['enabled'] = value
                return
            if self.peek() not in (44, 93, 125, 35, 10, 13, 9, 32, -1):
                self.value(None, depth)
            return
        if selected and self.peek() != 123:
            self.projection.partial = True
            selected = None
        self.value(selected, depth)

    def read(self):
        self.parse()
        return self.projection


def json_projection(stream, source):
    scanner = ms.JsonScanner(stream, jsonc=source.format == 'jsonc')
    result = Projection()

    def text(*, model=False):
        if scanner.peek() != 34:
            scanner.skip()
            return None
        return safe_label(scanner.string(limit=128), model=model)

    def obj(member, selected=None):
        if scanner.peek() != 123:
            scanner.skip()
            result.partial = True
        else:
            scanner.object(member, selected=selected, strict_keys=selected is None)

    def member(key):
        if key == 'model':
            result.add('model-selection', text(model=True), declaration='configured')
        elif source.harness == 'claude':
            if key == 'enabledPlugins':
                def plugin(name):
                    enabled = scanner.boolean()
                    result.add('plugin', safe_label(name), enabled=enabled, declaration='configured')
                obj(plugin)
            elif key == 'permissions':
                def policy(name):
                    scanner.skip()
                    result.add('setting', 'permissions.' + name, declaration='present')
                obj(policy, ('defaultMode', 'allow', 'deny', 'ask'))
            elif key == 'env':
                def endpoint(_name):
                    routes = {'CLAUDE_CODE_USE_BEDROCK': 'bedrock', 'CLAUDE_CODE_USE_VERTEX': 'vertex',
                              'CLAUDE_CODE_USE_FOUNDRY': 'foundry'}
                    if _name in routes:
                        if scanner.peek() == 34:
                            flag = scanner.string(limit=5)
                            if flag in ('0', '1', 'true', 'false'):
                                result.add('provider', routes[_name], enabled=flag in ('1', 'true'),
                                           declaration='configured-route')
                            else:
                                result.partial = True
                        else:
                            scanner.skip()
                            result.partial = True
                        return
                    # Never copy a URL, credential, header, environment value or key command.
                    if scanner.peek() != 34:
                        scanner.skip()
                        result.partial = True
                        return
                    short = scanner.string(limit=1)
                    if short == '' or short is not None:
                        result.partial = True
                        return
                    result.add('provider', 'custom-endpoint', declaration='configured-endpoint-present')
                obj(endpoint, ('ANTHROPIC_BASE_URL', 'CLAUDE_CODE_USE_BEDROCK',
                               'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY'))
            else:
                scanner.skip()
                result.add('setting', key, declaration='present')
        else:
            if key == 'providers':
                def provider(name):
                    name = safe_label(name)
                    if name is None or scanner.peek() != 123:
                        scanner.skip()
                        result.partial = True
                        return
                    result.add('provider', name, declaration='configured')
                    def provider_field(_field):
                        def model(model_id):
                            scanner.skip()
                            value = safe_label(model_id, model=True)
                            result.add('model', name + '/' + value if value else None, declaration='configured-catalog')
                        obj(model)
                    obj(provider_field, ('models',))
                obj(provider)
            elif key == 'plugins':
                # Only a plain identifier is shown; package URLs/paths/options are not copied.
                if scanner.peek() == 91:
                    def plugin():
                        result.add('plugin', text(), enabled=None, declaration='configured')
                    scanner.array(plugin)
                else:
                    scanner.skip()
                    result.partial = True
            else:
                scanner.skip()
                result.add('setting', key, declaration='present')

    selected = ('model', 'enabledPlugins', 'permissions', 'env', 'effortLevel', 'apiKeyHelper') if source.harness == 'claude' else (
        'model', 'providers', 'plugins', 'instructions', 'permissions', 'policies')
    if scanner.eat(239):
        scanner.literal(b'\xbb\xbf')
    scanner.spaces()
    scanner.object(member, selected=selected)
    scanner.spaces()
    if scanner.peek() != -1:
        raise ms.Unavailable()
    return result


def file_scan(project, source, *, metadata_only=False):
    path = source_path(project, source)
    with os.fdopen(ms._open_local(path), 'rb', buffering=0) as stream:
        revision = ms._file_revision(path, os.fstat(stream.fileno()))
        if metadata_only:
            return revision, None
        result = CodexCatalog(stream).read() if source.format == 'toml' else json_projection(stream, source)
        if ms._file_revision(path, os.fstat(stream.fileno())) != revision:
            raise ms.Unavailable()
    if file_scan(project, source, metadata_only=True)[0] != revision:
        raise ms.Unavailable()
    return revision, result


def guidance_scan(project, source):
    """Fixed instruction names and one-level skill manifest metadata only.

    Directory handles are pinned for each active path component. No
    instruction or SKILL.md bytes are opened, read or retained.
    """
    if os.name != 'nt' and (os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW')):
        raise NotImplementedError()
    root = source_path(project, source)
    projection = Projection()
    stamps = []

    def fingerprint(info):
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]

    def inspect_file(parent, name, relative, kind, label):
        try:
            info = guidance_paths.info(parent, name)
        except FileNotFoundError:
            stamps.append([relative, 'missing'])
            return
        stamps.append([relative, fingerprint(info)])
        if guidance_paths.unredirected(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            projection.add(kind, label, declaration='file-present', enabled=None)
        else:
            projection.partial = True

    def visit(parent, relative, action):
        try:
            with guidance_paths.directory(parent, relative) as fd:
                before = fingerprint(guidance_paths.info(fd))
                action(fd)
                if fingerprint(guidance_paths.info(fd)) != before:
                    raise ms.Unavailable()
                stamps.append([relative, before])
        except FileNotFoundError:
            stamps.append([relative, 'missing'])

    with guidance_paths.directory(root) as fd:
        # A scope's root is not a complete ancestor/nested/plugin inventory.
        instructions = {'codex': ('AGENTS.md', 'AGENTS.override.md'),
                        'claude': ('CLAUDE.md', 'CLAUDE.local.md'),
                        'copilot': ('.github/copilot-instructions.md', 'AGENTS.md') if source.scope == 'project' else ('copilot-instructions.md',),
                        'cline': ('AGENTS.md',) if source.scope == 'project' else (),
                        'opencode': ('AGENTS.md',)}[source.harness]
        if source.id.endswith('-shared-skills'):
            instructions = ()
        for relative in instructions:
            prefix, _, name = relative.rpartition('/')
            visit(fd, prefix, lambda directory: inspect_file(directory, name, relative, 'instruction', relative))
        if source.scope == 'project' and source.harness == 'claude':
            visit(fd, '.claude', lambda directory: inspect_file(directory, 'CLAUDE.md', '.claude/CLAUDE.md', 'instruction', '.claude/CLAUDE.md'))
        skills = {'codex': '.agents/skills' if source.scope == 'project' else 'skills',
                  'claude': '.claude/skills' if source.scope == 'project' else 'skills',
                  'copilot': '.github/skills' if source.scope == 'project' else 'skills',
                  'cline': '.cline/skills' if source.scope == 'project' else 'skills',
                  'opencode': '.opencode/skills' if source.scope == 'project' else 'skills'}[source.harness]

        def skill_dirs(directory):
            with os.scandir(directory) as entries:
                names = []
                for entry in entries:
                    if len(names) >= LIMIT:
                        raise ms.Unavailable()
                    names.append(entry.name)
                for name in sorted(names):
                    label = safe_label(name)
                    if not label:
                        projection.partial = True
                        continue
                    info = guidance_paths.info(directory, name)
                    stamps.append([name, fingerprint(info)])
                    if guidance_paths.unredirected(info) and stat.S_ISDIR(info.st_mode):
                        visit(directory, name, lambda child: inspect_file(child, 'SKILL.md', name + '/SKILL.md', 'skill', label))
                    else:
                        projection.partial = True
        visit(fd, skills, skill_dirs)
    return digest([str(root), stamps]), projection


def scan(project, source, *, metadata_only=False):
    if source.format == 'guidance':
        return guidance_scan(project, source)
    return file_scan(project, source, metadata_only=metadata_only)


def inspect(project, source):
    try:
        revision, projection = scan(project, source)
    except FileNotFoundError:
        return dict(state='missing', records=[])
    except NotImplementedError:
        return dict(state='unsupported', records=[])
    except (OSError, ValueError, RuntimeError):
        return dict(state='unavailable', records=[])
    return dict(state='inspected', source_revision=revision,
                source_locator=ms._locator(source_path(project, source)),
                records=projection.result(), partial=True)


def current(project, source, snapshot):
    if not snapshot or snapshot['state'] != 'inspected':
        return False
    try:
        if ms._locator(source_path(project, source)) != snapshot['source_locator']:
            return False
        return scan(project, source, metadata_only=True)[0] == snapshot['source_revision']
    except (OSError, ValueError, RuntimeError, NotImplementedError):
        return False


def tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS native_catalog (project TEXT, source TEXT, document TEXT, PRIMARY KEY(project,source))')
    db.execute('CREATE TABLE IF NOT EXISTS native_gateway_groups (project TEXT, id TEXT, document TEXT, PRIMARY KEY(project,id))')


def documents(db, key, table):
    if db is None or not db.execute('SELECT 1 FROM sqlite_master WHERE type=? AND name=?', ('table', table)).fetchone():
        return {}
    # Table names are internal constants, never request values.
    column = 'source' if table == 'native_catalog' else 'id'
    return {name: json.loads(document) for name, document in db.execute(
        'SELECT ' + column + ',document FROM ' + table + ' WHERE project=?', (key,))}


def precedence_note(source):
    if source.harness == 'claude':
        return 'Documented settings order: managed and session overrides, then local, project, user. Effective policy and guidance not resolved.'
    if source.harness == 'codex':
        return 'Project settings require native trust; provider definitions are machine-local. Restricted Apollo startup differs from standalone.'
    if source.harness == 'opencode':
        return 'Managed, ancestor and .opencode layers may override this source. Effective native settings not resolved.'
    return 'Native personal, project and managed precedence not inspected.'


def snapshot(project, key, db):
    saved = documents(db, key, 'native_catalog')
    rows, connections, conflicts = [], {}, {}
    for source in SOURCES.values():
        if source not in sources() and source.id not in saved:
            continue
        observation = saved.get(source.id)
        fresh = current(project, source, observation)
        row = dict(source._asdict(), observation=observation,
                   freshness='current' if fresh else 'historical' if observation else 'uninspected')
        row['records'] = []
        row['source_state'] = observation['state'] if observation else 'uninspected'
        for record in observation.get('records', []) if observation else ():
            item = dict(record, enabled=record.get('enabled') if fresh else None, source=source.id, scope=source.scope, harness=source.harness,
                        provenance='consented-native-file-metadata', precedence='unknown',
                        precedence_note=precedence_note(source),
                        availability={dimension: capabilities.fact('unknown', 'not-qualified') for dimension in capabilities.DIMENSIONS})
            item['identity'] = dict(harness=source.harness, surface='cli', scope=source.scope,
                                    source=source.id, kind=record['kind'], name=record['name'])
            item['source_evidence'] = dict(revision=observation.get('source_revision'),
                                           observation_revision=observation.get('revision'),
                                           inspected_at=observation.get('inspected_at'), freshness=row['freshness'])
            item['availability']['configured'] = capabilities.fact('yes' if fresh else 'unknown', source.id)
            if fresh and record.get('enabled') is not None:
                item['availability']['enabled'] = capabilities.fact('yes' if record['enabled'] else 'disabled', source.id)
            item['availability']['authorized'] = capabilities.fact('not-granted', 'inventory-only')
            row['records'].append(item)
            if fresh:
                # A selected model/provider is one setting per source, even
                # when two sources declare different identifiers. Other records
                # overlap by kind/name, never by name alone across harnesses.
                name = None if record['kind'] in ('model-selection', 'provider-selection', 'instruction') else record['name']
                conflicts.setdefault((source.harness, record['kind'], name), []).append(item)
            if fresh and record['kind'] == 'provider':
                # A project-local Codex provider table is not an eligible native connection.
                if source.harness == 'codex' and source.scope != 'user':
                    continue
                token = digest([source.id, observation['revision'], observation['source_revision'], record['name']])
                connections[token] = dict(id=token, harness=source.harness, scope=source.scope, source=source.id,
                                          name=record['name'], relationship='unknown', billing='unknown', account='unknown')
        rows.append(row)
    for items in conflicts.values():
        for item in items:
            peers = [peer for peer in items if peer is not item]
            item['possible_conflicts'] = sorted({peer['source'] for peer in peers})
            item['competing_declarations'] = [dict(source=peer['source'], name=peer['name'],
                value=peer.get('value'), enabled=peer.get('enabled')) for peer in peers
                if (peer['name'], peer.get('value'), peer.get('enabled')) !=
                   (item['name'], item.get('value'), item.get('enabled'))]
            if item['kind'] == 'connector-tool':
                parent = item['name'].split('/', 1)[0]
                owners = conflicts.get((item['harness'], 'connector', parent), [])
                item['disabled_in_sources'] = sorted(owner['source'] for owner in owners if owner.get('enabled') is False)
    groups = []
    for group, members in documents(db, key, 'native_gateway_groups').items():
        groups.append(dict(id=group, connections=[member['id'] for member in members], members=members,
                           state='confirmed' if all(member['id'] in connections for member in members) else 'historical',
                           relationship='operator-confirmed-gateway-only', account='unknown', billing='unknown'))
    return dict(schema_version=capabilities.SCHEMA_VERSION, sources=rows, connections=list(connections.values()), groups=groups,
                completeness='partial', native_process_catalog='not-qualified')


def model_candidates(project, harness, *, expected_identity=None):
    """Suggest only syntactically compatible, previously consented declarations.

    No new source inspection, credential read, entitlement claim or native
    provider mapping. Keep distinct scope/source provenance for equal IDs.
    """
    from run_engine import adapters

    contract = adapters.runtime_contract(harness)
    if contract is None:
        return dict(models=[], truncated=False, state='unsupported')
    try:
        data = perform(project, 'native-catalog', {}, expected_identity=expected_identity)
    except (OSError, ValueError, sqlite3.Error):
        return dict(models=[], truncated=False, state='unavailable')
    models = {}
    for row in data['sources']:
        if row['harness'] != harness or row['freshness'] != 'current':
            continue
        for record in row['records']:
            if record['kind'] not in ('model', 'model-selection'):
                continue
            model = safe_label(record['name'], model=True)
            if not model or adapters.runtime_problem(dict(harness=harness, provider=contract['providers'][0],
                                                           model=model, reasoning=None)):
                continue
            source = dict(id=row['id'], scope=row['scope'], observation_revision=row['observation']['revision'])
            sources = models.setdefault(model, [])
            if source not in sources:
                sources.append(source)
    return dict(models=[dict(model=model, sources=models[model], state='declared-unverified')
                        for model in sorted(models)[:32]], truncated=len(models) > 32,
                state='declared-unverified' if models else 'no-current-declarations')


def compare(snapshot, left, right):
    """Compare two current, separately inspected declaration sets. Never merge them."""
    rows = []
    for selection in (left, right):
        if not isinstance(selection, dict) or set(selection) != {'source', 'revision'}:
            raise ValueError('Select two inspected source revisions')
        row = next((r for r in snapshot['sources'] if r['id'] == selection['source']), None)
        if (not row or row['freshness'] != 'current' or
                row['observation']['revision'] != selection['revision']):
            raise Conflict('Source changed. Inspect the selected source again.')
        rows.append(row)
    if rows[0]['id'] == rows[1]['id']:
        raise ValueError('Choose two different sources')

    def declarations(row):
        result = {}
        for item in row['records']:
            selection = item['kind'] in ('model-selection', 'provider-selection')
            key = (item['kind'], '' if selection else item['name'])
            result.setdefault(key, []).append({name: item[name] for name in
                ('name', 'value', 'enabled', 'declaration') if name in item})
        return result

    a, b = map(declarations, rows)
    differences, matches = [], 0
    for key in sorted(a.keys() | b.keys()):
        if a.get(key) == b.get(key):
            matches += 1
        else:
            differences.append(dict(kind=key[0], left=a.get(key), right=b.get(key)))
    return dict(left=left, right=right, differences=differences, matching_declarations=matches,
                coverage='selected-metadata-only', effective_precedence='unknown',
                authorization='not-granted', observed_use='unknown')


def perform(project, action, args, *, expected_identity=None):
    if not isinstance(args, dict) or args.keys() != set(REQUESTS[action]):
        raise ValueError('Unexpected native catalog request fields')
    expected_identity = identity(project) if expected_identity is None else expected_identity
    mcp_inventory.check_project(project, expected_identity)
    key = digest([registration.key_for(project), *expected_identity])
    if action in ('native-catalog', 'native-catalog-compare'):
        with mcp_inventory.cache() as db:
            result = snapshot(project, key, db)
        mcp_inventory.check_project(project, expected_identity)
        return compare(result, **args) if action == 'native-catalog-compare' else result
    if action in ('native-catalog-inspect', 'native-catalog-group') and args['approved'] is not True:
        raise ValueError('Explicit approval is required')
    if action in ('native-catalog-inspect', 'native-catalog-forget'):
        source = next((s for s in (sources() if action == 'native-catalog-inspect' else SOURCES.values())
                       if s.id == args['source']), None)
        if source is None:
            raise ValueError('Choose a listed native catalog source')
        with mcp_inventory.cache() as db:
            original = documents(db, key, 'native_catalog').get(source.id)
        if action == 'native-catalog-inspect':
            observation = dict(inspect(project, source), revision=uuid.uuid4().hex, inspected_at=capabilities.timestamp())
    with mcp_inventory.cache(write=True) as db:
        tables(db)
        mcp_inventory.check_project(project, expected_identity)
        if action in ('native-catalog-inspect', 'native-catalog-forget'):
            saved = documents(db, key, 'native_catalog').get(source.id)
            if saved != original:
                raise Conflict('Catalog observation changed. Refresh and try again.')
            if action == 'native-catalog-forget':
                if not saved or saved['revision'] != args['revision']:
                    raise Conflict('Catalog observation changed. Refresh and try again.')
                db.execute('DELETE FROM native_catalog WHERE project=? AND source=?', (key, source.id))
            else:
                if observation['state'] == 'inspected' and not current(project, source, observation):
                    raise Conflict('Catalog source changed during inspection. Inspect again.')
                db.execute('INSERT OR REPLACE INTO native_catalog VALUES (?,?,?)', (key, source.id, json.dumps(observation)))
        elif action == 'native-catalog-group':
            members = args['connections']
            if not isinstance(members, list) or not 2 <= len(members) <= 8 or any(not isinstance(m, str) for m in members) or len(set(members)) != len(members):
                raise ValueError('Choose distinct current provider declarations')
            data = snapshot(project, key, db)
            connections = {item['id']: item for item in data['connections']}
            if len(data['groups']) >= 64:
                raise ValueError('Remove old gateway confirmations before adding another')
            if any(m not in connections for m in members):
                raise Conflict('Provider declaration changed. Refresh before confirming.')
            if len({connections[m]['harness'] for m in members}) != len(members):
                raise ValueError('Choose one distinct native connection per harness')
            if any(set(members).intersection(group['connections']) for group in data['groups'] if group['state'] == 'confirmed'):
                raise Conflict('A connection is already grouped. Remove that confirmation first.')
            db.execute('INSERT INTO native_gateway_groups VALUES (?,?,?)', (key, uuid.uuid4().hex, json.dumps([connections[member] for member in sorted(members)])))
        else:
            group = args['group']
            if not isinstance(group, str) or group not in documents(db, key, 'native_gateway_groups'):
                raise ValueError('Choose an existing gateway confirmation')
            db.execute('DELETE FROM native_gateway_groups WHERE project=? AND id=?', (key, group))
        result = snapshot(project, key, db)
        mcp_inventory.check_project(project, expected_identity)
    return result
