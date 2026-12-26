"""Local guidance, frozen approval and native setup fixtures; no native inference."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orchestrate import RUNS
from run_engine import context, planner, preparation, registration, scheduler
from team_builder import runs, shared_guidance as sg, store
from tests.codex_fixture import mock_cli
from tool_catalog.checks import digest


class SharedGuidanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / 'project'
        (self.project / RUNS).mkdir(parents=True)
        if os.name == 'posix':
            self.project.chmod(0o700)
            (self.project / sg.STATE).chmod(0o700)
        patch = mock.patch.object(registration, 'account_state_dir', return_value=self.root / 'account')
        patch.start()
        self.addCleanup(patch.stop)
        self.source = self.root / 'guidance'
        self.source.mkdir()
        self.file = self.source / 'notes.md'
        self.file.write_text('Review the approved interface.', encoding='utf-8')
        self.args = dict(root=str(self.source), kind='instruction', name='review', files=['notes.md'], approved=True)

    def call(self, suffix='', **args):
        return runs.perform(self.project, 'shared-guidance' + suffix, args)

    def register(self, args=None):
        args = self.args if args is None else args
        preview = self.call('-inspect', **args)
        return self.call('-register', **args, digest=preview['digest'])

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(['git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', *args],
                                       cwd=self.project, text=True, env=env).strip()

    def test_project_setup_preview_preserves_existing_files(self):
        saved = self.register()
        args = dict(ref=saved['ref'], revision=saved['revision'], harness='claude', scope='project', approved=True)
        target = self.project / 'CLAUDE.md'
        self.assertEqual(self.call('-setup', **args)['state'], 'missing')
        self.assertFalse(self.call('-setup', **args)['apply_supported'])
        target.write_text('keep original', encoding='utf8')
        self.assertEqual(self.call('-setup', **args)['state'], 'conflict')
        self.assertEqual(target.read_text(encoding='utf8'), 'keep original')
        override = self.project / 'CLAUDE.local.md'
        override.write_text('unread competing instructions')
        result = self.call('-setup', **args)
        self.assertIn(dict(target='CLAUDE.local.md', state='conflict'), result['alternatives'])
        self.assertNotIn('unread competing instructions', repr(result))
        self.assertFalse(result['apply_supported'])

    def test_selected_skill_dependencies_are_bounded_and_manifest_conflicts_survive_aliases(self):
        manifest = self.source / 'SKILL.md'
        manifest.write_text('---\nname: review\ndescription: Inspect.\n---\n'
                            '[Notes](./notes.md) [Other](unselected-private.md) [Escape](../private.md)')
        with mock.patch.object(sg.ms, '_open_local', wraps=sg.ms._open_local) as opened:
            saved = self.register(dict(self.args, files=['SKILL.md', 'notes.md'], kind='skill', name='alias'))
            result = self.call('-compose', team=[saved['ref']], seat=[], task=[], approved=True)
            setup = self.call('-setup', ref=saved['ref'], revision=saved['revision'],
                              harness='codex', scope='project', approved=True)
        self.assertEqual({call.args[0] for call in opened.call_args_list}, {manifest, self.file})
        self.assertEqual(setup['dependencies'], dict(coverage='simple-inline-markdown-only', selected=['notes.md'],
                                                     unselected_links=1, unsupported_links=1))
        self.assertEqual(result['dependencies'], [dict(ref=saved['ref'], **setup['dependencies'])])
        self.assertNotIn('private.md', repr(result) + repr(setup))
        other = self.root / 'second'
        other.mkdir()
        (other / 'SKILL.md').write_text('---\nname: "review"\ndescription: Conflicting skill.\n---\nDifferent.')
        peer = self.register(dict(self.args, root=str(other), files=['SKILL.md'], kind='skill', name='other'))
        with self.assertRaisesRegex(ValueError, 'Conflicting skill names'):
            self.call('-compose', team=[saved['ref']], seat=[peer['ref']], task=[], approved=True)

    @unittest.skipUnless(os.name == 'posix', 'POSIX directory-relative project link')
    def test_single_instruction_link_requires_exact_approval(self):
        saved = self.call('-author', kind='instruction', name='guide', files={'guide.md':'Use the approved file.'},
                          ref=None, revision=None, approved=True)
        route = dict(ref=saved['ref'], revision=saved['revision'], approved=True)
        target = self.project / 'CLAUDE.md'

        def preview():
            return self.call('-setup', **route, harness='claude', scope='project')

        with mock.patch.object(Path, 'home', return_value=self.root):
            for harness, scope in (('codex', 'project'), ('claude', 'user'), ('copilot', 'project')):
                self.assertFalse(self.call('-setup', **route, harness=harness, scope=scope)['apply_supported'])
        plan = preview()
        self.assertTrue(plan['apply_supported'])
        self.assertFalse(target.exists())
        self.assertNotIn('Use the approved file.', repr(plan))
        with self.assertRaises(ValueError):
            self.call('-link', **dict(route, approved=False), digest=plan['link_digest'])
        with self.assertRaises(store.Conflict):
            self.call('-link', **route, digest='0' * 64)
        other = self.project / 'CLAUDE.local.md'
        other.write_text('conflicting source')
        with self.assertRaises(store.Conflict):
            self.call('-link', **route, digest=plan['link_digest'])
        other.unlink()
        target.symlink_to('unmanaged')
        with self.assertRaises(store.Conflict):
            self.call('-link', **route, digest=plan['link_digest'])
        self.assertEqual(os.readlink(target), 'unmanaged')
        target.unlink()

        create_link = os.symlink

        def create_competing_file(*args, **kwargs):
            target.write_text('Created by another process.')
            return create_link(*args, **kwargs)

        with mock.patch.object(os, 'symlink', side_effect=create_competing_file) as race, \
                mock.patch.object(os, 'supports_dir_fd', os.supports_dir_fd | {race}):
            with self.assertRaises(store.Conflict):
                self.call('-link', **route, digest=plan['link_digest'])
        self.assertEqual(target.read_text(), 'Created by another process.')
        target.unlink()
        with mock.patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
            result = self.call('-link', **route, digest=plan['link_digest'])
        self.assertEqual(result['native_activation'], 'unverified')
        self.assertEqual(os.readlink(target), plan['link']['source'])
        self.assertEqual(target.read_text(), 'Use the approved file.')
        self.assertEqual(preview()['state'], 'linked-path-only')
        self.assertTrue(self.call('-link', **route, digest=plan['link_digest'])['unchanged'])
        undo = preview()['undo_digest']
        self.assertEqual(self.call('-unlink', **route, digest=undo)['state'], 'removed')
        self.assertFalse(target.is_symlink())
        self.call('-link', **route, digest=plan['link_digest'])
        with self.assertRaises(store.Conflict):
            self.call('-unlink', **route, digest=undo)
        undo = preview()['undo_digest']
        target.unlink()
        target.symlink_to(plan['link']['source'])
        self.assertNotIn('undo_digest', preview())
        with self.assertRaises(store.Conflict):
            self.call('-unlink', **route, digest=undo)
        self.assertTrue(target.is_symlink())
        source = self.project / plan['link']['source']
        source.write_text('changed instruction')
        self.assertEqual(target.read_text(), 'changed instruction')
        self.assertEqual(self.call()['resources'][0]['state'], 'stale-or-unavailable')
        self.assertEqual(os.readlink(target), plan['link']['source'])
        target.unlink()
        self.assertEqual(source.read_text(), 'changed instruction')
        with self.assertRaises(ValueError):
            self.call('-link', **route, digest=plan['link_digest'])
        self.assertFalse(target.is_symlink())

    @unittest.skipUnless(os.name == 'posix', 'POSIX directory-relative project link')
    def test_link_survives_new_revision_and_forget(self):
        args = dict(kind='instruction', name='guide', files={'guide.md': 'Original.'},
                    ref=None, revision=None, approved=True)
        saved = self.call('-author', **args)
        route = dict(ref=saved['ref'], revision=saved['revision'], approved=True)
        plan = self.call('-setup', **route, harness='claude', scope='project')
        self.call('-link', **route, digest=plan['link_digest'])
        target = self.project / 'CLAUDE.md'
        newer = self.call('-author', **dict(args, **route, files={'guide.md': 'Updated.'}))
        self.assertEqual(os.readlink(target), plan['link']['source'])
        self.call('-forget', ref=newer['ref'], revision=newer['revision'])
        self.assertEqual(self.call()['resources'], [])
        self.assertEqual(os.readlink(target), plan['link']['source'])
        self.assertEqual(target.read_text(), 'Original.')
        target.unlink()
        self.assertTrue((self.project / plan['link']['source']).exists())

    @unittest.skipUnless(os.name == 'posix', 'POSIX directory-relative project link')
    def test_link_rejects_imports_and_writable_source_ancestors(self):
        def instruction(text):
            saved = self.call('-author', kind='instruction', name='guide', files={'guide.md': text},
                              ref=None, revision=None, approved=True)
            return dict(ref=saved['ref'], revision=saved['revision'], approved=True)

        def preview(route):
            return self.call('-setup', **route, harness='claude', scope='project')

        self.assertFalse(preview(instruction('Read @other.md'))['apply_supported'])
        route = instruction('One local instruction.')
        plan = preview(route)
        folder = (self.project / plan['link']['source']).parent
        folder.chmod(0o770)
        self.assertFalse(preview(route)['apply_supported'])
        with self.assertRaises(store.Conflict):
            self.call('-link', **route, digest=plan['link_digest'])
        self.assertFalse((self.project / 'CLAUDE.md').is_symlink())

    def test_consent_exact_selection_and_drift(self):
        (self.source / 'unselected.md').write_text('UNSELECTED PRIVATE CONTENT', encoding='utf-8')
        self.assertEqual(self.call()['resources'], [])
        with self.assertRaises(ValueError):
            self.call('-inspect', **dict(self.args, approved=1))
        preview = self.call('-inspect', **self.args)
        self.assertNotIn('Review the approved interface', repr(preview))
        self.file.write_text('Changed approved interface.', encoding='utf-8')
        with self.assertRaises(store.Conflict):
            self.call('-register', **self.args, digest=preview['digest'])
        saved = self.register()
        self.assertEqual(self.call()['resources'][0]['state'], 'registered')
        view = self.call('-view', ref=saved['ref'], revision=saved['revision'], approved=True)
        self.assertEqual(view['files'][0]['text'], 'Changed approved interface.')
        self.assertNotIn('UNSELECTED', repr(view))
        self.file.write_text('Another approved interface.', encoding='utf-8')
        self.assertEqual(self.call()['resources'][0]['state'], 'stale-or-unavailable')
        with self.assertRaises(ValueError):
            self.call('-view', ref=saved['ref'], revision=saved['revision'], approved=True)
        current = self.register()
        self.assertEqual(current['ref'], saved['ref'])
        self.assertNotEqual(current['revision'], saved['revision'])
        with self.assertRaises(ValueError):
            self.call('-forget', ref=saved['ref'], revision=saved['revision'])
        self.call('-forget', ref=current['ref'], revision=current['revision'])
        self.assertTrue(self.file.exists())

    def test_owned_versions_supporting_text_and_setup(self):
        if not self.call()['author_supported']:
            self.skipTest('Private file creation is unavailable')
        files = {'SKILL.md': '---\nname: review\ndescription: Review an interface\n---\nRead the approved input.',
                 'scripts/check.py': 'raise RuntimeError("not executed")'}
        args = dict(kind='skill', name='review', files=files, ref=None, revision=None, approved=True)
        with mock.patch('subprocess.Popen', side_effect=AssertionError('unexpected execution')):
            with self.assertRaises(ValueError):
                self.call('-author', **dict(args, files={'SKILL.md': '---bad'}))
            saved = self.call('-author', **args)
            old = Path(self.call()['resources'][0]['source_root'])
            newer = self.call('-author', **dict(args, ref=saved['ref'], revision=saved['revision'],
                                                files=dict(files, **{'scripts/check.py': '# revised'})))
            self.assertEqual(newer['ref'], saved['ref'])
            self.assertNotEqual(newer['revision'], saved['revision'])
            self.assertEqual((old / 'scripts/check.py').read_text(), files['scripts/check.py'])
            preview = self.call('-setup', ref=newer['ref'], revision=newer['revision'], harness='claude', scope='project', approved=True)
            self.assertEqual(preview['state'], 'missing')
            self.assertFalse(preview['apply_supported'])
            self.assertFalse((self.project / '.claude').exists())
            if os.name == 'posix':
                target = self.project / '.claude/skills/review'
                target.parent.mkdir(parents=True)
                target.symlink_to(Path(self.call()['resources'][0]['source_root']), target_is_directory=True)
                self.assertEqual(self.call('-setup', ref=newer['ref'], revision=newer['revision'], harness='claude', scope='project', approved=True)['state'], 'linked-path-only')
            self.assertEqual(self.call('-setup', ref=newer['ref'], revision=newer['revision'], harness='cline', scope='project', approved=True)['target'], '.cline/skills/review/SKILL.md')

    def test_import_pins_selection_and_preserves_external_and_owned_versions(self):
        if not self.call()['author_supported']:
            self.skipTest('Private file creation is unavailable')
        body = b'---\r\nname: review\r\ndescription: Review an interface\r\n---\r\nUse the selected helpers.'
        (self.source / 'SKILL.md').write_bytes(body)
        (self.source / 'scripts').mkdir()
        (self.source / 'scripts/check.py').write_text('raise RuntimeError("not executed")')
        args = dict(self.args, kind='skill', files=['SKILL.md', 'scripts/check.py'])
        original = self.register(args)
        route = dict(ref=original['ref'], revision=original['revision'])
        with self.assertRaises(ValueError):
            self.call('-import', **route, approved=False)
        with mock.patch('subprocess.Popen', side_effect=AssertionError('unexpected execution')):
            imported = self.call('-import', **route, approved=True)
        self.assertNotEqual(imported['ref'], original['ref'])
        self.assertEqual(imported['imported_from'], route)
        resource = next(item for item in self.call()['resources'] if item['ref'] == imported['ref'])
        root = Path(resource['source_root'])
        self.assertEqual((root / 'SKILL.md').read_bytes(), body)
        self.assertFalse((root / 'notes.md').exists())
        self.assertEqual((root / 'scripts/check.py').read_bytes(), (self.source / 'scripts/check.py').read_bytes())
        (self.source / 'scripts/check.py').write_text('changed')
        with self.assertRaises(ValueError):
            self.call('-import', **route, approved=True)
        self.assertEqual((root / 'scripts/check.py').read_text(), 'raise RuntimeError("not executed")')
        edited = self.call('-author', ref=imported['ref'], revision=imported['revision'], approved=True,
                           files={'SKILL.md':body.decode() + ' Revised.'}, kind='skill', name='edited')
        self.assertEqual(edited['imported_from'], route)
        self.assertEqual((self.source / 'SKILL.md').read_bytes(), body)

    def test_owned_rejects_unsafe_paths_conflicts_and_substitution(self):
        args = dict(kind='instruction', name='test', ref=None, revision=None, approved=True)
        for path in ('../guide.md', 'NUL.md', 'CON .txt', 'COM1/review.md', 'text:read.md', 'test./x.md'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.call('-author', **args, files={path:'test'})
        base = self.project / sg.STATE / 'shared-guidance'
        with mock.patch.object(sg.guidance_paths, 'author_supported', return_value=False), self.assertRaises(ValueError):
            self.call('-author', **args, files={'review.md':'test'})
        self.assertFalse(base.exists())
        if not self.call()['author_supported']:
            self.skipTest('Private file creation is unavailable')
        create = sg.guidance_paths.create_file
        with mock.patch.object(sg.guidance_paths, 'create_file', side_effect=lambda parent, name, data:
                               create(parent, name, b'replacement')), self.assertRaises(store.Conflict):
            self.call('-author', **args, files={'guide.md':'requested'})
        self.assertEqual(self.call()['resources'], [])

    def test_owned_rejects_redirected_base(self):
        if not self.call()['author_supported']:
            self.skipTest('Private file creation is unavailable')
        base = self.project / sg.STATE / 'shared-guidance'
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(self.source), str(base))
            self.addCleanup(base.rmdir)
        else:
            base.symlink_to(self.source, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.call('-author', kind='instruction', name='test', ref=None, revision=None,
                      approved=True, files={'notes.md':'test'})
        self.assertEqual(list(self.source.iterdir()), [self.file])
        self.assertEqual(self.file.read_text(), 'Review the approved interface.')

    def test_reject_unsafe_files_without_mutating_sources(self):
        if os.name == 'posix':
            (self.source / 'link.md').symlink_to(self.file)
        os.link(self.file, self.source / 'hard.md')
        (self.source / 'binary.md').write_bytes(b'\xff\xfe')
        (self.source / 'secret.md').write_text('api_key: fixture-secret-value', encoding='utf-8')
        for path in ('../notes.md', '/notes.md', '.env', 'link.md', 'hard.md', 'notes.md', 'binary.md', 'secret.md'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.call('-inspect', **dict(self.args, files=[path]))
        self.assertEqual(self.call()['resources'], [])

    def test_native_skill_binds_one_file_and_rechecks_source_and_authority(self):
        from run_engine import claude, integration, native_skill
        self.git('init', '-q', '--template=')
        self.git('commit', '--allow-empty', '-qm', 'Fixture')
        path = self.source / 'SKILL.md'
        path.write_text('---\nname: review\ndescription: Check results\n---\nCompare outputs.')
        ref = self.register(dict(self.args, kind='skill', files=['SKILL.md']))['ref']
        ticket = store.perform(self.project, 'create', dict(title='Report', profile='Delivery'))
        node = ticket['team']['nodes'][0]
        node['settings'] = dict(harness='claude', provider='anthropic')
        ticket = store.perform(self.project, 'update', ticket)
        node = ticket['team']['nodes'][0]
        spec = dict(jobs=[dict(id='report', seat=node['id'], kind='harness',
                               instruction='Report', paths=[], native_skill=ref)])
        exe = self.root / 'claude'
        exe.write_bytes(b'fixture')
        exe.chmod(0o700)
        with mock.patch.object(integration, 'discover', return_value=dict(executable=str(exe))):
            with mock.patch.dict(os.environ, APOLLO_CLAUDE_SKILL_VERSION=''):
                with self.assertRaisesRegex(ValueError, 'disabled'):
                    planner.make_plan(self.project, ticket['id'], spec)
            active = mock.patch.dict(os.environ, APOLLO_CLAUDE_SKILL_VERSION=claude.VERSION)
            active.start()
            self.addCleanup(active.stop)
            plan = planner.make_plan(self.project, ticket['id'], spec)
            job = plan['jobs'][0]
            from run_engine import capabilities
            for ready, expected in ((True, 'exact-input-pending-plan-approval'), (False, 'blocked')):
                manifest = capabilities.job_manifest(job, node, dict(ready=ready))
                control = manifest['controls']['native_skill']
                self.assertEqual(control['state'], expected)
                self.assertEqual(control['sha256'], job['native_skill']['sha256'])
                self.assertNotIn('Compare outputs.', json.dumps(manifest))
            plain = dict(job)
            del plain['native_skill']
            self.assertEqual(capabilities.job_manifest(plain, node, dict(ready=True))
                             ['controls']['native_skill']['state'], 'not-granted')
            self.assertIn('Compare outputs.', json.dumps(runs.plan_view(plan, full_text=True)))
            self.assertNotIn('Compare outputs.', json.dumps(runs.plan_view(plan)))
            with store.database(self.project, read_only=True) as db:
                native_skill.require_current(db, job, node)
                with self.assertRaises(ValueError):
                    native_skill.require_current(db, job, dict(effective=dict(harness='codex')))
                path.write_text('changed')
                with self.assertRaises(ValueError):
                    native_skill.require_current(db, job, node)

    def test_freeze_profile_prompt_approval_and_drift(self):
        mock_cli(self, self.root)
        self.git('init', '-q', '--template=')
        (self.project / 'source.txt').write_text('fixture', encoding='utf-8')
        self.git('add', 'source.txt')
        self.git('commit', '-qm', 'Fixture')
        saved = self.register()
        ref = saved['ref']
        ticket = store.perform(self.project, 'create', dict(title='Check interface', profile='Delivery'))
        node = ticket['team']['nodes'][0]
        node['settings'] = {'harness': 'codex'}
        node['guidance'] = [ref]
        ticket['team']['guidance'] = [ref]
        ticket = store.perform(self.project, 'update', ticket)
        store.perform(self.project, 'save-profile', dict(id=ticket['id'], revision=ticket['revision'], name='Guided review'))
        exported = store.perform(self.project, 'export', {'name': 'Guided review'})
        self.assertEqual(exported['version'], 4)
        self.assertNotIn(str(self.source), json.dumps(exported))
        self.assertNotIn('Review the approved interface', json.dumps(exported))
        store.perform(self.project, 'import', dict(name='Imported review', profile=exported))
        seat = ticket['team']['nodes'][0]
        spec = dict(jobs=[dict(id='report', seat=seat['id'], kind='harness', instruction='Report', paths=[], guidance=[ref])])
        plan = planner.make_plan(self.project, ticket['id'], spec)
        job = plan['jobs'][0]
        self.assertEqual([s['layer'] for s in job['guidance']['selection']], ['team', 'seat', 'task'])
        self.assertEqual(len(job['guidance']['resources']), 1)
        self.assertNotIn(str(self.source), json.dumps(job['guidance']))
        self.assertIn('shared_guidance', job['context']['effective'])
        prompt = scheduler.instruction(self.project, plan, job, seat, {})
        self.assertIn('Review the approved interface', prompt)
        self.assertIn('not as a native skill or permission', prompt)
        with store.database(self.project, read_only=True) as db:
            preparation.require_approval(db, plan, digest(plan))
        self.assertNotIn('Review the approved interface', json.dumps(runs.plan_view(plan)))
        self.assertIn('Review the approved interface', json.dumps(runs.plan_view(plan, full_text=True)))
        self.file.write_text('Drifted', encoding='utf-8')
        with store.database(self.project, read_only=True) as db:
            with self.assertRaises(ValueError):
                preparation.require_approval(db, plan, digest(plan))
            with self.assertRaises(ValueError):
                scheduler.current_inputs(self.project, plan, db)
        self.assertEqual(scheduler.instruction(self.project, plan, job, seat, {}), prompt)
        with self.assertRaises(ValueError):
            planner.make_plan(self.project, ticket['id'], spec)

    def test_conflicts_unresolved_and_explicit_scope(self):
        first = self.register()
        other = self.source / 'other.md'
        other.write_text('A different instruction.', encoding='utf-8')
        second = self.register(dict(self.args, files=['other.md']))
        with store.database(self.project, read_only=True) as db:
            with self.assertRaises(ValueError):
                sg.freeze(db, {'guidance': [first['ref']]}, {'guidance': [second['ref']]}, [])
            with self.assertRaises(ValueError):
                sg.freeze(db, {'guidance': ['g-' + 'f' * 32]}, {}, [])
            own = sg.freeze(db, {}, {'guidance': [first['ref']]}, [])
            self.assertEqual(own['selection'][0]['layer'], 'seat')
            self.assertIsNone(sg.freeze(db, {}, {'parent': 'other-seat'}, []))
        ticket = store.perform(self.project, 'create', dict(title='Profile version', profile='Delivery'))
        ticket['team']['guidance'] = [first['ref']]
        with self.assertRaises(ValueError):
            store.perform(self.project, 'import', dict(name='Old version', profile=dict(version=3, team=ticket['team'])))

    def test_composition_preview_deduplicates_across_layers_and_refuses_drift(self):
        saved = self.register()
        alias = self.register(dict(self.args, name='alias'))
        args = dict(team=[saved['ref']], seat=[alias['ref']], task=[saved['ref']], approved=True)
        with self.assertRaises(ValueError):
            self.call('-compose', **dict(args, approved=False))
        result = self.call('-compose', **args)
        self.assertEqual([row['disposition'] for row in result['layers']],
                         ['supplied-once', 'deduplicated', 'deduplicated'])
        self.assertEqual(len(result['guidance']['resources']), 1)
        self.assertNotIn('Review the approved interface', repr(result))
        with store.database(self.project, read_only=True) as db:
            manifest = sg.freeze(db, {'guidance': args['team']}, {'guidance': args['seat']}, args['task'])
        self.assertEqual(result['digest'], sg.digest(manifest))
        self.file.write_text('Changed', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.call('-compose', **args)

    def test_selected_set_rechecks_earlier_file(self):
        (self.source / 'later.md').write_text('Later selected text', encoding='utf-8')
        original = sg.text_content
        def drift(raw):
            if raw == b'Later selected text':
                self.file.write_text('Changed while reading another file', encoding='utf-8')
            return original(raw)
        with mock.patch.object(sg, 'text_content', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'changed during inspection'):
                sg.read_selected(self.source, ['notes.md', 'later.md'])

    def test_no_guidance_for_tool_or_source_blind_route(self):
        saved = self.register()
        plan = dict(assignment=dict(team=dict(guidance=[saved['ref']])))
        with store.database(self.project, read_only=True) as db:
            for job in (dict(kind='tool'), dict(kind='harness', acceptance={})):
                sg.require_current(db, plan, job, {})
                with self.assertRaises(ValueError):
                    sg.require_current(db, plan, dict(job, guidance={}), {})
        with self.assertRaises(ValueError):
            context.require_manifest({}, dict(kind='harness', acceptance={}, guidance={}))
