"""Bounded ACP v1 session contract used by the local qualification transport.

This protocol layer does not launch a harness, authenticate, grant permissions,
provide file/terminal access, or establish sandboxing. A transport must drive it
under a qualified process boundary, deliver outbound frames, and check the
monotonic deadline even when the agent is silent. It is not a dispatch route.
"""

import json
import time
from pathlib import Path

from . import capabilities


MAX_FRAME = 256 * 1024
MAX_WIRE = 2 * 1024 * 1024
MAX_REPORT = 256 * 1024
MAX_SESSION_ID = 256
PROTOCOL_VERSION = 1


class ProtocolError(ValueError):
    """A redacted error suitable for the local integration boundary."""


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ProtocolError('Duplicate ACP message fields')
    return result


def _invalid_constant(_):
    raise ProtocolError('Invalid ACP JSON constant')


def encode(message):
    try:
        data = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')
    except (ValueError, TypeError, RecursionError):
        raise ProtocolError('Invalid outbound ACP message') from None
    if len(data) > MAX_FRAME:
        raise ProtocolError('ACP message exceeded its frame limit')
    return data + b'\n'


class Frames:
    """Strict newline-framed JSON-RPC with bounded cumulative buffering."""

    def __init__(self):
        self.buffer = bytearray()
        self.received = 0

    def feed(self, chunk):
        if not isinstance(chunk, bytes) or self.received + len(chunk) > MAX_WIRE:
            raise ProtocolError('ACP stream exceeded its byte limit')
        self.received += len(chunk)
        self.buffer.extend(chunk)
        while True:
            end = self.buffer.find(b'\n')
            if end < 0:
                if len(self.buffer) > MAX_FRAME:
                    raise ProtocolError('ACP message exceeded its frame limit')
                break
            if not 0 < end <= MAX_FRAME:
                raise ProtocolError('Invalid ACP message frame')
            frame = bytes(self.buffer[:end])
            del self.buffer[:end + 1]
            try:
                message = json.loads(frame.decode('utf-8'), object_pairs_hook=_object,
                                     parse_constant=_invalid_constant)
            except (ValueError, RecursionError):
                raise ProtocolError('Invalid ACP JSON message') from None
            if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
                raise ProtocolError('Invalid ACP JSON-RPC envelope')
            yield message

    def finish(self):
        if self.buffer:
            raise ProtocolError('Incomplete ACP message at transport exit')


def _identifier(value):
    return (isinstance(value, str) and 0 < len(value) <= MAX_SESSION_ID and
            all(32 <= ord(c) < 127 for c in value))


def _rpc_id(value):
    return type(value) is int or _identifier(value)


class ReportSession:
    """One restricted text-report turn; all agent-originated authority is denied.

    Outbound calls and inbound bytes are intentionally transport-independent so
    native stdio adapters and synthetic fixtures can exercise the same contract.
    The caller may only publish `result()` after an independent process/scope
    check, and must discard this object if the transport reports a failure.
    """

    def __init__(self, *, timeout, publish=lambda _: None, clock=time.monotonic, requested=None, operations=(),
                 steering_ack=lambda *_: None):
        if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
            raise ValueError('Invalid ACP session timeout')
        self.clock = clock
        self.deadline = clock() + timeout
        self.publish = publish
        self.requested = {category: requested[key] for category, key in
                          (("model", "model"), ("thought_level", "reasoning"))
                          if requested and requested.get(key)}
        self.frames = Frames()
        self.phase = 'new'
        self.pending = None
        self.next_id = 0
        self.session = None
        self.operations = frozenset(operations)
        self.steering_ack = steering_ack
        self.steering_pending = None
        self.steering = False
        self.capabilities = None
        self.report = bytearray()
        self.unexpected_access = False
        self.stop_reason = None
        self.cancelled = False
        self.sent = 0
        self._tool_seen = False
        # Local correlation only. Never retain tool names, titles, arguments,
        # results, paths or native IDs in a durable observation.
        self._observed_calls = {}

    def _check_configuration(self, options):
        """The native command selects settings. A contradictory session cannot proceed."""
        if not self.requested:
            return
        observed = self.capabilities.setdefault("requested_options", {})
        if options is not None and (not isinstance(options, list) or len(options) > capabilities.MAX_OPTION_ENTRIES
                                    or any(not isinstance(item, dict) for item in options)):
            self._fail("Invalid ACP session configuration")
        counts = capabilities.acp_option_counts(options)
        for category, expected in self.requested.items():
            matches = [item for item in options or [] if isinstance(item, dict) and item.get("category") == category]
            if not matches:
                if observed.get(category) == "matched":
                    self._fail("ACP session lost an approved selection")
                observed[category] = "unknown"
                continue
            if len(matches) != 1 or not counts[category] or matches[0].get("currentValue") != expected:
                self._fail("ACP session configuration differs from the approved request")
            choices = matches[0]["options"]
            if not any(option["value"] == expected for group in choices for option in group.get("options", [group])):
                self._fail("ACP selection is outside the advertised options")
            observed[category] = "matched"

    def _observe_call(self, kind, key, state):
        if key in self._observed_calls or len(self._observed_calls) < 32:
            previous = self._observed_calls.get(key)
            if previous and previous['state'] != 'pending':
                return
            self._observed_calls[key] = dict(kind=kind, state=state)

    def tool_observations(self):
        calls = list(self._observed_calls.values())
        return dict(coverage='partial' if calls else 'unknown', calls=calls)

    def _event(self, stage):
        # Protocol milestones are tentative until transport exit and the
        # caller's independent scope/evidence checks. Never report job success.
        self.publish(dict(stage=stage, provisional=True))

    def _fail(self, reason):
        self.phase = 'failed'
        self.report.clear()
        raise ProtocolError(reason)

    def check_deadline(self):
        if self.clock() >= self.deadline:
            self._fail('ACP session reached its time limit')
        if self.phase == 'failed':
            raise ProtocolError('ACP session is not usable')

    def _send(self, message):
        frame = encode(dict(jsonrpc='2.0', **message))
        self.sent += len(frame)
        if self.sent > MAX_WIRE:
            self._fail('ACP outbound stream exceeded its byte limit')
        return frame

    def _request(self, method, params, phase):
        self.check_deadline()
        if self.pending is not None:
            self._fail('An ACP request is already pending')
        request_id = self.next_id
        frame = self._send(dict(id=request_id, method=method, params=params))
        self.next_id += 1
        self.pending = request_id
        self.phase = phase
        return frame

    def initialize(self):
        if self.phase != 'new':
            self._fail('ACP initialization is out of sequence')
        # No client-owned filesystem, terminal, subagent or auth interaction.
        return self._request('initialize', dict(protocolVersion=PROTOCOL_VERSION, clientCapabilities={}),
                             'initializing')

    def new_session(self, cwd):
        if self.phase != 'initialized':
            self._fail('ACP session creation is out of sequence')
        cwd = Path(cwd)
        if not cwd.is_absolute():
            self._fail('ACP session needs an absolute approved working directory')
        return self._request('session/new', dict(cwd=str(cwd), mcpServers=[]), 'creating')

    def resume_session(self, cwd, session):
        if (self.phase != 'initialized' or 'resume' not in self.operations or
                self.capabilities.get('resume_session') is not True or not _identifier(session) or not Path(cwd).is_absolute()):
            self._fail('ACP resume requires its exact reviewed operation and advertised capability')
        self.session = session
        return self._request('session/resume', dict(sessionId=session, cwd=str(cwd), mcpServers=[]), 'resuming')

    def prompt(self, text):
        if self.phase != 'ready' or self.unexpected_access:
            self._fail('ACP prompt is out of sequence or outside its permission profile')
        if not isinstance(text, str) or not text.strip():
            self._fail('ACP report requires a nonempty approved prompt')
        return self._request('session/prompt', dict(sessionId=self.session,
                                                   prompt=[dict(type='text', text=text)]), 'prompting')

    def steer(self, text, reference):
        self.check_deadline()
        if (self.phase != 'prompting' or 'steer' not in self.operations or not self.steering or
                self.steering_pending is not None or self.unexpected_access or not isinstance(text, str) or
                not text.strip() or not _identifier(reference)):
            self._fail('ACP steering is unavailable for the exact active turn')
        request = self.next_id
        self.next_id += 1
        self.steering_pending = (request, self.pending, reference)
        params = dict(sessionId=self.session, prompt=[dict(type='text', text=text)],
                      _meta=dict(steering=dict(idleBehavior='promptRequired')))
        return self._send(dict(id=request, method='_session/steering', params=params))

    def cancel(self):
        self.check_deadline()
        if self.phase != 'prompting':
            self._fail('ACP cancellation is out of sequence')
        self.cancelled = True
        self.report.clear()
        self.phase = 'cancelling'
        return self._send(dict(method='session/cancel', params=dict(sessionId=self.session)))

    def feed(self, chunk):
        """Consume inbound bytes; return mandatory protocol replies to send."""
        self.check_deadline()
        replies = []
        try:
            for message in self.frames.feed(chunk):
                self.check_deadline()
                if 'method' in message:
                    if 'result' in message or 'error' in message or not isinstance(message['method'], str):
                        self._fail('Invalid ACP method envelope')
                    reply = self._agent_method(message)
                    if reply is not None:
                        replies.append(reply)
                else:
                    self._response(message)
        except ProtocolError:
            self.phase = 'failed'
            self.report.clear()
            raise
        return replies

    def _agent_method(self, message):
        method = message['method']
        params = message.get('params', {})
        if not isinstance(params, dict):
            self._fail('Invalid ACP method parameters')
        if 'id' in message:
            # Never grant a server-initiated request, including filesystem,
            # terminal, elicitation, auth or an unknown extension.
            self.unexpected_access = True
            if not _rpc_id(message['id']):
                self._fail('Invalid ACP agent request ID')
            # A refusal response is produced by this client. It is not proof
            # that the native server obeyed the refusal or never used its own tools.
            self._observe_call('acp-permission', ('request', message['id']), 'refused')
            if method == 'session/request_permission' and params.get('sessionId') == self.session and self.session:
                return self._send(dict(id=message['id'], result=dict(outcome=dict(outcome='cancelled'))))
            return self._send(dict(id=message['id'], error=dict(code=-32601, message='Unsupported by this client')))
        if method != 'session/update':
            # Notifications cannot grant authority. Unknown optional events
            # are not retained or reflected as verified capabilities.
            return None
        if not self.session or params.get('sessionId') != self.session:
            self._fail('ACP update does not belong to the current session')
        update = params.get('update')
        if not isinstance(update, dict):
            self._fail('Invalid ACP session update')
        kind = update.get('sessionUpdate')
        if kind == "config_option_update" and self.phase != "cancelled":
            # Transport still drains after end_turn. Reject contradictory metadata
            # until EOF, without promoting late matches to evidence for the turn.
            previous = self.capabilities.get("requested_options", {}).copy()
            self._check_configuration(update.get("configOptions"))
            if self.phase == "completed" and self.requested:
                self.capabilities["requested_options"] = previous
        # ACP v1 permits core metadata outside an active prompt, including
        # session_info_update. Discard these payloads, including any title,
        # commands or usage; never treat them as authority or result evidence.
        metadata = ('available_commands_update', 'current_mode_update', 'config_option_update',
                    'session_info_update', 'usage_update')
        if self.phase == 'resuming' and kind in metadata:
            return None
        if self.phase not in ('ready', 'prompting', 'cancelling'):
            if self.phase in ('completed', 'cancelled') and kind in metadata:
                return None
            self._fail('ACP update arrived outside the active session')
        if kind in ('tool_call', 'tool_call_update', 'subagent_update', 'session_message', 'session_message_chunk'):
            self.unexpected_access = True
            if kind in ('tool_call', 'tool_call_update'):
                call = update.get('toolCallId')
                if _identifier(call):
                    state = 'unclassified' if update.get('status') in ('completed', 'failed') else 'pending'
                    self._observe_call('acp-tool', ('call', call), state)
                else:
                    self._observe_call('acp-tool', ('unknown-call',), 'unclassified')
            else:
                self._observe_call('acp-tool', ('other-update',), 'unclassified')
            if not self._tool_seen:
                self._event('tool-observed')
                self._tool_seen = True
        elif kind == 'usage_update':
            if self.phase in ('prompting', 'cancelling'):
                self.capabilities['usage_update_observed'] = True
        elif kind == 'agent_message_chunk':
            if self.phase not in ('prompting', 'cancelling'):
                self._fail('ACP report arrived outside the prompt turn')
            content = update.get('content')
            if not isinstance(content, dict) or content.get('type') != 'text' or not isinstance(content.get('text'), str):
                self._fail('ACP restricted report accepts text only')
            try:
                text = content['text'].encode('utf-8')
            except UnicodeError:
                self._fail('ACP report contains invalid text')
            if not self.cancelled:
                if len(self.report) + len(text) > MAX_REPORT:
                    self._fail('ACP report exceeded its byte limit')
                if not self.report:
                    self._event('response-received')
                self.report.extend(text)
        elif kind not in ("user_message_chunk", "agent_thought_chunk", "plan", *metadata):
            self._fail("Unsupported ACP session update for the restricted profile")
        return None

    def _response(self, message):
        if self.steering_pending is not None and message.get('id') == self.steering_pending[0]:
            _, turn, ref = self.steering_pending
            result = message.get('result')
            outcome = result.get('outcome') if isinstance(result, dict) else None
            if (type(message['id']) is not int or 'error' in message or self.phase != 'prompting' or
                    self.pending != turn or outcome not in ('injected', 'promptRequired')):
                self._fail('ACP did not acknowledge steering for the exact active turn')
            if outcome == 'promptRequired' and result.get('reason') != 'noRunningTurn':
                self._fail('ACP returned an unsupported steering refusal')
            self.steering_pending = None
            self.steering_ack(ref, outcome)
            return
        if (self.pending is None or type(message.get('id')) is not int or message['id'] != self.pending or
                ('error' in message) == ('result' in message)):
            self._fail('Unexpected or unmatched ACP response')
        self.pending = None
        if 'error' in message:
            # Error data may contain paths, provider secrets or raw prompts.
            self._fail('ACP request failed; inspect the native harness setup')
        result = message['result']
        if not isinstance(result, dict):
            self._fail('Invalid ACP response result')
        if self.phase == 'initializing':
            if type(result.get('protocolVersion')) is not int or result['protocolVersion'] != PROTOCOL_VERSION:
                self._fail('Unsupported ACP protocol version')
            advertised = result.get('agentCapabilities', {})
            if not isinstance(advertised, dict):
                self._fail('Invalid ACP capability advertisement')
            mcp = advertised.get('mcpCapabilities', {})
            if not isinstance(mcp, dict):
                self._fail('Invalid ACP MCP capability advertisement')
            methods = result.get('authMethods', [])
            if not isinstance(methods, list):
                self._fail('Invalid ACP authentication advertisement')
            self.capabilities = dict(protocol='acp-v1', load_session=advertised.get('loadSession') is True,
                                     mcp_http=mcp.get('http') is True, mcp_sse=mcp.get('sse') is True,
                                     auth_methods_advertised=bool(methods), native_auth='unverified')
            self.capabilities.update(capabilities.acp_lifecycle(advertised))
            metadata = result.get('_meta')
            steering = metadata.get('steering') if isinstance(metadata, dict) else None
            self.steering = isinstance(steering, dict) and steering.get('supported') is True
            self.capabilities['steer'] = self.steering if isinstance(steering, dict) else None
            self.phase = 'initialized'
        elif self.phase in ('creating', 'resuming'):
            session = result.get('sessionId', self.session)
            if not _identifier(session):
                self._fail('ACP session identity is missing or invalid')
            if self.phase == 'resuming' and session != self.session:
                self._fail('ACP resumed a different native session')
            self.session = session
            options = result.get('configOptions')
            self._check_configuration(options)
            # Record only fixed capability flags and bounded option counts.
            # No arbitrary native IDs, labels, values or session identities.
            self.capabilities['config_options_advertised'] = isinstance(options, list)
            categories = {item.get('category') for item in options
                          if isinstance(item, dict) and isinstance(item.get('category'), str)} if isinstance(options, list) else set()
            for category in ('model', 'mode', 'thought_level'):
                self.capabilities[category + '_option_advertised'] = category in categories if isinstance(options, list) else None
            self.capabilities['option_counts'] = capabilities.acp_option_counts(options)
            self.capabilities['legacy_models_advertised'] = isinstance(result.get('models'), dict)
            self.capabilities['legacy_modes_advertised'] = isinstance(result.get('modes'), dict)
            self.phase = 'ready'
            self._event('session-opened')
        elif self.phase in ('prompting', 'cancelling'):
            self.stop_reason = result.get('stopReason')
            if self.cancelled:
                self.phase = 'cancelled'
                return
            if (self.stop_reason != 'end_turn' or self.unexpected_access or not self.report.strip() or
                    self.steering_pending is not None):
                self._fail('ACP report did not satisfy the restricted completion contract')
            self.phase = 'completed'
            self._event('turn-completed')
        else:
            self._fail('ACP response is out of sequence')

    def result(self):
        """A protocol candidate only, never an approved scheduler result."""
        self.check_deadline()
        try:
            self.frames.finish()
        except ProtocolError:
            self._fail('Incomplete ACP message at transport exit')
        if self.phase != 'completed' or self.pending is not None or self.unexpected_access or self.cancelled:
            self._fail('ACP session has no complete restricted report')
        return bytes(self.report)
