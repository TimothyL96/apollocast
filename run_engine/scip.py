"""Bounded, read-only SCIP location queries. Do not start a build or load a plugin."""
import hashlib
import os
from functools import lru_cache
from pathlib import Path

from team_builder.mcp_sources import _open_local
from tool_catalog.checks import digest

LIMIT = 32 * 1024 * 1024
OPERATIONS = ('definitions', 'references', 'implementations')


def _varint(data, pos):
    value = 0
    for shift in range(0, 64, 7):
        if pos >= len(data):
            break
        byte = data[pos]
        pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError('Invalid SCIP integer')


def _fields(data):
    if not isinstance(data, memoryview):
        raise ValueError('Expected nested SCIP data')
    pos = 0
    while pos < len(data):
        tag, pos = _varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if not number or wire not in (0, 1, 2, 5):
            raise ValueError('Unsupported SCIP field')
        if wire == 0:
            value, pos = _varint(data, pos)
        else:
            size = 8 if wire == 1 else 4
            if wire == 2:
                size, pos = _varint(data, pos)
            if size > len(data) - pos:
                raise ValueError('Incomplete SCIP index')
            value = data[pos:pos + size]
            pos += size
        yield number, value


def _bytes(value):
    if not isinstance(value, memoryview) or len(value) > 8192:
        raise ValueError('Invalid SCIP string')
    return value.tobytes()


def _span(fields, record):
    for key, size in ((8, 3), (9, 4)):
        if key in fields:
            values = dict(_fields(fields[key]))
            return tuple(values.get(i, 0) for i in range(1, size + 1))
    packed = fields.get(1, b'')
    if isinstance(packed, int):
        values = []
        for key, value in _fields(record):
            if key == 1:
                if not isinstance(value, int) or len(values) == 4:
                    raise ValueError('Ambiguous SCIP position')
                values.append(value)
        if len(values) < 3:
            raise ValueError('Missing SCIP position')
        return tuple(values)
    pos, result = 0, []
    while pos < len(packed) and len(result) < 5:
        value, pos = _varint(packed, pos)
        result.append(value)
    if len(result) not in (3, 4):
        raise ValueError('Missing SCIP position')
    return tuple(result)


@lru_cache(maxsize=1)
def _documents(raw):
    # Only cache immutable serialized documents. A query always starts with
    # its own allowlist, including when another member used this same index.
    documents = {}
    for key, value in _fields(memoryview(raw)):
        if key != 2:
            continue
        path = next((_bytes(v).decode() for k, v in _fields(value) if k == 1), None)
        if not path or path in documents or len(documents) >= 50000:
            raise ValueError('Ambiguous SCIP document')
        documents[path] = value
    if not documents:
        raise ValueError('No SCIP documents')
    return documents


def _query(documents, paths, request):
    occurrences, implements = [], {}
    target = set()
    row, column = request['line'] - 1, request['column'] - 1
    for path in sorted(paths):
        if path not in documents:
            continue
        doc = documents[path]
        encoding = next((v for k, v in _fields(doc) if k == 6), 0)
        for key, value in _fields(doc):
            if key not in (2, 3):
                continue
            if len(value) > 1024 * 1024:
                raise ValueError('SCIP record too large')
            fields = dict(_fields(value))
            name = _bytes(fields.get(2 if key == 2 else 1, memoryview(b'')))
            if not name:
                continue
            symbol = (path if name.startswith(b'local ') else None, name)
            if key == 3:
                for field, relation in _fields(value):
                    if field == 4:
                        link = dict(_fields(relation))
                        if link.get(3) == 1:
                            implements.setdefault((None, _bytes(link[1])), set()).add(symbol)
                continue
            span = _span(fields, value)
            if any(type(n) is not int or not 0 <= n <= 2147483647 for n in span):
                raise ValueError('Invalid SCIP position')
            line, start = span[:2]
            end_line, end = (line, span[2]) if len(span) == 3 else span[2:]
            if (end_line, end) < (line, start):
                raise ValueError('Reversed SCIP position')
            if len(occurrences) >= 100000:
                raise ValueError('SCIP query exceeds the occurrence limit')
            occurrences.append((symbol, path, line + 1, bool(fields.get(3, 0) & 1)))
            if path == request['path'] and (line, start) <= (row, column) < (end_line, end):
                if encoding != 2:
                    raise ValueError('Select a SCIP index with explicit UTF-16 positions')
                target.add(symbol)
    if len(target) != 1:
        return dict(coverage='ambiguous' if target else 'unresolved', hits=[])
    symbol = target.pop()
    operation = request['operation']
    selected = implements.get(symbol, set()) if operation == 'implementations' else {symbol}
    matches = sorted({(path, line) for key, path, line, definition in occurrences
                      if key in selected and definition == (operation != 'references')})
    return dict(coverage='truncated' if len(matches) > 24 else 'partial' if matches else 'no-match',
                hits=[dict(path=path, line=line) for path, line in matches[:24]],
                missing_documents=len(paths - documents.keys()))


def _artifact(project, commit):
    path = Path(project) / 'index.scip'
    if os.environ.get('APOLLO_SCIP_COMMIT') != commit:
        raise ValueError('Bind index.scip to this project commit before use.')
    with os.fdopen(_open_local(path), 'rb') as stream:
        raw = stream.read(LIMIT + 1)
    checksum = hashlib.sha256(raw).hexdigest()
    if len(raw) > LIMIT or checksum != os.environ.get('APOLLO_SCIP_SHA256'):
        raise ValueError('The SCIP index exceeds 32 MiB or differs from the operator pin.')
    build = os.environ.get('APOLLO_SCIP_BUILD', '')
    if not build.strip() or len(build) > 256:
        raise ValueError('Pin the generator version and build input identity in APOLLO_SCIP_BUILD.')
    return raw, dict(artifact=checksum, build=digest(build), commit=commit, reader=1)


def inventory(project, commit):
    try:
        raw, identity = _artifact(project, commit)
        _documents(raw)
        return dict(available=True, operations=list(OPERATIONS), revision=digest(identity),
                    reason='Pinned index.scip · operator-declared build identity', identity=identity)
    except (OSError, ValueError, TypeError, OverflowError, IndexError):
        return dict(available=False, operations=[], revision=None,
                    reason='Check index.scip format and the commit, build and SHA-256 pins.')


def query(project, commit, paths, request, revision):
    try:
        raw, identity = _artifact(project, commit)
        if digest(identity) != revision or request['operation'] not in OPERATIONS:
            raise ValueError('SCIP source or operation changed')
        return _query(_documents(raw), set(paths), request)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, IndexError):
        raise ValueError('Unable to resolve this bounded SCIP query. Check format, pins and UTF-16 positions.') from None
