"""G03-A: normalized evidence, consent and source drift, without vendor calls."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import acp_stdio, capabilities, integration, process
from team_builder import mcp_sources, runs
from tests.test_integrations import host, installation


class CapabilityTests(unittest.TestCase):
    def test_lifecycle_and_bounded_option_counts_are_not_controls(self):
        lifecycle = capabilities.acp_lifecycle({'sessionCapabilities': {
            'resume': {}, 'close': False, 'additionalDirectories': {},
            'systemPrompt': {'mode': {'override': {}}}}})
        self.assertIs(lifecycle['resume_session'], True)
        self.assertIsNone(lifecycle['close_session'])
        self.assertIs(lifecycle['system_prompt_override'], True)
        self.assertIs(capabilities.acp_lifecycle({})['resume_session'], False)
        self.assertIsNone(capabilities.acp_lifecycle({'sessionCapabilities': False})['resume_session'])
        a = {'value': 'fixture-private-a', 'name': 'private name'}
        b = {'value': 'fixture-private-b', 'name': 'private name'}
        def select(category, options):
            return {'type': 'select', 'category': category, 'options': options}
        options = [select('model', [a, b]), select('thought_level', [{'options': [a]}]),
                   select('mode', [a, a]), select('speed', [a, {'options': [b]}]),
                   select('model_config', [a] * 129)]
        counts = capabilities.acp_option_counts(options)
        self.assertEqual(counts, {'model': 2, 'thought_level': 1, 'mode': None,
                                 'speed': None, 'model_config': None})
        self.assertNotIn('private', repr(counts))
        self.assertIsNone(capabilities.acp_option_counts([options[0], options[0]])['model'])

    def test_native_skill_contract_requires_explicit_opt_in(self):
        from run_engine import native_skill
        found = {name: installation('/fixture/' + name) for name in integration.ROUTES}
        rows = integration.inventory(host=dict(host(True), backend='posix-process-group'), installations=found)['harnesses']
        for enabled in (False, True):
            with mock.patch.object(native_skill, 'enabled', return_value=enabled):
                for row in rows:
                    manifest = capabilities.route_manifest(row)
                    if row['harness'] == 'claude':
                        for state in ('check-required', 'unavailable'):
                            route = capabilities.route_manifest(dict(row, state=state))
                            expected = 'eligible' if enabled and state == 'check-required' else 'blocked'
                            self.assertEqual(route['controls']['native_skill_grant']['state'], expected)
                    else:
                        self.assertEqual(manifest['controls']['native_skill_grant']['state'], 'unsupported')
                    self.assertEqual(manifest['availability']['authorized']['state'], 'not-granted')

    def test_route_contract_is_not_native_readiness(self):
        found = {name: installation('/fixture/' + name) for name in integration.ROUTES}
        rows = integration.inventory(host=dict(host(True), backend='posix-process-group'), installations=found)['harnesses']
        manifests = {row['harness']: capabilities.route_manifest(row) for row in rows}
        codex = manifests['codex']
        self.assertEqual(codex['schema_version'], 1)
        self.assertEqual(codex['controls']['report']['state'], 'eligible')
        self.assertEqual(codex['controls']['external_mcp_grant']['state'], 'unsupported')
        self.assertEqual(codex['availability']['authorized']['state'], 'not-granted')
        self.assertEqual(codex['availability']['connected']['state'], 'unknown')
        self.assertEqual(codex['resources']['models']['state'], 'unknown')
        self.assertIsNone(codex['identity']['observed_version'])
        self.assertEqual(len({item['provider']['connection'] for item in manifests.values()}), len(manifests))
        self.assertTrue(all(item['provider']['relationship'] == 'unknown' for item in manifests.values()))

    def test_advertisements_require_explicit_consent_and_exact_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            exe = project / 'fixture'
            exe.write_text('fixture')
            stamp = integration.executable_stamp(str(exe))
            values = dict(load_session=True, mcp_http=False, mcp_sse='secret',
                          auth_methods_advertised=True, private='secret')
            with mock.patch.object(integration, 'discover', return_value=installation(str(exe))), \
                    mock.patch.object(process, 'capabilities', return_value=host()), \
                    mock.patch.object(acp_stdio, 'native_handshake', return_value=acp_stdio.Observation('initialized', values)) as probe:
                for args in (dict(harness='copilot', stamp=stamp, approved=1),
                             dict(harness='copilot', stamp='stale', approved=True),
                             dict(harness='codex', stamp=stamp, approved=True),
                             dict(harness='copilot', stamp=stamp, approved=True, command='unexpected')):
                    with self.assertRaises(ValueError):
                        runs.perform(project, 'integration-capabilities', args)
                probe.assert_not_called()
                result = runs.perform(project, 'integration-capabilities', dict(harness='copilot', stamp=stamp, approved=True))
                probe.assert_called_once_with('copilot', approved=True, expected_stamp=stamp)
                self.assertEqual(result['state'], 'observed')
                self.assertEqual(result['advertisements']['load_session']['state'], 'advertised')
                self.assertEqual(result['advertisements']['mcp_http']['state'], 'not-advertised')
                self.assertEqual(result['advertisements']['mcp_sse']['state'], 'unknown')
                self.assertIsNone(result['observed_version'])
                self.assertNotIn('secret', json.dumps(result))
                probe.return_value = acp_stdio.Observation('failed', values, reason='secret')
                result = integration.capability_check('copilot', stamp, True)
                self.assertEqual(result['state'], 'unknown')
                self.assertTrue(all(item['state'] == 'unknown' for item in result['advertisements'].values()))
                self.assertNotIn('secret', json.dumps(result))
                def replace(*args, **kwargs):
                    exe.write_text('replaced fixture')
                    return acp_stdio.Observation('initialized', values)
                probe.side_effect = replace
                with self.assertRaisesRegex(ValueError, 'changed during'):
                    integration.capability_check('copilot', stamp, True)

    def test_mcp_same_name_preserves_sources_and_never_grants_access(self):
        def source(key, harness, freshness='current'):
            return dict(id=key, harness=harness, scope='project', freshness=freshness,
                        inspection=dict(state='inspected', source_revision='fixture', servers=[
                            dict(name='docs', transport='http', enabled=True, declared_tools=['read'],
                                 check=dict(status='reachable', tools=['read'], complete=True))]))
        result = capabilities.mcp_manifest([source('one', 'codex'), source('two', 'codex', 'stale'),
                                            source('three', 'claude'), dict(id='four', harness='claude', scope='user', inspection=None)])
        one, two, three = result['registrations']
        self.assertEqual(one['possible_conflicts'], [])
        self.assertEqual(one['historical_overlaps'], ['two'])
        self.assertEqual(two['historical_overlaps'], ['one'])
        current = capabilities.mcp_manifest([source('one', 'codex'), source('two', 'codex')])
        self.assertEqual(current['registrations'][0]['possible_conflicts'], ['two'])
        self.assertEqual(current['registrations'][0]['historical_overlaps'], [])
        self.assertEqual(three['possible_conflicts'], [])
        self.assertEqual(one['availability']['configured']['state'], 'yes')
        self.assertEqual(two['availability']['configured']['state'], 'unknown')
        self.assertIsNone(two['declared_tools'])
        self.assertIsNone(two['endpoint_observation'])
        self.assertEqual(one['endpoint_observation']['status'], 'reachable')
        for record in result['registrations']:
            self.assertEqual(record['availability']['connected']['state'], 'unknown')
            self.assertEqual(record['availability']['model_visible']['state'], 'unknown')
            self.assertEqual(record['availability']['authorized']['state'], 'not-granted')
            self.assertEqual(record['availability']['observed']['state'], 'unknown')
            self.assertEqual(record['precedence'], 'unknown')
        self.assertEqual(result['coverage'][-1]['state'], 'uninspected')

    def test_real_source_revision_and_locator_are_metadata_only(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            path = project / '.mcp.json'
            path.write_text('{"mcpServers":{"docs":{"type":"http","url":"https://example.invalid/mcp","headers":{"Authorization":"private-secret"}}}}')
            snapshot = mcp_sources.inspect_source(project, 'claude-project')
            self.assertEqual(snapshot['state'], 'inspected')
            self.assertNotIn('private-secret', json.dumps(snapshot))
            self.assertNotIn('example.invalid', json.dumps(snapshot))
            with mock.patch.object(mcp_sources, '_read_json', side_effect=AssertionError('no content read')):
                self.assertEqual(mcp_sources.source_revision(project, 'claude-project', snapshot['source_locator']), snapshot['source_revision'])
                with mock.patch.object(mcp_sources, '_open_local', side_effect=AssertionError('no unrelated source access')):
                    self.assertIsNone(mcp_sources.source_revision(project, 'claude-project', 'other-locator'))
                path.write_text('{}')
                self.assertNotEqual(mcp_sources.source_revision(project, 'claude-project', snapshot['source_locator']), snapshot['source_revision'])
                path.unlink()
                self.assertIsNone(mcp_sources.source_revision(project, 'claude-project', snapshot['source_locator']))


if __name__ == '__main__':
    unittest.main()
