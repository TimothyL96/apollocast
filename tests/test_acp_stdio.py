"""Exercise actual bidirectional local pipes with a synthetic trusted agent."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import acp_stdio, integration, posix_process, process

FIXTURE = r'''
import json, os, sys, time
mode = sys.argv[1]
def read():
    return json.loads(sys.stdin.buffer.readline())
def send(obj):
    data = (json.dumps(dict(jsonrpc='2.0', **obj), ensure_ascii=False) + '\n').encode('utf-8')
    # Deliberately split a frame across reads.
    os.write(1, data[:7]); os.write(1, data[7:])
def respond(req, result):
    send(dict(id=req['id'], result=result))
req = read()
assert req['method'] == 'initialize'
if mode == 'silent':
    time.sleep(8)
if mode == 'malformed':
    os.write(1, b'{broken secret\n'); sys.exit(0)
respond(req, dict(protocolVersion=1, agentCapabilities={'loadSession': True}, authMethods=[{'id':'private'}]))
line = sys.stdin.buffer.readline()
if mode == 'handshake':
    assert not line, 'a handshake must never create a session'
    sys.exit(0)
req = json.loads(line)
assert req['method'] == 'session/new' and req['params']['mcpServers'] == []
respond(req, dict(sessionId='fixture', configOptions=[]))
if mode == 'metadata':
    send(dict(method='session/update', params=dict(sessionId='fixture', update=dict(sessionUpdate='session_info_update', title='private title'))))
req = read()
assert req['method'] == 'session/prompt'
assert req['params']['prompt'][0]['text'] == 'approved fixture'
if mode == 'cancel':
    assert read()['method'] == 'session/cancel'
    sys.exit(0)
if mode == 'deny':
    send(dict(id=80, method='session/request_permission', params={'sessionId':'fixture'}))
    assert read()['result']['outcome']['outcome'] == 'cancelled'
if mode == 'overflow':
    os.write(2, b'z' * (3 * 1024 * 1024)); sys.exit(0)
send(dict(method='session/update', params=dict(sessionId='fixture', update=dict(sessionUpdate='agent_message_chunk', content=dict(type='text',text=os.environ['COPILOT_PROVIDER_API_KEY'] if mode == 'secret' else 'Candidate result ∑')))))
respond(req, dict(stopReason='end_turn'))
if mode == 'metadata':
    send(dict(method='session/update', params=dict(sessionId='fixture', update=dict(sessionUpdate='usage_update', used=10, size=100))))
if mode == 'late-message':
    send(dict(method='session/update', params=dict(sessionId='fixture', update=dict(sessionUpdate='agent_message_chunk', content=dict(type='text',text='late')))))
if mode == 'late':
    os.write(1, b'{')
if mode == 'nonzero':
    sys.exit(7)
assert not sys.stdin.buffer.readline()
'''


@unittest.skipUnless(process.available(), 'Trusted local lifecycle')
class StdioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='apollo stdio ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def trial(self, mode, **kwargs):
        options = dict(cwd=self.root, env=dict(os.environ), timeout=4, prompt='approved fixture')
        options.update(kwargs)
        return acp_stdio.trusted_trial([sys.executable, '-I', '-B', '-c', FIXTURE, mode], **options)

    def test_full_duplex_turn_and_eof(self):
        events = []
        result = self.trial('success', publish=events.append)
        self.assertEqual(result.state, 'completed')
        self.assertEqual(result.report, 'Candidate result ∑'.encode())
        self.assertEqual([item['stage'] for item in events], ['session-opened', 'response-received', 'turn-completed'])
        self.assertNotIn('private', repr(result.capabilities))
        self.assertTrue(all(item['provisional'] for item in events))

    def test_core_metadata_after_end_turn_does_not_invalidate_report(self):
        events = []
        result = self.trial('metadata', publish=events.append)
        self.assertEqual(result.state, 'completed')
        self.assertEqual(result.report, 'Candidate result ∑'.encode())
        self.assertNotIn('private', repr(events))

    def test_handshake_does_not_open_a_session(self):
        result = self.trial('handshake', prompt=None)
        self.assertEqual(result.state, 'initialized')
        self.assertIsNone(result.report)
        self.assertEqual(result.capabilities['native_auth'], 'unverified')

    def test_invalid_denied_late_nonzero_and_overflow_discard_candidates(self):
        for mode in ('deny', 'late', 'late-message', 'nonzero', 'malformed', 'overflow'):
            with self.subTest(mode=mode):
                result = self.trial(mode)
                self.assertIn(result.state, ('failed', 'output-limit'))
                self.assertIsNone(result.report)
                self.assertNotIn('secret', repr(result))

    def test_deadline_and_cancellation_while_silent(self):
        start = time.monotonic()
        result = self.trial('silent', timeout=.4)
        self.assertEqual(result.state, 'timeout')
        self.assertLess(time.monotonic() - start, 3)
        start = time.monotonic()
        result = self.trial('silent', cancel=lambda: time.monotonic() - start >= .4)
        self.assertEqual(result.state, 'cancelled')
        self.assertIsNone(result.report)

    def test_managed_turn_denial_timeout_and_secret_never_materialize_candidate(self):
        from run_engine import adapters, process
        from tests import patched_environment
        if not process.available():
            self.skipTest('Managed process identity unavailable')
        exe = Path(sys.executable).resolve()
        output = self.root / 'candidate.txt'
        for mode, expected in [('success', 'passed'), ('deny', 'failed'), ('secret', 'failed'),
                               ('late-message', 'failed'), ('nonzero', 'failed'), ('silent', 'failed')]:
            with self.subTest(mode=mode), patched_environment({'APOLLO_COPILOT_EXECUTABLE': str(exe),
                                                               'APOLLO_COPILOT_ACP_VERSION': '1.2.3'}):
                inv = adapters.AdapterInvocation('copilot', [str(exe), '-I', '-B', '-c', FIXTURE, mode],
                    self.root, {**adapters._vendor_env(), 'COPILOT_PROVIDER_API_KEY': 'synthetic-native-secret'},
                    False, 'approved fixture', {'harness': 'copilot'}, {}, '1.2.3',
                    integration.COPILOT_ACP_PROFILE, protocol='acp-v1',
                    executable_revision=integration.executable_stamp(str(exe)))
                evidence, events, observations = [], [], []
                state, reason = acp_stdio.managed_report(inv, output=output, timeout=.5 if mode == 'silent' else 5,
                    cancel=lambda: False, started=lambda key: evidence.append(key) or True,
                    attempt='fixture-' + mode, publish=events.append, observe_capabilities=observations.append)
                self.assertEqual(state, expected, reason)
                self.assertEqual(len(observations), int(expected == 'passed'))
                if observations:
                    record = observations[0]
                    self.assertEqual(record['effective_model'], 'unknown')
                    self.assertEqual(record['executable_revision'], inv.executable_revision)
                    self.assertNotIn('private', repr(record))
                self.assertEqual(len(evidence), 1)
                self.assertTrue(process.attempt_stopped('fixture-' + mode, evidence[0]))
                self.assertEqual(output.exists(), expected == 'passed')
                if output.exists():
                    output.unlink()
                self.assertNotIn('synthetic-native-secret', repr(events) + repr(reason) + repr(inv))

    def test_managed_cancellation_sends_protocol_cancel_and_discards_report(self):
        from run_engine import adapters, process
        from tests import patched_environment
        if not process.available():
            self.skipTest('Managed process identity unavailable')
        exe = Path(sys.executable).resolve()
        output = self.root / 'candidate.txt'
        # Agent writes a marker only after it receives the actual cancel frame.
        marker = self.root / 'cancel-received'
        script = FIXTURE.replace("assert read()['method'] == 'session/cancel'",
            "assert read()['method'] == 'session/cancel'\n    open(" + repr(str(marker)) + ", 'w').close()")
        # Make cancellation happen only after the prompt is received, not while
        # creating the session. The fixture tells us at the prompt boundary.
        ready = self.root / 'prompt-received'
        script = script.replace("if mode == 'cancel':", "if mode == 'cancel':\n    open(" + repr(str(ready)) + ", 'w').close()")
        with patched_environment({'APOLLO_COPILOT_EXECUTABLE': str(exe), 'APOLLO_COPILOT_ACP_VERSION': '1.2.3'}):
            inv = adapters.AdapterInvocation('copilot', [str(exe), '-I', '-B', '-c', script, 'cancel'], self.root,
                adapters._vendor_env(), False, 'approved fixture', {}, {}, '1.2.3', integration.COPILOT_ACP_PROFILE,
                protocol='acp-v1', executable_revision=integration.executable_stamp(str(exe)))
            evidence = []
            state, reason = acp_stdio.managed_report(inv, output=output, timeout=5,
                cancel=ready.exists, started=lambda key: evidence.append(key) or True,
                attempt='fixture-cancel', publish=lambda _: None)
        self.assertEqual(state, 'cancelled', reason)
        self.assertFalse(output.exists())
        self.assertTrue(marker.exists())
        self.assertTrue(process.attempt_stopped('fixture-cancel', evidence[0]))

    def test_native_probe_is_explicit_disposable_and_never_prompts(self):
        executable = self.root / 'trusted-fixture'
        executable.write_text('fixture', encoding='utf-8')
        with self.assertRaises(ValueError):
            acp_stdio.native_handshake('copilot')
        def inspect(argv, *, cwd, env, **options):
            self.assertEqual(argv, [str(executable), '--acp', '--stdio'])
            self.assertNotEqual(cwd, self.root)
            self.assertNotEqual(env['HOME'], str(Path.home()))
            self.assertNotIn('ANTHROPIC_API_KEY', env)
            self.assertNotIn('COPILOT_PROVIDER_KEY', env)
            self.assertNotIn('prompt', options)
            return acp_stdio.Observation('initialized')
        with mock.patch('harness_discovery.discover', return_value={'executable':str(executable)}), \
                mock.patch.object(acp_stdio, 'trusted_trial', side_effect=inspect), \
                mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY':'synthetic', 'COPILOT_PROVIDER_KEY':'synthetic'}):
            self.assertEqual(acp_stdio.native_handshake('copilot', approved=True).state, 'initialized')


if __name__ == '__main__':
    unittest.main()
