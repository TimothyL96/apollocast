"""Platform foundation fixtures: no vendor executable, credential or model use."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness_discovery import discover, search_directories
from run_engine import adapters, claude, posix_process, process


class DiscoveryTests(unittest.TestCase):
    def test_dispatch_requires_recoverable_owner_and_group_inspection(self):
        with mock.patch.object(process, 'backend', return_value='windows-job'), \
                mock.patch.object(process, 'Job', create=True), \
                mock.patch.object(process, 'process_identity', return_value=('unknown', None)):
            self.assertFalse(process.available())
        with mock.patch.object(os.path, 'isfile', return_value=False):
            self.assertIsNone(posix_process.process_list())
            self.assertFalse(posix_process.supported())

    def test_macos_fallbacks_and_absolute_path_order(self):
        home = Path.cwd() / 'fake home'
        custom = home / 'custom bin'
        result = list(search_directories(entries=['.', str(custom), str(custom), 'relative'],
                                         home=home, platform='darwin'))
        self.assertEqual(result[0], custom)
        self.assertEqual(result.count(custom), 1)
        self.assertIn(home / '.local/bin', result)
        # Use a POSIX host for absolute Darwin system paths.
        if os.name != 'nt':
            self.assertIn(Path('/opt/homebrew/bin'), result)
            self.assertIn(Path('/usr/local/bin'), result)
        self.assertTrue(all(path.is_absolute() for path in result))

    def test_discovery_is_metadata_only_and_resolves_the_same_execution_path(self):
        with tempfile.TemporaryDirectory(prefix='apollo install ') as directory:
            root = Path(directory).resolve()
            name = 'codex.exe' if os.name == 'nt' else 'codex'
            executable = root / name
            executable.write_text('fixture: never execute this file', encoding='utf-8')
            executable.chmod(0o700)
            with mock.patch('harness_discovery.search_directories', return_value=iter([root])):
                self.assertEqual(adapters._executable('codex'), str(executable))
            info = discover('codex', directories=[root])
            self.assertEqual(info, dict(detected=True, executable=str(executable), launcher=None, status='native'))
            self.assertEqual(discover('not-installed', directories=[root])['status'], 'missing')
            with self.assertRaises(ValueError):
                discover('../codex', directories=[root])
            self.assertEqual(list(root.iterdir()), [executable])

    def test_explicit_location_fails_closed_without_path_fallback(self):
        with tempfile.TemporaryDirectory(prefix='apollo manual ') as directory:
            root = Path(directory).resolve()
            executable = root / ('manual.exe' if os.name == 'nt' else 'manual')
            executable.write_text('metadata fixture', encoding='utf-8')
            executable.chmod(0o700)
            with mock.patch.dict(os.environ, {'APOLLO_CODEX_EXECUTABLE': str(executable)}):
                self.assertEqual(discover('codex')['executable'], str(executable))
            with mock.patch.dict(os.environ, {'APOLLO_CODEX_EXECUTABLE': 'relative'}):
                self.assertEqual(discover('codex')['status'], 'invalid-override')

    @unittest.skipUnless(os.name == 'nt', 'Windows launcher metadata')
    def test_windows_shell_launcher_is_not_an_execution_route(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'copilot.cmd').write_text('@echo no', encoding='utf-8')
            result = discover('copilot', directories=[root])
            self.assertTrue(result['detected'])
            self.assertIsNone(result['executable'])
            self.assertEqual(result['status'], 'launcher-only')

    def test_unqualified_plan_discovery_never_launches_a_harness(self):
        with mock.patch.object(adapters, '_executable', side_effect=lambda name: '/fixture/' + name), \
                mock.patch.object(adapters, '_probe') as probe, \
                mock.patch.object(process, 'probe') as native_probe, \
                mock.patch.object(process, 'available', return_value=False):
            for name in ('codex', 'claude', 'copilot', 'cline', 'opencode'):
                with self.subTest(name=name):
                    result = adapters.probe_adapter(name)
                    self.assertIsNone(result['version'])
                    self.assertFalse(result['ready'])
                    self.assertEqual(result['executable'], '/fixture/' + name)
                    self.assertIn('lifecycle' if name in ('codex', 'claude') else 'not implemented', result['reason'])
            probe.assert_not_called()
            native_probe.assert_not_called()

    def test_candidate_routes_do_not_launch_even_on_a_managed_host(self):
        with mock.patch.object(adapters, '_executable', return_value='/fixture/candidate'), \
                mock.patch.object(adapters, '_probe') as probe, \
                mock.patch.object(process, 'available', return_value=True):
            for name in ('copilot', 'cline', 'opencode'):
                result = adapters.probe_adapter(name)
                self.assertFalse(result['ready'])
                self.assertIn('not implemented', result['reason'])
            probe.assert_not_called()


@unittest.skipUnless(process.available(), 'managed local lifecycle')
class PortableDispatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='apollo portable dispatch ')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.marker = self.root / 'vendor-started'
        self.argv = [sys.executable, '-I', '-S', '-B', '-c',
                     f"from pathlib import Path; Path({str(self.marker)!r}).touch(); print('candidate')"]

    def invoke(self, *, argv=None, text='approved input', timeout=5, started=lambda _: True, cancel=lambda: False):
        invocation = SimpleNamespace(argv=argv or self.argv, cwd=self.root, env=dict(os.environ),
                                     stdin=text, capture_stdout=True)
        chunks = []
        result = process.execute(invocation, output=self.root / 'output', stdout=chunks.append,
                                 cancel=cancel, timeout=timeout, started=started, attempt='portable-fixture')
        return result, b''.join(chunks)

    def test_admission_deadline_and_cancel_do_not_release_payload(self):
        def late(_):
            time.sleep(.25)
            return True
        result, _ = self.invoke(started=late, timeout=.15)
        self.assertEqual(result, ('failed', 'Harness reached its approved time limit'))
        self.assertFalse(self.marker.exists())
        cancelled = []
        result, _ = self.invoke(started=lambda _: cancelled.append(True) or True,
                                cancel=lambda: bool(cancelled))
        self.assertEqual(result[0], 'cancelled')
        self.assertFalse(self.marker.exists())

    def test_large_finite_input_and_combined_output_are_bounded(self):
        argv = [sys.executable, '-I', '-S', '-B', '-c', 'import time; time.sleep(20)']
        begin = time.monotonic()
        result, _ = self.invoke(argv=argv, text='x' * (512 * 1024), timeout=.6)
        self.assertEqual(result, ('failed', 'Harness reached its approved time limit'))
        self.assertLess(time.monotonic() - begin, 15)
        argv[-1] = "import os,time; os.write(1,b'a'*200000); os.write(2,b'b'*200000); time.sleep(20)"
        result, observed = self.invoke(argv=argv)
        self.assertEqual(result, ('failed', 'Harness output exceeded its byte limit'))
        self.assertLessEqual(len(observed), process.OUTPUT_LIMIT)
        with self.assertRaisesRegex(ValueError, 'supervision limits'):
            self.invoke(text='x' * (2 * 1024 * 1024), started=lambda _: self.fail('oversize dispatch'))

    def test_finite_payload_completes_with_attempt_bound_evidence(self):
        evidence = []
        argv = [sys.executable, '-I', '-S', '-B', '-c', 'import sys; print(len(sys.stdin.read()))']
        result, observed = self.invoke(argv=argv, text='x' * 200000, started=lambda e: evidence.append(e) or True)
        self.assertEqual(result, ('passed', None))
        self.assertEqual(observed.strip(), b'200000')
        self.assertTrue(process.attempt_stopped('portable-fixture', evidence[0]))
        self.assertNotEqual(process.evidence_pin('portable-fixture', evidence[0])['sha256'], evidence[0])


@unittest.skipUnless(os.name == 'posix' and sys.platform in ('darwin', 'linux'), 'POSIX supervision')
class PosixTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='apollo lifecycle ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def argv(self, script, *args):
        return [sys.executable, '-I', '-B', str(process.BOOTSTRAP), '--probe', sys.executable, '-I', '-B', '-c',
                script, *map(str, args)]

    def run_fixture(self, script, *args, **kwargs):
        options = dict(cwd=self.root, env=dict(os.environ), payload=b'\x01', timeout=3, output_limit=1024)
        options.update(kwargs)
        return posix_process.supervise(self.argv(script, *args), **options)

    def test_output_and_exit_status_are_observed_without_reaping_early(self):
        result = self.run_fixture("import sys; print('hello'); print('warn', file=sys.stderr); sys.exit(7)")
        self.assertEqual((result.state, result.exit_status), ('exit', 7))
        self.assertEqual(result.stdout, b'hello\n')
        self.assertEqual(result.stderr, b'warn\n')

    def test_declined_dispatch_and_cancel_do_not_start_vendor(self):
        marker = self.root / 'started'
        script = 'import sys; from pathlib import Path; Path(sys.argv[1]).touch()'
        self.assertEqual(self.run_fixture(script, marker, started=lambda: False).state, 'deferred')
        self.assertEqual(self.run_fixture(script, marker, cancel=lambda: True).state, 'cancelled')
        self.assertFalse(marker.exists())

    def test_combined_output_budget_and_time_limit(self):
        result = self.run_fixture("import os,time; os.write(1,b'a'*700); os.write(2,b'b'*700); time.sleep(5)")
        self.assertEqual(result.state, 'output-limit')
        self.assertEqual(len(result.stdout) + len(result.stderr), 1024)
        started = time.monotonic()
        result = self.run_fixture('import time; time.sleep(4)', timeout=0.25)
        self.assertEqual(result.state, 'timeout')
        self.assertLess(time.monotonic() - started, 3)

    def test_closed_output_is_not_exit_and_cancellation_remains_effective(self):
        started = time.monotonic()
        result = self.run_fixture('import os,time; os.close(1); os.close(2); time.sleep(4)',
                                  cancel=lambda: time.monotonic() - started > 0.3)
        self.assertEqual(result.state, 'cancelled')
        self.assertLess(time.monotonic() - started, 3)

    def test_trusted_probe_opt_in_and_managed_execution_remain_distinct(self):
        argv = [sys.executable, '-I', '-B', '-c', "print('version')"]
        options = dict(cwd=self.root, env=dict(os.environ), timeout=3, output_limit=128)
        self.assertIsNone(process.probe(argv, **options))
        result = process.probe(argv, trusted_posix=True, **options)
        self.assertEqual((result.returncode, result.stdout), (0, 'version\n'))
        caps = process.capabilities()
        self.assertTrue(caps['probe_available'])
        self.assertTrue(caps['available'])
        self.assertIn('not a sandbox', caps['reason'])
        self.assertIsNone(process.containment_empty('a-' + '1' * 32))
        with mock.patch.object(process, 'available', return_value=False):
            result = process.execute(None, output=None, stdout=None, cancel=lambda: False, timeout=1,
                                     started=lambda: self.fail('Unavailable managed execution started'))
        self.assertEqual(result[0], 'blocked')

    def invoke(self, script, *, started=lambda _: True, cancel=lambda: False, timeout=4):
        inv = SimpleNamespace(argv=[sys.executable, '-I', '-B', '-c', script], cwd=self.root,
                              env=dict(os.environ), stdin='approved input', capture_stdout=True)
        chunks = []
        state, reason = process.execute(inv, output=self.root / 'unused', stdout=chunks.append,
                                        cancel=cancel, timeout=timeout, started=started, attempt='a-fixture')
        return state, reason, b''.join(chunks)

    def test_managed_dispatch_records_identity_before_payload_and_recovery(self):
        marker = self.root / 'started'
        recorded = []
        script = f"import sys; from pathlib import Path; Path({str(marker)!r}).touch(); print(sys.stdin.read())"
        def authorize(evidence):
            self.assertFalse(marker.exists())
            self.assertTrue(process.valid_attempt_evidence('a-fixture', evidence))
            self.assertFalse(process.attempt_stopped('a-fixture', evidence))
            recorded.append(evidence)
            return True
        self.assertEqual(self.invoke(script, started=authorize), ('passed', None, b'approved input\n'))
        self.assertTrue(marker.exists())
        self.assertTrue(process.attempt_stopped('a-fixture', recorded[0]))
        self.assertFalse(process.attempt_stopped('different-attempt', recorded[0]))
        with mock.patch.object(process, 'owner_state', return_value='unknown'):
            self.assertFalse(process.attempt_stopped('a-fixture', recorded[0]))
        with mock.patch.object(posix_process, 'group_live', return_value=None):
            self.assertFalse(process.attempt_stopped('a-fixture', recorded[0]))

    def test_managed_declined_dispatch_never_starts_vendor(self):
        marker = self.root / 'declined'
        state, reason, _ = self.invoke(f"from pathlib import Path; Path({str(marker)!r}).touch()",
                                       started=lambda _: False)
        self.assertEqual((state, reason), ('cancelled', 'Cancelled before dispatch'))
        self.assertFalse(marker.exists())

    def test_managed_leftover_descendant_cannot_publish_success(self):
        marker = self.root / 'heartbeat'
        child = (f"from pathlib import Path; import time; p=Path({str(marker)!r})\n"
                 "while True:\n p.write_text(str(time.monotonic())); time.sleep(.03)")
        script = ("import subprocess,sys,time; from pathlib import Path; "
                  f"subprocess.Popen([sys.executable,'-c',{child!r}],stdin=subprocess.DEVNULL,"
                  "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
                  f"while not Path({str(marker)!r}).exists(): time.sleep(.02)\nprint('candidate')")
        state, reason, _ = self.invoke(script)
        self.assertEqual((state, reason), ('failed', 'Harness left child processes that had to be stopped'))
        before = marker.read_bytes(); time.sleep(.15)
        self.assertEqual(marker.read_bytes(), before)

    def test_managed_cancel_stops_normal_group_and_records_recoverable_identity(self):
        marker = self.root / 'heartbeat'
        script = (f"from pathlib import Path; import time; p=Path({str(marker)!r})\n"
                  "while True:\n p.write_text(str(time.monotonic())); time.sleep(.03)")
        recorded = []
        state, _, _ = self.invoke(script, started=lambda e: recorded.append(e) or True, cancel=marker.exists)
        self.assertEqual(state, 'cancelled')
        self.assertTrue(process.attempt_stopped('a-fixture', recorded[0]))
        before = marker.read_bytes(); time.sleep(.15)
        self.assertEqual(marker.read_bytes(), before)

    def test_diagnostic_probe_refuses_leftover_ordinary_descendants(self):
        argv = [sys.executable, '-I', '-B', '-c',
                "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'],"
                "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); print('version')"]
        self.assertIsNone(process.probe(argv, cwd=self.root, env=dict(os.environ), timeout=5,
                                        output_limit=1024, trusted_posix=True))

    def test_managed_cleanup_uncertainty_is_not_a_success(self):
        with mock.patch.object(posix_process, 'group_live', return_value=None):
            with self.assertRaises(process.ContainmentLost):
                self.invoke("print('candidate')")

    def test_watchdog_stops_cooperative_group_if_supervising_parent_dies(self):
        marker = self.root / 'heartbeat'
        vendor = ("import sys,time; from pathlib import Path; p=Path(sys.argv[1]); "
                  "end=time.monotonic()+15\nwhile time.monotonic()<end:\n p.write_text(str(time.monotonic())); time.sleep(.025)")
        # Isolate the supervisor so killing it cannot terminate the test process.
        launcher = self.root / 'parent.py'
        launcher.write_text('import sys,os\nfrom pathlib import Path\n'
                            f'sys.path.insert(0,{str(process.BOOTSTRAP.parents[1])!r})\n'
                            'from run_engine import posix_process\n'
                            f'posix_process.supervise({self.argv(vendor, marker)!r},cwd=Path({str(self.root)!r}),'
                            'env=dict(os.environ),payload=b"\\x01",timeout=20,output_limit=1024)\n', encoding='utf-8')
        parent = subprocess.Popen([sys.executable, '-I', '-B', str(launcher)],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 8
            while not marker.exists() and parent.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(marker.exists(), 'Fixture did not start')
        finally:
            if parent.poll() is None:
                parent.kill()
            parent.wait(timeout=3)
        time.sleep(.25)
        first = marker.read_bytes()
        time.sleep(.2)
        self.assertEqual(marker.read_bytes(), first)

    def test_watchdog_survives_vendor_exit_with_descendant_holding_output(self):
        marker = self.root / 'descendant-heartbeat'
        descendant = ("import sys,time; from pathlib import Path; p=Path(sys.argv[1]); "
                      "end=time.monotonic()+15\nwhile time.monotonic()<end:\n p.write_text(str(time.monotonic())); time.sleep(.025)")
        vendor = ('import subprocess,sys; subprocess.Popen([sys.executable,"-c",'
                  + repr(descendant) + ',sys.argv[1]], stdin=subprocess.DEVNULL)')
        launcher = self.root / 'parent.py'
        launcher.write_text('import sys,os\nfrom pathlib import Path\n'
                            f'sys.path.insert(0,{str(process.BOOTSTRAP.parents[1])!r})\n'
                            'from run_engine import posix_process\n'
                            f'posix_process.supervise({self.argv(vendor, marker)!r},cwd=Path({str(self.root)!r}),'
                            'env=dict(os.environ),payload=b"\\x01",timeout=20,output_limit=1024)\n', encoding='utf-8')
        parent = subprocess.Popen([sys.executable, '-I', '-B', str(launcher)],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 8
            while not marker.exists() and parent.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(marker.exists())
            time.sleep(.25)  # The vendor has returned; its descendant remains active.
            self.assertIsNone(parent.poll())
        finally:
            if parent.poll() is None:
                parent.kill()
            parent.wait(timeout=3)
        time.sleep(.2)
        first = marker.read_bytes()
        time.sleep(.2)
        self.assertEqual(marker.read_bytes(), first)

    def test_local_process_identity_and_pid_reuse_are_distinct(self):
        child = subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(10)'])
        try:
            state, identity = process.process_identity(child.pid)
            self.assertEqual(state, 'alive')
            self.assertIsNotNone(identity)
            self.assertEqual(process.owner_state(child.pid, identity), 'alive')
            prefix, _, started = identity.rpartition(':')
            self.assertEqual(process.owner_state(child.pid, prefix + ':bad'), 'unknown')
            alternative = ('1.000000' if sys.platform == 'darwin' else '1')
            self.assertNotEqual(started, alternative)
            self.assertEqual(process.owner_state(child.pid, prefix + ':' + alternative), 'stopped')
        finally:
            child.kill()
            child.wait(timeout=3)
        self.assertEqual(process.owner_state(child.pid, identity), 'stopped')
        self.assertEqual(process.process_identity('../self'), ('unknown', None))

    def test_managed_policy_files_block_and_absence_is_not_qualification(self):
        for target in ('darwin', 'linux'):
            with self.subTest(target=target), mock.patch.object(claude.sys, 'platform', target):
                with mock.patch.object(Path, 'lstat', return_value=object()):
                    self.assertIn('endpoint-managed', claude.managed_policy_problem())
                with mock.patch.object(Path, 'lstat', side_effect=PermissionError):
                    self.assertIn('could not be ruled out', claude.managed_policy_problem())
                with mock.patch.object(Path, 'lstat', side_effect=FileNotFoundError), mock.patch.dict(os.environ, {'APOLLO_CLAUDE_POSIX_VERSION': ''}):
                    self.assertIn('qualification', claude.managed_policy_problem())
                with mock.patch.dict(os.environ, {'APOLLO_CLAUDE_POSIX_VERSION': claude.VERSION}):
                    with mock.patch.object(Path, 'lstat', side_effect=FileNotFoundError):
                        self.assertIsNone(claude.managed_policy_problem())
                    with mock.patch.object(Path, 'lstat', return_value=object()):
                        self.assertIn('endpoint-managed', claude.managed_policy_problem())
                    with mock.patch.object(Path, 'lstat', side_effect=PermissionError):
                        self.assertIn('could not be ruled out', claude.managed_policy_problem())


if __name__ == '__main__':
    unittest.main()
