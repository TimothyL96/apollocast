"""Explicit local guidance resources; neither native installation nor tool authority.

External resources are references, never a recursive scan or a copied home.
Only selected bounded text files enter a frozen managed prompt. Owned edits
create a new private revision rather than overwrite an existing source.
"""

from contextlib import ExitStack
import hashlib
import json
import os
import re
import stat
import uuid
from pathlib import Path, PurePosixPath

from orchestrate import STATE
from tool_catalog.checks import digest
from . import guidance_links, guidance_paths, mcp_sources as ms
from .run_evidence import PRIVATE_BLOCK, PRIVATE_LINE, TOKEN, CONTROLS

MAX_FILES = 12
MAX_BYTES = 24 * 1024
MAX_REFS = 8
MAX_RESOURCES = 64
REF = re.compile(r'g-[a-f0-9]{32}\Z')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z')
PART = re.compile(r'[A-Za-z0-9][A-Za-z0-9_. -]{0,95}\Z')
DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]) *(?:\.|$)', re.I)
TEXT_SUFFIXES = {'.md', '.txt', '.rst', '.py', '.js', '.ts', '.sh', '.ps1', '.csv', '.svg'}
SENSITIVE = {'.git', '.ssh', '.aws', '.azure', '.gnupg', '.kube', '.env', '.netrc', 'credentials', 'secrets',
             'auth.json', 'settings.json', 'config.toml', 'id_rsa', 'id_ed25519'}
DELIVERY = 'approved-user-turn-text-v1'
REQUESTS = {
    'shared-guidance': (),
    'shared-guidance-compose': ('team', 'seat', 'task', 'approved'),
    'shared-guidance-inspect': ('root', 'kind', 'name', 'files', 'approved'),
    'shared-guidance-register': ('root', 'kind', 'name', 'files', 'digest', 'approved'),
    'shared-guidance-author': ('kind', 'name', 'files', 'ref', 'revision', 'approved'),
    'shared-guidance-import': ('ref', 'revision', 'approved'),
    'shared-guidance-view': ('ref', 'revision', 'approved'),
    'shared-guidance-forget': ('ref', 'revision'),
    'shared-guidance-setup': ('ref', 'revision', 'harness', 'scope', 'approved'),
    'shared-guidance-link': ('ref', 'revision', 'digest', 'approved'),
    'shared-guidance-unlink': ('ref', 'revision', 'digest', 'approved'),
}


def refs(value):
    if (not isinstance(value, list) or len(value) > MAX_REFS or
            any(not isinstance(ref, str) or not REF.fullmatch(ref) for ref in value) or len(set(value)) != len(value)):
        raise ValueError('Select unique shared guidance resources (at most eight per scope)')
    return list(value)


def relative(value):
    if not isinstance(value, str) or len(value) > 240 or '\\' in value or TOKEN.search(value):
        raise ValueError('Choose a portable relative guidance file path')
    path = PurePosixPath(value)
    if (path.as_posix() != value or not path.parts or path.is_absolute() or len(path.parts) > 6 or
            any(not PART.fullmatch(p) or DEVICE.match(p) or p.casefold() in SENSITIVE or p.endswith(('.', ' '))
                for p in path.parts) or path.suffix.lower() not in TEXT_SUFFIXES):
        raise ValueError('Only explicit, non-hidden relative text guidance files are supported')
    return value


def shape(kind, name, files):
    if (kind not in ('instruction', 'skill') or not isinstance(name, str) or not NAME.fullmatch(name) or
            DEVICE.match(name) or name.endswith('.') or TOKEN.search(name)):
        raise ValueError('Choose an instruction or skill and a simple resource name')
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError('Select one to twelve explicit files')
    paths = [relative(f) for f in files]
    if len({p.casefold() for p in paths}) != len(paths):
        raise ValueError('Duplicate guidance file path')
    names = {p.casefold() for p in paths}
    if any(str(parent).casefold() in names for path in paths for parent in PurePosixPath(path).parents):
        raise ValueError('A selected file cannot also be a directory')
    if kind == 'skill' and paths[0] != 'SKILL.md':
        raise ValueError('A skill must start with its root SKILL.md; select supporting files explicitly')
    if kind == 'instruction' and (len(paths) != 1 or PurePosixPath(paths[0]).suffix.lower() not in ('.md', '.txt', '.rst')):
        raise ValueError('An instruction resource is one text instruction file')
    return paths


def root_path(value):
    if not isinstance(value, str) or not 0 < len(value) <= 2048 or CONTROLS.search(value):
        raise ValueError('Choose an absolute local guidance root')
    try:
        path = Path(value).expanduser()
    except RuntimeError:
        raise ValueError('The selected local root could not be expanded') from None
    if (not path.is_absolute() or path.anchor.startswith(('//', '\\\\')) or '..' in path.parts or
            any(p.casefold() in SENSITIVE for p in path.parts[1:]) or path == Path(path.anchor)):
        raise ValueError('Choose a specific local guidance root, not a credential or filesystem root')
    return path


def stamp(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, 'st_file_attributes', 0) & 0x400 or info.st_size > MAX_BYTES):
        raise ValueError('Guidance must be a bounded regular local file, not a link')
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def text_content(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError('Guidance files must be nonempty bounded UTF-8 text')
    try:
        text = raw.decode('utf-8')
    except UnicodeError:
        raise ValueError('Binary or non-UTF-8 guidance is unsupported; no files were executed') from None
    if CONTROLS.search(text.replace("\r\n", "\n")) or PRIVATE_BLOCK.search(text) or PRIVATE_LINE.search(text) or TOKEN.search(text):
        raise ValueError('Guidance contains a recognized sensitive or unsafe text pattern; remove it before selection')
    # Pattern checks are not a guarantee that arbitrary personal text is secret-free.
    return text


def read_selected(root, paths):
    entries, total = [], 0
    try:
        for rel in paths:
            path = root / rel
            with os.fdopen(ms._open_local(path), 'rb', buffering=0) as handle:
                before = stamp(os.fstat(handle.fileno()))
                data = handle.read(MAX_BYTES + 1)
                if stamp(os.fstat(handle.fileno())) != before or len(data) != before[2]:
                    raise ValueError('Guidance changed during inspection')
            with os.fdopen(ms._open_local(path), 'rb', buffering=0) as handle:
                if stamp(os.fstat(handle.fileno())) != before:
                    raise ValueError('Guidance changed during inspection')
            total += len(data)
            if total > MAX_BYTES:
                raise ValueError('Selected resource exceeds 24 KiB')
            entries.append(dict(path=rel, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                                identity=digest(before), text=text_content(data)))
        # Check the entire explicitly selected set, including earlier files.
        for entry in entries:
            with os.fdopen(ms._open_local(root / entry["path"]), "rb", buffering=0) as handle:
                if digest(stamp(os.fstat(handle.fileno()))) != entry["identity"]:
                    raise ValueError("Guidance changed during inspection")
    except (OSError, ms.Unavailable):
        raise ValueError('Selected guidance is missing, linked, changed or inaccessible') from None
    return entries


def metadata(entries):
    return [{k: v for k, v in entry.items() if k != 'text'} for entry in entries]


def dependency_preview(entries):
    """Count simple inline Markdown links without opening or disclosing their targets."""
    selected = {entry['path'] for entry in entries}
    linked, omitted, unknown = set(), 0, 0
    for entry in entries:
        path = PurePosixPath(entry['path'])
        if path.suffix.lower() != '.md':
            continue
        for match in re.finditer(r'\]\(([^()\r\n]{1,512})\)', entry['text']):
            target = match.group(1).split('#', 1)[0].strip()
            if not target:
                continue
            try:
                candidate = relative((path.parent / target).as_posix())
            except ValueError:
                unknown += 1
                continue
            if candidate in selected:
                linked.add(candidate)
            else:
                omitted += 1
    return dict(coverage='simple-inline-markdown-only', selected=sorted(linked),
                unselected_links=omitted, unsupported_links=unknown)


def check_skill(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise ValueError('A skill requires a root SKILL.md front matter block')
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == '---'), None)
    if end is None or not all(any(re.match(r'^' + key + r':\s*\S', line) for line in lines[1:end])
                             for key in ('name', 'description')):
        raise ValueError('A skill requires name and description front matter; native recognition is unverified')
    names = [line[5:].strip() for line in lines[1:end] if line.startswith('name:')]
    if len(names) != 1:
        raise ValueError('Choose one unambiguous skill name in the front matter')
    name = names[0]
    if len(name) > 1 and name[0] in ('"', "'") and name[-1] == name[0]:
        name = name[1:-1]
    # Only compare a simple scalar. Complex YAML remains unverified.
    return name.casefold() if NAME.fullmatch(name) else None


def snapshot(root, kind, name, paths, *, ref=None, origin='reference', imported_from=None):
    entries = read_selected(root, paths)
    if kind == 'skill':
        check_skill(entries[0]['text'])
    locator = digest([str(root), kind, name, paths])
    doc = dict(ref=ref or 'g-' + locator[:32], kind=kind, name=name, origin=origin,
               root=str(root), files=metadata(entries))
    if imported_from is not None:
        doc['imported_from'] = imported_from
    doc['revision'] = digest(doc)
    return doc, entries


def documents(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_guidance'").fetchone():
        return {}
    return {ref: json.loads(doc) for ref, doc in db.execute('SELECT ref,document FROM shared_guidance ORDER BY ref')}


def resolve(doc):
    paths = shape(doc['kind'], doc['name'], [f['path'] for f in doc['files']])
    current, entries = snapshot(root_path(doc['root']), doc['kind'], doc['name'],
                                paths, ref=doc['ref'], origin=doc['origin'], imported_from=doc.get('imported_from'))
    if doc != current:
        raise ValueError('Shared guidance changed. Inspect, register and preview it again.')
    return entries


def public(doc, *, check=False):
    item = {k: v for k, v in doc.items() if k != 'root'}
    item['state'] = 'registered'
    if check:
        try:
            resolve(doc)
        except ValueError:
            item['state'] = 'stale-or-unavailable'
    return item


def lookup(db, ref, revision):
    refs([ref])
    doc = documents(db).get(ref)
    if not doc or revision != doc['revision']:
        raise ValueError('Shared guidance registration is missing or changed')
    return doc


def freeze(db, team, seat, job_refs):
    """Exact content, order and source identity. No path or permission grant in the prompt."""
    sources = [('team', team.get('guidance', [])), ('seat', seat.get('guidance', [])), ('task', job_refs)]
    if not any(items for _, items in sources):
        return None
    saved = documents(db)
    resources, selected, seen, labels, total = [], [], {}, {}, 0
    for layer, items in sources:
        for ref in refs(items):
            doc = saved.get(ref)
            if doc is None:
                raise ValueError('Selected guidance is not registered in this project; resolve the profile reference')
            entries = resolve(doc)
            content = digest([[f['path'], f['sha256']] for f in entries])
            label = (doc['kind'], doc['name'].casefold())
            if label in labels and labels[label] != content:
                raise ValueError('Conflicting shared guidance names; select only one revision')
            labels[label] = content
            if doc['kind'] == 'skill':
                declared = check_skill(entries[0]['text'])
                if declared and labels.setdefault(('skill-manifest', declared), content) != content:
                    raise ValueError('Conflicting skill names in selected manifests. Select one revision.')
            key = (doc['kind'], content)
            selected.append(dict(layer=layer, ref=ref, revision=doc['revision']))
            if key in seen:
                continue
            seen[key] = ref
            total += sum(f['bytes'] for f in entries)
            if total > MAX_BYTES or len(resources) >= MAX_REFS:
                raise ValueError('Combined shared guidance exceeds eight resources or 24 KiB')
            resources.append(dict(ref=ref, revision=doc['revision'], kind=doc['kind'], name=doc['name'],
                                  origin=doc['origin'], files=entries))
    return dict(version=1, delivery=DELIVERY, selection=selected, resources=resources)


def require_current(db, plan, job, seat):
    if job['kind'] == 'tool' or 'acceptance' in job or 'merge' in job:
        if 'guidance' in job:
            raise ValueError('This job route cannot receive shared guidance')
        return
    if 'guidance' not in job:
        if plan['assignment']['team'].get('guidance') or seat.get('guidance'):
            raise ValueError('The job is missing its required shared guidance manifest')
        return
    approved = job['guidance']
    if not isinstance(approved, dict) or approved.get('delivery') != DELIVERY:
        raise ValueError('Unsupported approved guidance delivery')
    task = [item['ref'] for item in approved['selection'] if item['layer'] == 'task']
    expected = freeze(db, plan['assignment']['team'], seat, task)
    if approved != expected:
        raise ValueError('Shared guidance differs from frozen approval. Preview the plan again.')


def projection(manifest):
    if not manifest:
        return None
    return dict(version=manifest['version'], delivery=manifest['delivery'], selection=manifest['selection'],
                resources=[{**r, 'files': metadata(r['files'])} for r in manifest['resources']],
                native_activation='unverified', precedence='user-turn text only; ambient native policy/precedence is route-specific')


def composition(manifest):
    """A metadata-only explanation of exact selection and deduplication.

    Keep the frozen v1 manifest/projection unchanged: historical approval and
    dispatch digests must remain readable. Duplicate aliases retain provenance.
    """
    if manifest is None:
        return dict(digest=None, guidance=None, layers=[], native_activation='not-selected')
    # resolve() has already validated each ref; repeated selections are listed
    # even when only one payload is actually delivered.
    retained = {resource['ref'] for resource in manifest['resources']}
    seen = set()
    layers = []
    for item in manifest['selection']:
        key = item['ref']
        layers.append(dict(item, disposition='supplied-once' if key in retained and key not in seen else 'deduplicated'))
        seen.add(key)
    return dict(digest=digest(manifest), guidance=projection(manifest), layers=layers,
                dependencies=[dict(ref=r['ref'], **dependency_preview(r['files'])) for r in manifest['resources']],
                native_activation='unverified', coverage='selected-files-only; dependencies and native recognition unverified')


def prompt(manifest):
    return [dict(name=r['name'], kind=r['kind'], files={f['path']: f['text'] for f in r['files']})
            for r in manifest['resources']]


def owned_write(project, files, expected_identity):
    """Create a fresh private revision with no overwrite or symlink traversal."""
    if not guidance_paths.author_supported(project):
        raise ValueError('Private file creation is unavailable here. Use external guidance references.')
    name = 'shared-guidance'
    revision = uuid.uuid4().hex
    root = project / STATE / name / revision
    root_path(str(root))
    try:
        with ExitStack() as stack:
            def pin(path, part=None):
                return stack.enter_context(guidance_paths.directory(path, part, writing=True))
            directory = pin(project)
            info = guidance_paths.info(directory)
            if (info.st_dev, info.st_ino) != expected_identity:
                raise ms.Unavailable()
            state = pin(directory, STATE.as_posix())
            guidance_paths.mkdir(state, name, existing=True)
            base = pin(state, name)
            guidance_paths.mkdir(base, revision)
            parents = {PurePosixPath('.'): pin(base, revision)}
            for rel, value in files.items():
                path = PurePosixPath(rel)
                for child in reversed(path.parents):
                    if child not in parents:
                        parent = parents[child.parent]
                        guidance_paths.mkdir(parent, child.name)
                        parents[child] = pin(parent, child.name)
                guidance_paths.create_file(parents[path.parent], path.name, value)
    except (OSError, ms.Unavailable):
        raise ValueError('Cannot create a private revision. Check project access, links and path conflicts.') from None
    return root


def native_target_state(target, selected, *, skill):
    """Consent-scoped metadata of a single default target, without following links."""
    if target == selected:
        return 'native-path-selected'
    if os.name == 'nt':
        try:
            with guidance_paths.directory(target.parent) as parent:
                info = guidance_paths.info(parent, target.name)
            return 'conflict' if guidance_paths.unredirected(info) else 'unknown-redirected-target'
        except FileNotFoundError:
            return 'missing'
        except (OSError, ms.Unavailable):
            return 'unknown-inaccessible'
    if os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW'):
        return 'unsupported-target-inspection'
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(target.anchor, flags)
    try:
        for index, part in enumerate(target.parts[1:], start=1):
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return 'missing'
            last = index == len(target.parts) - 1
            link_position = last if not skill else index == len(target.parts) - 2
            if stat.S_ISLNK(info.st_mode):
                if not link_position:
                    return 'unknown-redirected-ancestor'
                value = os.readlink(part, dir_fd=fd)
                if '..' in Path(value).parts:
                    return 'unknown-redirected-target'
                parent = Path(*target.parts[:index])
                destination = Path(os.path.normpath(str(parent / value)))
                expected = selected.parent if skill else selected
                return 'linked-path-only' if destination == expected else 'conflict'
            if last:
                return 'conflict'  # Never open a different native file to guess equivalence.
            if not stat.S_ISDIR(info.st_mode):
                return 'conflict'
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
    except OSError:
        return 'unknown-inaccessible'
    finally:
        os.close(fd)
    return 'unknown'


def link_source_current(directory, source, entry):
    """Recheck the path a relative link will resolve from the pinned project."""
    def controlled(info):
        return info.st_uid == os.geteuid() and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)

    try:
        with ExitStack() as stack:
            if not controlled(os.fstat(directory)):
                return False
            for part in source.parts[:-1]:
                directory = stack.enter_context(guidance_paths.directory(directory, part))
                if not controlled(os.fstat(directory)):
                    return False
            info = guidance_paths.info(directory, source.name)
            return controlled(info) and digest(stamp(info)) == entry['identity']
    except (OSError, ValueError, ms.Unavailable):
        return False


def project_link(project, doc, state, entries, alternatives):
    """One opt-in POSIX file reference. Never link a whole external directory."""
    from .projects import identity

    if (os.name != 'posix' or not hasattr(os, 'O_NOFOLLOW') or os.symlink not in os.supports_dir_fd or
            doc['origin'] != 'owned' or doc['kind'] != 'instruction' or state != 'missing'):
        return None
    root = Path(doc['root'])
    source = root / doc['files'][0]['path']
    if (root.parent != project / STATE / 'shared-guidance' or not re.fullmatch(r'[a-f0-9]{32}', root.name) or
            source.suffix.lower() != '.md'):
        return None
    # Keep potential native imports out of this single-file approval.
    if len(entries) != 1 or '@' in entries[0]['text']:
        return None
    with guidance_paths.directory(project) as directory:
        if not link_source_current(directory, source.relative_to(project), entries[0]):
            return None
    # Do not install beside an existing local override or a competing project instruction.
    if {item['target'] for item in alternatives if item['state'] == 'missing'} != {'CLAUDE.local.md', '.claude/CLAUDE.md'}:
        return None
    return dict(project=str(project), project_identity=list(identity(project)), source=source.relative_to(project).as_posix(),
                target='CLAUDE.md', harness='claude', scope='project', revision=doc['revision'])


def link_instruction(project, doc, approval, expected_identity, db, *, undo=False):
    from . import mcp_inventory
    from .store import Conflict

    with guidance_paths.directory(project) as directory:
        info = os.fstat(directory)
        if (info.st_dev, info.st_ino) != expected_identity:
            raise Conflict('Project changed. Inspect the instruction again.')
        if undo:
            return guidance_links.remove(db, directory, doc, approval)
        preview = setup_preview(project, doc, 'claude', 'project')
        if preview['state'] == 'linked-path-only':
            receipt = guidance_links.inspect(db, directory, doc)
            if receipt and receipt['approval'] == approval:
                return dict(state='linked-path-only', target=receipt['target'], source=receipt['source'],
                            revision=doc['revision'], native_activation='unverified', unchanged=True)
        link = preview.get('link')
        if not link or approval != digest(link):
            raise Conflict('Link preview changed or unavailable. Inspect the instruction again.')
        mcp_inventory.check_project(project, expected_identity)
        entry = resolve(doc)[0]
        if not link_source_current(directory, Path(link['source']), entry):
            raise Conflict('Instruction ownership or source changed. Inspect the instruction again.')
        try:
            # Creation with a pinned parent fails atomically if a file or dangling link won the race.
            guidance_links.create(db, directory, doc, link)
        except FileExistsError:
            raise Conflict('CLAUDE.md already exists. No file was replaced.') from None
        except OSError:
            raise ValueError('The selected project does not permit this local link.') from None
    return dict(state='linked-path-only', target=link['target'], source=link['source'],
                revision=doc['revision'], native_activation='unverified')


def setup_preview(project, doc, harness, scope):
    if scope not in ('user', 'project') or harness not in ('codex', 'claude', 'copilot', 'opencode', 'cline'):
        raise ValueError('Choose a listed native harness and scope')
    entries = resolve(doc)
    # Documented candidates only, no automatic native mutation or reload.
    user_skill = {'codex': '~/.agents/skills', 'claude': '~/.claude/skills', 'copilot': '~/.agents/skills',
                  'opencode': '~/.config/opencode/skills', 'cline': '~/.cline/skills'}
    project_skill = {'codex': '.agents/skills', 'claude': '.claude/skills', 'copilot': '.github/skills',
                     'opencode': '.opencode/skills', 'cline': '.cline/skills'}
    user_instruction = {'codex': '~/.codex/AGENTS.md', 'claude': '~/.claude/CLAUDE.md',
                        'copilot': '~/.copilot/copilot-instructions.md', 'cline': '~/.agents/AGENTS.md'}
    project_instruction = {'codex': 'AGENTS.md', 'claude': 'CLAUDE.md', 'copilot': '.github/copilot-instructions.md',
                           'opencode': 'AGENTS.md', 'cline': 'AGENTS.md'}
    if doc['kind'] == 'skill':
        base = (user_skill if scope == 'user' else project_skill).get(harness)
        target = base + '/' + doc['name'] + '/SKILL.md' if base else None
    else:
        target = (user_instruction if scope == 'user' else project_instruction).get(harness)
    state = 'unsupported' if target is None else 'uninspected'
    source = Path(doc['root']) / doc['files'][0]['path']
    if target is not None:
        native = Path(target).expanduser() if scope == 'user' else project / target
        state = native_target_state(native, source, skill=doc['kind'] == 'skill')
    elif harness == 'opencode' and scope == 'user' and doc['kind'] == 'instruction':
        target, state = '~/.config/opencode/opencode.json (instructions references)', 'manual-configuration'
    alternatives = []
    if doc['kind'] == 'instruction' and scope == 'project':
        candidates = {'claude': ('CLAUDE.local.md', '.claude/CLAUDE.md'), 'codex': ('AGENTS.override.md',),
                      'copilot': ('AGENTS.md',)}
        alternatives = [dict(target=path, state=native_target_state(project / path, source, skill=False))
                        for path in candidates.get(harness, ())]
    link = project_link(project, doc, state, entries, alternatives) if (harness, scope) == ('claude', 'project') else None
    resolve(doc)  # Recheck the source after inspecting the target.
    return dict(resource=public(doc), harness=harness, scope=scope, target=target, state=state,
                source_root=doc['root'], apply_supported=bool(link), link=link,
                link_digest=digest(link) if link else None,
                selected_files=metadata(entries), dependencies=dependency_preview(entries), alternatives=alternatives,
                dependency_coverage='explicit selected files only; no recursive dependency discovery',
                native_activation='unverified',
                link_scope='whole directory; unselected files would not be confined' if doc['kind'] == 'skill' else 'single instruction file',
                authentication='native account only; no credential transfer',
                precedence='Default path candidate only; environment overrides, native load order and mandatory policy remain unverified.',
                reload='Review the selected native client and its documented reload requirements; Apollo does not reload sessions.',
                action=('Apollo checks the instruction only at link creation. Direct file edits can change future native instructions. '
                        'Saving a new revision or forgetting the registration leaves this link in place. '
                        'Keep it out of commits. To undo, verify the destination and remove only the CLAUDE.md symlink.'
                        if link else 'Review competing or inaccessible project instruction paths in the native client.'
                        if any(item['state'] != 'missing' for item in alternatives)
                        else 'A link requires one owned Markdown instruction without @ references on a POSIX path '
                        'owned by this user and protected from group and other writes. '
                        if (harness, scope, state, doc['kind']) == ('claude', 'project', 'missing', 'instruction')
                        else 'Review the target in the native client. Apollo will not change this path. '
                        'Managed guidance delivery does not require a native link.'))


def perform(project, action, args, *, expected_identity=None):
    from . import mcp_inventory
    from .projects import identity
    from .store import database, Conflict

    if not isinstance(args, dict) or args.keys() != set(REQUESTS[action]):
        raise ValueError('Unexpected shared guidance request fields')
    expected_identity = identity(project) if expected_identity is None else expected_identity
    mcp_inventory.check_project(project, expected_identity)
    if 'approved' in args and args['approved'] is not True:
        raise ValueError('Explicit local guidance consent is required')
    if action in ('shared-guidance-link', 'shared-guidance-unlink'):
        if os.name != 'posix':
            raise ValueError('Project instruction links require POSIX path controls.')
        with database(project) as db:
            db.execute('BEGIN IMMEDIATE')
            doc = lookup(db, args['ref'], args['revision'])
            return link_instruction(project, doc, args['digest'], expected_identity, db,
                                    undo=action == 'shared-guidance-unlink')
    if action == 'shared-guidance':
        with database(project, read_only=True) as db:
            saved = documents(db)
        result = [dict(public(doc, check=True), source_root=doc['root']) for doc in saved.values()]
        mcp_inventory.check_project(project, expected_identity)
        return dict(resources=result, delivery=DELIVERY, author_supported=guidance_paths.author_supported(project))
    if action == 'shared-guidance-compose':
        with database(project, read_only=True) as db:
            manifest = freeze(db, {'guidance': refs(args['team'])}, {'guidance': refs(args['seat'])}, refs(args['task']))
        mcp_inventory.check_project(project, expected_identity)
        return composition(manifest)
    if action in ('shared-guidance-inspect', 'shared-guidance-register'):
        paths = shape(args['kind'], args['name'], args['files'])
        doc, _ = snapshot(root_path(args['root']), args['kind'], args['name'], paths)
        if action == 'shared-guidance-inspect':
            with database(project, read_only=True) as db:
                previous = documents(db).get(doc['ref'])
            mcp_inventory.check_project(project, expected_identity)
            return dict(resource=public(doc), digest=digest([doc, previous]))
    if action in ('shared-guidance-view', 'shared-guidance-setup'):
        with database(project, read_only=True) as db:
            doc = lookup(db, args['ref'], args['revision'])
            if action == 'shared-guidance-setup':
                result = setup_preview(project, doc, args['harness'], args['scope'])
                if (os.name == 'posix' and result['state'] == 'linked-path-only' and
                        args['harness'] == 'claude' and args['scope'] == 'project' and doc['kind'] == 'instruction'):
                    with guidance_paths.directory(project) as directory:
                        receipt = guidance_links.inspect(db, directory, doc)
                    if receipt:
                        result.update(undo_digest=digest(receipt), action='Apollo created this project link. '
                                      'Remove it before revising or forgetting this instruction to keep managed undo.')
            else:
                result = dict(resource=public(doc), files=resolve(doc))
        mcp_inventory.check_project(project, expected_identity)
        return result
    with database(project) as db:
        db.execute('BEGIN IMMEDIATE')
        mcp_inventory.check_project(project, expected_identity)
        db.execute('CREATE TABLE IF NOT EXISTS shared_guidance (ref TEXT PRIMARY KEY, document TEXT NOT NULL)')
        current = documents(db)
        if action == 'shared-guidance-forget':
            lookup(db, args['ref'], args['revision'])
            db.execute('DELETE FROM shared_guidance WHERE ref=?', (args['ref'],))
            return dict(forgotten=args['ref'])
        if action == 'shared-guidance-register':
            if digest([doc, current.get(doc['ref'])]) != args['digest']:
                raise Conflict('Guidance or registration changed after inspection')
            resolve(doc)
        elif action in ('shared-guidance-author', 'shared-guidance-import'):
            imported_from = None
            if action == 'shared-guidance-import':
                original = lookup(db, args['ref'], args['revision'])
                if original['origin'] != 'reference':
                    raise ValueError('Choose an external reference to import')
                entries = resolve(original)
                imported_from = dict(ref=original['ref'], revision=original['revision'])
                args = dict(kind=original['kind'], name=original['name'], ref=None, revision=None,
                            files={entry['path']: entry['text'] for entry in entries})
            if not isinstance(args['files'], dict):
                raise ValueError('Provide explicit named text files')
            paths = shape(args['kind'], args['name'], list(args['files']))
            if any(not isinstance(v, str) for v in args['files'].values()):
                raise ValueError('Owned guidance files must be text')
            data = {p: args['files'][p].encode('utf-8') for p in paths}
            if sum(map(len, data.values())) > MAX_BYTES:
                raise ValueError('Owned guidance exceeds 24 KiB')
            for value in data.values():
                text_content(value)
            if args['kind'] == 'skill':
                check_skill(data['SKILL.md'].decode('utf-8'))
            if args['ref'] is not None:
                old = lookup(db, args['ref'], args['revision'])
                if old['origin'] != 'owned':
                    raise ValueError('External guidance is never overwritten; edit its original source')
                resolve(old)
                ref = old['ref']
                imported_from = old.get('imported_from')
            else:
                if args['revision'] is not None:
                    raise ValueError('A new resource has no prior revision')
                ref = 'g-' + uuid.uuid4().hex
            if ref not in current and len(current) >= MAX_RESOURCES:
                raise ValueError('Remove a resource before creating another')
            root = owned_write(project, data, expected_identity)
            doc, entries = snapshot(root, args['kind'], args['name'], paths, ref=ref, origin='owned',
                                    imported_from=imported_from)
            if any(entry['text'] != args['files'][entry['path']] for entry in entries):
                raise Conflict('Owned guidance changed while saving. Inspect the files before retrying.')
        else:
            raise ValueError('Unsupported shared guidance action')
        if doc['ref'] not in current and len(current) >= MAX_RESOURCES:
            raise ValueError('Remove a resource before adding another')
        mcp_inventory.check_project(project, expected_identity)
        db.execute('INSERT OR REPLACE INTO shared_guidance VALUES (?,?)', (doc['ref'], json.dumps(doc)))
    return public(doc)
