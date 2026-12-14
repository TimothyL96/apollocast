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
from tool_catalog.checks import digest


class SharedGuidanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / 'project'
        (self.project / RUNS).mkdir(parents=True)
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

    @unittest.skipUnless(os.name == 'posix', 'POSIX local file fixture')
    def test_owned_versions_supporting_text_and_setup(self):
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
            target = self.project / '.claude/skills/review'
            target.parent.mkdir(parents=True)
            target.symlink_to(Path(self.call()['resources'][0]['source_root']), target_is_directory=True)
            self.assertEqual(self.call('-setup', ref=newer['ref'], revision=newer['revision'], harness='claude', scope='project', approved=True)['state'], 'linked-path-only')
            self.assertEqual(self.call('-setup', ref=newer['ref'], revision=newer['revision'], harness='cline', scope='project', approved=True)['state'], 'unsupported')

    @unittest.skipUnless(os.name == 'posix', 'POSIX file guards')
    def test_reject_unsafe_files_without_mutating_sources(self):
        (self.source / 'link.md').symlink_to(self.file)
        os.link(self.file, self.source / 'hard.md')
        (self.source / 'binary.md').write_bytes(b'\xff\xfe')
        (self.source / 'secret.md').write_text('api_key: fixture-secret-value', encoding='utf-8')
        for path in ('../notes.md', '/notes.md', '.env', 'link.md', 'hard.md', 'notes.md', 'binary.md', 'secret.md'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.call('-inspect', **dict(self.args, files=[path]))
        self.assertEqual(self.call()['resources'], [])

    def test_freeze_profile_prompt_approval_and_drift(self):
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
