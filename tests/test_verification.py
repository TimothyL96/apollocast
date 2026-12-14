"""Regression runner must fail on compile errors, empty matches and test failures."""
import argparse
import contextlib
import io
import unittest
from unittest import mock

from tests import verify


class VerificationTests(unittest.TestCase):
    def invoke(self, args, *, compiles=True, count=1, successful=True):
        suite = mock.Mock()
        suite.countTestCases.return_value = count
        result = mock.Mock()
        result.wasSuccessful.return_value = successful
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(verify, 'compile_sources', return_value=compiles) as compile_sources, \
                mock.patch.object(verify.unittest, 'TestLoader') as loader, \
                mock.patch.object(verify.unittest, 'TextTestRunner') as runner:
            loader.return_value.discover.return_value = suite
            runner.return_value.run.return_value = result
            status = verify.main(args)
            compile_sources.assert_called_once_with()
            if compiles:
                loader.return_value.discover.assert_called_once_with(str(verify.ROOT / 'tests'),
                    pattern=args[-1] if args else 'test_*.py', top_level_dir=str(verify.ROOT))
            else:
                loader.assert_not_called()
            if compiles and count:
                runner.return_value.run.assert_called_once_with(suite)
            else:
                runner.assert_not_called()
        return status

    def test_compile_and_empty_failures(self):
        self.assertEqual(self.invoke([], compiles=False), 1)
        self.assertEqual(self.invoke(['--pattern', 'missing.py'], count=0), 1)

    def test_discovery_and_failed_result(self):
        self.assertEqual(self.invoke(['--pattern', 'test_native_catalog.py']), 0)
        self.assertEqual(self.invoke([], successful=False), 1)


class ShardTests(unittest.TestCase):
    def test_nested_suites_partition_once_and_keep_modules_together(self):
        def test_method(self):
            pass

        classes = [type('Case' + str(index), (unittest.TestCase,),
                        {'__module__': module, 'test_one': test_method, 'test_two': test_method})
                   for index, module in enumerate(('tests.alpha', 'tests.alpha', 'tests.beta',
                                                   'tests.gamma', 'tests.delta', 'tests.epsilon'))]
        cases = [case(name) for case in classes for name in ('test_one', 'test_two')]

        def suite():
            return unittest.TestSuite([unittest.TestSuite(cases[:4]),
                                       unittest.TestSuite([unittest.TestSuite(cases[4:8]),
                                                           unittest.TestSuite(cases[8:])])])

        shards = [list(verify.shard_suite(suite(), index, 4)) for index in range(1, 5)]
        self.assertTrue(all(shards))
        self.assertCountEqual([case.id() for shard in shards for case in shard],
                              [case.id() for case in cases])
        modules = {}
        for index, shard in enumerate(shards):
            for case in shard:
                module = case.__class__.__module__
                if module in modules:
                    self.assertEqual(modules[module], index)
                modules[module] = index
        again = [list(verify.shard_suite(suite(), index, 4)) for index in range(1, 5)]
        self.assertEqual([[case.id() for case in shard] for shard in shards],
                         [[case.id() for case in shard] for shard in again])

    def test_heavy_modules_are_separated_even_with_new_names(self):
        def placement(names):
            suite = unittest.TestSuite(type("Fixture", (unittest.TestCase,), {
                "__module__": "tests.test_" + name, "runTest": lambda self: None})() for name in names)
            return [{type(case).__module__ for case in verify.shard_suite(suite, i, 2)} for i in (1, 2)]
        for names in (["delivery", "collective_completion", "extra"],
                      ["extra", "delivery", "another", "collective_completion"]):
            first, second = placement(names)
            self.assertIn("tests.test_delivery", first)
            self.assertIn("tests.test_collective_completion", second)
            self.assertFalse(first & second)
            self.assertEqual(len(first | second), len(names))

    def test_shard_argument_bounds(self):
        self.assertEqual(verify.parse_shard('1/4'), (1, 4))
        self.assertEqual(verify.parse_shard('4/4'), (4, 4))
        for value in ('', '0/4', '5/4', '1/0', '-1/4', 'x/4', '1/x', '1', '1/2/3'):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                verify.parse_shard(value)

    def test_shard_rejects_discovery_errors_before_filtering(self):
        loader = mock.Mock()
        loader.errors = ['Synthetic import failure']
        loader.discover.return_value = unittest.TestSuite()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr), \
                mock.patch.object(verify, 'compile_sources', return_value=True), \
                mock.patch.object(verify.unittest, 'TestLoader', return_value=loader), \
                mock.patch.object(verify.unittest, 'TextTestRunner') as runner:
            self.assertEqual(verify.main(['--shard', '1/4']), 1)
            runner.assert_not_called()
        self.assertIn('Synthetic import failure', stderr.getvalue())

    def test_empty_shard_fails(self):
        loader = mock.Mock()
        loader.errors = []
        loader.discover.return_value = unittest.TestSuite([unittest.TestSuite([self])])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(verify, 'compile_sources', return_value=True), \
                mock.patch.object(verify.unittest, 'TestLoader', return_value=loader), \
                mock.patch.object(verify.unittest, 'TextTestRunner') as runner:
            self.assertEqual(verify.main(['--shard', '2/2']), 1)
            runner.assert_not_called()
