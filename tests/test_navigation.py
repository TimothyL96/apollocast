"""No vendor account. Exercise real Git, plan, journal and isolated stdio."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import adapters, journal, navigation, planner, process, scheduler, scip
from team_builder import runs, store
from tests import test_native_mcp as native
from tool_catalog.checks import digest
from tool_catalog.mcp import VERSION, wire_name


def integer(value):
    return bytes([value]) if value < 128 else bytes([128 | (value & 127)]) + integer(value >> 7)


def field(key, value):
    if isinstance(value, int):
        return integer(key * 8) + integer(value)
    return integer(key * 8 + 2) + integer(len(value)) + value


def document(path, symbol, role=0, implements=None):
    occurrence = field(1, bytes([0, 0, 3])) + field(2, symbol) + field(3, role)
    data = field(1, path.encode()) + field(6, 2) + field(2, occurrence)
    if implements:
        data += field(3, field(1, symbol) + field(4, field(1, implements) + field(3, 1)))
    return field(2, data)


class NavigationTests(unittest.TestCase):
    git = native.NativeMcpTests.git
    ready_route = native.NativeMcpTests.ready_route

    def setUp(self):
        native.NativeMcpTests.setUp(self)
        self.ticket['team']['nodes'][0]['tools'] = []
        self.ticket = store.perform(self.project, 'update', self.ticket)
        self.paths = ['one/Foo.java', 'two/Use.java', 'two/Bar.java']
        for p in self.paths:
            path = self.project / p
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'Foo\n')
        self.git('add', *self.paths)
        self.git('commit', '-qm', 'JVM fixture')
        self.commit = self.git('rev-parse', 'HEAD')
        raw = (document(self.paths[0], b'Foo', 1) + document(self.paths[1], b'Foo') +
               document(self.paths[2], b'Bar', 1, b'Foo') + document('private.java', b'Foo'))
        self.index = self.project / 'index.scip'
        self.index.write_bytes(raw)
        env = mock.patch.dict(os.environ, APOLLO_SCIP_COMMIT=self.commit,
                              APOLLO_SCIP_SHA256=hashlib.sha256(raw).hexdigest(), APOLLO_SCIP_BUILD='fixture-v1')
        env.start()
        self.addCleanup(env.stop)
        self.query = dict(operation='references', path=self.paths[0], line=1, column=1)
        self.job = dict(id='lookup', kind='harness', seat=self.seat['id'], instruction='Report locations',
                        paths=self.paths, navigation=dict(request=self.query))
        self.spec = dict(navigation=dict(team='scip'), jobs=[self.job])

    def plan(self):
        return planner.make_plan(self.project, self.ticket['id'], self.spec)

    def test_scoped_operations_and_member_override(self):
        for op, target in zip(('definitions', 'references', 'implementations'), self.paths):
            self.query['operation'] = op
            result = self.plan()['jobs'][0]['navigation']['result']
            self.assertEqual(result['hits'], [dict(path=target, line=1)])
        self.query['operation'] = 'references'
        self.job['paths'] = self.paths[:1]
        self.assertEqual(self.plan()['jobs'][0]['navigation']['result']['hits'], [])
        self.spec['navigation']['members'] = {self.job['seat']: 'off'}
        with self.assertRaises(ValueError):
            self.plan()
        self.job['navigation']['backend'] = 'scip'
        self.assertEqual(self.plan()['jobs'][0]['navigation']['result']['coverage'], 'no-match')

    def test_drift_scope_and_unsupported_combinations(self):
        plan = self.plan()
        self.assertTrue(runs.perform(self.project, 'navigation', {})['scip']['available'])
        for key in ('retrieval_query', 'acceptance', 'native_skill'):
            with mock.patch.dict(self.job, {key: 'conflict'}), self.assertRaises(ValueError):
                self.plan()
        with mock.patch.dict(self.query, path='private.java'), self.assertRaises(ValueError):
            self.plan()
        with mock.patch.dict(os.environ, APOLLO_SCIP_BUILD='different'), self.assertRaises(ValueError):
            journal.save_approval(self.project, plan, digest(plan))
        self.index.write_bytes(b'stale')
        with self.assertRaises(ValueError):
            self.plan()
        with self.assertRaises(ValueError):
            navigation.require_current(self.project, plan, plan['jobs'][0])

    def test_callers_require_distinct_project_wide_consent(self):
        query = dict(self.query, operation='callers', symbol='pkg.Foo.run')
        args = dict(approved=True, paths=self.paths, request=query, commit=self.commit, revision='bound')
        info = dict(available=True, operations=['callers'], revision='bound')
        with mock.patch.object(navigation.intellij, 'inventory', return_value=info), \
                mock.patch.object(navigation.intellij, 'query') as call:
            for stamp in (None, True, 'stale'):
                with self.assertRaisesRegex(ValueError, 'project-wide'):
                    runs.perform(self.project, 'navigation-inspect', dict(args, project_scope=stamp))
            call.assert_not_called()
            call.return_value = dict(coverage='file-only', hits=[dict(path=self.paths[0], line=None)])
            pin = runs.perform(self.project, 'navigation-inspect', dict(args, project_scope='bound'))
            self.job['navigation'] = dict(request=query, backend='intellij', evidence=pin['id'])
            nav = self.plan()['jobs'][0]['navigation']
            self.assertEqual(nav['binding']['inspection_scope'], 'project')
            self.assertIsNone(nav['result']['hits'][0]['line'])

    def test_ide_inspection_is_explicit_bounded_and_replayable(self):
        self.query.update(operation='symbols', symbol='Foo')
        self.job['navigation']['backend'] = 'intellij'
        args = dict(approved=False, paths=self.paths, request=self.query, commit=self.commit, revision='rev')
        info = dict(available=True, operations=['symbols'], revision='rev')
        with mock.patch.object(navigation.intellij, 'inventory', return_value=info), \
                mock.patch.object(navigation.intellij, 'query') as call:
            with self.assertRaises(ValueError):
                runs.perform(self.project, 'navigation-inspect', args)
            with self.assertRaises(ValueError):
                self.plan()
            call.assert_not_called()
            args['approved'] = True
            call.return_value = dict(coverage='partial', hits=[dict(path='private.java', line=1)])
            with self.assertRaises(ValueError):
                runs.perform(self.project, 'navigation-inspect', args)
            call.return_value = dict(coverage='partial', hits=[dict(path=self.paths[0], line=1)])
            pin = runs.perform(self.project, 'navigation-inspect', args)
            self.job['navigation']['evidence'] = pin['id']
            self.assertEqual(self.plan(), self.plan())
            self.assertEqual(call.call_count, 2)
            self.query['symbol'] = 'Changed'
            with self.assertRaises(ValueError):
                self.plan()

    def execute(self, mode, repeat=False):
        self.job['navigation']['delivery'] = mode
        plan = self.plan()
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        nav = plan['jobs'][0]['navigation']

        def vendor(invocation, *, output, started, **kwargs):
            self.assertTrue(started())
            self.assertNotIn('private.java', invocation.stdin)
            if mode == 'managed':
                self.assertIn('"hits"', invocation.stdin)
            else:
                self.assertNotIn('"hits"', invocation.stdin)
                name = wire_name('navigation@1.0.0')
                self.assertIn(name, ' '.join(invocation.argv))
                rpc = native.rpc
                messages = [rpc('initialize', key=1, protocolVersion=VERSION, capabilities={}, clientInfo={}),
                            rpc('notifications/initialized'), rpc('tools/list', key=2)]
                messages += [rpc('tools/call', key=3+i, name=name, arguments=dict(sha256=nav['sha256']))
                             for i in range(2 if repeat else 1)]
                proc = subprocess.run([sys.executable, '-I', '-B', str(adapters.MCP_ENTRY.with_name('_navigation_mcp.py')),
                                       str(output.parent / 'mcp'), nav['sha256']],
                                      input=''.join(json.dumps(x)+'\n' for x in messages),
                                      text=True, capture_output=True, timeout=10, check=True)
                replies = [json.loads(line)['result'] for line in proc.stdout.splitlines()]
                self.assertEqual([tool['name'] for tool in replies[1]['tools']], [name])
                self.assertIn('two/Use.java', replies[2]['content'][0]['text'])
                event = dict(type='item.completed', item=dict(type='mcp_tool_call', id='item_0',
                             server=adapters.MCP_SERVER, tool=name, arguments=dict(sha256=nav['sha256']),
                             status='completed', result=dict(content=replies[2]['content'])))
                kwargs['stdout']((json.dumps(event) + '\n').encode())
                if repeat:
                    self.assertTrue(replies[3]['isError'])
            output.write_text('Only approved locations.', encoding='utf8')
            return 'passed', None

        ready = self.ready_route()
        with mock.patch.object(adapters, 'probe_adapter', return_value=ready), \
                mock.patch.object(adapters, '_executable', return_value=ready['executable']), \
                mock.patch.object(process, 'available', return_value=True), \
                mock.patch.object(process, 'execute', side_effect=vendor) as launch:
            status = scheduler.execute(self.project, run)
        self.assertEqual(launch.call_count, 1, str(status['jobs'])[:400])
        attempt = status['jobs']['lookup']['attempts'][0]
        self.assertEqual(attempt['result']['navigation']['sha256'], nav['sha256'])
        self.assertEqual(status['state'], 'failed' if repeat else 'completed')
        public = runs.read_status(self.project, run)['jobs']['lookup']['attempts'][0]
        self.assertEqual(public['navigation']['observed'], mode == 'mcp' and not repeat)

    def test_managed_dispatch(self):
        self.execute('managed')

    def test_scoped_stdio_dispatch(self):
        self.execute('mcp')

    def test_duplicate_stdio_call_fails(self):
        self.execute('mcp', True)

    def test_typed_and_unpacked_scip_positions(self):
        for encoded in (field(8, field(3, 3)), field(1, 0) + field(1, 0) + field(1, 3)):
            data = field(1, self.paths[0].encode()) + field(6, 2) + field(2, encoded + field(2, b'Foo'))
            documents = scip._documents(field(2, data))
            result = scip._query(documents, {self.paths[0]}, self.query)
            self.assertEqual(result['hits'], [dict(path=self.paths[0], line=1)])

    def test_missing_telemetry_and_changed_scope_fail_closed(self):
        from run_engine import context
        plan = self.plan()
        job = plan['jobs'][0]
        observer = navigation.Delivery(job['navigation'])
        observer.observe(dict(type='item.completed', item=dict(type='mcp_tool_call', status='completed')))
        self.assertFalse(observer.valid)
        seat = dict(id='restricted', effective_context=dict(mode='custom', inputs=[]))
        with self.assertRaises(ValueError):
            context.check_route(seat, job)
        with self.assertRaises(ValueError):
            context.check_route(self.seat, dict(job, acceptance={}))
        job['files'].pop()
        with self.assertRaises(ValueError):
            navigation.require_current(self.project, plan, job)

    def test_malformed_index(self):
        for raw in (b'\x12\xff', b'\x10\x01', field(2, field(1, 100000000))):
            with self.assertRaises(ValueError):
                scip._documents(raw)
