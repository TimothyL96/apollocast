"""Bounded local ACP stdio transport for trusted POSIX fixtures and managed reports.

This joins real pipes to the ACP state machine without granting an agent file,
terminal, or MCP access. The diagnostic and managed entry points are distinct: an ACP agent may use
native capabilities without asking the client.
The shared POSIX lifecycle is not a security sandbox. Never use a real vendor
prompt here without a separately established native authority profile and
scheduler admission.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from . import acp, posix_process, process


@dataclass(frozen=True)
class Observation:
    state: str
    capabilities: object = None
    report: object = None
    reason: object = None


class Exchange:
    """Progress the protocol only after a matching response has arrived."""

    def __init__(self, *, cwd, prompt, timeout, publish, requested=None, interaction=None):
        self.cwd = cwd
        self.prompt = prompt
        self.interaction = interaction
        self.session = acp.ReportSession(timeout=timeout, publish=publish, requested=requested,
                                         operations=interaction.operations if interaction else (),
                                         steering_ack=interaction.acknowledge if interaction else lambda *_: None)

    def start(self):
        return self.session.initialize()

    def receive(self, chunk):
        replies = self.session.feed(chunk)
        # Requests are denied by ReportSession. Do not begin further work if
        # an agent requested unexpected authority before a prompt was sent.
        if self.session.unexpected_access and self.session.phase in ('initialized', 'ready'):
            return b''.join(replies), True
        if self.session.phase == 'initialized' and self.prompt is not None:
            if self.interaction and self.interaction.session:
                frame = self.session.resume_session(self.cwd, self.interaction.session)
                self.interaction.require('resume')
                replies.append(frame)
            else:
                if self.interaction:
                    self.interaction.require('start')
                replies.append(self.session.new_session(self.cwd))
        elif self.session.phase == 'ready':
            if self.interaction:
                self.interaction.require('prompt')
            replies.append(self.session.prompt(self.prompt))
        elif self.session.phase == 'prompting' and self.interaction and self.session.steering_pending is None:
            pending = self.interaction.next_steer()
            if pending is not None:
                frame = self.session.steer(pending['text'], pending['id'])
                self.interaction.require('steer')
                replies.append(frame)
        done = self.session.phase in ('completed', 'cancelled') or (
            self.session.phase == 'initialized' and self.prompt is None)
        return b''.join(replies), done

    def cancel(self):
        if self.session.phase == 'prompting':
            try:
                return self.session.cancel()
            except acp.ProtocolError:
                pass
        return b''

    def finish(self):
        self.session.check_deadline()
        self.session.frames.finish()
        if self.session.unexpected_access:
            raise acp.ProtocolError('ACP agent requested authority outside the restricted profile')
        if self.prompt is None and self.session.phase == 'initialized' and self.session.pending is None:
            return Observation('initialized', dict(self.session.capabilities))
        return Observation('completed', dict(self.session.capabilities), self.session.result())


def trusted_trial(argv, *, cwd, env, timeout=10, prompt=None, cancel=lambda: False,
                  publish=lambda _: None):
    """Run a trusted local fixture with a bounded handshake or text-only turn.

    Explicit trusted caller only. The manual native startup trial below uses
    initialize only. No browser route, automatic discovery or scheduler
    admission calls this function. The caller
    owns the fixture, cwd and environment. Cancellation terminates the group;
    a candidate is discarded on timeout, malformed/late data or nonzero exit.
    The return value is NOT a durable run receipt or a containment guarantee.
    """
    if not ((sys.platform in ('darwin', 'linux') and posix_process.supported()) or
            (os.name == 'nt' and process.available())):
        return Observation('blocked', reason='Trusted local stdio supervision is unavailable.')
    cwd = Path(cwd)
    if (not cwd.is_absolute() or cwd.resolve(strict=True) != cwd or not cwd.is_dir() or
            not isinstance(argv, (list, tuple)) or not argv or
            not all(isinstance(item, str) and item and '\x00' not in item for item in argv) or
            not Path(argv[0]).is_absolute()):
        raise ValueError('Trusted ACP trial requires an absolute executable and working directory')
    exchange = Exchange(cwd=cwd, prompt=prompt, timeout=timeout, publish=publish)
    if cancel():
        return Observation('cancelled', reason='Cancelled before launch.')
    try:
        args = [sys.executable, '-I', '-S', '-B', str(process.BOOTSTRAP), '--stdio', *argv]
        options = dict(cwd=cwd, env=env, payload=b'\x01' + exchange.start(), timeout=timeout,
                       output_limit=acp.MAX_WIRE, cancel=cancel, exchange=exchange.receive)
        if os.name == 'nt':
            result = process.managed_stdio(args, **options, started=lambda: True, attempt=None,
                                           cancel_exchange=exchange.cancel)
        else:
            result = posix_process.supervise(args, **options)
        if result.state != 'exit':
            return Observation(result.state, reason='ACP transport did not complete.')
        if result.exit_status != 0:
            return Observation('failed', reason='ACP subprocess did not exit successfully.')
        if cancel():
            return Observation('cancelled', reason='Cancelled before accepting protocol output.')
        return exchange.finish()
    except acp.ProtocolError:
        return Observation('failed', reason='ACP protocol did not satisfy the restricted contract.')
    except (OSError, posix_process.GroupCleanupError, process.ContainmentLost):
        return Observation('failed', reason='ACP subprocess or cleanup failed.')


def native_handshake(harness, *, approved=False, expected_stamp=None):
    """Explicit initialize-only candidate trial, never a configured user session.

    No model prompt or session creation. Use an empty disposable home and a
    reduced environment to avoid importing native credentials/settings. This
    is not a filesystem/network sandbox. Only a trusted installed executable
    should be used, and native startup behavior may differ by version.
    """
    import tempfile
    from harness_discovery import discover
    from . import integration

    if approved is not True or not isinstance(harness, str) or harness not in integration.ACP_CANDIDATES:
        raise ValueError('Choose a supported ACP candidate and explicitly approve the local startup probe.')
    if not ((sys.platform in ('darwin', 'linux') and posix_process.supported()) or
            (os.name == 'nt' and process.available())):
        return Observation('blocked', reason='Native ACP startup trial requires a supported local lifecycle.')
    executable = discover(harness)['executable']
    if not executable:
        return Observation('blocked', reason='No supported native executable was detected.')
    stamp = integration.executable_stamp(executable)
    if not stamp or (expected_stamp is not None and stamp != expected_stamp):
        return Observation('blocked', reason='The selected executable identity could not be established.')
    with tempfile.TemporaryDirectory(prefix='apollo-acp-trial-') as location:
        root = Path(location).resolve(strict=True)
        work = root / 'work'
        work.mkdir(mode=0o700)
        env = integration.diagnostic_environment(root)
        if discover(harness)['executable'] != executable or integration.executable_stamp(executable) != stamp:
            return Observation('failed', reason='The executable changed before the startup trial.')
        result = trusted_trial([executable, *integration.ACP_CANDIDATES[harness]], cwd=work, env=env, timeout=15)
    if discover(harness)['executable'] != executable or integration.executable_stamp(executable) != stamp:
        return Observation('failed', reason='The executable changed during the startup trial.')
    return result


def managed_report(invocation, *, output, timeout, cancel, started, attempt, publish,
                   observe_capabilities=lambda _: None, observe_tools=lambda _: None, interaction=None):
    """Scheduler-owned native report turn. Never use the diagnostic trial.

    The operator opted into a trusted native configuration; the fixed tool
    filter is specific to the selected native harness, not an OS sandbox. A report is accepted
    only after the managed lifecycle, exact protocol and candidate checks.
    """
    from . import adapters, capabilities, integration

    if (not integration.native_acp(invocation.kind) or invocation.protocol != 'acp-v1' or
            invocation.permission_profile != integration.ACP_PROFILES.get(invocation.kind) or
            process.backend() not in ('posix-process-group', 'windows-job') or not process.available()):
        return 'blocked', 'The native ACP report lifecycle is unavailable.'
    if cancel():
        return 'cancelled', 'Cancelled before dispatch'
    def current():
        expected = integration.native_profile(invocation.kind)
        return (integration.discover(invocation.kind)['executable'] == invocation.argv[0]
                and expected == integration.invocation_profile(invocation))

    if not current():
        return 'blocked', 'The native ACP executable, configuration scope or local version opt-in changed.'
    exchange = Exchange(cwd=invocation.cwd, prompt=invocation.stdin, timeout=timeout, publish=publish,
                        requested=invocation.requested, interaction=interaction)
    def admit(evidence):
        return current() and started(evidence)
    try:
        observation = process.managed_stdio(
            [sys.executable, '-I', '-S', '-B', str(process.BOOTSTRAP), '--stdio', *invocation.argv],
            cwd=invocation.cwd, env=invocation.env, payload=b'\x01' + exchange.start(),
            timeout=timeout, output_limit=acp.MAX_WIRE, cancel=cancel, started=admit,
            attempt=attempt, exchange=exchange.receive, cancel_exchange=exchange.cancel)
        if observation.state == 'deferred':
            if not current():
                return 'blocked', 'The native ACP executable, configuration scope or local version opt-in changed.'
            return 'cancelled', 'Cancelled before dispatch'
        if observation.state == 'cancelled' or cancel():
            return 'cancelled', 'Cancellation requested'
        if observation.state != 'exit' or observation.exit_status != 0:
            reasons = {'timeout': 'Harness reached its approved time limit',
                       'output-limit': 'Harness output exceeded its byte limit',
                       'left-processes': 'Harness left child processes that had to be stopped'}
            return 'failed', reasons.get(observation.state, 'Native ACP process did not complete successfully')
        result = exchange.finish()
        if result.state != 'completed' or not current():
            return 'failed', 'Native ACP completion or executable identity could not be verified'
        # Never retain raw frames, provider output, native auth tokens or tool
        # results. Suppress literal inherited credential echoes in the candidate.
        if any(value and value.encode('utf-8') in result.report
               for key, value in invocation.env.items() if key in adapters.NATIVE_SECRETS[invocation.kind]):
            return 'failed', 'Native ACP returned credential material in its report'
        if cancel():
            return 'cancelled', 'Cancelled before accepting protocol output'
        if interaction:
            interaction.require('result')
            interaction.complete(exchange.session.session)
        with output.open('xb') as candidate:
            candidate.write(result.report)
        observe_capabilities(capabilities.acp_session_observation(invocation, result.capabilities))
        return 'passed', None
    except acp.ProtocolError:
        return 'failed', 'Native ACP did not satisfy the restricted report protocol'
    # ContainmentLost MUST propagate into scheduler lease recovery.
    except (OSError, UnicodeError):
        return 'failed', 'Native ACP subprocess or candidate output failed'
    finally:
        observe_tools(exchange.session.tool_observations())
