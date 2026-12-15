"""Bounded sidecar rechecks preserve path safety across transient deletion."""
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from run_engine import registration


class SidecarRaceTests(unittest.TestCase):
    def test_zero_link_sidecar_rechecked_and_disappearing_entry_accepted(self):
        with tempfile.TemporaryDirectory() as root:
            database = Path(root) / "execution.sqlite3"
            database.touch()
            sidecar = database.with_name(database.name + "-journal")
            original = Path.lstat
            observations = mock.Mock(side_effect=[SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=0), FileNotFoundError()])
            def lstat(path):
                return observations() if path == sidecar else original(path)
            with mock.patch.object(Path, "lstat", lstat), mock.patch.object(registration.time, "sleep"):
                self.assertEqual(registration.checked_database(database), database)
            self.assertEqual(observations.call_count, 2)

    def test_persistent_zero_link_and_hardlink_fail_closed(self):
        with tempfile.TemporaryDirectory() as root:
            database = Path(root) / "execution.sqlite3"
            database.touch()
            sidecar = database.with_name(database.name + "-journal")
            original = Path.lstat
            for links, count in ((0, 4), (2, 1)):
                with self.subTest(links=links):
                    observations = mock.Mock(return_value=SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=links))
                    def lstat(path):
                        return observations() if path == sidecar else original(path)
                    with mock.patch.object(Path, "lstat", lstat), mock.patch.object(registration.time, "sleep"):
                        with self.assertRaisesRegex(ValueError, "regular local files"):
                            registration.checked_database(database)
                    self.assertEqual(observations.call_count, count)

    def test_zero_link_main_database_never_retried(self):
        with tempfile.TemporaryDirectory() as root:
            database = Path(root) / "execution.sqlite3"
            observations = mock.Mock(return_value=SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=0))
            with mock.patch.object(Path, "lstat", lambda path: observations()), mock.patch.object(registration.time, "sleep"):
                with self.assertRaisesRegex(ValueError, "regular local files"):
                    registration.checked_database(database)
            self.assertEqual(observations.call_count, 1)
