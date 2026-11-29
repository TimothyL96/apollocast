import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import registration


class DatabasePathTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows delete-pending metadata")
    def test_waits_for_delete_pending_journal_to_disappear(self):
        from ctypes import WinError

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "execution.sqlite3"
            database.touch()
            sidecar = database.with_name(database.name + "-journal")
            sidecar_stat = mock.Mock(side_effect=[
                SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=0), WinError(5), FileNotFoundError(),
            ])
            original_lstat = Path.lstat

            def lstat(path):
                return sidecar_stat() if path == sidecar else original_lstat(path)

            with mock.patch.object(Path, "lstat", lstat):
                self.assertEqual(registration.checked_database(database), database)
            self.assertEqual(sidecar_stat.call_count, 3)

    @unittest.skipUnless(os.name == "nt", "Windows delete-pending metadata")
    def test_propagates_ambiguous_windows_path_error_after_retry(self):
        from ctypes import WinError

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "execution.sqlite3"
            database.touch()
            sidecar = database.with_name(database.name + "-journal")
            original_lstat = Path.lstat

            def lstat(path):
                return sidecar_stat() if path == sidecar else original_lstat(path)

            for code in (15, 53, 206):
                with self.subTest(winerror=code):
                    ambiguous = WinError(code)
                    sidecar_stat = mock.Mock(side_effect=[WinError(5), ambiguous])
                    with mock.patch.object(Path, "lstat", lstat):
                        with self.assertRaises(FileNotFoundError) as caught:
                            registration.checked_database(database)
                    self.assertIs(caught.exception, ambiguous)
                    self.assertEqual(sidecar_stat.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows delete-pending metadata")
    def test_rejects_persistent_unknown_journal_link_count(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "execution.sqlite3"
            database.touch()
            sidecar = database.with_name(database.name + "-journal")
            original_lstat = Path.lstat

            def lstat(path):
                if path == sidecar:
                    return SimpleNamespace(st_mode=stat.S_IFREG, st_nlink=0)
                return original_lstat(path)

            with mock.patch.object(Path, "lstat", lstat):
                with self.assertRaisesRegex(ValueError, "regular local files"):
                    registration.checked_database(database)

    def test_rejects_hardlinked_database_and_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "execution.sqlite3"
            sidecar = database.with_name(database.name + "-journal")
            alias = Path(directory) / "other-file"
            database.touch()
            sidecar.touch()
            for path in (database, sidecar):
                with self.subTest(entry=path.name):
                    os.link(path, alias)
                    try:
                        with self.assertRaisesRegex(ValueError, "regular local files"):
                            registration.checked_database(database)
                    finally:
                        alias.unlink()
