"""Bounded Claude Code v2 registry reader. Never start plugins or a marketplace."""
import os
from pathlib import Path

from tool_catalog.checks import digest
from . import integration


def location():
    override = os.environ.get('CLAUDE_CONFIG_DIR')
    try:
        root = Path(override) if override else Path.home() / '.claude'
    except RuntimeError:
        raise ValueError('Claude configuration root is unknown.') from None
    if not root.is_absolute():
        raise ValueError('Choose an absolute Claude configuration directory.')
    return root, 'claude-home-settings' if override else 'claude-user-settings'


def binding(version_stamp):
    root, source = location()
    return digest(dict(executable=version_stamp, root=str(root), source=source, schema=2))


def plugins(stream):
    from team_builder import mcp_sources as ms
    from team_builder.native_catalog import safe_label
    scanner = ms.JsonScanner(stream)
    records = []
    seen = set()

    def plugin(name):
        if not safe_label(name):
            raise ms.Unavailable()

        def installation():
            fields = {}
            scanner.object(lambda key: fields.update({key: scanner.string(limit=128)}),
                           selected=('scope', 'version'))
            scope = fields.get('scope')
            version = safe_label(fields.get('version'))
            if not version or scope not in ('user', 'project', 'local', 'managed') or len(records) >= 128:
                raise ms.Unavailable()
            # No path, repository association, account or activation is inferred.
            records.append(dict(name=name, version=version, scope=scope))
        scanner.array(installation)

    def section(key):
        seen.add(key)
        if key == 'version':
            scanner.literal(b'2')
        else:
            scanner.object(plugin, strict_keys=True)

    scanner.spaces()
    scanner.object(section, selected=('version', 'plugins'))
    scanner.spaces()
    if scanner.peek() != -1 or seen != {'version', 'plugins'}:
        raise ms.Unavailable()
    return records


def registry(path, *, metadata=False):
    from team_builder import mcp_sources as ms
    try:
        with os.fdopen(ms._open_local(path), 'rb', buffering=0) as stream:
            revision = ms._file_revision(path, os.fstat(stream.fileno()))
            rows = [] if metadata else plugins(stream)
            if revision != ms._file_revision(path, os.fstat(stream.fileno())):
                raise ms.Unavailable()
            return revision, rows
    except FileNotFoundError:
        return None, []
    except (OSError, ValueError, RuntimeError):
        raise ValueError('The installed plugin registry is unavailable or unsupported.') from None


def inspect(project, stamp, approved):
    from team_builder import native_catalog
    if approved is not True or not isinstance(stamp, str):
        raise ValueError('Approve inspection of the selected Claude registry and user settings.')

    def current():
        executable = integration.discover('claude')['executable']
        revision = integration.executable_stamp(executable) if executable else None
        if not revision or binding(revision) != stamp:
            raise ValueError('The selected Claude installation or configuration directory changed.')

    current()
    root, key = location()
    path = root / 'plugins' / 'installed_plugins.json'
    revision, rows = registry(path)
    settings = native_catalog.inspect(project, native_catalog.SOURCES[key])
    if registry(path, metadata=True)[0] != revision:
        raise ValueError('Plugin registry changed. Inspect again.')
    current()
    return dict(harness='claude', schema=2, stamp=stamp, source=key,
                registry='inspected' if revision else 'missing', registry_revision=revision,
                providers=[r for r in settings['records'] if r['kind'] in ('provider', 'model-selection')],
                settings=settings['state'], plugins=rows, authorization='none',
                coverage='partial', activation='unverified')
