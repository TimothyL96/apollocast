import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrate import RUNS
from run_engine import adapters, edits, journal, planner, process, registration, review, scheduler
from tests.codex_fixture import mock_cli, mock_invocation
from team_builder.model import ROLE_INSTRUCTIONS
from team_builder.runs import perform as run_request
from team_builder.store import Conflict, perform
from tool_catalog.checks import CSV_ROWS, SCOPE, digest


class SourceEditTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="apollo-edits-")
        self.addCleanup(directory.cleanup)
        self.area = Path(directory.name).resolve()
        mock_cli(self, self.area)
        self.project = self.area / "source"
        self.project.mkdir()
        (self.project / RUNS).mkdir(parents=True)
        patch = mock.patch.object(registration, "account_state_dir", return_value=self.area / "registry")
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-q", "--template=")
        (self.project / "src").mkdir()
        self.path = "src/café notes.txt"
        self.before = b"Export rows\r\nLimit=25\r\nEnd"
        self.after = b"Export rows\r\nLimit=all\r\nEnd"
        (self.project / self.path).write_bytes(self.before)
        (self.project / "src/empty.txt").touch()
        (self.project / "context.txt").write_bytes(b"All filtered records are needed.\n")
        (self.project / "private.txt").write_bytes(b"UNAPPROVED-CANARY\n")
        (self.project / ".gitignore").write_bytes(b".orchestrate/\n")
        self.git("add", "src", "context.txt", "private.txt", ".gitignore")
        self.git("commit", "-qm", "Fixture")
        self.ticket = perform(self.project, "create", dict(title="Export", criteria="All filtered rows",
                                                           profile="Delivery"))
        self.ticket["team"]["nodes"][1]["settings"] = dict(harness="codex")
        self.ticket = perform(self.project, "update", self.ticket)
        self.job = dict(id="edit-export", kind="edit", seat="worker-2", instruction="Remove the page limit.",
                        paths=["src/", "context.txt"], write_paths=[self.path])

    def git(self, *args, cwd=None, input=None):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        "-c", "core.autocrlf=false", *args], cwd=cwd or self.project, env=env,
                                       input=input)

    def plan(self, **updates):
        return planner.make_plan(self.project, self.ticket["id"], dict(jobs=[dict(self.job, **updates)]))

    @staticmethod
    def proposal(*changes):
        return json.dumps(dict(changes=[dict(path=path, content=content) for path, content in changes])).encode()

    def run_proposal(self, plan, proposal):
        job = next(job for job in plan["jobs"] if job["id"] == self.job["id"])

        def adapter_fixture(seat, *, prompt, cwd, output_path, isolated_context=False):
            context = json.loads(prompt.split("\n\n")[-1])
            if job["files"]:
                self.assertEqual(set(context["source"]), {self.path, "src/empty.txt", "context.txt"})
                self.assertEqual(context["source"][self.path].encode(), self.before)
            else:
                self.assertNotIn("source", context)
                self.assertTrue(isolated_context)
                self.assertNotIn(self.project, cwd.parents)
            self.assertEqual(context["write_paths"], job["write_paths"])
            self.assertEqual(context["new_paths"], job.get("new_paths", []))
            self.assertNotIn("UNAPPROVED-CANARY", prompt)
            self.assertFalse(list(cwd.iterdir()))
            self.assertEqual(output_path.name, edits.PROPOSAL)
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile="report-only")

        def contained_fixture(invocation, *, output, stdout, cancel, timeout, started, attempt):
            self.assertTrue(started())
            output.write_bytes(proposal)
            return "passed", None

        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        with mock.patch.object(planner, "readiness", return_value={"edit-export": {"ready": True}}), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter_fixture)), \
                mock.patch.object(process, "execute", side_effect=contained_fixture):
            status = scheduler.execute(self.project, run)
        attempt, = status["jobs"]["edit-export"]["attempts"]
        return status, attempt, scheduler.attempt_path(self.project, run, attempt["id"])

    def test_approval_and_runtime_reject_writes_outside_literal_read_scope(self):
        for paths in ([], ["src/"], ["src/missing.txt"], ["../context.txt"], ["private.txt"],
                      ["src/Café notes.txt"], [self.path, self.path]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.plan(write_paths=paths)
        plan = self.plan()
        body = self.proposal((self.path, self.after.decode()), ("context.txt", "Outside its write scope"))
        status, attempt, root = self.run_proposal(plan, body)
        self.assertEqual(status["state"], "failed")
        self.assertNotIn("patch", attempt["result"])
        self.assertFalse((root / edits.PATCH).exists())
        self.assertEqual((self.project / self.path).read_bytes(), self.before)

    def test_no_optional_context_preserves_the_exact_creation_contract(self):
        seat = self.ticket["team"]["nodes"][1]
        seat.update(settings=dict(harness="codex"), context_override=dict(mode="replace", inputs=[]))
        self.ticket = perform(self.project, "update", self.ticket)
        with self.assertRaisesRegex(ValueError, "within the approved read scope"):
            self.plan()
        addition = "export-summary.txt"
        plan = self.plan(write_paths=[], new_paths=[addition])
        [job] = plan["jobs"]
        self.assertEqual(job["context"]["effective"], [
            "assignment_intent", "job_instruction", "seat_identity", "commit", "edit_contract", "role_instructions"])
        self.assertEqual(job["context"]["selected"], [])
        self.assertEqual(job["seat_instructions"], ROLE_INSTRUCTIONS["worker"])
        self.assertEqual((job["files"], job["paths"], job["new_paths"]), ([], [], [addition]))
        status, attempt, root = self.run_proposal(plan, self.proposal((addition, "Export all rows.\n")))
        self.assertEqual(status["state"], "completed")
        self.assertIn("context_proof", attempt["result"])
        self.assertFalse((root / "inputs").exists())
        self.assertFalse((self.project / addition).exists())

    def test_checkout_and_index_are_untouched_and_replay_checks_exact_bytes(self):
        plan = self.plan()
        dirty = b"Local uncommitted version\n"
        (self.project / self.path).write_bytes(dirty)
        (self.project / "context.txt").write_bytes(b"Local staged context\n")
        self.git("add", "context.txt")
        status_before = self.git("status", "--porcelain=v1")
        index_before = self.git("ls-files", "--stage")
        status, attempt, root = self.run_proposal(plan, self.proposal((self.path, self.after.decode())))
        self.assertEqual(status["state"], "completed")
        result = attempt["result"]
        self.assertNotIn("candidate", result)
        receipt = result["patch"]
        lookup = dict(id=status["id"], kind="patch", attempt=attempt["id"], sha256=receipt["id"])
        state = run_request(self.project, "status", {"id": status["id"]})
        observed, = state["jobs"]["edit-export"]["attempts"][0]["evidence"]
        self.assertEqual(observed["sha256"], receipt["id"])
        details = run_request(self.project, "evidence", lookup)
        self.assertEqual((details["commit"], details["owner"]), (plan["commit"], "worker-2"))
        self.assertIn("+Limit=all", details["preview"]["text"])
        raw = subprocess.check_output([sys.executable, "-I", "-B", str(ROOT / "orchestrate.py"), "run", status["id"],
                                       "--project", str(self.project), "--patch", attempt["id"], "--sha256", receipt["id"]])
        self.assertEqual((details["bytes"], details["patch_sha256"]), (len(raw), hashlib.sha256(raw).hexdigest()))
        self.assertEqual(raw, (root / edits.PATCH).read_bytes())
        self.assertEqual(self.git("status", "--porcelain=v1"), status_before)
        self.assertEqual(self.git("ls-files", "--stage"), index_before)
        self.assertEqual((self.project / self.path).read_bytes(), dirty)

        clone = self.area / "apply"
        self.git("clone", "--local", "-q", str(self.project), str(clone))
        self.git("apply", "--check", "--cached", str(root / edits.PATCH), cwd=clone)
        self.git("apply", "--cached", str(root / edits.PATCH), cwd=clone)
        self.assertEqual(self.after, self.git("show", ":" + self.path, cwd=clone))
        self.assertEqual((clone / "context.txt").read_bytes(), b"All filtered records are needed.\n")
        self.git("commit", "-qm", "Stage new context after the source edit")
        self.assertEqual(run_request(self.project, "evidence", lookup), details)
        with self.assertRaisesRegex(ValueError, "receipt digest changed"):
            edits.verify(self.project, root, plan, status["id"], plan["jobs"][0], attempt["id"],
                         dict(receipt, owner="worker-3"))
        for field, value in (("sha256", "0" * 64), ("attempt", "a-other")):
            with self.assertRaises(ValueError):
                run_request(self.project, "evidence", dict(lookup, **{field: value}))
        (root / edits.PATCH).write_bytes(raw.replace(b"Limit=all", b"Limit=999"))
        with self.assertRaisesRegex(ValueError, "patch digest changed"):
            run_request(self.project, "evidence", lookup)
        (root / edits.PATCH).write_bytes(raw)
        proposal = root / edits.PROPOSAL
        proposal.write_bytes(proposal.read_bytes().replace(b"Limit=all", b"Limit=999"))
        with self.assertRaisesRegex(ValueError, "proposal digest changed"):
            run_request(self.project, "evidence", lookup)

    def test_new_source_and_test_export_apply_and_replay_at_the_approved_base(self):
        source_path = "src/export_rows.py"
        test_path = "tests/test_export_rows.py"
        code = "def export_rows(rows):\n    return '\\n'.join(rows)\n"
        test = ("import unittest\n\nfrom src.export_rows import export_rows\n\n"
                "class ExportTests(unittest.TestCase):\n"
                "    def test_exports_all_rows(self):\n"
                "        rows = [str(i) for i in range(33)]\n"
                "        self.assertEqual(export_rows(rows).splitlines(), rows)\n")
        plan = self.plan(new_paths=[test_path, source_path])
        job = plan["jobs"][0]
        self.assertEqual(job["new_paths"], [source_path, test_path])
        self.assertNotEqual(digest(plan), digest(self.plan(new_paths=[source_path])))
        (self.project / source_path).write_text("Local unpublished draft\n", encoding="utf-8")
        status_before = self.git("status", "--porcelain=v1")
        index_before = self.git("ls-files", "--stage")
        proposed = self.proposal((test_path, test), (self.path, self.after.decode()), (source_path, code))
        status, attempt, root = self.run_proposal(plan, proposed)
        self.assertEqual(status["state"], "completed")
        receipt = attempt["result"]["patch"]
        self.assertEqual(receipt["base"], plan["commit"])
        self.assertEqual([item["path"] for item in receipt["changes"]], [self.path, source_path, test_path])
        self.assertIsNotNone(receipt["changes"][0]["before"])
        self.assertTrue(all(item["before"] is None and item["mode"] == "100644"
                            for item in receipt["changes"][1:]))
        lookup = dict(id=status["id"], kind="patch", attempt=attempt["id"], sha256=receipt["id"])
        replay = run_request(self.project, "evidence", lookup)
        self.assertEqual(replay["preview"]["text"].count("new file mode 100644"), 2)
        self.assertIn("+++ \"b/" + source_path + "\"", replay["preview"]["text"])
        self.assertIn("+++ \"b/" + test_path + "\"", replay["preview"]["text"])
        raw = subprocess.check_output([sys.executable, "-I", "-B", str(ROOT / "orchestrate.py"), "run", status["id"],
                                       "--project", str(self.project), "--patch", attempt["id"], "--sha256", receipt["id"]])
        self.assertEqual(raw, (root / edits.PATCH).read_bytes())
        self.assertEqual(raw.count(b"--- /dev/null\n"), 2)
        self.assertEqual(replay["patch_sha256"], hashlib.sha256(raw).hexdigest())
        export = self.area / "export.patch"
        export.write_bytes(raw)
        clone = self.area / "apply-additions"
        self.git("clone", "--local", "-q", str(self.project), str(clone))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=clone).decode().strip(), plan["commit"])
        self.git("apply", "--check", "--cached", str(export), cwd=clone)
        self.git("apply", "--index", str(export), cwd=clone)
        for item, expected in zip(receipt["changes"], (self.after, code.encode(), test.encode())):
            self.assertEqual(self.git("show", ":" + item["path"], cwd=clone), expected)
            self.assertEqual(self.git("rev-parse", ":" + item["path"], cwd=clone).decode().strip(), item["after"])
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                       cwd=clone, capture_output=True, check=True)
        self.assertEqual(self.git("status", "--porcelain=v1"), status_before)
        self.assertEqual(self.git("ls-files", "--stage"), index_before)
        self.assertEqual((self.project / source_path).read_text(encoding="utf-8"), "Local unpublished draft\n")
        self.assertFalse((self.project / test_path).exists())
        proposal = root / edits.PROPOSAL
        proposal.write_bytes(proposal.read_bytes().replace(b"export_rows", b"export_r0ws", 1))
        with self.assertRaisesRegex(ValueError, "proposal digest changed"):
            run_request(self.project, "evidence", lookup)

    def test_reject_new_file_collisions_aliases_and_paths_outside_grant(self):
        tree = self.git("mktree", input=b"").strip()
        commit = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", "160000," + commit.decode() + ",submodule")
        blob = self.git("hash-object", "-w", "--stdin", input=b"private.txt").strip()
        self.git("update-index", "--add", "--cacheinfo", "120000," + blob.decode() + ",linked")
        self.git("commit", "-qm", "Add special Git entries")
        tree_listing = (self.git("ls-tree", "HEAD") + b"040000 tree " + tree + b"\tempty\n" +
                        b"100644 blob " + blob + "\twith\u200cjoiner.py\n".encode("utf-8"))
        root = self.git("mktree", input=tree_listing)
        new_head = self.git("commit-tree", root.strip().decode(), "-p", "HEAD", "-m", "Add an empty Git tree")
        self.git("update-ref", "HEAD", new_head.strip().decode())
        for paths in ([self.path], ["private.txt"], ["src"], ["empty"], ["empty", "empty/a.py"], ["src/"],
                      ["SRC/new.py"], ["src/Café notes.txt"], ["src/cafe\u0301 notes.txt"],
                      ["context.txt/new.py"], ["linked/new.py"], ["submodule/new.py"],
                      ["../new.py"], ["/new.py"], ["src/./new.py"], ["src\\new.py"], ["C:/new.py"],
                      ["src/a.py "], ["src/a.py:stream"], ["src/NUL.py"], ["src/short~1.py"], [".git/new.py"],
                      ["src/NUL .txt"], ["CONIN$ .txt/new.py"], ["src/CONOUT$ .txt"], ["src/LPT1 .log"],
                      ["src/COM¹ .py"],
                      ["withjoiner.py"], [".g\u200cit/new.py"], ["é" * 128 + ".py"],
                      ["new/a.py", "new/A.py"], ["new/a.py", "New/b.py"], ["new/a.py", "new/a.py"],
                      ["new.py"] * 32, "new.py", [42]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.plan(new_paths=paths)
        plan = self.plan(new_paths=["src/new.py"])
        approved = edits.scope(self.project, plan["commit"], plan["jobs"][0])
        for path in ("src/NEW.py", "src/other.py", "../outside.py", "context.txt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                edits.build(self.project, approved, self.proposal((path, "Outside grant")))
        status, attempt, root = self.run_proposal(plan, self.proposal(("src/other.py", "Outside grant")))
        self.assertEqual(status["state"], "failed")
        self.assertNotIn("patch", attempt["result"])
        self.assertFalse((root / edits.PATCH).exists())

    def test_nearby_windows_names_preserve_exact_paths_and_bytes(self):
        additions = {"src/NULL .txt": "Ordinary basename\n", "LPT10 .log/CONIN$ notes.txt": "Literal space\n"}
        plan = self.plan(write_paths=[], new_paths=list(additions))
        status, attempt, root = self.run_proposal(plan, self.proposal(*additions.items()))
        self.assertEqual(status["state"], "completed")
        receipt = attempt["result"]["patch"]
        self.assertEqual({item["path"] for item in receipt["changes"]}, set(additions))
        raw = edits.verify(self.project, root, plan, status["id"], plan["jobs"][0], attempt["id"], receipt)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), receipt["sha256"])
        clone = self.area / "apply-nearby-names"
        self.git("clone", "--local", "-q", str(self.project), str(clone))
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=clone).decode().strip(), receipt["base"])
        self.git("apply", "--index", str(root / edits.PATCH), cwd=clone)
        for item in receipt["changes"]:
            self.assertEqual((clone / item["path"]).read_bytes(), additions[item["path"]].encode())
            self.assertEqual(self.git("rev-parse", ":" + item["path"], cwd=clone).decode().strip(), item["after"])

    def test_creation_only_supports_empty_and_unicode_files_and_rejects_stale_approval(self):
        new_path = "new directory/café.txt"
        spec = dict(self.job, new_paths=[new_path])
        del spec["write_paths"]
        plan = planner.make_plan(self.project, self.ticket["id"], dict(jobs=[spec]))
        job = plan["jobs"][0]
        self.assertEqual(job["write_paths"], [])
        approved = edits.scope(self.project, plan["commit"], job)
        raw, changes = edits.build(self.project, approved, self.proposal((new_path, "")))
        patch = self.area / "empty-new.patch"
        patch.write_bytes(raw)
        self.git("apply", "--check", "--cached", str(patch))
        self.git("apply", "--cached", str(patch))
        self.assertEqual(self.git("show", ":" + new_path), b"")
        self.assertEqual(changes[0]["after"], self.git("rev-parse", ":" + new_path).decode().strip())
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        self.git("commit", "-qm", "The intended destination has now been committed")
        with self.assertRaises(Conflict):
            journal.save_approval(self.project, plan, run)
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            scheduler.execute(self.project, run)
        with self.assertRaisesRegex(ValueError, "collides"):
            planner.make_plan(self.project, self.ticket["id"], dict(jobs=[spec]))

    def test_proposal_rejects_ambiguous_and_non_text_formats(self):
        plan = self.plan()
        approved = edits.scope(self.project, plan["commit"], plan["jobs"][0])
        valid = self.proposal((self.path, self.after.decode()))
        for body in (b'{"changes":[],"changes":[]}', b"```" + valid + b"```", b"[1]",
                     self.proposal((self.path, "x"), (self.path, "y")),
                     self.proposal((self.path, "a\0b")), self.proposal((self.path, "\ud800")),
                     self.proposal((self.path, "a" * (64 * 1024 + 1))),
                     self.proposal((self.path, self.before.decode()))):
            with self.subTest(prefix=body[:55]), self.assertRaises(ValueError):
                edits.build(self.project, approved, body)

    def test_patch_keeps_mode_and_handles_empty_files(self):
        self.git("update-index", "--chmod=+x", self.path)
        self.git("commit", "-qm", "Executable fixture")
        plan = self.plan(write_paths=[self.path, "src/empty.txt"])
        approved = edits.scope(self.project, plan["commit"], plan["jobs"][0])
        body = self.proposal(("src/empty.txt", "Start"), (self.path, ""))
        raw, changes = edits.build(self.project, approved, body)
        self.assertEqual(changes[0]["mode"], "100755")
        patch = self.area / "empty.patch"
        patch.write_bytes(raw)
        self.git("apply", "--check", "--cached", str(patch))
        self.git("apply", "--cached", str(patch))
        self.assertEqual(self.git("show", ":src/empty.txt"), b"Start")
        self.assertEqual(self.git("show", ":" + self.path), b"")
        self.assertTrue(self.git("ls-files", "--stage", self.path).startswith(b"100755 "))

    def test_review_verifies_auxiliary_edit_and_its_handoff_to_a_committed_observation(self):
        (self.project / "members.csv").write_bytes(b"member\nm01\n")
        self.git("add", "members.csv")
        self.git("commit", "-qm", "Committed member record")
        commit = self.git("rev-parse", "HEAD").decode().strip()
        self.ticket["criteria"] = "The committed member record contains m01."
        self.ticket["team"]["nodes"][2]["tools"] = [SCOPE]
        self.ticket["team"]["nodes"][3]["tools"] = [CSV_ROWS]
        ticket = perform(self.project, "update", self.ticket)
        author = dict(id="check-scope", kind="tool", seat="worker-3", tool=SCOPE,
                      instruction="Verify committed source scope.",
                      input=dict(base=commit, head=commit, allowed=[self.path]))
        observer = dict(id="observe-members", kind="tool", seat="reviewer-4", tool=CSV_ROWS,
                        instruction="Verify the committed member record.", needs=[self.job["id"]],
                        input=dict(commit=commit, path="members.csv", column="member", expected=["m01"]))
        checkpoint = dict(authors=[author["id"]], reviewer=observer["seat"], candidates=["members.csv"],
                          criteria=[dict(id="record", requested=ticket["criteria"], evidence=[observer["id"]])])
        edit = dict(self.job, new_paths=["src/export_rows.py"])
        plan = planner.make_plan(self.project, ticket["id"], dict(jobs=[author, edit, observer], review=checkpoint))
        body = self.proposal((self.path, self.after.decode()), ("src/export_rows.py", "def export_rows(rows): return list(rows)\n"))
        status, attempt, root = self.run_proposal(plan, body)
        self.assertEqual(status["state"], "completed")
        run = status["id"]
        patch = attempt["result"]["patch"]
        self.assertTrue(any(change["path"] == "src/export_rows.py" and change["before"] is None
                            for change in patch["changes"]))
        handoff, = [event for event in status["events"] if event["kind"] == "dependency-handoff"]
        self.assertEqual(handoff["details"]["inputs"], [dict(job=self.job["id"], attempt=attempt["id"], patch=patch["id"])])
        report = run_request(self.project, "review", {"id": run})
        self.assertEqual(report["handoff"]["issues"], [])
        self.assertEqual(report["handoff"]["criteria"][0]["state"], "passed")
        info = report["handoff"]["jobs"][self.job["id"]]
        self.assertFalse(info["author"])
        self.assertEqual(info["observation"]["patch"]["id"], patch["id"])
        args = dict(id=run, handoff=report["handoff_id"], verdict="approved", by="Reviewer",
                    note="Verified the committed member record.")
        verdict = run_request(self.project, "verdict", args)
        self.assertEqual(verdict["verdict"]["verdict"], "approved")
        self.assertEqual([candidate["path"] for candidate in verdict["handoff"]["candidates"]], ["members.csv"])
        self.assertEqual((self.project / self.path).read_bytes(), self.before)
        self.assertFalse((self.project / "src/export_rows.py").exists())
        original = review.inspect(self.project, run)

        path = root / edits.PATCH
        path.write_bytes(path.read_bytes().replace(b"Limit=all", b"Limit=999"))
        report = run_request(self.project, "review", {"id": run})
        self.assertIsNone(report["verdict"])
        self.assertIsNone(report["handoff"]["jobs"][self.job["id"]]["observation"])
        self.assertEqual(report["handoff"]["criteria"][0]["state"], "unverified")
        self.assertIn("edit-export: missing or invalid patch receipt or approved inputs", report["handoff"]["issues"])
        self.assertIn("observe-members: missing, stale or duplicate prerequisite handoff", report["handoff"]["issues"])
        with self.assertRaisesRegex(ValueError, "invalid or stale"):
            review.inspect(self.project, run, received=original)


if __name__ == "__main__":
    unittest.main()
