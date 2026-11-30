"""Exercise the shipped examples through the actual CLI, without native inference.

Only the account registry path is redirected for fixture isolation. The same
CLI parsing, preparation, plan approval, scheduler, receipt and patch verifier
run as in a normal invocation.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = (
    "import sys; from pathlib import Path; root, account, *args = sys.argv[1:]; "
    "sys.path.insert(0, root); from run_engine import registration; "
    "registration.account_state_dir = lambda: Path(account); "
    "from orchestrate import main; sys.argv = ['orchestrate.py', *args]; sys.exit(main())"
)


class BaselineJourneyTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="apollo-baseline-")
        self.addCleanup(scratch.cleanup)
        self.area = Path(scratch.name).resolve()
        self.project = self.area / "Sample project"
        self.project.mkdir()
        self.account = self.area / "account"
        self.home = self.area / "home"
        self.home.mkdir()
        # No vendor credentials, Git overrides, configuration or remote transport.
        keep = {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
                "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ"}
        self.env = {k: v for k, v in os.environ.items() if k.upper() in keep}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), APPDATA=str(self.home),
                        LOCALAPPDATA=str(self.home), XDG_CONFIG_HOME=str(self.home),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1")

    def command(self, args, *, expected=0, env=None):
        completed = subprocess.run(args, cwd=self.project, env=self.env if env is None else env,
                                   capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        return completed.stdout.strip()

    def cli(self, command, *args, expected=0, document=None):
        invocation = [sys.executable, "-I", "-B", "-X", "utf8", "-c", BOOTSTRAP,
                      str(ROOT), str(self.account), command, "--project", str(self.project), *args]
        if document is not None:
            spec = self.area / "plan.json"
            spec.write_text(json.dumps(document), encoding="utf-8")
            invocation += ["--file", str(spec)]
        return self.command(invocation, expected=expected)

    def git(self, *args, env=None):
        return self.command(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                             "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args], env=env)

    def commit_fixture(self, title, *, recorded=False):
        self.git("init", "--quiet", "--template=", "--object-format=sha1")
        self.git("add", "--", ".")
        env = dict(self.env)
        if recorded:
            env.update(GIT_AUTHOR_DATE="1795747368 +0800", GIT_COMMITTER_DATE="1795747368 +0800")
        self.git("commit", "--quiet", "-m", title, env=env)
        return self.git("rev-parse", "HEAD")

    def test_shipped_csv_example_from_doctor_to_verified_receipt(self):
        source = ROOT / "examples" / "check-only"
        target = self.project / "examples" / "check-only"
        target.mkdir(parents=True)
        shutil.copyfile(source / "members.csv", target / "members.csv")
        (self.project / ".gitignore").write_bytes(b".orchestrate/\n")
        commit = self.commit_fixture("First check fixture")
        self.assertIn("workspace: not prepared", self.cli("doctor"))
        self.assertIn("Preview only", self.cli("prepare", "--select", "workspace"))
        self.assertFalse((self.project / ".orchestrate").exists())
        self.assertFalse(self.account.exists())
        self.cli("prepare", "--select", "workspace", "--apply")
        self.assertIn("Nothing outstanding", self.cli("prepare", "--select", "workspace", "--apply"))
        ticket = json.loads(self.cli("assignment", "create", "--profile", "Checks only", "--title",
                                     "Check the member export", "--criteria", "Each ID appears once."))
        spec = json.loads((source / "plan.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["jobs"][0]["input"]["commit"], "FULL_COMMIT_ID")
        spec["jobs"][0]["input"]["commit"] = commit
        plan = json.loads(self.cli("plan", ticket["id"], document=spec))
        self.assertFalse(plan["approved"])
        self.assertFalse(self.account.exists())
        self.cli("run", plan["id"], expected=1)
        changed = json.loads(json.dumps(spec))
        changed["jobs"][0]["instruction"] = "Changed after preview"
        self.cli("plan", ticket["id"], "--approve", plan["id"], document=changed, expected=1)
        self.assertFalse(self.account.exists())
        approved = json.loads(self.cli("plan", ticket["id"], "--approve", plan["id"], document=spec))
        self.assertTrue(approved["approved"])
        status = json.loads(self.cli("run", plan["id"], "--status"))
        self.assertEqual(status["jobs"]["check-members"]["attempts"], [])
        run = json.loads(self.cli("run", plan["id"]))
        self.assertEqual(run["state"], "completed")
        job = run["jobs"]["check-members"]
        self.assertEqual(job["state"], "passed")
        self.assertEqual(len(job["attempts"]), 1)
        receipt = job["attempts"][0]["result"]["receipt"]
        self.assertEqual(receipt["revision"], commit)
        self.assertEqual(receipt["plan_revision"], plan["id"])
        self.assertEqual(receipt["disposition"], "pass")
        self.assertEqual(receipt["outputs"], dict(expected=["m01", "m02", "m03"],
                         observed=["m01", "m02", "m03"], missing=[], unexpected=[], duplicates=[]))
        stored = json.loads(self.cli("tool", "receipt", receipt["id"]))
        self.assertEqual(stored, {k: v for k, v in receipt.items() if k != "id"})
        self.assertEqual(json.loads(self.cli("run", plan["id"])), run)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)

    def test_recorded_release_patch_is_reproduced_and_independently_checked(self):
        example = ROOT / "examples" / "0006-release-notes"
        # CI runs compileall first; copy the recorded source fixture, not generated
        # bytecode, editor artifacts, or arbitrary new directory entries.
        for name in (".gitignore", "check_release.py", "publication.py", "release-contract.txt",
                     "release_notes.py", "rendering.py", "unapproved.txt"):
            shutil.copyfile(example / "fixture" / name, self.project / name)
        base = self.commit_fixture("Release notes baseline", recorded=True)
        self.assertEqual(base, "be7dff4fd5eaae271a6ed2a96c8397405dc17eee")
        patch = example / "reviewed.patch"
        metadata = json.loads(self.cli("patch-check", str(patch)))
        self.assertEqual(metadata["base"], base)
        self.assertEqual(metadata["target"], "a2e4f2f4b46e702667f5b10469d88573b9466b3b")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.git("apply", "--index", str(patch))
        self.assertEqual(self.git("write-tree"), metadata["target"])
        observations = json.loads(self.command([sys.executable, "-X", "utf8", "-B", "check_release.py", "."]))
        self.assertEqual(observations, dict(count=3, published_only=True, newest_first=True,
                                            stable_ties=True, empty=True))
        self.git("commit", "-qm", "Independent patch application")
        self.cli("patch-check", str(patch), expected=1)
        self.assertFalse(self.account.exists())


if __name__ == "__main__":
    unittest.main()
