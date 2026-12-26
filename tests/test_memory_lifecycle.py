"""Scoped memory retirement and current authorized repository evidence."""
import json
from types import SimpleNamespace
from unittest import TestCase, mock

from run_engine import adapters, candidate_lifecycle, foundation, memory, planner, process, repository_map, review, scheduler
from tests.codex_fixture import mock_invocation
from team_builder import runs
from team_builder.store import perform
from tests import test_collective_completion, test_foundation


class MemoryLifecycleTests(TestCase):
    Fixture = test_foundation.FoundationTests
    setUp = Fixture.setUp
    prepare = Fixture.prepare
    git = Fixture.git
    new_project = Fixture.new_project
    assignment = Fixture.assignment
    approve = Fixture.approve
    plan = Fixture.plan
    child = Fixture.child
    run_cli = Fixture.run_cli

    def approved(self):
        ticket = self.assignment(profile="Delivery")
        jobs = [dict(id=key, kind="harness", seat=seat, instruction="Find the approved symbol", paths=["source.txt"])
                for key, seat in (("reader", "worker-2"), ("other", "worker-3"))]
        return self.approve(self.plan(ticket, jobs))

    def test_repeated_source_text_preserves_each_authorized_origin(self):
        (self.project / "copy.txt").write_bytes((self.project / "source.txt").read_bytes())
        self.git(self.project, "add", "copy.txt")
        self.git(self.project, "commit", "-qm", "Repeated input")
        ticket = self.assignment(profile="Delivery")
        job = dict(id="reader", kind="harness", seat="worker-2", instruction="Check both files",
                   paths=["source.txt", "copy.txt"])
        run = self.approve(self.plan(ticket, [job]))
        view = memory.inspect(self.project, run, "reader")
        refs = [dict(artifact=item["id"], line=1) for item in view["view"]["archive"]]
        saved = memory.save(self.project, run, "reader", approval=view["id"],
                            claims=[dict(kind="finding", evidence=refs, opposes=[])])
        result = memory.load(self.project, run, "reader", saved["id"])
        self.assertEqual(result["repeated_text"], [[ref["artifact"] for ref in refs]])
        links = result["relationships"][saved["claims"][0]["id"]]
        self.assertCountEqual(links["files"], ["source.txt", "copy.txt"])

    def test_alternatives_and_unresolved_claims_require_current_evidence(self):
        from tool_catalog.checks import digest
        run = self.approved()
        view = memory.inspect(self.project, run, "reader")
        ref = dict(artifact=view["view"]["archive"][0]["id"], line=1)
        question = dict(kind="unresolved", evidence=[ref], opposes=[])
        alternative = dict(question, kind="alternative", alternative_to=digest(question))
        def save(claims):
            return memory.save(self.project, run, "reader", approval=view["id"], claims=claims)
        for invalid in (dict(alternative, alternative_to="0" * 64), dict(question, confidence=1),
                        dict(alternative, evidence=[]), dict(question, alternative_to=digest(question))):
            with self.assertRaises(ValueError):
                save([question, invalid])
        saved = save([question, alternative])
        self.assertEqual(memory.catalog(self.project, run, "reader")["records"][0]["status"], "current")
        matches = memory.search(self.project, run, "reader", saved["id"], "approved")["matches"]
        self.assertEqual(matches[0]["alternatives"], [digest(alternative)])
        self.assertEqual(matches[1]["alternative_to"], digest(question))
        self.assertEqual(matches[0]["opposed_by"], [])
        with self.assertRaises(ValueError):
            memory.load(self.project, run, "other", saved["id"])
        with mock.patch.object(memory, "MAX_RECORD_BYTES", 1), self.assertRaisesRegex(ValueError, "Too many"):
            save([question])

    def test_redaction_purges_derived_views_and_prevents_stale_saves(self):
        run = self.approved()
        view = memory.inspect(self.project, run, "reader")
        artifact = view["view"]["archive"][0]["id"]
        approval = view["id"]
        def save(kind):
            claim = dict(kind=kind, evidence=[dict(artifact=artifact, line=1)], opposes=[])
            return memory.save(self.project, run, "reader", approval=approval, claims=[claim])
        saved = save("finding")
        save("hypothesis")
        for job, key in (("other", artifact), ("reader", "0" * 64)):
            with self.assertRaises(ValueError):
                memory.redact(self.project, run, job, approval=approval, artifact=key)
        result = runs.perform(self.project, "memory-redact", dict(
            id=run, job="reader", approval=approval, artifact=artifact))
        self.assertEqual(result["removed_views"], 2)
        self.assertEqual(memory.catalog(self.project, run, "reader")["records"], [])
        with self.assertRaises(ValueError):
            memory.load(self.project, run, "reader", saved["id"])
        with self.assertRaises(ValueError):
            memory.inspect(self.project, run, "reader", checkpoint=view["manifest"]["checkpoint"])
        with mock.patch.object(memory, "inspect", return_value=view), self.assertRaises(ValueError):
            save("finding")
        fresh = self.run_cli(run, "--memory", "reader", "--query", "approved")
        self.assertNotIn("approved source", json.dumps(fresh))
        self.assertEqual(fresh["view"]["archive"], [])
        self.assertEqual(fresh["view"]["retrieval_coverage"]["status"], "partial")
        self.assertEqual(foundation.scoped(self.project, run, "reader")["repository"]["files"], [])
        other = memory.inspect(self.project, run, "other")
        self.assertIn("approved source", other["view"]["archive"][0]["text"])
        self.assertEqual(self.run_cli(run, "--memory", "other", "--redact-memory", other["id"], artifact)
                         ["canonical_evidence"], "retained")
        self.assertEqual((self.project / "source.txt").read_text(), "approved source")

    def test_cited_handoff_search_withholds_other_lines_and_rechecks_visibility(self):
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"]:
            if seat["id"] in ("worker-2", "worker-3"):
                seat["settings"] = dict(harness="codex")
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id="writer", seat="worker-2", kind="harness", instruction="Write evidence", paths=["source.txt"]),
                dict(id="reader", seat="worker-3", kind="harness", instruction="Use evidence", paths=["source.txt"],
                     needs=["writer"], disclose=["writer"])]
        run = self.approve(self.plan(ticket, jobs))

        def adapter(seat, **kwargs):
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile="fixture", capture_stdout=False, source_blind=False)

        def execute(invocation, *, output, started, **kwargs):
            self.assertTrue(started())
            output.write_bytes(b"Selected complementary evidence\nUncited complementary detail\n")
            return "passed", None

        ready = {job["id"]: {"ready": True} for job in jobs}
        with mock.patch.object(planner, "readiness", return_value=ready), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter)), \
                mock.patch.object(process, "execute", side_effect=execute):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        view = memory.inspect(self.project, run, "reader")
        handoff = next(item for item in view["view"]["archive"] if item["kind"] == "retained-handoff")
        claim = dict(kind="finding", evidence=[dict(artifact=handoff["id"], line=1)], opposes=[])
        saved = memory.save(self.project, run, "reader", approval=view["id"], claims=[claim])
        args = dict(id=run, job="reader", view_id=saved["id"], query="complementary")
        result = runs.perform(self.project, "memory-search", args)
        self.assertEqual(result, self.run_cli(run, "--memory", "reader", "--search-memory", saved["id"],
                                              "--query", "complementary"))
        self.assertEqual(result["matches"][0]["holder"], "worker-2")
        self.assertNotIn("Uncited", json.dumps(result))
        self.assertEqual(memory.search(self.project, run, "reader", saved["id"], "Uncited")["status"],
                         "no-match-in-cited-lines")
        with self.assertRaises(ValueError):
            runs.perform(self.project, "memory-search", dict(args, job="writer"))
        memory.redact(self.project, run, "reader", approval=view["id"], artifact=handoff["id"])
        with self.assertRaises(ValueError):
            runs.perform(self.project, "memory-search", args)
        after = memory.inspect(self.project, run, "reader", query="complementary")
        self.assertEqual(after["view"]["handoffs"][0]["status"], "withheld-by-operator")
        self.assertNotIn("complementary", json.dumps(after))

    def test_reuse_only_after_current_authorization_and_blob_validation(self):
        run = self.approved()
        with mock.patch.object(foundation, "symbols", wraps=foundation.symbols) as parser:
            first = foundation.scoped(self.project, run, "reader")
            first["source"][0]["symbols"]["items"].append("poison")
            fresh = foundation.scoped(self.project, run, "reader", query="source")
            self.assertNotIn("poison", json.dumps(fresh))
            self.assertEqual(parser.call_count, 1)
            other = foundation.scoped(self.project, run, "other")
            self.assertNotEqual(other["repository"]["analyzer_key"], fresh["repository"]["analyzer_key"])
            self.assertEqual(parser.call_count, 2)
            (self.project / "source.txt").write_text("unapproved working tree", encoding="utf-8")
            self.assertEqual(foundation.scoped(self.project, run, "reader", query="unapproved")["matches_returned"], 0)
            self.git(self.project, "add", "source.txt")
            self.git(self.project, "commit", "-qm", "Change source")
            with self.assertRaisesRegex(ValueError, "HEAD changed"):
                foundation.scoped(self.project, run, "reader")

    def test_targeted_cross_module_evidence_is_static_and_partial(self):
        contents = {"pkg/interface.py": "class Port(Protocol):\n def send(self): pass\n",
                    "pkg/sender.py": "from . import interface\nfrom elsewhere import data\ngetattr(data, 'send')()\n",
                    "broken.py": "def broken(:", "unsafe.py": "# <thinking>\ndef hidden(): pass\n# </thinking>"}
        files = [dict(path=path, blob="a"*40, symbols=foundation.symbols(path, text))
                 for path, text in contents.items()]
        result = repository_map.build(files, "b"*40, query="Port")
        self.assertEqual(result["lookup"]["symbols"][0]["interface_hint"], "Protocol")
        self.assertEqual(result["lookup"]["imports"][0]["target"], "pkg/interface.py")
        self.assertEqual(result["edges"][1]["kind"], "unresolved-static-import")
        self.assertTrue(any(call["callee"] is None for call in result["calls"]))
        self.assertEqual(result["incomplete_call_files"], ["broken.py", "unsafe.py"])
        self.assertNotIn("hidden", json.dumps(files))


class ReviewedMapTests(TestCase):
    Fixture = test_collective_completion.CandidateLifecycleTests
    setUp = Fixture.setUp
    git = Fixture.git
    candidate = Fixture.candidate
    child = test_foundation.FoundationTests.child
    run_cli = test_foundation.FoundationTests.run_cli

    def test_requires_active_approved_candidate_and_only_edit_paths(self):
        (self.project / "merge-check.py").write_text(
            "from pathlib import Path\nassert 'export=33' in Path('table.txt').read_text()\nprint('ok')\n",
            encoding="utf-8")
        self.git("add", "merge-check.py")
        self.git("commit", "-qm", "Pin independent check")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        run, _ = self.candidate("table.txt", "page=25\nexport=33\n")
        pin = candidate_lifecycle.preview(self.project, run, "capture")["id"]
        candidate_lifecycle.save(self.project, run, "capture", approval=pin)
        args = dict(id=run, job="edit", candidate_checkpoint=pin, query="export")
        with self.assertRaisesRegex(ValueError, "human-approved"):
            runs.perform(self.project, "context-map", args)
        handoff = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator",
                      note="Review exact edit")
        view = runs.perform(self.project, "context-map", args)
        self.account = self.area / "account"
        self.assertEqual(view, self.run_cli(run, "--context-map", "edit", "--map-candidate", pin,
                                            "--query", "export"))
        self.assertEqual([item["path"] for item in view["source"]], ["table.txt"])
        self.assertEqual(view["source"][0]["matches"][0]["text"], "export=33")
        self.assertNotIn("FIXTURE_SOURCE_CANARY", json.dumps(view))
        citation = view["source"][0]["matches"][0]["citation"]
        self.assertEqual(citation["candidate"], view["candidate"])
        self.assertEqual(citation["source_revision"], self.base)
        self.assertEqual(citation["checkpoint"], pin)
        self.assertEqual(citation["redacted_view_line"], 2)
        repeated = runs.perform(self.project, "context-map", dict(args, query="33"))
        self.assertEqual(citation, repeated["source"][0]["matches"][0]["citation"])
        with self.assertRaises(ValueError):
            runs.perform(self.project, "context-map", dict(args, job="check"))
        prune = candidate_lifecycle.preview(self.project, run, "prune", parent=pin)
        candidate_lifecycle.save(self.project, run, "prune", parent=pin, approval=prune["id"])
        with self.assertRaisesRegex(ValueError, "active candidate"):
            runs.perform(self.project, "context-map", args)
