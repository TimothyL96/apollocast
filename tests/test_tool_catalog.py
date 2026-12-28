import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import queue
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tool_catalog.mcp import Session

CLI = ROOT / "orchestrate.py"
SCOPE = "change-scope@1.0.0"
JOIN = "evidence-join@1.0.0"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cli("prepare", "--select", "workspace", "--apply", json_output=False)

    def cli(self, *args, data=None, code=0, json_output=True):
        p = subprocess.run([sys.executable, "-I", str(CLI), *args], cwd=self.root,
                           input=json.dumps(data) if data is not None else None,
                           capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout[:500])
        if code == 1:
            return p.stderr
        return json.loads(p.stdout) if json_output else p.stdout

    def tool(self, *args, **kwargs):
        return self.cli("tool", *args, **kwargs)

    def commit_pair(self):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                            *args], cwd=self.root, env=env, text=True).strip()
        git("init", "--quiet", "--template=")
        (self.root / "src").mkdir()
        source = self.root / "src" / "old file"
        source.write_text("example")
        git("add", "src")
        git("commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        source.rename(self.root / "outside")
        git("add", "--", "src", "outside")
        git("commit", "-qm", "rename")
        return {"base": base, "head": git("rev-parse", "HEAD"), "allowed": ["src/"]}

    def test_preparation_reuse_failed_fixtures_and_exact_digest_approval(self):
        db = self.root / ".orchestrate" / "builder.sqlite3"
        for ref in (SCOPE, JOIN):
            self.assertTrue(self.tool("test", ref)["passed"])
        self.assertEqual(self.tool("propose", "--instruction", "check changed files")["tool"]["ref"], SCOPE)
        instruction = ("--instruction", "List removed  CLI options", "--version", "2.0.0")
        draft = self.tool("propose", *instruction)
        self.assertFalse(db.exists())
        ref = draft["tool"]["ref"]
        self.tool("approve", draft["digest"], code=1)
        self.assertNotIn(ref, [t["ref"] for t in self.tool("list")])
        cases = draft["tool"]["fixtures"]
        cases[1]["expected"]["outputs"]["removed"] = []
        broken = self.tool("prepare", *instruction, "--fixtures", "-", data=cases)
        self.assertFalse(broken["verification"]["passed"])
        self.tool("approve", broken["digest"], code=1)
        ready = self.tool("prepare", *instruction)
        self.assertEqual(ready["digest"], draft["digest"])
        self.assertTrue(self.tool("candidate", ready["digest"])["verification"]["passed"])
        self.tool("run", ref, "--input", "-", data={"before":[], "after":[]}, code=1)
        for _ in range(2):
            self.assertEqual(self.tool("approve", ready["digest"])["registered"], ref)
        self.assertEqual(self.tool("propose", "--instruction", ref)["status"], "existing")
        normalized = self.tool("propose", "--instruction", "List removed CLI options", "--version", "2.0.0")
        self.assertEqual(normalized["status"], "existing")
        self.assertEqual(normalized["tool"]["ref"], ref)
        failed = self.tool("run", ref, "--input", "-", data={"before":["--quiet"], "after":[]}, code=2)
        self.assertEqual(failed["outputs"], {"removed":["--quiet"]})
        self.assertTrue(self.tool("test", ref)["passed"])
        self.tool("prepare", "--instruction", "Consider usability", code=1)

    def test_real_scope_and_join_reject_missing_duplicate_stale_and_failed_receipts(self):
        args = self.commit_pair()
        first = self.tool("run", SCOPE, "--input", "-", data=args, code=2)
        self.assertEqual(first["outputs"], {"changed":["outside", "src/old file"], "outside":["outside"]})
        args["allowed"].append("outside")
        passed = self.tool("run", SCOPE, "--input", "-", data=args)
        self.assertEqual(self.tool("run", SCOPE, "--input", "-", data=args), passed)
        self.assertEqual(self.tool("receipt", passed["id"])["disposition"], "pass")
        expect = {k:passed[k] for k in ("seat", "tool", "attempt", "revision", "input_sha256")}
        def join(received, expected=expect, code=2):
            return self.tool("run", JOIN, "--input", "-", data=dict(expected=[expected], received=received), code=code)
        self.assertEqual(join([passed["id"]], code=0)["outputs"]["issues"], [])
        for ids, reason in (([], "missing"), ([passed["id"]]*2, "duplicate"), ([first["id"]], "failed"),
                            (["0"*64], "unknown")):
            self.assertIn(reason, " ".join(join(ids)["outputs"]["issues"]))
        self.assertIn("stale", " ".join(join([passed["id"]], dict(expect, attempt="old"))["outputs"]["issues"]))
        big = join(["0"*64]*4096)
        self.assertEqual(len(big["outputs"]["issues"]), 4097)
        self.tool("run", SCOPE, "--input", "-", data=dict(args, head="HEAD"), code=1)
        self.tool("run", SCOPE, "--input", "-", data=dict(args, allowed=["../"]), code=1)

        changed = dict(passed, outputs={"changed": [], "outside": []})
        del changed["id"]
        with closing(sqlite3.connect(str(self.root / ".orchestrate" / "builder.sqlite3"))) as db, db:
            db.execute("UPDATE tool_receipts SET document=? WHERE key=?", (json.dumps(changed), passed["id"]))
        self.assertIn("digest", self.tool("receipt", passed["id"], code=1))
        self.assertIn("digest", join([passed["id"]], code=1))

    def test_stdio_client_lists_only_seat_grants_and_shares_the_cli_receipt(self):
        args = self.commit_pair()
        args["allowed"].append("outside")
        assignment = self.cli("assignment", "create", "--title", "Check changed files", "--profile", "Delivery")
        worker = assignment["team"]["nodes"][1]
        worker["tools"] = [SCOPE]
        assignment = self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        session = dict(assignment=assignment["id"], plan_revision=assignment["revision"], seat=worker["id"],
                       attempt="first", revision=args["head"], grants={SCOPE:{"allowed":args["allowed"], "base":args["base"]}})
        ctx = self.root / "session.json"
        ctx.write_text(json.dumps(session))
        self.tool("run", SCOPE, "--input", "-", "--session", "", data=args, code=1)
        manual = self.tool("run", SCOPE, "--input", "-", "--session", str(ctx), data=args)
        self.assertEqual(manual["input_sha256"], self.tool("digest", "--input", "-", data=args)["input_sha256"])
        server = subprocess.Popen([sys.executable, "-I", str(CLI), "tool", "mcp", "--session", str(ctx)],
                                  cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.close_server, server)
        replies = queue.Queue()
        def read_replies():
            for line in server.stdout:
                replies.put(line)
            replies.put("")
        threading.Thread(target=read_replies, daemon=True).start()
        request_id = 0
        def send(method, params=None, notification=False):
            nonlocal request_id
            request_id += 1
            request = dict(jsonrpc="2.0", method=method, params=params or {})
            if not notification:
                request["id"] = request_id
            server.stdin.write(json.dumps(request) + "\n")
            server.stdin.flush()
            if not notification:
                line = replies.get(timeout=10)
                self.assertTrue(line, "MCP session exited")
                reply = json.loads(line)
                self.assertEqual(reply["id"], request_id)
                return reply
        self.assertIn("error", send("tools/list"))
        self.assertEqual(send("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                         clientInfo=dict(name="test-client", version="1")))["result"]["protocolVersion"], "2025-11-25")
        send("notifications/initialized", notification=True)
        visible = send("tools/list")["result"]["tools"]
        self.assertEqual([t["title"] for t in visible], [SCOPE])
        name = visible[0]["name"]
        good = send("tools/call", dict(name=name, arguments=args))["result"]
        self.assertFalse(good["isError"])
        self.assertEqual(good["structuredContent"], manual)
        denied = send("tools/call", dict(name=name, arguments=dict(args, allowed=["outside"])))
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("error", send("tools/call", dict(name="evidence-join__1_0_0", arguments={})))
        self.assertIn("error", send("approve"))
        self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        self.assertIn("stale", send("tools/list")["error"]["message"])
        self.assertIn("error", send("tools/call", dict(name=name, arguments=args)))

    def test_context_excludes_granted_seat_sessions_and_preserves_local_checks(self):
        args = self.commit_pair()
        args["allowed"].append("outside")
        assignment = self.cli("assignment", "create", "--title", "Check changed files", "--profile", "Delivery")
        _, worker, _, reviewer = assignment["team"]["nodes"]
        for seat, mode in ((worker, "standard"), (reviewer, "source-blind-acceptance")):
            seat.update(tools=[SCOPE], context=dict(version=1, mode=mode, inputs=[]))
        assignment = self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        for seat in (worker, reviewer):
            with self.subTest(seat=seat["id"]):
                grant = {SCOPE: {"allowed": args["allowed"], "base": args["base"]}}
                session = dict(assignment=assignment["id"], plan_revision=assignment["revision"], seat=seat["id"],
                               attempt="restricted", revision=args["head"], grants=grant)
                path = self.root / "session.json"
                path.write_text(json.dumps(session), encoding="utf-8")
                self.assertIn("context excludes tool sessions",
                              self.tool("run", SCOPE, "--input", "-", "--session", str(path), data=args, code=1))
                with self.assertRaisesRegex(ValueError, "context excludes tool sessions"):
                    Session(self.root, session)
                self.assertEqual(Session(self.root, dict(session, grants={})).tools(), {})
        self.assertEqual(self.tool("run", SCOPE, "--input", "-", data=args)["seat"], "local")

    def test_tool_session_uses_effective_context_overrides(self):
        args = self.commit_pair()
        assignment = self.cli("assignment", "create", "--title", "Check changed files", "--profile", "Delivery")
        worker = assignment["team"]["nodes"][1]
        worker.update(tools=[SCOPE], context_override=dict(mode="replace", inputs=[]))
        assignment = self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        grant = {SCOPE: {"allowed": args["allowed"], "base": args["base"]}}
        session = dict(assignment=assignment["id"], plan_revision=assignment["revision"], seat=worker["id"],
                       attempt="restricted", revision=args["head"], grants=grant)
        with self.assertRaisesRegex(ValueError, "context excludes tool sessions"):
            Session(self.root, session)
        self.assertEqual(Session(self.root, dict(session, grants={})).tools(), {})

        worker = assignment["team"]["nodes"][1]
        worker.update(context=dict(version=1, mode="standard", inputs=[]),
                      context_override=dict(mode="add", inputs=["native_tool"]))
        assignment = self.cli("assignment", "update", assignment["id"], "--file", "-", data=assignment)
        allowed = Session(self.root, dict(session, plan_revision=assignment["revision"]))
        self.assertEqual([tool["ref"] for tool in allowed.tools().values()], [SCOPE])

    @staticmethod
    def close_server(server):
        server.stdin.close()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
        server.stdout.close()
        server.stderr.close()
