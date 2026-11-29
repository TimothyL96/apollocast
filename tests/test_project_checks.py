import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import process, source
from tests import patched_environment
from tool_catalog import project_checks, registry
from tool_catalog.checks import digest


REF = "export-csv@1.0.0"
CHECK = ROOT / "examples" / "0005-csv-export" / "checks" / "export_csv.py"
TABLE = '''import csv
import io
from query import filter_rows

def view(rows, group):
    return filter_rows(rows, group)[:25]

def export(rows, group):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=["id", "group"])
    writer.writeheader()
    writer.writerows(view(rows, group))
    return stream.getvalue()
'''


class ProjectCheckTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="apollo-check-test-")
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.cli("prepare", "--select", "workspace", "--apply", raw=True)
        self.git("init", "-q", "--template=")

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        "-c", "core.autocrlf=false", *args], cwd=self.project, env=env,
                                       text=True, timeout=15).strip()

    def commit(self, **files):
        for path, contents in files.items():
            destination = self.project / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(contents, encoding="utf-8")
        self.git("add", "--", *files)
        self.git("commit", "-qm", "Check test fixture")
        return source.head(self.project)

    def cli(self, *args, data=None, code=0, raw=False):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), *args], cwd=self.project,
                                input=None if data is None else json.dumps(data), capture_output=True, text=True,
                                timeout=20)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout[:500])
        return result.stderr if code == 1 else result.stdout if raw else json.loads(result.stdout)

    def definition(self, commit):
        return dict(ref=REF, description="Observe all filtered CSV rows", commit=commit, script="verify.py",
                    paths=["table.py", "query.py"], limits=dict(timeout_seconds=5, output_bytes=4096,
                                                               work_bytes=65536, work_entries=16))

    def test_definition_must_be_explicit_and_cannot_replace_registered_version(self):
        base = self.commit(**{"verify.py": "raise RuntimeError('Must not execute when preparing or approving')\n"})
        definition = self.definition(base)
        prepared = self.cli("tool", "prepare-project", "--definition", "-", data=definition)
        self.assertEqual(prepared["digest"], digest(prepared["tool"]))
        self.assertEqual(self.cli("tool", "candidate", prepared["digest"])["verification"]["verification"],
                         "definition")
        self.assertIn("not registered", self.cli("tool", "run", REF, "--input", "-", data={"commit": base}, code=1))
        self.cli("tool", "approve", prepared["digest"])
        self.assertEqual(self.cli("tool", "test", REF)["verification"], "definition")
        self.assertIn("already pinned", self.cli("tool", "prepare-project", "--definition", "-",
                                                data=dict(definition, paths=["query.py"]), code=1))
        self.assertIn("Unsafe", self.cli("tool", "prepare-project", "--definition", "-",
                                        data=dict(definition, paths=["../outside.py"]), code=1))

    @unittest.skipUnless(process.available(), "requires supported local lifecycle")
    def test_export_receipt_observes_failure_adjacent_case_and_scoped_correction(self):
        raw_query = 'def filter_rows(rows, group):\n    return [row for row in rows if row["group"] == group]\n'
        base = self.commit(**{"table.py": TABLE, "query.py": raw_query, "verify.py": CHECK.read_text(encoding="utf-8")})
        prepared = self.cli("tool", "prepare-project", "--definition", "-", data=self.definition(base))
        self.cli("tool", "approve", prepared["digest"])
        ref = "tool", "run", REF, "--input", "-"
        first = self.cli(*ref, data={"commit": base}, code=2)
        actual = json.loads(first["outputs"]["stdout"])
        self.assertEqual((actual["view_count"], actual["export_count"], actual["adjacent"]), (25, 25, False))
        self.assertEqual(first["outputs"]["exit_status"], 1)

        download = self.commit(**{"table.py": TABLE.replace("writer.writerows(view", "writer.writerows(filter_rows")})
        adjacent = self.cli(*ref, data={"commit": download}, code=2)
        actual = json.loads(adjacent["outputs"]["stdout"])
        self.assertEqual((actual["view_count"], actual["export_count"], actual["filtered"], actual["adjacent"]),
                         (25, 33, True, False))

        corrected = self.commit(**{"query.py": raw_query.replace('row["group"] == group',
                                                               'row["group"].strip().casefold() == group.strip().casefold()')})
        # The current worktree may differ from the approved commit and check definition.
        (self.project / "table.py").write_text("raise RuntimeError('wrong candidate')\n")
        (self.project / "verify.py").write_text("raise RuntimeError('wrong verifier')\n")
        passed = self.cli(*ref, data={"commit": corrected})
        actual = json.loads(passed["outputs"]["stdout"])
        self.assertEqual((actual["view_count"], actual["export_count"], actual["filtered"], actual["adjacent"]),
                         (25, 33, True, True))
        self.assertEqual(passed["outputs"]["exit_status"], 0)
        self.assertEqual(passed["check_sha256"], first["check_sha256"])
        self.assertEqual(passed["revision"], corrected)
        self.assertEqual(self.cli("tool", "receipt", passed["id"]), {k: v for k, v in passed.items() if k != "id"})

    @unittest.skipUnless(process.available(), "requires supported local lifecycle")
    def test_candidate_snapshot_uses_pinned_working_space_limits(self):
        script = 'from pathlib import Path\nprint(len(Path("data/rows.txt").read_bytes()))\n'
        base = self.commit(**{"verify.py": script, "data/rows.txt": "x" * 70_000})
        definition = dict(self.definition(base), paths=["data/"])
        with self.assertRaisesRegex(ValueError, "input limit"):
            source.manifest(self.project, source.tree(self.project, base), definition["paths"])
        ample = dict(definition["limits"], work_bytes=1024 * 1024)
        tool = project_checks.prepare(self.project, dict(definition, limits=ample))
        result = project_checks.evaluate(self.project, tool, base)
        self.assertEqual(result["disposition"], "pass")
        self.assertEqual(result["outputs"]["stdout"].strip(), "70000")
        self.assertEqual(result["outputs"]["limits"], ample)

        for reduced, message in ((dict(work_bytes=70_000), "input limit"),
                                 (dict(work_entries=4), "working-space limits")):
            with self.subTest(reduced=reduced):
                too_small = project_checks.prepare(self.project, dict(definition, limits=dict(ample, **reduced)))
                with mock.patch.object(process, "observe") as observe:
                    with self.assertRaisesRegex(ValueError, message):
                        project_checks.evaluate(self.project, too_small, base)
                    observe.assert_not_called()

    @unittest.skipUnless(os.name == "nt" and process.available(), "requires Windows Job Objects")
    def test_owned_receipt_checks_candidate_and_reports_process_limits(self):
        base = self.commit(**{"verify.py": '''import os
from pathlib import Path
from time import sleep
request = Path("mode").read_text()
assert "APOLLO_TEST_CHECK_VENDOR_TOKEN" not in os.environ
assert not Path("secret.txt").exists()
if request == "output":
    os.write(1, b"x" * 1024)
elif request == "time":
    sleep(5)
elif request == "work":
    Path("larger.txt").write_bytes(b"x" * 8192)
else:
    Path("readonly.txt").touch()
    os.chmod("readonly.txt", 0o444)
''', "mode": "output", "secret.txt": "source canary"})
        limits = dict(timeout_seconds=1, output_bytes=64, work_bytes=4096, work_entries=8)
        tool = project_checks.prepare(self.project, dict(self.definition(base), paths=["mode"], limits=limits))
        attempt_prefix = "test-" + uuid4().hex
        rmtree = shutil.rmtree
        delayed = []

        def deny_candidate_delete_once(path, *args, **kwargs):
            root = Path(path)
            if not delayed and root.name.startswith("apollo-project-check-"):
                delayed.append(root)
                raise PermissionError(13, "Directory is in use", root / "candidate", 32)
            return rmtree(path, *args, **kwargs)

        for mode, state in (("output", "output-limit"), ("time", "timeout"), ("work", "work-limit"), ("clear", "exit")):
            with self.subTest(mode=mode), patched_environment({"APOLLO_TEST_CHECK_VENDOR_TOKEN": "example"}):
                commit = base if mode == "output" else self.commit(mode=mode)
                candidate = dict(id=digest(commit), commit=commit, target=self.git("rev-parse", commit + "^{tree}"))
                context = dict(assignment="fixture", plan_revision="run", seat="local-check",
                               attempt=f"{attempt_prefix}-{mode}", revision=commit)
                started = mock.Mock(return_value=True)
                with (mock.patch.object(shutil, "rmtree", side_effect=deny_candidate_delete_once)
                      if mode == "time" else nullcontext()):
                    receipt = project_checks.scheduled_receipt(self.project, tool, candidate, context,
                                                              cancel=lambda: False, attempt=context["attempt"],
                                                              started=started)
                started.assert_called_once_with()
                self.assertEqual(receipt["outputs"]["state"], state)
                self.assertEqual(receipt["outputs"]["exit_status"], 0 if mode == "clear" else None)
                self.assertLessEqual(receipt["outputs"]["output_bytes"], limits["output_bytes"])
                self.assertTrue(process.containment_empty(context["attempt"]))
                with self.assertRaisesRegex(ValueError, "different candidate"):
                    project_checks.validate_receipt(tool, candidate, dict(receipt, candidate="0" * 64))
        self.assertEqual(len(delayed), 1)
        self.assertFalse(delayed[0].exists())
        deferred_context = dict(context, attempt=f"{attempt_prefix}-deferred")
        deferred = project_checks.scheduled_receipt(self.project, tool, candidate, deferred_context,
                                                   cancel=lambda: False, attempt=deferred_context["attempt"],
                                                   started=lambda: False)
        self.assertEqual(deferred["outputs"]["state"], "deferred")
        self.assertEqual(deferred["outputs"]["output_bytes"], 0)

    @unittest.skipUnless(os.name == "posix" and process.available(), "requires POSIX lifecycle")
    def test_posix_check_runtime_pin_and_attempt_recovery(self):
        base = self.commit(**{"verify.py": "print('verified')\n", "input.txt": "hello"})
        definition = dict(self.definition(base), paths=["input.txt"])
        tool = project_checks.prepare(self.project, definition)
        self.assertEqual(tool["check"]["runtime"], project_checks.POSIX_RUNTIME)
        windows_tool = project_checks.prepare(self.project, dict(definition, runtime=project_checks.RUNTIME))
        with mock.patch.object(process, "observe") as observe:
            with self.assertRaisesRegex(ValueError, "approved project check runtime"):
                project_checks.evaluate(self.project, windows_tool, base)
            observe.assert_not_called()
        started = mock.Mock(return_value=True)
        result = project_checks.evaluate(self.project, tool, base, started=started, attempt="a-posix-fixture")
        self.assertEqual(result["disposition"], "pass")
        self.assertEqual(result["outputs"]["stdout"], "verified\n")
        evidence = started.call_args.args[0]
        self.assertTrue(process.attempt_stopped("a-posix-fixture", evidence))
        self.assertFalse(process.attempt_stopped("different", evidence))
        deferred = project_checks.evaluate(self.project, tool, base, started=lambda _: False, attempt="a-deferred")
        self.assertEqual(deferred["outputs"]["state"], "deferred")

    @unittest.skipUnless(os.name == "nt", "requires Windows sharing errors")
    def test_workspace_cleanup_reports_a_persistent_sharing_violation(self):
        error = PermissionError(13, "Directory is in use", None, 32)
        with mock.patch.object(tempfile, "tempdir", str(self.project)), \
                mock.patch.object(shutil, "rmtree", side_effect=error) as remove, \
                mock.patch.object(project_checks.time, "sleep") as wait:
            with self.assertRaises(PermissionError) as raised:
                with project_checks._candidate_workspace() as root:
                    pass
        self.assertIs(raised.exception, error)
        self.assertTrue(root.is_dir())
        self.assertEqual(wait.call_count, 5)
        self.assertEqual(remove.call_count, 6)

    def test_workspace_cleanup_preserves_unconfirmed_process_containment(self):
        error = process.ContainmentLost("Cannot confirm the contained process tree stopped")
        with mock.patch.object(tempfile, "tempdir", str(self.project)), \
                mock.patch.object(shutil, "rmtree") as remove:
            with self.assertRaises(process.ContainmentLost) as raised:
                with project_checks._candidate_workspace() as root:
                    raise error
        self.assertIs(raised.exception, error)
        self.assertTrue(root.is_dir())
        remove.assert_not_called()

    def test_project_checks_are_unavailable_to_mcp_sessions(self):
        base = self.commit(**{"verify.py": "pass\n"})
        project = registry.manage(self.project, "prepare-project", {"definition": self.definition(base)})
        registry.manage(self.project, "approve", {"digest": project["digest"]})
        assignment = self.cli("assignment", "create", "--title", "Pinned local check")
        seat = assignment["team"]["nodes"][0]
        seat["tools"] = [REF]
        assignment = self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        session = dict(assignment=assignment["id"], plan_revision=assignment["revision"], seat=seat["id"],
                       attempt="check", revision=base, grants={REF: {"commit": base}})
        with self.assertRaisesRegex(ValueError, "local operator or approved candidate job"):
            registry.permitted_tools(self.project, session)
