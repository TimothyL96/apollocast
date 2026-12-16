"""Synthetic ACP v1 frames; no live harness, authentication or inference."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import acp, integration


def rpc(**fields):
    return acp.encode(dict(jsonrpc='2.0', **fields))


def response(request, **result):
    return rpc(id=json.loads(request)['id'], result=result)


def update(kind, **fields):
    return rpc(method='session/update', params=dict(sessionId='fixture', update=dict(sessionUpdate=kind, **fields)))


class AcpContractTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.client = acp.ReportSession(timeout=10, publish=self.events.append)

    def ready(self):
        initialize = self.client.initialize()
        self.assertEqual(json.loads(initialize)['params']['clientCapabilities'], {})
        self.client.feed(response(initialize, protocolVersion=1, agentCapabilities={
            'loadSession': True, 'mcpCapabilities': {'http': True}}, authMethods=[{'id': 'private'}]))
        self.assertEqual(self.client.capabilities['native_auth'], 'unverified')
        self.assertNotIn('private', repr(self.client.capabilities))
        session = self.client.new_session(Path.cwd())
        self.assertEqual(json.loads(session)['params']['mcpServers'], [])
        self.client.feed(response(session, sessionId='fixture', configOptions=[
            {'category': 'model', 'id': 'private model', 'currentValue': 'private value'},
            {'category': 'thought_level', 'id': 'private effort'}]))
        self.assertTrue(self.client.capabilities['model_option_advertised'])
        self.assertTrue(self.client.capabilities['thought_level_option_advertised'])
        self.assertFalse(self.client.capabilities['mode_option_advertised'])
        self.assertNotIn('private', repr(self.client.capabilities))
        return self.client.prompt('approved fixture')

    def test_advertised_settings_bind_the_requested_turn_without_retaining_ids(self):
        def start(options):
            client = acp.ReportSession(timeout=10, requested=dict(model="private-model"))
            client.feed(response(client.initialize(), protocolVersion=1))
            client.feed(response(client.new_session(Path.cwd()), sessionId="fixture", configOptions=options))
            return client

        option = dict(category="model", type="select", currentValue="private-model",
                      options=[dict(value="private-model", name="Example")])
        self.assertEqual(start([]).capabilities["requested_options"]["model"], "unknown")
        client = start([option])
        self.assertEqual(client.capabilities["requested_options"]["model"], "matched")
        self.assertNotIn("private-model", repr(client.capabilities))
        client.prompt("approved")
        with self.assertRaises(acp.ProtocolError):
            client.feed(update("config_option_update", configOptions=[]))
        client = start([option])
        prompt = client.prompt("approved")
        client.feed(update("agent_message_chunk", content={"type": "text", "text": "candidate"}))
        client.feed(response(prompt, stopReason="end_turn"))
        with self.assertRaises(acp.ProtocolError):
            client.feed(update("config_option_update", configOptions=[dict(option, currentValue="other")]))
        with self.assertRaises(acp.ProtocolError):
            client.result()
        for options in ([None], [option, option], [dict(option, currentValue="other")], [dict(option, options=[])]):
            with self.assertRaises(acp.ProtocolError):
                start(options)

    def test_fragmented_report_and_correlated_result(self):
        prompt = self.ready()
        frame = update('agent_message_chunk', content={'type': 'text', 'text': 'Hello ∑'})
        self.client.feed(frame[:15])
        self.client.feed(frame[15:] + update('agent_thought_chunk', content={'type': 'text', 'text': 'secret thought'}))
        self.client.feed(response(prompt, stopReason='end_turn'))
        self.assertEqual(self.client.result(), 'Hello ∑'.encode())
        self.assertEqual(self.events, [{'stage': 'session-opened', 'provisional': True},
                                       {'stage': 'response-received', 'provisional': True},
                                       {'stage': 'turn-completed', 'provisional': True}])
        self.assertTrue(self.client.capabilities['mcp_http'])
        self.assertEqual(integration.describe('copilot')['qualification'], 'not-qualified')

    def test_usage_presence_and_session_options_are_sanitized(self):
        initialize = self.client.initialize()
        self.client.feed(response(initialize, protocolVersion=1, agentCapabilities={
            'sessionCapabilities': {'resume': {}, 'close': {}, 'systemPrompt': {'mode': {'override': {}}}}}))
        session = self.client.new_session(Path.cwd())
        self.client.feed(response(session, sessionId='fixture', configOptions=[
            {'category': 'model', 'type': 'select', 'id': 'fixture-private-id',
             'options': [{'value': 'fixture-private-value', 'name': 'fixture-private-name'}]}]))
        self.client.feed(update('usage_update', used=123, size=456))
        self.assertNotIn('usage_update_observed', self.client.capabilities)
        prompt = self.client.prompt('approved fixture')
        self.client.feed(update('usage_update', used=123, size=456, secret='fixture-private'))
        self.assertTrue(self.client.capabilities['usage_update_observed'])
        self.assertTrue(self.client.capabilities['resume_session'])
        self.assertTrue(self.client.capabilities['system_prompt_override'])
        self.assertEqual(self.client.capabilities['option_counts']['model'], 1)
        self.assertNotIn('fixture-private', repr(self.client.capabilities))
        self.assertNotIn('123', repr(self.client.capabilities))
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'report'}))
        self.client.feed(response(prompt, stopReason='end_turn'))
        self.assertEqual(self.client.result(), b'report')

    def test_core_metadata_during_and_after_turn_is_discarded(self):
        prompt = self.ready()
        self.client.feed(update('session_info_update', title='private title'))
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'report'}))
        self.client.feed(response(prompt, stopReason='end_turn'))
        self.client.feed(update('session_info_update', title='private title after turn') +
                         update('usage_update', used=10, size=100))
        self.assertEqual(self.client.result(), b'report')
        self.assertNotIn('private', repr(self.events))
        self.assertTrue(all(event['provisional'] for event in self.events))
        with self.assertRaises(acp.ProtocolError):
            self.client.feed(update('tool_call', title='late tool'))

    def test_server_permission_request_is_cancelled_and_report_is_not_accepted(self):
        prompt = self.ready()
        replies = self.client.feed(rpc(id='permission', method='session/request_permission',
                                      params={'sessionId': 'fixture', 'options': [{'optionId': 'allow'}]}))
        self.assertEqual(json.loads(replies[0])['result']['outcome'], {'outcome': 'cancelled'})
        self.assertEqual(self.client.tool_observations(), dict(coverage="partial", calls=[dict(kind="acp-permission", state="refused")]))
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'report'}))
        with self.assertRaises(acp.ProtocolError):
            self.client.feed(response(prompt, stopReason='end_turn'))
        with self.assertRaises(acp.ProtocolError):
            self.client.result()

    def test_fs_terminal_and_unknown_agent_requests_are_never_granted(self):
        self.ready()
        for method in ('fs/read_text_file', 'terminal/create', 'extension/secret'):
            reply, = self.client.feed(rpc(id=10, method=method, params={'path': 'private path'}))
            self.assertEqual(json.loads(reply)['error']['code'], -32601)
            self.assertNotIn(b'private path', reply)
        self.assertTrue(self.client.unexpected_access)

    def test_reported_tool_activity_blocks_restricted_completion(self):
        prompt = self.ready()
        self.client.feed(update('tool_call', title='private file', toolCallId='secret-id'))
        self.client.feed(update('tool_call_update', toolCallId='secret-id', status='completed'))
        self.assertEqual(self.events.count({'stage': 'tool-observed', 'provisional': True}), 1)
        self.assertEqual(self.client.tool_observations(), dict(coverage="partial", calls=[dict(kind="acp-tool", state="unclassified")]))
        self.assertNotIn("secret-id", repr(self.client.tool_observations()))
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'report'}))
        with self.assertRaises(acp.ProtocolError):
            self.client.feed(response(prompt, stopReason='end_turn'))

    def test_cancelled_turn_discards_output_even_if_end_turn_arrives(self):
        prompt = self.ready()
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'before cancellation'}))
        self.assertEqual(json.loads(self.client.cancel())['method'], 'session/cancel')
        self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'after cancellation'}))
        self.client.feed(response(prompt, stopReason='end_turn'))
        self.assertEqual(self.client.phase, 'cancelled')
        self.assertEqual(self.client.report, b'')
        with self.assertRaises(acp.ProtocolError):
            self.client.result()

    def test_unmatched_response_duplicate_json_and_wrong_protocol_fail_closed(self):
        for frame in (rpc(id=999, result={}), b'{"jsonrpc":"2.0","id":0,"id":1,"result":{}}\n',
                      rpc(id=0, result={'protocolVersion': 2}), rpc(id=False, result={'protocolVersion': 1})):
            with self.subTest(frame=frame):
                self.client = acp.ReportSession(timeout=10)
                self.client.initialize()
                with self.assertRaises(acp.ProtocolError):
                    self.client.feed(frame)
                self.assertEqual(self.client.phase, 'failed')

    def test_wrong_session_late_event_and_incomplete_transport_cannot_be_published(self):
        self.ready()
        with self.assertRaises(acp.ProtocolError):
            self.client.feed(rpc(method='session/update', params={'sessionId': 'other', 'update': {}}))
        for tail in (b'{', update('agent_message_chunk', content={'type': 'text', 'text': 'late'})):
            self.client = acp.ReportSession(timeout=10)
            request = self.ready()
            self.client.feed(update('agent_message_chunk', content={'type': 'text', 'text': 'report'}))
            self.client.feed(response(request, stopReason='end_turn'))
            with self.assertRaises(acp.ProtocolError):
                self.client.feed(tail)
                self.client.result()

    def test_time_and_frame_limits_do_not_echo_secrets(self):
        now = [0]
        client = acp.ReportSession(timeout=1, clock=lambda: now[0])
        client.initialize()
        now[0] = 2
        with self.assertRaisesRegex(acp.ProtocolError, 'time limit'):
            client.check_deadline()
        with mock.patch.object(acp, 'MAX_FRAME', 64):
            client = acp.ReportSession(timeout=10)
            with self.assertRaises(acp.ProtocolError) as error:
                client.feed(b'secret' * 50)
            self.assertNotIn('secret', str(error.exception))
        self.client.initialize()
        with self.assertRaises(acp.ProtocolError) as error:
            self.client.feed(rpc(id=0, error={'code': -1, 'message': 'raw key sentinel'}))
        self.assertNotIn('raw key sentinel', str(error.exception))


if __name__ == '__main__':
    unittest.main()
