"""A single-file Claude report skill. Never load an external directory."""
import hashlib
import os
import re
import stat

from team_builder import shared_guidance
from . import claude, integration


def enabled():
    return os.environ.get('APOLLO_CLAUDE_SKILL_VERSION') == claude.VERSION


def freeze(db, ref):
    if not enabled():
        raise ValueError('Native skills are disabled. Qualify the pinned Claude route before explicit opt-in.')
    resource, = shared_guidance.freeze(db, {}, {}, [ref])['resources']
    if resource['kind'] != 'skill' or len(resource['files']) != 1:
        raise ValueError('Native activation requires a self-contained SKILL.md without supporting files.')
    file, = resource['files']
    # Regenerate metadata. Never pass through extension-supplied YAML, tool
    # grants, hooks, substitutions or shell preprocessing.
    text = file['text'].replace('\r\n', '\n')
    header, sep, body = text.partition('\n---\n')
    if (not sep or not re.fullmatch(r'---\nname: [a-z0-9-]{1,64}\ndescription: [a-zA-Z0-9][a-zA-Z0-9 .,()-]{0,199}', header)
            or not body.strip() or any(c in body for c in ('!', '$', '\x00', '\r', '](', '{{', chr(96)))):
        raise ValueError('Use name and description only, followed by plain skill text without commands or references.')
    path = integration.discover('claude')['executable']
    stamp = integration.executable_stamp(path) if path else None
    if not stamp:
        raise ValueError('Select an installed Claude Code executable before approving a native skill.')
    name = 'apollo-' + hashlib.sha256(text.encode()).hexdigest()[:16]
    content = ('---\nname: ' + name + '\ndescription: Approved report instructions\n'
               'disable-model-invocation: true\n---\n' + body + '\n\n$ARGUMENTS\n')
    return dict(ref=ref, revision=resource['revision'], name=name, source=resource['name'],
                version=claude.VERSION, executable_revision=stamp, content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(), tools=[], hooks=[], dependencies=[])


def require_current(db, job, seat):
    if 'native_skill' not in job:
        return
    approved = job['native_skill']
    if (job['kind'] != 'harness' or seat['effective'].get('harness') != 'claude' or
            any(key in job for key in ('mcp', 'acceptance', 'managed_reply', 'fresh_action', 'request_payload'))
            or approved != freeze(db, approved['ref'])):
        raise ValueError('The selected skill, executable or job authority changed. Preview and approve again.')


def stage(cwd, skill):
    root = cwd.parent / 'approved-skill'
    current = root
    try:
        root.mkdir(mode=0o700)
        for component in ('.claude', 'skills', skill['name']):
            current = current / component
            current.mkdir(mode=0o700)
        with (current / 'SKILL.md').open('xb') as stream:
            stream.write(skill['content'].encode())
    except OSError:
        raise ValueError('Unable to create a private skill directory.') from None
    return root


def intact(cwd, skill):
    current = cwd.parent / 'approved-skill'
    try:
        for component in ('.claude', 'skills', skill['name'], 'SKILL.md'):
            info = current.lstat()
            if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                    or os.listdir(current) != [component]):
                return False
            current = current / component
        info = current.lstat()
        return (stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400
                and info.st_nlink == 1 and info.st_size == len(skill['content'].encode())
                and current.read_bytes() == skill['content'].encode())
    except OSError:
        return False
