import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "orchestrate.py"


def snapshot(root):
    result = {}
    for path in root.rglob("*"):
        info = path.lstat()
        content = path.read_bytes() if stat.S_ISREG(info.st_mode) else None
        result[path.relative_to(root)] = (info.st_mode, info.st_mtime_ns, content)
    return result


class EnvironmentExampleTests(unittest.TestCase):
    def test_template_has_blank_placeholders_for_runtime_and_browser_settings(self):
        example = (CLI.parent / ".env.example").read_text(encoding="utf-8")
        entries = [line for line in example.splitlines() if line and not line.startswith("#")]
        browser_settings = set()
        for script in Path(__file__).parent.glob("*-browser.mjs"):
            script_text = script.read_text(encoding="utf-8")
            browser_settings.update(re.findall(r"\bprocess\.env\.([A-Z][A-Z0-9_]*)\b", script_text))
        expected = browser_settings | {"ANTHROPIC_API_KEY", "CODEX_HOME"}
        self.assertEqual(sorted(entries), sorted(name + "=" for name in expected))


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project with spaces"
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        for directory in (self.project, self.home, self.bin):
            directory.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        APPDATA=str(self.home), LOCALAPPDATA=str(self.home), PATH=str(self.bin))
        # If the diagnostic ever executes a discovered CLI, leave visible evidence.
        if os.name == "nt":
            (self.bin / "codex.cmd").write_text("@echo invoked > invoked.txt\n")
        else:
            stub = self.bin / "codex"
            stub.write_text("#!/bin/sh\necho invoked > invoked.txt\n")
            stub.chmod(0o700)

    def cli(self, *args, expected=0):
        proc = subprocess.run([sys.executable, "-I", str(CLI), *args],
                              cwd=self.project, env=self.env, text=True, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def test_fresh_doctor_and_previews_leave_project_and_home_untouched(self):
        before = snapshot(self.root)
        report = self.cli("doctor")
        self.assertIn("codex (optional): executable detected", report)
        self.assertIn("claude (optional): executable not detected", report)
        self.assertIn("unverified:", report)
        default = self.cli("prepare")
        self.assertIn("would create: directory " + str(Path(".orchestrate/runs")), default)
        preview = self.cli("prepare", "--select", "claude")
        self.assertIn("claude.enabled", preview)
        self.assertNotIn("codex.enabled", preview)
        self.assertEqual(before, snapshot(self.root))

    def test_headless_integration_inventory_and_request_do_not_launch(self):
        before = snapshot(self.root)
        result = json.loads(self.cli("integrations"))
        codex = next(row for row in result["harnesses"] if row["harness"] == "codex")
        self.assertEqual(codex["readiness"]["inference"], "not-verified")
        self.assertEqual(codex["runtime_contract"]["providers"], ["chatgpt"])
        blocked = json.loads(self.cli("runtime-check", "--harness", "codex", "--provider", "native", expected=1))
        self.assertEqual(blocked["settings_state"], "blocked")
        self.cli("integration-version", "--harness", "codex", expected=2)
        self.cli("integration-check", "--harness", "copilot", expected=2)
        self.cli("integration-credential", "--harness", "claude", expected=2)
        self.assertEqual(before, snapshot(self.root))

    def test_project_env_file_does_not_override_process_settings(self):
        (self.project / ".env").write_text("PATH=\n", encoding="utf-8")
        before = snapshot(self.root)
        report = self.cli("doctor")
        self.assertIn("codex (optional): executable detected", report)
        self.assertEqual(before, snapshot(self.root))

    def test_apply_rejects_missing_unknown_and_abbreviated_selections(self):
        before = snapshot(self.root)
        for args in (("--apply",), ("--apply", "--select", "workspace", "--select", "../other"),
                     ("--app", "--select", "codex"), ("--apply", "--sel", "codex")):
            with self.subTest(args=args):
                self.cli("prepare", *args, expected=2)
        self.cli("doctor", "--apply", expected=2)
        self.assertEqual(before, snapshot(self.root))

    def test_apply_creates_only_selected_paths_and_repeat_is_a_no_op(self):
        target = self.root / "second project"
        target.mkdir()
        args = ("prepare", "--project", str(target), "--select", "codex", "--select", "codex")
        preview = self.cli(*args)
        self.assertEqual(len(list(target.iterdir())), 0)
        applied = self.cli(*args, "--apply")
        proposed = [line[len("would create: "):] for line in preview.splitlines()
                    if line.startswith("would create: ")]
        created = [line[len("created: "):] for line in applied.splitlines()
                   if line.startswith("created: ")]
        self.assertEqual(proposed, created)
        self.assertEqual({p.relative_to(target).as_posix() for p in target.rglob("*")},
                         {".orchestrate", ".orchestrate/harnesses", ".orchestrate/harnesses/codex.enabled"})
        before = snapshot(self.root)
        self.assertIn("Nothing outstanding", self.cli(*args, "--apply"))
        self.assertIn("codex (selected): executable detected", self.cli("doctor", "--project", str(target)))
        self.assertEqual(before, snapshot(self.root))

    def test_missing_selected_harness_and_existing_run_data(self):
        self.cli("prepare", "--select", "workspace", "--select", "claude", "--apply")
        existing_run = self.project / ".orchestrate" / "runs" / "keep.txt"
        existing_run.write_text("owned by an earlier run")
        before = snapshot(self.root)
        self.assertIn("blocked: selected", self.cli("doctor", expected=1))
        self.assertIn("Nothing outstanding", self.cli("prepare", "--select", "workspace", "--apply"))
        self.assertEqual(before, snapshot(self.root))

    def test_conflict_or_missing_project_blocks_before_creating_anything(self):
        harnesses = self.project / ".orchestrate" / "harnesses"
        harnesses.mkdir(parents=True)
        (harnesses / "claude.enabled").write_text("preserve this")
        before = snapshot(self.root)
        for mode in ([], ["--apply"]):
            self.cli("prepare", "--select", "workspace", "--select", "claude", *mode, expected=1)
        self.cli("prepare", "--select", "workspace", "--apply", "--project", "missing", expected=1)
        self.assertEqual(before, snapshot(self.root))

    def test_redirected_state_directory_never_receives_files(self):
        state = self.project / ".orchestrate"
        if os.name == "nt":
            # Directory junctions exercise Windows reparse points without symlink privileges.
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(state), str(self.home)],
                           check=True, capture_output=True)
        else:
            state.symlink_to(self.home, target_is_directory=True)
        self.cli("doctor", expected=1)
        self.cli("prepare", "--select", "workspace", "--apply", expected=1)
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
