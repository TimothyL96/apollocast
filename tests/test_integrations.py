"""Local integration metadata, opt-in version observation, and API guards."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import acp_stdio, adapters, claude, integration, process, provider_keys
from team_builder import runs


def installation(executable=None, status=None):
    return dict(detected=bool(executable), executable=executable, launcher=None,
                status=status or ('native' if executable else 'missing'))


def host(available=False, probe=True):
    return dict(available=available, probe_available=probe, backend='fixture', owner_identity=True, reason=None)


class IntegrationTests(unittest.TestCase):
    def test_native_inventory_is_pinned_consent_bound_and_redacted(self):
        from run_engine import native_inventory
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            exe = root / 'claude'
            exe.write_bytes(b'fixture')
            exe.chmod(0o700)
            (root / 'settings.json').write_text(json.dumps(dict(env=dict(
                CLAUDE_CODE_USE_VERTEX='1', ANTHROPIC_API_KEY='private'))))
            (root / 'plugins').mkdir()
            registry = root / 'plugins/installed_plugins.json'
            row = dict(scope='user', version='1.0', installPath='private')
            registry.write_text(json.dumps(dict(version=2, plugins={'example@local': [row]})))
            with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(root)), \
                    mock.patch.object(integration, 'discover', return_value=installation(str(exe))), \
                    mock.patch.object(process, 'probe', side_effect=AssertionError('vendor launch')):
                stamp = native_inventory.binding(integration.executable_stamp(str(exe)))
                for pin, consent in [(stamp, False), ('outdated', True)]:
                    with self.assertRaises(ValueError):
                        native_inventory.inspect(root, pin, consent)
                result = runs.perform(root, 'integration-inventory', dict(stamp=stamp, approved=True))
                self.assertEqual(result['plugins'], [dict(name='example@local', scope='user', version='1.0')])
                self.assertEqual(result['providers'][0]['name'], 'vertex')
                self.assertNotIn('private', json.dumps(result))
                for invalid in ({'version': 3, 'plugins': {}}, {'version': 2, 'plugins': {'sk-secret':[row]}}, {}):
                    registry.write_text(json.dumps(invalid))
                    with self.assertRaises(ValueError):
                        native_inventory.inspect(root, stamp, True)

    def test_operator_preflight_binds_installation_and_projects_only_safe_results(self):
        with tempfile.TemporaryDirectory() as location:
            project = Path(location).resolve()
            executable = project / "test runtime.exe"
            executable.write_bytes(b"fixture")
            executable.chmod(0o700)
            with mock.patch.object(integration, "discover", return_value=installation(str(executable))), \
                 mock.patch.object(process, "capabilities", return_value=host(True)), \
                 mock.patch.object(adapters, "probe_adapter") as probe:
                row = integration.overview()["harnesses"][0]
                args = dict(harness="codex", stamp=row["preflight_stamp"], approved=True)
                self.assertEqual(row["next_step"], "check-runtime")
                for change in (dict(approved=False), dict(stamp="stale")):
                    with self.assertRaises(ValueError):
                        runs.perform(project, "integration-preflight", dict(args, **change))
                probe.assert_not_called()
                probe.return_value = dict(ready=True, version=adapters.CODEX_VERSION, login="chatgpt",
                                          credential_revision="private", raw="private")
                observed = runs.perform(project, "integration-preflight", args, expected_identity=(17, 22))
                self.assertEqual(observed["account"], "local-sign-in")
                self.assertEqual(observed["inference"], "not-verified")
                self.assertNotIn("private", repr(observed))
                probe.assert_called_once_with("codex", cwd=project, expected_stamp=row["version_stamp"],
                                              expected_identity=(17, 22))
                def change(*args, **kwargs):
                    executable.write_bytes(b"changed fixture")
                    return probe.return_value
                probe.side_effect = change
                with self.assertRaisesRegex(ValueError, "changed"):
                    runs.perform(project, "integration-preflight", args)

    def test_native_profiles_require_explicit_supported_pins(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory).resolve() / 'fixture'
            executable.write_text('fixture')
            with mock.patch.object(integration, 'discover', return_value=installation(str(executable))), \
                    mock.patch.dict(os.environ, {'APOLLO_COPILOT_ACP_VERSION': '1.2.3',
                        'APOLLO_CLINE_ACP_VERSION': '3.0.1', 'APOLLO_OPENCODE_ACP_VERSION': '2.2.6'}):
                profiles = [integration.native_profile(kind) for kind in integration.ACP_PROFILES]
                self.assertEqual(len({item['profile'] for item in profiles}), 3)
                self.assertEqual(profiles[0]['profile'], 'trusted-native-acp-report-v1')
                for kind in integration.ACP_PROFILES:
                    self.assertEqual(integration.route_for(kind).job_types, ('harness',))
                for pin in ('', '1.9.9', '2.2.5', '2.2.6-preview', '3.0.0'):
                    with mock.patch.dict(os.environ, {'APOLLO_OPENCODE_ACP_VERSION': pin}):
                        self.assertIsNone(integration.native_profile('opencode'))
                        self.assertIsNone(integration.route_for('opencode').active_protocol)

    def test_acp_scope_binds_routing_and_paths_without_credentials(self):
        class SelectedOnly(dict):
            def __getitem__(self, name):
                if name.endswith(('TOKEN', '_KEY')):
                    raise AssertionError('Credential read during scope check')
                return super().__getitem__(name)

        root = str(Path.cwd() / 'selected local directory')
        env = SelectedOnly(COPILOT_HOME=root, COPILOT_MODEL='private-model',
                           COPILOT_PROVIDER_API_KEY='fixture', GITHUB_TOKEN='fixture')
        result = integration.acp_scope('copilot', env)
        self.assertEqual(result['path_overrides'], ['COPILOT_HOME'])
        self.assertEqual(result['routing_overrides'], ['COPILOT_MODEL'])
        self.assertNotIn(root, repr(result))
        self.assertNotIn('private-model', repr(result))
        self.assertNotIn('fixture', repr(result))
        self.assertEqual(integration.acp_scope('copilot', dict(env, COPILOT_PROVIDER_API_KEY='rotated')), result)
        self.assertNotEqual(integration.acp_scope('copilot', dict(env, COPILOT_MODEL='changed')), result)
        self.assertNotEqual(integration.acp_scope('copilot', dict(env, COPILOT_HOME=root+'two')), result)

    def test_acp_profile_rejects_path_drift_and_relative_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory).resolve() / 'fixture'
            exe.write_text('fixture')
            with mock.patch.object(integration, 'discover', return_value=installation(str(exe))), \
                    mock.patch.object(process, 'capabilities', return_value=dict(host(True), backend='posix-process-group')), \
                    mock.patch.dict(os.environ, {'APOLLO_COPILOT_ACP_VERSION':'1.2.3',
                                               'COPILOT_HOME':str(exe.parent / 'first')}, clear=True):
                profile = integration.native_profile('copilot')
                self.assertIsNotNone(profile)
                inv = adapters.AdapterInvocation('copilot', [str(exe)], exe.parent, adapters.native_environment('copilot'),
                    False, 'fixture', {}, {}, '1.2.3', integration.COPILOT_ACP_PROFILE,
                    protocol='acp-v1', executable_revision=integration.executable_stamp(str(exe)))
                self.assertEqual(integration.invocation_profile(inv), profile)
                os.environ['COPILOT_HOME'] = str(exe.parent / 'second')
                self.assertNotEqual(integration.native_profile('copilot'), profile)
                self.assertEqual(integration.invocation_profile(inv), profile)
                os.environ['COPILOT_HOME'] = 'relative-path'
                self.assertIsNone(integration.native_profile('copilot'))
                summary = integration.runtime_preview(dict(harness='copilot', provider='native'))
                self.assertEqual(summary['status'], 'blocked')
                self.assertIn('COPILOT_HOME', summary['route_reason'])
                with self.assertRaises(adapters.AdapterUnavailable):
                    adapters.native_environment('copilot')

    def test_native_runtime_options_and_environment(self):
        with mock.patch.dict(os.environ, {'CLINE_API_KEY': 'fixture-key', 'CLINE_AUTO_APPROVE': 'true',
                'OPENAI_API_KEY': 'fixture-openai', 'OPENCODE_CONFIG_CONTENT': '{"permission":"allow"}',
                'OPENCODE_PERMISSION': 'allow', 'COPILOT_PROVIDER_API_KEY': 'fixture-copilot'}):
            requested = dict(model='provider/model', reasoning='high')
            self.assertEqual(adapters.native_command('cline', '/fixture/cline', requested),
                             ['/fixture/cline', '--acp', '--auto-approve', 'false', '--model', 'provider/model', '--thinking', 'high'])
            cline_env = adapters.native_environment('cline', requested)
            self.assertEqual(cline_env['CLINE_API_KEY'], 'fixture-key')
            self.assertNotIn('CLINE_AUTO_APPROVE', cline_env)
            self.assertNotIn('COPILOT_PROVIDER_API_KEY', cline_env)
            opencode_env = adapters.native_environment('opencode', requested)
            self.assertEqual(opencode_env['OPENAI_API_KEY'], 'fixture-openai')
            self.assertNotIn('OPENCODE_PERMISSION', opencode_env)
            config = json.loads(opencode_env['OPENCODE_CONFIG_CONTENT'])
            self.assertEqual(config['model'], 'provider/model')
            self.assertEqual(config['default_agent'], 'apollo-report')
            self.assertEqual({p['action'] for p in config['policies']},
                             {'tool.use','mcp.use','skill.use','plugin.use','websearch.use'})
            self.assertTrue(all(p['effect'] == 'deny' for p in config['policies'] + config['permissions']))
            self.assertIn('--model=provider/model', adapters.native_command('copilot', '/fixture/copilot', requested))
        with mock.patch.object(adapters, 'probe_adapter', side_effect=AssertionError('blocked settings launched CLI')):
            for harness, settings, kind, mcp in (
                ('cline', {'provider':'native'}, 'edit', False),
                ('opencode', {'provider':'native'}, 'harness', True),
                ('cline', {'provider':'wrong'}, 'harness', False),
                ('opencode', {'provider':'native','model':'not-qualified'}, 'harness', False),
                ('copilot', {'provider':'native','reasoning':'high'}, 'harness', False),
            ):
                self.assertFalse(adapters.probe_seat({'effective':dict(harness=harness, **settings)},
                    job_kind=kind, native_mcp=mcp)['ready'])

    def test_request_contract_and_actual_preflight_agree_without_vendor_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory).resolve() / 'fixture'
            exe.write_text('fixture')
            with mock.patch.object(integration, 'discover', return_value=installation(str(exe))), \
                    mock.patch.object(process, 'capabilities', return_value=dict(host(True), backend='posix-process-group')), \
                    mock.patch.dict(os.environ, {'APOLLO_CLINE_ACP_VERSION':'1.2.3',
                                               'APOLLO_OPENCODE_ACP_VERSION':'2.2.6'}), \
                    mock.patch.object(adapters, 'probe_adapter', side_effect=AssertionError('No native launch')), \
                    mock.patch.object(provider_keys, 'status', side_effect=AssertionError('No credential inspection')):
                data = integration.overview()
                rows = {row['harness']:row for row in data['harnesses']}
                self.assertEqual(rows['cline']['runtime_contract']['reasoning'], list(adapters.CLINE_REASONING))
                self.assertTrue(rows['claude']['runtime_contract']['provider_required'])
                self.assertFalse(rows['codex']['runtime_contract']['provider_required'])
                valid = integration.runtime_preview({'harness':'cline','provider':'native','reasoning':'high'})
                self.assertEqual(valid['status'], 'checks-required')
                self.assertEqual(valid['settings_state'], 'compatible-request')
                self.assertTrue(all(value is None for value in valid['observed'].values()))
                self.assertEqual(valid['readiness']['permissions'], 'per-job-approval-required')
                for settings, kind in (({'harness':'cline','provider':'native'},'edit'),
                                       ({'harness':'cline','provider':'wrong'},'harness'),
                                       ({'harness':'claude','provider':'anthropic','reasoning':'high'},'harness'),
                                       ({'harness':'codex','provider':'native'},'harness'),
                                       ({'harness':'opencode','provider':'native','model':'provider/'},'harness'),
                                       ({'harness':'opencode','provider':'native','model':'provider//model'},'harness'),
                                       ({'harness':'unknown'},'harness')):
                    with self.subTest(settings=settings, kind=kind):
                        preview = integration.runtime_preview(settings, kind)
                        self.assertEqual(preview['status'], 'blocked')
                        actual = adapters.probe_seat({'effective':settings}, job_kind=kind)
                        self.assertEqual(preview['settings_reason'], actual['reason'])
                self.assertEqual(integration.runtime_preview({'harness':'codex '})['settings_state'], 'compatible-request')
                for value in ({'harness':[]}, {'harness':'codex','model':'a\nb'}, {'harness':'codex','model':'x'*161},
                              {'harness':'codex','extra':'foo'}, None):
                    with self.assertRaises(ValueError):
                        integration.runtime_preview(value)
                with self.assertRaises(ValueError):
                    integration.runtime_preview({'harness':'codex'}, 'arbitrary-command')
                with mock.patch.dict(os.environ, {'APOLLO_CLINE_ACP_VERSION':''}):
                    preview = integration.runtime_preview({'harness':'cline','provider':'native'})
                    self.assertEqual(preview['settings_state'], 'compatible-request')
                    self.assertEqual(preview['route_state'], 'discovery-only')
                    self.assertEqual(preview['status'], 'blocked')

    def test_explicit_credential_metadata_has_same_precedence_without_decryption(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            with mock.patch.object(provider_keys, 'status') as saved, \
                    mock.patch.object(provider_keys, 'credential_for_run', side_effect=AssertionError('No decryption')), \
                    mock.patch.object(adapters, 'probe_adapter', side_effect=AssertionError('No native launch')), \
                    mock.patch.dict(os.environ, {claude.CREDENTIAL:'fixture-private-value'}):
                for harness, approved in (('claude', False), ('claude', 1), ('codex', True)):
                    with self.assertRaises(ValueError):
                        integration.credential_check(project, harness, approved)
                saved.assert_not_called()
                saved.return_value = {'stored':True, 'revision':'private-revision'}
                result = integration.credential_check(project, 'claude', True, expected_identity=(1,2))
                saved.assert_called_once_with(project, expected_identity=(1,2))
                self.assertEqual(result['source'], claude.SAVED_CREDENTIAL)
                self.assertEqual(result['credential_state'], 'present')
                self.assertNotIn('private', json.dumps(result))
                self.assertEqual(result['inference'], 'not-verified')
                saved.return_value = {'stored':False,'revision':None}
                self.assertEqual(integration.credential_check(project,'claude',True)['source'], claude.ENVIRONMENT_CREDENTIAL)
                with mock.patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(integration.credential_check(project,'claude',True)['credential_state'], 'missing')
                saved.side_effect = provider_keys.ProviderKeyUnavailable('fixture-private-value')
                result = integration.credential_check(project,'claude',True)
                self.assertEqual(result['credential_state'], 'unavailable')
                self.assertNotIn('private', json.dumps(result))

    def test_route_drift_and_prelaunch_replacement_refuse_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory).resolve() / 'fixture'
            exe.write_text('fixture')
            stamp = integration.executable_stamp(str(exe))
            with mock.patch.object(integration, 'discover', return_value=installation(str(exe))), \
                    mock.patch.object(process, 'capabilities', return_value=host()), \
                    mock.patch.dict(os.environ, {'APOLLO_CLINE_ACP_VERSION':'1.2.3'}), \
                    mock.patch.object(adapters, '_probe') as probe:
                def change_pin(*args, **kwargs):
                    os.environ['APOLLO_CLINE_ACP_VERSION'] = '1.2.4'
                    return subprocess.CompletedProcess([], 0, '1.2.3', '')
                probe.side_effect = change_pin
                with self.assertRaisesRegex(ValueError, 'route changed'):
                    integration.version_check('cline', stamp, True)
                probe.reset_mock()
                def replace(root):
                    exe.write_text('changed executable')
                    return {}
                with mock.patch.object(integration, 'diagnostic_environment', side_effect=replace):
                    with self.assertRaisesRegex(ValueError, 'installation changed'):
                        integration.version_check('codex', stamp, True)
                probe.assert_not_called()

    def test_acp_startup_refuses_replaced_executable_before_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory).resolve() / 'fixture'
            exe.write_text('fixture')
            stamp = integration.executable_stamp(str(exe))
            def replace(root):
                exe.write_text('replacement executable')
                return {}
            with mock.patch('harness_discovery.discover', return_value=installation(str(exe))), \
                    mock.patch.object(acp_stdio.posix_process, 'supported', return_value=True), \
                    mock.patch.object(process, 'available', return_value=True), \
                    mock.patch.object(integration, 'diagnostic_environment', side_effect=replace), \
                    mock.patch.object(acp_stdio, 'trusted_trial', side_effect=AssertionError('No launch')):
                result = acp_stdio.native_handshake('copilot', approved=True, expected_stamp=stamp)
                self.assertEqual(result.state, 'failed')
                self.assertIn('changed before', result.reason)

    def test_inventory_states_and_desktop_boundary(self):
        found = {name: installation('/fixture/' + name) for name in integration.ROUTES}
        found['claude'] = installation(status='invalid-override')
        found['cline'] = installation(status='missing')
        found['opencode'] = dict(detected=True, executable=None, launcher='/fixture/launcher', status='launcher-only')
        result = integration.inventory(host=host(), installations=found)
        rows = {row['harness']: row for row in result['harnesses']}
        self.assertEqual(set(rows), set(integration.ROUTES))
        self.assertEqual({key: row['state'] for key, row in rows.items()}, dict(codex='host-blocked',
            claude='invalid-location', copilot='discovery-only', cline='missing', opencode='launcher-only'))
        self.assertEqual(rows['codex']['job_types'], ['harness', 'edit'])
        self.assertEqual(rows['copilot']['job_types'], [])
        self.assertEqual(result['openchamber']['state'], 'not-checked')
        self.assertTrue(all(row['account_status'] == 'not-checked' for row in rows.values()))
        self.assertEqual(integration.inventory(host=host(True), installations=found)['harnesses'][0]['state'], 'check-required')

    def test_posix_lifecycle_does_not_qualify_claude_policy(self):
        found = {name: installation('/fixture/' + name) for name in integration.ROUTES}
        rows = {row['harness']: row for row in integration.inventory(
            host=dict(host(True), backend='posix-process-group'), installations=found)['harnesses']}
        self.assertEqual(rows['codex']['state'], 'check-required')
        self.assertEqual(rows['claude']['state'], 'host-blocked')
        self.assertIn('policy', rows['claude']['reason'])

    def test_api_discovery_never_runs_vendor_or_reads_credentials(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(integration, 'discover',
                side_effect=lambda _: installation()), mock.patch.object(process, 'capabilities', return_value=host()), \
                mock.patch.object(adapters, '_probe', side_effect=AssertionError('No implicit process launch')):
            project = Path(directory).resolve()
            result = runs.perform(project, 'integrations', {})
            self.assertEqual(len(result['harnesses']), 5)
            with self.assertRaises(ValueError):
                runs.perform(project, 'integrations', {'command': 'unexpected'})
            with self.assertRaises(ValueError):
                runs.perform(project, 'integration-version', {'harness': 'codex', 'stamp': '', 'approved': False})
            with self.assertRaises(ValueError):
                runs.perform(project, 'integration-version', {'harness': 'codex', 'stamp': '', 'approved': True,
                                                              'argv': ['arbitrary']})

    def test_version_observation_approval_revision_and_redaction(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory).resolve() / 'fixture'
            executable.write_text('trusted fixture')
            selected = installation(str(executable))
            with mock.patch.object(integration, 'discover', return_value=selected), \
                    mock.patch.object(process, 'capabilities', return_value=host()), \
                    mock.patch.object(adapters, '_probe') as probe:
                row = integration.overview()['harnesses'][0]
                stamp = row['version_stamp']
                self.assertTrue(stamp)
                probe.assert_not_called()
                for approved, supplied in ((False, stamp), (True, 'stale')):
                    with self.assertRaises(ValueError):
                        integration.version_check('codex', supplied, approved)
                probe.assert_not_called()
                probe.return_value = subprocess.CompletedProcess([], 0, 'codex-cli 0.166.0\n', '')
                observed = integration.version_check('codex', stamp, True)
                self.assertEqual(observed['version'], '0.166.0')
                self.assertEqual(observed['version_compatibility'], 'matches-pin')
                probe.return_value = subprocess.CompletedProcess([], 0, 'codex-cli 99.0.0', '')
                self.assertEqual(integration.version_check('codex', stamp, True)['version_compatibility'], 'mismatch')
                self.assertEqual(probe.call_args.args[0], [str(executable), '--version'])
                self.assertNotEqual(probe.call_args.args[1], executable.parent)
                self.assertTrue(probe.call_args.kwargs['trusted_posix'])
                diagnostic = probe.call_args.kwargs['env']
                self.assertNotEqual(diagnostic['HOME'], str(Path.home()))
                self.assertEqual(Path(diagnostic['CODEX_HOME']).parent, Path(diagnostic['HOME']))
                self.assertFalse(Path(diagnostic['HOME']).exists())
                for stdout, stderr in (('other-cli 0.166.0', ''),
                                       ('codex-cli 0.166.0', 'unexpected diagnostic'),
                                       ('codex-cli 0.166.0 extra text', '')):
                    probe.return_value = subprocess.CompletedProcess([], 0, stdout, stderr)
                    self.assertEqual(integration.version_check('codex', stamp, True)['version_status'], 'unknown')
                probe.return_value = subprocess.CompletedProcess([], 0, 'token=secret-1.2.3', '')
                observed = integration.version_check('codex', stamp, True)
                self.assertEqual(observed['version_status'], 'unknown')
                self.assertNotIn('secret', repr(observed))
                executable.write_text('changed installation content')
                with self.assertRaises(ValueError):
                    integration.version_check('codex', stamp, True)

    @unittest.skipUnless(sys.platform in ('darwin', 'linux'), 'POSIX local fixture')
    def test_real_local_version_probe_requires_explicit_consent(self):
        with tempfile.TemporaryDirectory(prefix='apollo version ') as directory:
            root = Path(directory).resolve()
            executable = root / 'codex'
            marker = root / 'invoked'
            executable.write_text('#!/bin/sh\nprintf "codex-cli 0.166.0\\n"\n' +
                                  'touch "' + str(marker) + '"\n', encoding='utf-8')
            executable.chmod(0o700)
            with mock.patch.dict(os.environ, {'APOLLO_CODEX_EXECUTABLE':str(executable)}):
                row = integration.overview()['harnesses'][0]
                self.assertFalse(marker.exists())
                self.assertTrue(row['version_check_available'])
                result = integration.version_check('codex', row['version_stamp'], True)
                self.assertEqual(result['version'], '0.166.0')
                self.assertTrue(marker.exists())
                self.assertEqual(integration.overview()['harnesses'][0]['state'],
                                 'check-required' if process.available() else 'host-blocked')

    def test_diagnostic_environment_is_disposable_and_does_not_import_credentials(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, {
                'CODEX_HOME': '/native-config', 'CLAUDE_CONFIG_DIR': '/native-claude',
                'ANTHROPIC_API_KEY': 'sentinel', 'COPILOT_PROVIDER_KEY': 'sentinel',
                'PATH': os.pathsep.join(('.', 'relative', str(Path(directory).resolve())))}):
            root = Path(directory).resolve()
            env = integration.diagnostic_environment(root)
            for name in ('HOME', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME'):
                self.assertTrue(Path(env[name]).is_dir())
                self.assertIn(root, Path(env[name]).parents)
            self.assertNotIn('ANTHROPIC_API_KEY', env)
            self.assertNotIn('COPILOT_PROVIDER_KEY', env)
            self.assertTrue(all(Path(part).is_absolute() for part in env['PATH'].split(os.pathsep)))

    def test_change_during_probe_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory).resolve() / 'fixture'
            executable.write_text('fixture')
            stamp = integration.executable_stamp(str(executable))
            def replace(*args, **kwargs):
                executable.write_text('replaced during probe')
                return subprocess.CompletedProcess([], 0, '1.2.3', '')
            with mock.patch.object(integration, 'discover', return_value=installation(str(executable))), \
                    mock.patch.object(process, 'capabilities', return_value=host()), \
                    mock.patch.object(adapters, '_probe', side_effect=replace):
                with self.assertRaisesRegex(ValueError, 'changed during'):
                    integration.version_check('codex', stamp, True)


if __name__ == '__main__':
    unittest.main()
