"""Opt-in, bounded JetBrains MCP symbol candidates for a saved snapshot.

The snapshot assertion is operator supplied; Git checks cannot attest IDE buffers,
indexes, or a hostile local endpoint. No endpoint is contacted by inventory().
"""
import os
import re
import http.client
import json
from pathlib import Path

from team_builder import mcp_check, mcp_sources
from tool_catalog.checks import digest
from . import source

_SYMBOL = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]{0,127}\Z")
_FQN = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)+\Z")
_ENV = ('APOLLO_INTELLIJ_ENDPOINT', 'APOLLO_INTELLIJ_PROJECT',
        'APOLLO_INTELLIJ_COMMIT', 'APOLLO_INTELLIJ_SAVED_SNAPSHOT')
_PROPERTIES = {'q': 'string', 'paths': 'array', 'include_external': 'boolean',
               'limit': 'integer', 'projectPath': 'string'}


def _binding(project, commit):
    values = [os.environ.get(key, '') for key in _ENV]
    endpoint, selected, pinned, assertion = values
    parsed = mcp_check.validate_endpoint(endpoint)
    root = Path(project).resolve(strict=True)
    if (parsed[0] != 'http' or parsed[4] is None or not parsed[4].is_loopback or
            not selected or Path(selected).resolve(strict=True) != root or
            pinned != commit or assertion != 'yes'):
        raise ValueError('Select a numeric loopback endpoint and explicitly assert the saved project snapshot.')
    source.require_commit(root, commit)
    return root, parsed, digest(dict(endpoint=endpoint, project=str(root), commit=commit, assertion=assertion))


def inventory(project, commit):
    try:
        _, _, revision = _binding(project, commit)
    except (ValueError, OSError):
        return dict(available=False, reason='IntelliJ snapshot binding is not configured.', revision=None, operations=[])
    return dict(available=True, reason='Operator asserts a saved snapshot; IDE buffers and indexes are unverified.',
                revision=revision, operations=['symbols', 'callers'])


def _snapshot(project, commit, paths):
    status = source.git(project, 'status', '--porcelain=v1', '-z', '--untracked-files=all').split(b'\0')
    # Apollo keeps its own untracked state in this directory; tracked changes,
    # including tracked state, and all other untracked files still block.
    changes = [row for row in status if row and not row.startswith(b'?? .orchestrate/')]
    if source.head(project) != commit or changes:
        raise ValueError('The selected project is not a clean checkout of the approved commit.')
    entries = source.tree(project, commit)
    for path in paths:
        entry = source.file_entry(project, entries, path, source.MAX_INPUT)
        expected = source.git(project, 'cat-file', 'blob', entry['blob'])
        try:
            fd = mcp_sources._open_local(project / path)
            with os.fdopen(fd, 'rb') as stream:
                actual = stream.read(source.MAX_INPUT + 1)
        except (OSError, ValueError):
            raise ValueError('An approved snapshot file is unavailable or redirected.') from None
        if actual != expected:
            raise ValueError('An approved file differs from the committed snapshot.')


def _schema(entry, operation='symbols'):
    properties_wanted = _PROPERTIES if operation == 'symbols' else {
        'symbolFqn': 'string', 'analysisKind': 'string', 'depth': 'integer',
        'maxChildren': 'integer', 'maxNodes': 'integer', 'timeout': 'integer', 'projectPath': 'string'}
    schema = entry.get('inputSchema') if isinstance(entry, dict) else None
    if not isinstance(schema, dict) or schema.get('type') != 'object':
        raise ValueError('Unsupported IntelliJ tool schema.')
    properties, required = schema.get('properties'), schema.get('required', [])
    if (not isinstance(properties, dict) or not isinstance(required, list) or
            any(not isinstance(key, str) for key in required) or set(required) - set(properties_wanted)):
        raise ValueError('Unsupported IntelliJ tool schema.')
    for name, kind in properties_wanted.items():
        prop = properties.get(name)
        if not isinstance(prop, dict) or prop.get('type') != kind:
            raise ValueError('Unsupported IntelliJ tool schema.')
        if any(k in prop for k in ('const', 'pattern', 'minimum', 'maximum', 'minLength', 'maxLength')):
            raise ValueError('Unsupported IntelliJ tool schema constraints.')
        if 'enum' in prop and (name != 'analysisKind' or not isinstance(prop['enum'], list) or 'INCOMING_CALLS' not in prop['enum']):
            raise ValueError('Unsupported IntelliJ tool schema constraints.')
        if kind == 'array' and (not isinstance(prop.get('items'), dict) or prop['items'].get('type') != 'string'):
            raise ValueError('Unsupported IntelliJ tool schema.')


class _Client(mcp_check._Discovery):
    def __init__(self, endpoint, operation='symbols'):
        super().__init__(endpoint)
        self.operation = operation
        self.provenance = {}

    def _result(self, response, method, request_id):
        result = super()._result(response, method, request_id)
        if method == 'initialize' and isinstance(result.get('serverInfo'), dict):
            version = result['serverInfo'].get('version')
            if isinstance(version, str) and re.fullmatch(r'[0-9][0-9a-zA-Z.+_-]{0,47}', version):
                self.provenance['server_version'] = version
        return result

    def _list_tools(self):
        page = self._post('tools/list', 2)
        if not isinstance(page.get('tools'), list) or 'nextCursor' in page or len(page['tools']) > 128:
            raise ValueError('Unsupported or incomplete IntelliJ tool list.')
        name = 'search_symbol' if self.operation == 'symbols' else 'analyze_calls'
        matches = [item for item in page['tools'] if isinstance(item, dict) and item.get('name') == name]
        if len(matches) != 1:
            raise ValueError('IntelliJ symbol search is unavailable or ambiguous.')
        _schema(matches[0], self.operation)
        self.provenance['schema_sha256'] = digest(matches[0]['inputSchema'])
        self.tools = [name]


def _locations(result, paths):
    if not isinstance(result, dict) or result.get('isError'):
        raise ValueError('IntelliJ did not return supported structured results.')
    data = result.get('structuredContent')
    if data is None:
        content = result.get('content')
        if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict) or content[0].get('type') != 'text' or not isinstance(content[0].get('text'), str):
            raise ValueError('IntelliJ did not return supported structured results.')
        try:
            data = json.loads(content[0]['text'], object_pairs_hook=mcp_check._json_object,
                              parse_constant=mcp_check._json_number)
        except (ValueError, RecursionError):
            raise ValueError('IntelliJ did not return supported structured results.') from None
    if not isinstance(data, dict):
        raise ValueError('IntelliJ did not return supported structured results.')
    # SearchResult in JetBrains SearchToolset.kt uses `items` and `startLine`.
    # Compact `hits` are free text and cannot be safely attributed here.
    if 'hits' in data or set(data) - {'items', 'more', 'partialResultReason'}:
        raise ValueError('Compact IntelliJ results cannot be safely attributed.')
    rows = data.get('items', [])
    if not isinstance(rows, list) or len(rows) > 24:
        raise ValueError('IntelliJ returned unsupported or unbounded results.')
    hits = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('IntelliJ returned an unsupported location.')
        path, line = row.get('filePath'), row.get('startLine')
        if path not in paths or type(line) is not int or not 1 <= line <= 10000000:
            raise ValueError('IntelliJ returned an out-of-scope or invalid location.')
        item = dict(path=path, line=line)
        if item not in hits:
            hits.append(item)
    return hits


def _caller_locations(result, paths):
    if not isinstance(result, dict):
        raise ValueError('Unsupported call hierarchy response.')
    content = result.get('content')
    if result.get('isError') or not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict) or content[0].get('type') != 'text' or not isinstance(content[0].get('text'), str):
        raise ValueError('Unsupported call hierarchy response.')
    lines = content[0]['text'].splitlines()
    nodes = [line for line in lines if re.match(r'^\s*[│ ]*[├└]─ ', line)]
    if not nodes or len(nodes) > 26:
        raise ValueError('Unsupported call hierarchy response.')
    hits = []
    for node in nodes[1:]:
        if '… ' in node:
            continue
        match = re.search(r'\bfilePath=("(?:[^"\\]|\\.)*")(?=,|\])', node)
        if not match:
            continue
        path = json.loads(match.group(1))
        item = dict(path=path, line=None)
        if path in paths and item not in hits:
            hits.append(item)
    return hits


def query(project, commit, paths, request, revision, *, project_scope=None):
    root, endpoint, current = _binding(project, commit)
    if revision != current:
        raise ValueError('The IntelliJ binding changed. Inspect again.')
    if (not isinstance(paths, list) or not 1 <= len(paths) <= 64 or
            any(not isinstance(path, str) or any(c in path for c in '[]!{}') for path in paths) or
            len(set(paths)) != len(paths) or
            not isinstance(request, dict) or set(request) != {'operation', 'symbol', 'path', 'line', 'column'} or
            request['operation'] not in ('symbols', 'callers') or not isinstance(request['symbol'], str) or
            not (_SYMBOL if request['operation'] == 'symbols' else _FQN).fullmatch(request['symbol']) or request['path'] not in paths or
            any(type(request[k]) is not int or not 1 <= request[k] <= 10000000 for k in ('line', 'column'))):
        raise ValueError('Unsupported IntelliJ symbol request.')
    if request['operation'] == 'callers' and project_scope != current:
        raise ValueError('Caller lookup requires explicit project-wide inspection consent for this binding.')
    if request['operation'] == 'symbols' and any('/' not in path for path in paths):
        raise ValueError('Use module-relative paths. IntelliJ broadens bare filenames to recursive patterns.')
    for path in paths:
        source.safe_path(path)
    _snapshot(root, commit, paths)
    try:
        client = _Client(endpoint, request['operation'])
        client.discover()
        expected = 'search_symbol' if request['operation'] == 'symbols' else 'analyze_calls'
        if client.tools != [expected]:
            raise ValueError('The requested IntelliJ tool was not advertised.')
        if request['operation'] == 'symbols':
            result = client._post('tools/call', 3, dict(name='search_symbol', arguments=dict(
                q=request['symbol'], paths=paths, include_external=False, limit=24, projectPath=str(root))))
            hits = _locations(result, paths)
        else:
            result = client._post('tools/call', 3, dict(name='analyze_calls', arguments=dict(
                symbolFqn=request['symbol'], analysisKind='INCOMING_CALLS', depth=1,
                maxChildren=24, maxNodes=25, timeout=1000, projectPath=str(root))))
            hits = _caller_locations(result, paths)
    except (mcp_check._CheckError, http.client.HTTPException, OSError, ValueError) as error:
        raise ValueError('IntelliJ symbol query unavailable or unsupported.') from error
    if _binding(root, commit)[2] != revision:
        raise ValueError('The IntelliJ binding changed during the query.')
    _snapshot(root, commit, paths)
    if request['operation'] == 'callers':
        return dict(hits=hits, provenance=client.provenance, coverage='file-only' if hits else 'unknown', details='The IDE call hierarchy does not provide caller line locations.')
    return dict(hits=hits, provenance=client.provenance, coverage='partial', details='Name matches are candidates; IDE buffer and index state is operator asserted, not verified.')
