"""Regression runner must fail on compile errors, empty matches and test failures."""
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
