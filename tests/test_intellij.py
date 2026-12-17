import os
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from run_engine import intellij


class IntelliJTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        def git(*args):
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
            env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
            return subprocess.check_output(['git', '-C', str(self.root), *args], env=env).decode().strip()
        git('init', '-q', '--template=')
        git('config', 'user.email', 'test@example.invalid')
        git('config', 'user.name', 'Fixture')
        git('config', 'core.autocrlf', 'false')
        (self.root / 'src').mkdir()
        (self.root / 'src/Example.java').write_bytes(b'class Example {}\n')
        git('add', 'src/Example.java')
        git('commit', '-qm', 'Fixture')
        self.commit = git('rev-parse', 'HEAD')
        self.env = dict(APOLLO_INTELLIJ_ENDPOINT='http://127.0.0.1:12345/mcp',
                        APOLLO_INTELLIJ_PROJECT=str(self.root), APOLLO_INTELLIJ_COMMIT=self.commit,
                        APOLLO_INTELLIJ_SAVED_SNAPSHOT='yes')
        self.request = dict(operation='symbols', symbol='Example', path='src/Example.java', line=1, column=7)
        self.props = {name: {'type': kind} for name, kind in intellij._PROPERTIES.items()}
        self.props['paths']['items'] = {'type': 'string'}
        self.tool = dict(name='search_symbol', inputSchema=dict(type='object', properties=self.props, required=['q']))

    def test_bare_filename_glob_is_refused_before_connection(self):
        with mock.patch.dict(os.environ, self.env), mock.patch.object(intellij._Client, 'discover') as discover:
            revision = intellij.inventory(self.root, self.commit)['revision']
            with self.assertRaisesRegex(ValueError, 'bare filenames'):
                intellij.query(self.root, self.commit, ['Example.java'], dict(self.request, path='Example.java'), revision)
            discover.assert_not_called()

    def test_inventory_never_connects_and_binding_is_explicit(self):
        with mock.patch.dict(os.environ, {key: '' for key in intellij._ENV}), mock.patch.object(intellij._Client, 'discover') as discover:
            self.assertFalse(intellij.inventory(self.root, self.commit)['available'])
            with mock.patch.dict(os.environ, self.env):
                self.assertTrue(intellij.inventory(self.root, self.commit)['available'])
            discover.assert_not_called()

    def test_no_tools_capability_never_invokes_a_query(self):
        with mock.patch.dict(os.environ, self.env), mock.patch.object(intellij._Client, 'discover'), \
                mock.patch.object(intellij._Client, '_post') as post:
            revision = intellij.inventory(self.root, self.commit)['revision']
            with self.assertRaises(ValueError):
                intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)
            post.assert_not_called()

    def test_caller_scope_is_bound_to_the_selected_snapshot(self):
        class Fake(intellij._Client):
            def discover(self):
                self.tools = ['analyze_calls']

            def _post(self, method, request_id, params):
                self_test.assertEqual(params['arguments']['depth'], 1)
                self_test.assertEqual(params['arguments']['symbolFqn'], 'pkg.Example.run')
                text = '└─ pkg.Example.run\n   └─ + pkg.Other.go [filePath="src/Example.java", treePath=[]]'
                return dict(content=[dict(type='text', text=text)])

        self_test = self
        with mock.patch.dict(os.environ, self.env), mock.patch.object(intellij, '_Client', Fake):
            revision = intellij.inventory(self.root, self.commit)['revision']
            request = dict(self.request, operation='callers', symbol='pkg.Example.run')
            with self.assertRaisesRegex(ValueError, 'project-wide'):
                intellij.query(self.root, self.commit, ['src/Example.java'], request, revision)
            response = intellij.query(self.root, self.commit, ['src/Example.java'], request, revision,
                                      project_scope=revision)
            self.assertEqual(response['coverage'], 'file-only')
            self.assertEqual(response['hits'], [dict(path='src/Example.java', line=None)])

    def test_allowlisted_query_filters_and_rechecks(self):
        calls = []
        class Fake(intellij._Client):
            def discover(self):
                intellij._schema(self_test.tool)
                self.tools = ['search_symbol']
            def _post(self, method, request_id, params):
                calls.append((method, params))
                return {'structuredContent': {'items': [{'filePath': 'src/Example.java', 'startLine': 1,
                                                            'text': 'private text'}]}}
        self_test = self
        with mock.patch.dict(os.environ, self.env), mock.patch.object(intellij, '_Client', Fake):
            revision = intellij.inventory(self.root, self.commit)['revision']
            result = intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)
            self.assertEqual(result['hits'], [{'path': 'src/Example.java', 'line': 1}])
            self.assertNotIn('private text', str(result))
            self.assertEqual(result['coverage'], 'partial')
            self.assertEqual(calls[0][1]['name'], 'search_symbol')
            self.assertFalse(calls[0][1]['arguments']['include_external'])
            (self.root / '.orchestrate').mkdir()
            (self.root / '.orchestrate' / 'state').write_bytes(b'state')
            self.assertEqual(intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)['hits'], result['hits'])
            (self.root / 'untracked.java').write_bytes(b'untracked')
            with self.assertRaises(ValueError):
                intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)
            (self.root / 'untracked.java').unlink()
            with self.assertRaises(ValueError):
                intellij.query(self.root, self.commit, ['src/Example.java'], self.request, 'stale')
            with self.assertRaises(ValueError):
                intellij.query(self.root, self.commit, ['src/Example.java'], dict(self.request, operation='callers'), revision)
            (self.root / 'src/Example.java').write_text('changed', encoding='utf-8')
            with self.assertRaises(ValueError):
                intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)

    def test_rejects_schema_drift_and_unapproved_results(self):
        intellij._schema(self.tool)
        with self.assertRaises(ValueError):
            intellij._schema(dict(inputSchema=dict(type='object', properties=self.props, required=['write'])))
        with self.assertRaises(ValueError):
            intellij._schema(dict(inputSchema=dict(type='object', properties=self.props, required=[{}])))
        for result in ({'structuredContent': {'items': [{'filePath': 'private.java', 'startLine': 1}]}},
                       {'structuredContent': {'items': [{'filePath': 'src/Example.java', 'startLine': True}]}},
                       {'structuredContent': {'items': [{}] * 25}}, {'content': []}):
            with self.assertRaises(ValueError):
                intellij._locations(result, ['src/Example.java'])
        self.assertEqual(intellij._locations({'content': [{'type': 'text', 'text':
            '{"items":[{"filePath":"src/Example.java","startLine":1}]}'}]}, ['src/Example.java']),
            [{'path': 'src/Example.java', 'line': 1}])
        hierarchy = '└─ pkg.Target.run [filePath="src/Example.java", treePath=[]]\n   ├─ + pkg.Caller.go [filePath="src/Example.java", treePath=["pkg.Caller.go"]]\n   └─ + external [filePath="elsewhere.java", treePath=["external"]]'
        self.assertEqual(intellij._caller_locations({'content': [{'type': 'text', 'text': hierarchy}]},
                                                   ['src/Example.java']), [{'path': 'src/Example.java', 'line': None}])

    def test_streamable_http_only_calls_the_selected_tool(self):
        from tests.test_mcp_check import MockSocket, http, initialize, reply
        replies = iter([http(initialize()), http(b'', 202),
                        http(reply(2, tools=[self.tool])),
                        http(reply(3, structuredContent={'items': [{'filePath': 'src/Example.java', 'startLine': 1}]}))])
        sockets = []
        def fake_socket(*_):
            connection = MockSocket(next(replies))
            sockets.append(connection)
            return connection
        with mock.patch.dict(os.environ, self.env), mock.patch.object(intellij.mcp_check.socket, 'socket', side_effect=fake_socket):
            revision = intellij.inventory(self.root, self.commit)['revision']
            result = intellij.query(self.root, self.commit, ['src/Example.java'], self.request, revision)
        self.assertEqual(result['hits'], [{'path': 'src/Example.java', 'line': 1}])
        requests = [entry[2] for sock in sockets for entry in sock.requests]
        self.assertEqual([item['method'] for item in requests], ['initialize', 'notifications/initialized', 'tools/list', 'tools/call'])
        self.assertEqual(requests[-1]['params']['name'], 'search_symbol')


if __name__ == '__main__':
    unittest.main()
