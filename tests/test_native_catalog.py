"""Consented catalog fixtures. No native executable, inference or endpoint access."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from run_engine import registration
from team_builder import native_catalog, mcp_inventory, mcp_sources, runs
from team_builder.store import Conflict


class NativeCatalogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / 'project'
        self.home = self.root / 'home'
        self.project.mkdir(); self.home.mkdir()
        for patch in (mock.patch.object(registration, 'account_state_dir', return_value=self.root / 'account'),
                      mock.patch.object(Path, 'home', return_value=self.home),
                      mock.patch.dict(os.environ, {'CODEX_HOME': '', 'CLAUDE_CONFIG_DIR': '', 'XDG_CONFIG_HOME': ''})):
            patch.start(); self.addCleanup(patch.stop)

    def call(self, suffix='', **args):
        return runs.perform(self.project, 'native-catalog' + suffix, args)

    def write(self, source, content):
        path = native_catalog.source_path(self.project, native_catalog.SOURCES[source])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def inspect(self, source):
        return self.call('-inspect', source=source, approved=True)

    @staticmethod
    def row(data, source):
        return next(row for row in data['sources'] if row['id'] == source)

    def test_list_consent_and_selected_projection_no_native_execution(self):
        source = 'codex-user-settings'
        self.write(source, '''model = "capable-model"
model_provider = "gateway"
model_reasoning_effort = "high"
sandbox_mode = "fixture-private-policy"
[model_providers.gateway]
base_url = "https://fixture-private-endpoint.invalid"
env_key = "fixture-private-variable"
[plugins."utility@local"]
enabled = true
[plugins."disabled@local"]
enabled = false
''')
        with mock.patch('subprocess.Popen', side_effect=AssertionError('unexpected process')), \
                mock.patch('socket.create_connection', side_effect=AssertionError('unexpected network')):
            with mock.patch.object(native_catalog, 'scan', side_effect=AssertionError('unexpected source read')):
                self.assertIsNone(self.row(self.call(), source)['observation'])
                for approval in (False, 1, None, 'true'):
                    with self.assertRaises(ValueError):
                        self.call('-inspect', source=source, approved=approval)
                with self.assertRaises(ValueError):
                    self.call('-inspect', source='../config.toml', approved=True)
            data = self.inspect(source)
        row = self.row(data, source)
        self.assertEqual(row['freshness'], 'current', row)
        records = {(r['kind'], r['name']): r for r in row['records']}
        self.assertEqual(records['plugin', 'utility@local']['availability']['enabled']['state'], 'yes')
        self.assertEqual(records['plugin', 'disabled@local']['availability']['enabled']['state'], 'disabled')
        self.assertEqual(records['setting', 'model_reasoning_effort']['value'], 'high')
        self.assertIn(('model-selection', 'capable-model'), records)
        self.assertEqual(len(data['connections']), 1)
        for r in row['records']:
            self.assertEqual(r['availability']['authorized']['state'], 'not-granted')
            self.assertEqual(r['availability']['connected']['state'], 'unknown')
        self.assertNotIn('fixture-private', json.dumps(data))
        with mcp_inventory.cache() as db:
            self.assertNotIn('fixture-private', '\n'.join(db.iterdump()))
        self.assertEqual(data['completeness'], 'partial')

    def test_declared_connectors_and_tool_overrides_do_not_grant_access(self):
        source = 'codex-user-settings'
        path = self.write(source, '''
[apps._default]
enabled = false
[apps.docs]
enabled = false
headers = { Authorization = "Bearer fixture-private" }
[apps.docs.tools."repos/list"]
enabled = true
approval_mode = "fixture-private"
[apps.notes]
tools = { write = { enabled = false } }
[apps."ghp_01234567890123456789"]
enabled = true
[plugins.docs]
enabled = true
''')
        data = self.inspect(source)
        row = self.row(data, source)
        records = {(r['kind'], r['name']): r for r in row['records']}
        self.assertFalse(records['setting', 'apps._default']['enabled'])
        self.assertFalse(records['connector', 'docs']['enabled'])
        self.assertTrue(records['plugin', 'docs']['enabled'])
        self.assertIsNone(records['connector', 'notes']['enabled'])
        self.assertFalse(records['connector-tool', 'notes/write']['enabled'])
        tool = records['connector-tool', 'docs/repos/list']
        self.assertTrue(tool['enabled'])
        self.assertEqual(tool['disabled_in_sources'], [source])
        self.assertEqual(tool['availability']['authorized']['state'], 'not-granted')
        self.assertEqual(tool['availability']['model_visible']['state'], 'unknown')
        self.assertNotIn('fixture-private', json.dumps(data))
        self.assertNotIn('ghp_', json.dumps(data))
        self.assertEqual(data['connections'], [])
        path.write_text('apps.docs.enabled = true')
        self.assertEqual(self.row(self.call(), source)['freshness'], 'historical')
        self.assertTrue(self.row(self.inspect(source), source)['records'][0]['enabled'])
        path.write_text('apps.docs.enabled = true\napps.docs.enabled = false')
        self.assertEqual(self.row(self.inspect(source), source)['source_state'], 'unavailable')

    def test_guidance_overrides_and_same_root_keep_distinct_harness_identities(self):
        for name in ('AGENTS.md', 'AGENTS.override.md'):
            (self.project / name).write_text('unread')
        source = 'codex-project-guidance'
        row = self.row(self.inspect(source), source)
        self.assertEqual(len(row['records']), 2)
        for item in row['records']:
            self.assertEqual(item['possible_conflicts'], [source])
            self.assertEqual(item['precedence'], 'unknown')
        skill = self.home / '.agents/skills/review/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('unread')
        for harness in ('codex', 'copilot'):
            source = harness + '-user-shared-skills'
            result = self.row(self.inspect(source), source)['records']
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0]['identity']['harness'], harness)
            self.assertEqual(result[0]['possible_conflicts'], [])

    def test_json_and_jsonc_projection_policy_and_conflicts(self):
        self.write('claude-project-settings', json.dumps({'model':'selected', 'enabledPlugins':{'utility@market':True, 'off@market':False},
            'env':{'ANTHROPIC_BASE_URL':'https://fixture-private.invalid', 'ANTHROPIC_API_KEY':'fixture-private'},
            'apiKeyHelper':'fixture-private-command', 'permissions':{'allow':['fixture-private-rule']}}))
        data = self.inspect('claude-project-settings')
        row = self.row(data, 'claude-project-settings')
        self.assertEqual(row['freshness'], 'current', row)
        self.assertEqual(data['connections'][0]['name'], 'custom-endpoint')
        self.assertNotIn('fixture-private', json.dumps(data))
        self.write('claude-local-settings', '{"enabledPlugins":{"utility@market":false}}')
        data = self.inspect('claude-local-settings')
        plugin = next(r for r in self.row(data, 'claude-project-settings')['records'] if r['name'] == 'utility@market')
        self.assertEqual(plugin['possible_conflicts'], ['claude-local-settings'])
        self.assertEqual(plugin['precedence'], 'unknown')
        self.write('opencode-project-jsonc', '''{ // comment
        "providers": {"gateway": {"models": {"model-one": {"secret": "fixture-private"}}, "apiKey": "fixture-private"}, "invalid": true},
        "model": "gateway/model-one", "plugins": ["utility", "https://fixture-private.invalid",],
        "instructions": ["fixture-private-path"], }''')
        data = self.inspect('opencode-project-jsonc')
        row = self.row(data, 'opencode-project-jsonc')
        self.assertEqual(row['freshness'], 'current', row)
        names = {(r['kind'], r['name']) for r in row['records']}
        self.assertIn(('model', 'gateway/model-one'), names)
        self.assertIn(('model-selection', 'gateway/model-one'), names)
        self.assertIn(('plugin', 'utility'), names)
        self.assertNotIn(('provider', 'invalid'), names)
        self.assertNotIn('fixture-private', json.dumps(data))

    def test_competing_model_selections_are_source_scoped_and_current(self):
        self.write('claude-project-settings', '{"model":"model-one"}')
        self.inspect('claude-project-settings')
        path = self.write('claude-local-settings', '{"model":"model-two"}')
        data = self.inspect('claude-local-settings')
        def model(data):
            return next(r for r in self.row(data, 'claude-project-settings')['records']
                        if r['kind'] == 'model-selection')
        row = model(data)
        self.assertEqual(row['identity']['source'], 'claude-project-settings')
        self.assertEqual(row['source_evidence']['freshness'], 'current')
        self.assertEqual(row['possible_conflicts'], ['claude-local-settings'])
        self.assertEqual(row['competing_declarations'][0]['name'], 'model-two')
        self.assertEqual(row['precedence'], 'unknown')
        path.write_text('{"model":"model-three"}')
        self.assertEqual(model(self.call())['possible_conflicts'], [])

    def test_runtime_model_suggestions_are_consented_current_and_not_entitlements(self):
        source = 'opencode-project-settings'
        path = self.write(source, '{"providers":{"gateway":{"models":{"model-one":{},"model-two":{}}}},"model":"gateway/model-one"}')
        request = dict(settings=dict(harness='opencode', provider='native'), include_declarations=True)
        self.assertEqual(runs.perform(self.project, 'integration-runtime', request)['model_declarations']['models'], [])
        self.inspect(source)
        with mock.patch.object(native_catalog, 'file_scan', wraps=native_catalog.file_scan) as scan:
            result = runs.perform(self.project, 'integration-runtime', request)
            self.assertTrue(all(call.kwargs.get('metadata_only') for call in scan.call_args_list))
        models = result['model_declarations']['models']
        self.assertEqual([item['model'] for item in models], ['gateway/model-one','gateway/model-two'])
        self.assertTrue(all(item['state'] == 'declared-unverified' for item in models))
        self.assertEqual(len(models[0]['sources']), 1)
        self.assertIsNone(result['observed']['model'])
        self.assertNotIn('model_declarations', runs.perform(self.project, 'integration-runtime', dict(settings=request['settings'])))
        path.write_text('{"model":"gateway/changed-model"}')
        self.assertEqual(runs.perform(self.project, 'integration-runtime', request)['model_declarations']['models'], [])
        with self.assertRaises(ValueError):
            runs.perform(self.project, 'integration-runtime', dict(request, include_declarations=1))
        with mock.patch.object(native_catalog, 'perform', side_effect=ValueError('private cache failure')):
            result = runs.perform(self.project, 'integration-runtime', request)
            self.assertEqual(result['model_declarations']['state'], 'unavailable')
            self.assertNotIn('private', json.dumps(result))

    def test_source_revision_and_confirmed_relationship(self):
        codex = 'codex-user-settings'; claude = 'claude-user-settings'
        path = self.write(codex, '[model_providers.shared]\nbase_url = "https://fixture.invalid"\n')
        self.write(claude, '{"env":{"ANTHROPIC_BASE_URL":"https://fixture.invalid"}}')
        self.inspect(codex); data = self.inspect(claude)
        members = [r['id'] for r in data['connections']]
        self.assertEqual(len(members), 2)
        self.assertEqual(data['groups'], [])
        with self.assertRaises(ValueError):
            self.call('-group', connections=members, approved=False)
        with self.assertRaises(Conflict):
            self.call('-group', connections=[members[0], 'bogus'], approved=True)
        data = self.call('-group', connections=members, approved=True)
        self.assertEqual(data['groups'][0]['state'], 'confirmed')
        self.assertEqual(data['groups'][0]['account'], 'unknown')
        with self.assertRaises(Conflict):
            self.call('-group', connections=members, approved=True)
        old = self.row(data, codex)['observation']['revision']
        path.write_text('[model_providers.changed]\nbase_url = "https://other.invalid"\n')
        with mock.patch.object(native_catalog.CodexCatalog, 'read', side_effect=AssertionError('content reread')):
            data = self.call()
        self.assertEqual(self.row(data, codex)['freshness'], 'historical')
        self.assertEqual(data['groups'][0]['state'], 'historical')
        self.assertEqual(len(data['connections']), 1)
        with self.assertRaises(Conflict):
            self.call('-group', connections=members, approved=True)
        data = self.inspect(codex)
        self.assertEqual(data['groups'][0]['state'], 'historical')
        with self.assertRaises(Conflict):
            self.call('-forget', source=codex, revision=old)
        data = self.call('-ungroup', group=data['groups'][0]['id'])
        self.assertEqual(data['groups'], [])
        data = self.call('-forget', source=codex, revision=self.row(data, codex)['observation']['revision'])
        self.assertIsNone(self.row(data, codex)['observation'])
        another = self.root / 'other'; another.mkdir()
        self.assertFalse(runs.perform(another, 'native-catalog', {})['connections'])

    def test_missing_invalid_duplicate_and_oversize(self):
        source = 'codex-user-settings'
        self.assertEqual(self.row(self.inspect(source), source)['observation']['state'], 'missing')
        for text in ('model="one"\nmodel="two"', 'model = [', 'model="' + 'x' * mcp_sources.MAX_BYTES + '"'):
            self.write(source, text)
            self.assertEqual(self.row(self.inspect(source), source)['observation']['state'], 'unavailable')
        source = 'claude-project-settings'
        self.write(source, '{"model":"one",}')
        self.assertEqual(self.row(self.inspect(source), source)['observation']['state'], 'unavailable')

    @unittest.skipUnless(os.name == 'nt', 'Windows directory reparse points')
    def test_guidance_refuses_redirected_directory(self):
        import _winapi
        elsewhere = self.root / 'elsewhere'
        (elsewhere / 'skills/private').mkdir(parents=True)
        (elsewhere / 'skills/private/SKILL.md').write_text('private instruction')
        link = self.project / '.agents'
        _winapi.CreateJunction(str(elsewhere), str(link))
        try:
            source = 'codex-project-guidance'
            row = self.row(self.inspect(source), source)
            self.assertEqual(row['observation']['state'], 'unavailable')
            self.assertEqual(row['records'], [])
        finally:
            link.rmdir()

    def test_cline_guidance_uses_only_explicit_scope_and_file_metadata(self):
        (self.project / 'AGENTS.md').write_text('private body')
        for scope, root in [('project', self.project), ('user', self.home)]:
            source = 'cline-' + scope + '-guidance'
            skill = root / '.cline/skills' / scope / 'SKILL.md'
            skill.parent.mkdir(parents=True)
            skill.write_text('private body')
            view = self.inspect(source)
            records = self.row(view, source)['records']
            expected = {('skill', scope)}
            if scope == 'project':
                expected.add(('instruction', 'AGENTS.md'))
            self.assertEqual({(r['kind'], r['name']) for r in records}, expected)
            self.assertNotIn('private body', json.dumps(view))

    def test_guidance_names_only_hardlinks_and_freshness(self):
        source = 'codex-project-guidance'
        instruction = self.project / 'AGENTS.md'
        instruction.write_text('unread instruction')
        skills = self.project / '.agents/skills'
        skill = skills / 'review/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('unread skill')
        external = self.root / 'private.md'
        external.write_text('private document')
        (skills / 'hard').mkdir()
        os.link(external, skills / 'hard/SKILL.md')
        (skills / 'not-a-skill').mkdir()
        with mock.patch.object(Path, 'read_text', side_effect=AssertionError('unexpected content access')), \
                mock.patch.object(mcp_sources, '_open_local', side_effect=AssertionError('unexpected file open')):
            view = self.inspect(source)
        row = self.row(view, source)
        self.assertEqual(row['freshness'], 'current', row)
        self.assertEqual({(r['kind'], r['name']) for r in row['records']},
                         {('instruction', 'AGENTS.md'), ('skill', 'review')})
        self.assertNotIn('unread', json.dumps(view))
        skill.write_text('updated file revision')
        self.assertEqual(self.row(self.call(), source)['freshness'], 'historical')

    @unittest.skipUnless(os.name == 'posix', 'POSIX safe directory traversal')
    def test_guidance_metadata_and_link_guards(self):
        source = 'codex-project-guidance'
        instruction = self.project / 'AGENTS.md'; instruction.write_text('fixture-private-instructions')
        skill = self.project / '.agents/skills/utility/SKILL.md'; skill.parent.mkdir(parents=True); skill.write_text('fixture-private-skill')
        link = skill.parent.parent / 'linked'; link.mkdir(); (link / 'SKILL.md').symlink_to(skill)
        with mock.patch.object(Path, 'read_text', side_effect=AssertionError('unexpected instruction content read')):
            data = self.inspect(source)
        row = self.row(data, source)
        self.assertEqual(row['freshness'], 'current', row)
        self.assertEqual({(r['kind'], r['name']) for r in row['records']}, {('instruction', 'AGENTS.md'), ('skill', 'utility')})
        self.assertNotIn('fixture-private', json.dumps(data))
        skill.write_text('changed skill content')
        self.assertEqual(self.row(self.call(), source)['freshness'], 'historical')
        target = self.root / 'secret'; target.write_text('model="private"')
        config = self.home / '.codex/config.toml'; config.parent.mkdir(); config.symlink_to(target)
        self.assertEqual(self.row(self.inspect('codex-user-settings'), 'codex-user-settings')['observation']['state'], 'unavailable')
        config.unlink(); os.link(target, config)
        self.assertEqual(self.row(self.inspect('codex-user-settings'), 'codex-user-settings')['observation']['state'], 'unavailable')

    def test_comparison_preserves_scope_and_rejects_stale_sources(self):
        left, right = 'claude-user-settings', 'claude-project-settings'
        self.write(left, '{"model":"alpha","env":{"API_KEY":"private-value"},"enabledPlugins":{"same":true}}')
        self.write(right, '{"model":"beta","enabledPlugins":{"same":false}}')
        def select(source):
            observation = self.row(self.inspect(source), source)['observation']
            return dict(source=source, revision=observation['revision'])
        first, second = select(left), select(right)
        with mock.patch.object(native_catalog, 'json_projection', side_effect=AssertionError('unexpected content read')):
            result = self.call('-compare', left=first, right=second)
        self.assertNotIn('private-value', json.dumps(result))
        self.assertEqual(result['authorization'], 'not-granted')
        self.assertEqual(result['effective_precedence'], 'unknown')
        changed = {item['kind']:item for item in result['differences']}
        self.assertEqual(changed['model-selection']['left'][0]['name'], 'alpha')
        self.assertEqual(changed['model-selection']['right'][0]['name'], 'beta')
        self.assertTrue(changed['plugin']['left'][0]['enabled'])
        self.assertFalse(changed['plugin']['right'][0]['enabled'])
        with self.assertRaises(ValueError):
            self.call('-compare', left=first, right=first)
        self.write(left, '{"model":"gamma"}')
        with self.assertRaises(Conflict):
            self.call('-compare', left=first, right=second)
        select(left)
        with self.assertRaises(Conflict):
            self.call('-compare', left=first, right=second)

    def test_removed_environment_override_is_historical_and_forgettable(self):
        source = 'codex-home-settings'
        with mock.patch.dict(os.environ, {'CODEX_HOME':str(self.root / 'override')}):
            self.write(source, '[model_providers.gateway]\n')
            data = self.inspect(source)
            revision = self.row(data, source)['observation']['revision']
        data = self.call()
        self.assertEqual(self.row(data, source)['freshness'], 'historical')
        self.assertFalse(data['connections'])
        data = self.call('-forget', source=source, revision=revision)
        self.assertNotIn(source, [r['id'] for r in data['sources']])
