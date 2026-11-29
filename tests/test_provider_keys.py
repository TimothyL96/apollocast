import hmac
import os
import secrets
import sqlite3
import stat
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from run_engine import provider_keys, registration


FIRST = "provider-fixture-one"
SECOND = "provider-fixture-two"
ABSENT = {"supported": True, "stored": False, "revision": None}


class ProviderKeysTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.project = root / "project"
        self.project.mkdir()
        self.other = root / "other"
        self.other.mkdir()
        self.account = root / "account"
        self.db_path = self.account / "provider-keys.sqlite3"
        self.patch(registration, "account_state_dir", return_value=self.account)
        self.patch(provider_keys, "_windows", return_value=True)

    def patch(self, target, name, **kwargs):
        patch = mock.patch.object(target, name, **kwargs)
        value = patch.start()
        self.addCleanup(patch.stop)
        return value

    def fixture_crypto(self):
        tokens = {}

        def crypt(value, scope, *, protect):
            if protect:
                ciphertext = secrets.token_bytes(32)
                tokens[scope, ciphertext] = value.decode("ascii")
                return ciphertext
            if (scope, value) not in tokens:
                raise OSError("Fixture blob rejected")
            return tokens[scope, value]

        return self.patch(provider_keys, "_crypt", side_effect=crypt)

    def test_missing_store_reads_and_absent_forget_do_not_create_files(self):
        crypt = self.fixture_crypto()
        self.assertEqual(provider_keys.status(self.project), ABSENT)
        self.assertIsNone(provider_keys.credential_for_run(self.project))
        self.assertEqual(provider_keys.forget(self.project, None), ABSENT)
        self.assertFalse(self.account.exists())
        crypt.assert_not_called()

    def test_unsupported_platform_does_not_inspect_storage(self):
        with mock.patch.object(provider_keys, "_windows", return_value=False), mock.patch.object(
            registration, "account_state_dir"
        ) as account:
            self.assertEqual(provider_keys.status(self.project), dict(ABSENT, supported=False))
            self.assertIsNone(provider_keys.credential_for_run(self.project))
            with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                provider_keys.save(self.project, FIRST, None)
            with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                provider_keys.forget(self.project, None)
        account.assert_not_called()

    def test_crud_preserves_metadata_scope_and_compare_and_swap(self):
        crypt = self.fixture_crypto()
        stored = provider_keys.save(self.project, FIRST, None)
        self.assertTrue(stored["stored"])
        self.assertRegex(stored["revision"], r"^[0-9a-f]{32}$")
        raw = crypt.call_args.args[0]
        self.assertFalse(any(raw))
        self.assertEqual(provider_keys.status(self.project), stored)
        self.assertEqual(provider_keys.status(self.other), ABSENT)
        self.assertTrue(hmac.compare_digest(provider_keys.credential_for_run(self.project), FIRST))
        self.assertTrue(FIRST.encode("ascii") not in self.db_path.read_bytes())
        with self.assertRaises(provider_keys.ProviderKeyConflict):
            provider_keys.save(self.project, SECOND, None)

        replaced = provider_keys.save(self.project, SECOND, stored["revision"])
        self.assertNotEqual(replaced["revision"], stored["revision"])
        with self.assertRaises(provider_keys.ProviderKeyConflict):
            provider_keys.forget(self.project, stored["revision"])
        self.assertTrue(hmac.compare_digest(provider_keys.credential_for_run(self.project), SECOND))
        self.assertEqual(provider_keys.forget(self.project, replaced["revision"]), ABSENT)
        self.assertEqual(provider_keys.status(self.project), ABSENT)
        self.assertIsNone(provider_keys.credential_for_run(self.project))

    def test_status_does_not_select_ciphertext_or_call_crypto(self):
        crypt = self.fixture_crypto()
        stored = provider_keys.save(self.project, FIRST, None)
        crypt.reset_mock()
        original = sqlite3.connect

        def authorize(action, table, column, _schema, _callback):
            if action == sqlite3.SQLITE_READ and table == "provider_keys" and column == "ciphertext":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        def connect(*args, **kwargs):
            db = original(*args, **kwargs)
            db.set_authorizer(authorize)
            return db

        with mock.patch.object(sqlite3, "connect", side_effect=connect):
            self.assertEqual(provider_keys.status(self.project), stored)
        crypt.assert_not_called()

    def test_moving_or_replacing_directory_changes_credential_scope(self):
        self.fixture_crypto()
        provider_keys.save(self.project, FIRST, None)
        relocated = self.project.with_name("relocated")
        self.project.rename(relocated)
        self.project.mkdir()
        self.assertEqual(provider_keys.status(relocated), ABSENT)
        self.assertEqual(provider_keys.status(self.project), ABSENT)
        self.assertIsNone(provider_keys.credential_for_run(self.project))

    def test_project_replacement_during_absent_lookup_is_unavailable(self):
        row = provider_keys._row

        def read(*args, **kwargs):
            self.project.rename(self.project.with_name("relocated"))
            self.project.mkdir()
            return row(*args, **kwargs)

        with mock.patch.object(provider_keys, "_row", side_effect=read):
            with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                provider_keys.credential_for_run(self.project, expected_revision=None)

    def test_selected_project_identity_must_match_before_opening_store(self):
        info = self.project.stat()
        selected = (info.st_dev, info.st_ino)
        self.assertEqual(provider_keys.status(self.project, expected_identity=selected), ABSENT)
        self.project.rename(self.project.with_name("relocated"))
        self.project.mkdir()
        for action, args in ((provider_keys.status, ()), (provider_keys.save, (FIRST, None)),
                             (provider_keys.forget, (None,))):
            with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                action(self.project, *args, expected_identity=selected)
        self.assertFalse(self.account.exists())

    def test_bounds_and_malformed_revision_errors_leave_store_untouched(self):
        crypt = self.fixture_crypto()
        for value in (None, "", "a b", "a\n", "a\x00", "aé", "x" * (provider_keys.MAX_KEY_BYTES + 1)):
            with self.assertRaisesRegex(ValueError, "Enter an Anthropic API key"):
                provider_keys.save(self.project, value, None)
        with self.assertRaisesRegex(ValueError, "Refresh Provider access"):
            provider_keys.save(self.project, FIRST, "unexpected")
        self.assertFalse(self.account.exists())
        crypt.assert_not_called()
        self.assertTrue(provider_keys.save(self.project, "x" * provider_keys.MAX_KEY_BYTES, None)["stored"])

    def test_failed_first_encryption_leaves_an_empty_usable_store(self):
        with mock.patch.object(provider_keys, "_crypt", side_effect=OSError("Fixture encryption failed")):
            with self.assertRaisesRegex(provider_keys.ProviderKeyUnavailable, "^The local Anthropic API key store"):
                provider_keys.save(self.project, FIRST, None)
        self.assertEqual(provider_keys.status(self.project), ABSENT)
        self.fixture_crypto()
        self.assertTrue(provider_keys.save(self.project, FIRST, None)["stored"])

    def test_unavailable_store_or_malformed_record_cannot_look_like_missing_key(self):
        self.fixture_crypto()
        stored = provider_keys.save(self.project, FIRST, None)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE provider_keys SET ciphertext=?", (b"invalid fixture",))
        self.assertEqual(provider_keys.status(self.project), stored)
        with self.assertRaises(provider_keys.ProviderKeyUnavailable):
            provider_keys.credential_for_run(self.project)
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("UPDATE provider_keys SET revision=?", ("f" * 32 + "\0" + "f" * 32,))
        with self.assertRaises(provider_keys.ProviderKeyUnavailable):
            provider_keys.status(self.project)
        self.db_path.write_bytes(b"invalid SQLite file")
        with self.assertRaises(provider_keys.ProviderKeyUnavailable):
            provider_keys.credential_for_run(self.project)

    def test_orphan_sidecars_are_unavailable_and_prevent_save(self):
        self.account.mkdir()
        for suffix in ("-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                sidecar = self.db_path.with_name(self.db_path.name + suffix)
                sidecar.touch()
                with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                    provider_keys.status(self.project)
                with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                    provider_keys.credential_for_run(self.project)
                with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                    provider_keys.save(self.project, FIRST, None)
                self.assertFalse(self.db_path.exists())
                sidecar.unlink()

    def test_redirected_directory_and_hardlinked_database_are_unavailable(self):
        self.account.mkdir()
        original = Path.lstat

        def lstat(path):
            if path == self.account:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return original(path)

        with mock.patch.object(Path, "lstat", lstat):
            with self.assertRaises(provider_keys.ProviderKeyUnavailable):
                provider_keys.status(self.project)
        self.db_path.touch()
        os.link(self.db_path, self.account / "database-link")
        with self.assertRaises(provider_keys.ProviderKeyUnavailable):
            provider_keys.status(self.project)

    def test_concurrent_replacement_commits_once_for_one_revision(self):
        self.fixture_crypto()
        revision = provider_keys.save(self.project, FIRST, None)["revision"]
        start = threading.Barrier(2, timeout=5)

        def replace():
            start.wait()
            try:
                return provider_keys.save(self.project, SECOND, revision)
            except provider_keys.ProviderKeyConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(replace) for _ in range(2)]
            saved = [future.result(timeout=10) for future in futures]
        current = provider_keys.status(self.project)
        self.assertCountEqual(saved, [None, current])
        self.assertNotEqual(current["revision"], revision)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_windows_dpapi_round_trip_with_project_bound_entropy(self):
        provider_keys.save(self.project, FIRST, None)
        provider_keys.save(self.other, SECOND, None)
        self.assertTrue(hmac.compare_digest(provider_keys.credential_for_run(self.project), FIRST))
        self.assertTrue(FIRST.encode("ascii") not in self.db_path.read_bytes())

        with closing(sqlite3.connect(self.db_path)) as db, db:
            first = provider_keys._project_scope(self.project)
            other = provider_keys._project_scope(self.other)
            db.execute("UPDATE provider_keys SET ciphertext=(SELECT ciphertext FROM provider_keys WHERE scope=?) "
                       "WHERE scope=?", (first, other))
        with self.assertRaises(provider_keys.ProviderKeyUnavailable):
            provider_keys.credential_for_run(self.other)
