"""Replay targeted prompts and operator citations without widening disclosure."""
import json
import re
from types import SimpleNamespace
from unittest import TestCase, mock

from run_engine import review, adapters, foundation, journal, memory, planner, process, repository_map, scheduler
from tests.codex_fixture import mock_invocation
from team_builder import runs
from team_builder.store import perform
from tests import test_foundation
from tool_catalog.checks import digest


class ScopedClaimTests(TestCase):
    for name in ("setUp", "prepare", "git", "new_project", "assignment", "approve", "plan", "scope_job"):
        locals()[name] = getattr(test_foundation.FoundationTests, name)
    del name

    def targeted(self, *, shared=False, fact="west", preserve=False, reviewed=False):
        if not (self.project / "scope.py").exists():
            (self.project / "scope.py").write_text("def undisclosed_symbol(): pass\n# NEEDLE north\n# NEEDLE " +
                                                   "a" * 620 + "\n# NEEDLE east\n# NEEDLE south\n# NEEDLE omitted\n")
            self.git(self.project, "add", "scope.py")
            self.git(self.project, "commit", "-qm", "Targeted evidence")
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"]:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        if reviewed:
            ticket["team"]["nodes"][0]["custom_role"] = dict(
                label="Memory", behaviors=["report"], binding="preserve-context", max_jobs=1)
            ticket["team"]["architecture"] = dict(version=1, groups=[], edges=[
                dict(id="public-context", source="worker-3", target="coordinator-1", kind="share", pass_on="targeted")])
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id=key, kind="harness", seat=seat, instruction=key, paths=["scope.py"])
                for key, seat in (("private", "worker-2"), ("public", "worker-3"), ("reader", "coordinator-1"))]
        jobs[-1].update(needs=["private", "public"], disclose=["public"], retrieval_query="NEEDLE")
        if shared:
            jobs[-1].pop("retrieval_query")
            jobs[-1]["disclose"] = ["private", "public"]
        spec = dict(jobs=jobs)
        if reviewed:
            spec["review"] = dict(authors=["private", "public", "reader"], criteria=[
                dict(id="summary", requested="Check preserved summary", evidence=["reader"])])
            spec["preservation"] = dict(jobs=["public", "reader"], max_captures=2, fallback="settlement")
            spec["work_contract"] = dict(max_activations=3, max_attempts_per_job=1)
        if preserve:
            spec["preservation"] = dict(jobs=["public"], max_captures=1, fallback="settlement")
        plan = planner.make_plan(self.project, ticket["id"], spec, allow_unready=True)
        run = self.approve(plan)
        waiting = memory.inspect(self.project, run, "reader")
        if not shared:
            self.assertEqual(waiting["view"]["targeted_selection"]["phase"], "waiting-for-inputs")
            self.assertFalse(waiting["view"]["archive"])
        prompts = {}

        def adapter(seat, *, prompt, **kwargs):
            prompts[seat["id"]] = prompt
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile="fixture", capture_stdout=False, seat=seat["id"])

        def execute(invocation, *, output, started, **kwargs):
            self.assertTrue(started())
            text = {"worker-2": "NEEDLE private_fact", "worker-3": "uncited_fact\nNEEDLE " + fact,
                    "coordinator-1": "Ordinary reader"}
            if not shared and invocation.seat == "coordinator-1":
                # Only facts delivered to the reader can contribute to its answer.
                facts = sorted(set(re.findall(r"NEEDLE (north|west|private_fact|omitted)", prompts[invocation.seat])))
                text[invocation.seat] = " + ".join(facts) or "insufficient"
            if shared:
                text["worker-2"] = "x" * (scheduler.PROMPT_RECEIPTS_LIMIT - 7)
                text["worker-3"] = "visible\nundelivered_fact"
            output.write_bytes(text[invocation.seat].encode("utf-8"))
            return "passed", None

        ready = {job["id"]: {"ready": True} for job in jobs}
        with mock.patch.object(planner, "readiness", return_value=ready), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter)), \
                mock.patch.object(process, "execute", side_effect=execute):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        return run, prompts["coordinator-1"]

    def test_identical_seat_names_cannot_transfer_references_across_assignments(self):
        first, _ = self.targeted()
        a = memory.inspect(self.project, first, "reader")
        citation = dict(artifact=a["view"]["archive"][-1]["id"], line=2)
        claim = dict(kind="finding", evidence=[citation], opposes=[])
        saved = memory.save(self.project, first, "reader", approval=a["id"], claims=[claim])
        second, prompt = self.targeted(fact="other_assignment")
        self.assertIn("NEEDLE other_assignment", prompt)
        self.assertNotIn("NEEDLE west", prompt)
        b = memory.inspect(self.project, second, "reader")
        self.assertEqual(a["view"]["manifest"]["source_revision"], b["view"]["manifest"]["source_revision"])
        self.assertEqual(memory.load(self.project, first, "reader", saved["id"])["claims"][0]["evidence"], [citation])
        self.assertNotIn("NEEDLE west", json.dumps(b))
        with self.assertRaises(ValueError):
            memory.save(self.project, second, "reader", approval=b["id"], claims=[claim])
        with self.assertRaises(ValueError):
            runs.perform(self.project, "memory-load", dict(id=second, job="reader", view_id=saved["id"]))

    def test_ordinary_lookup_preserves_shared_dispatch_budget_after_withholding(self):
        run, prompt = self.targeted(shared=True)
        self.assertIn("visible", prompt)
        self.assertNotIn("undelivered_fact", prompt)
        args = dict(id=run, job="reader", query="undelivered")
        for action in ("context-map", "memory"):
            self.assertNotIn("undelivered_fact", json.dumps(runs.perform(self.project, action, args)))
        view = memory.inspect(self.project, run, "reader")
        first, second = view["view"]["archive"][-2:]
        self.assertEqual(second["text"], "visible")
        self.assertTrue(second["truncated"])
        memory.redact(self.project, run, "reader", approval=view["id"], artifact=first["id"])
        fresh = memory.inspect(self.project, run, "reader")
        self.assertEqual(fresh["view"]["archive"][-1]["text"], "visible")
        self.assertNotIn("undelivered_fact", json.dumps(fresh))

    def test_planted_facts_reach_the_reader_but_never_the_metadata_channels(self):
        from tests import test_delegation_mcp as mcp
        run, _ = self.targeted()
        with journal.connection(journal.location(self.project)) as db:
            row = db.execute("SELECT id,result FROM attempts WHERE run=? AND job='reader'", (run,)).fetchone()
            result = json.loads(row["result"])
            answer = review.candidate_report_bytes(self.project, run, row["id"], result["candidate"])
            self.assertEqual(answer, b"north + west")
            for event in journal.matching_events(db, run):
                self.assertNotIn("private_fact", json.dumps(event))
        for action in ("status", "trace", "trace-otlp", "foundation", "collective"):
            summary = runs.perform(self.project, action, dict(id=run))
            for fact in ("private_fact", "NEEDLE west", "uncited_fact"):
                self.assertNotIn(fact, json.dumps(summary), action)
        # A live local delegation grant for another assignment cannot request
        # the reader's results, or invoke operator-only lookup functions.
        ticket, _ = mcp.DelegationTests.saved(self)
        grant = mcp.DelegationTests.grant(self, ticket)
        session = mcp.DelegationTests.connect(self, grant)
        for name, args in (("apollo_get_result", dict(proposal=run)),
                           ("apollo_get_evidence", dict(query=run)),
                           ("memory", dict(id=run, job="reader"))):
            result = mcp.call(session, name, **args)
            self.assertTrue(result.get("isError") or "error" in result, result)
            self.assertNotIn("private_fact", json.dumps(result))

    def test_targeted_map_archive_and_search_preserve_recipient_scope(self):
        run, prompt = self.targeted()
        args = dict(id=run, job="reader", query="uncited_fact")
        view = runs.perform(self.project, "memory", args)
        mapped = runs.perform(self.project, "context-map", args)
        self.assertEqual(mapped["targeted_selection"]["phase"], "dispatch-recorded")
        self.assertEqual(mapped["matches_returned"], 0)
        self.assertEqual(mapped["evidence_lookup"]["status"], "insufficient-coverage")
        self.assertEqual(mapped["evidence_lookup"]["order_only"], 1)
        retained = runs.perform(self.project, "context-map", dict(args, query="west"))["evidence_lookup"]
        self.assertEqual(retained["holders"], [dict(job="public", holder="worker-3", lines=[2])])
        self.assertEqual(retained["factual_sufficiency"], "unknown")
        self.assertNotIn("private", json.dumps(retained))
        for text in (prompt, json.dumps(view), json.dumps(mapped)):
            for hidden in ("private_fact", "uncited_fact", "undisclosed_symbol", "NEEDLE omitted"):
                self.assertNotIn(hidden, text)
        for text in (prompt, json.dumps(view)):
            self.assertIn("NEEDLE west", text)
            self.assertIn("NEEDLE north", text)
        source, report = view["view"]["archive"]
        finding = dict(kind="finding", evidence=[dict(artifact=source["id"], line=2)], opposes=[])
        opposing = dict(kind="counterexample", evidence=[dict(artifact=report["id"], line=2)], opposes=[digest(finding)])
        for line in (1, 3, 6):
            with self.assertRaisesRegex(ValueError, "missing"):
                memory.save(self.project, run, "reader", approval=view["id"],
                            claims=[dict(finding, evidence=[dict(artifact=source["id"], line=line)])])
        saved = memory.save(self.project, run, "reader", approval=view["id"], claims=[finding, opposing])
        args.update(view_id=saved["id"], query="north")
        self.assertNotIn("NEEDLE west", json.dumps(runs.perform(self.project, "memory-search", args)))
        related = runs.perform(self.project, "memory-search", dict(args, include_related=True))
        self.assertEqual(related["related"][0]["text"], "NEEDLE west")
        self.assertEqual(related["related"][0]["holder"], "worker-3")
        self.assertEqual(related["coverage"]["excluded_order_only"], 1)
        self.assertEqual(related["coverage"]["native_utilization"], "unknown")
        self.assertNotIn("uncited_fact", json.dumps(related))
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(e for e in journal.matching_events(db, run, kind="attempt-dispatched") if e["job"] == "reader")
            proof = event["details"].pop("context_proof")
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        with self.assertRaisesRegex(ValueError, "prompt evidence"):
            memory.load(self.project, run, "reader", saved["id"])
        with journal.connection(journal.location(self.project), write=True) as db:
            event["details"]["context_proof"] = proof
            event["details"]["communications"] = []
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        with self.assertRaisesRegex(ValueError, "dispatch evidence"):
            memory.load(self.project, run, "reader", saved["id"])

    def test_map_uses_only_approved_blobs_and_labels_reflection_and_partial_files(self):
        sources = {
            "pkg/gateway.py": "from typing import Protocol\nclass Gateway(Protocol):\n    def send(self): ...\n",
            "tests/test_gateway.py": "from pkg.gateway import Gateway as Client\nClient()\ngetattr(obj, name)()\n",
            "pyproject.toml": "[project]\n",
            "broken.py": "def incomplete(",
            "hidden.py": "class HiddenCredential: pass",
        }
        for path, text in sources.items():
            dest = self.project / path
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(text, encoding="utf-8")
        self.git(self.project, "add", *sources)
        self.git(self.project, "commit", "-qm", "Scope map fixture")
        ticket = self.assignment(profile="Delivery")
        job = dict(id="reader", kind="harness", seat="worker-2", instruction="Inspect",
                   paths=[p for p in sources if p != "hidden.py"])
        run = self.approve(self.plan(ticket, [job]))
        args = dict(id=run, job="reader", query="Gateway")
        view = runs.perform(self.project, "context-map", args)
        index = view["repository"]
        files = {item["path"]: item for item in index["files"]}
        self.assertEqual(set(files), set(job["paths"]))
        self.assertEqual(files["pkg/gateway.py"]["module"], "pkg.gateway")
        self.assertEqual(files["tests/test_gateway.py"]["kind"], "test")
        self.assertEqual(files["pyproject.toml"]["kind"], "build")
        self.assertEqual(files["broken.py"]["coverage"], "parse-failed")
        self.assertTrue(index["lookup"]["incomplete"])
        symbols = index["lookup"]["symbols"]
        self.assertTrue(any(s.get("interface_hint") == "Protocol" for s in symbols))
        self.assertTrue(any(s.get("qualified_name") == "Gateway.send" for s in symbols))
        self.assertEqual(index["lookup"]["calls"][0]["inferred_definition"]["path"], "pkg/gateway.py")
        for call in index["calls"]:
            if call["callee"] != "Client":
                self.assertNotIn("inferred_definition", call)
        self.assertNotIn("HiddenCredential", json.dumps(view))
        self.assertEqual(index["source_revision"], view["manifest"]["source_revision"])
        (self.project / "pkg/gateway.py").write_text("class Other: pass", encoding="utf-8")
        self.git(self.project, "commit", "-qam", "Replace interface")
        with self.assertRaises(ValueError):
            runs.perform(self.project, "context-map", args)

    def test_report_retirement_requires_exact_confirmation_and_denies_restored_bytes(self):
        from run_engine import report_archive
        run, _ = self.targeted()
        args = dict(id=run, job="public")
        view = memory.inspect(self.project, run, "reader")
        stale = runs.perform(self.project, "report-retirement", args)
        saved = memory.save(self.project, run, "reader", approval=view["id"], claims=[])
        with self.assertRaisesRegex(ValueError, "preview changed"):
            report_archive.retire(self.project, run, "public", approval=stale["id"])
        preview = runs.perform(self.project, "report-retirement", args)
        self.assertEqual(preview["affected"]["derived_views"]["count"], 1)
        self.assertEqual(self.run_cli(run, "--retire-report", "public"), preview)
        path = scheduler.attempt_path(self.project, run, preview["attempt"]) / "candidate.txt"
        original = path.read_bytes()
        self.assertFalse(preview["retired"])
        with self.assertRaises(ValueError):
            report_archive.retire(self.project, run, "private", approval=preview["id"])
        with self.assertRaises(ValueError):
            report_archive.retire(self.new_project("unrelated"), run, "public", approval=preview["id"])
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            report_archive.retire(self.project, run, "public", approval=preview["id"])
        self.assertEqual(path.read_bytes(), b"changed")
        path.write_bytes(original)
        with mock.patch.object(type(path), "unlink", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
            report_archive.retire(self.project, run, "public", approval=preview["id"])
        self.assertFalse(path.exists())
        isolated = path.parent / ("retiring-" + preview["id"]) / path.name
        self.assertEqual(isolated.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "retired"):
            memory.inspect(self.project, run, "reader")
        with self.assertRaises(ValueError):
            memory.load(self.project, run, "reader", saved["id"])
        removed = self.run_cli(run, "--retire-report", "public", "--confirm-retirement", preview["id"])
        self.assertTrue(removed["removed"])
        self.assertFalse(path.exists())
        self.assertEqual(removed, runs.perform(self.project, "report-retirement", dict(args, approval=preview["id"])))
        path.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "retired"):
            memory.inspect(self.project, run, "reader")

    child = test_foundation.FoundationTests.child
    run_cli = test_foundation.FoundationTests.run_cli

    def test_retiring_disclosed_input_invalidates_review_and_export(self):
        from run_engine import report_archive
        run, _ = self.targeted(reviewed=True)
        status = memory.preservation_status(self.project, run, "reader")
        self.assertEqual(status["used"], 2)
        before = review.progress_receipt(self.project, run)
        proposal = report_archive.retire(self.project, run, "public")
        report_archive.retire(self.project, run, "public", approval=proposal["id"])
        after = review.progress_receipt(self.project, run)
        self.assertGreater(after["issue_count"], before["issue_count"])
        self.assertEqual(after["state"], "unverified")
        with self.assertRaises(ValueError):
            review.progress_receipt(self.project, run, expected=before["id"])
        for key in ("export_handoff", "export_patch", "export"):
            with self.assertRaises(ValueError):
                review.inspect(self.project, run, **{key: before["handoff"]})
        with self.assertRaises(ValueError):
            review.decide(self.project, run, handoff=before["handoff"], verdict="approved",
                          by="Fixture", note="Stale review")

    def test_retirement_rechecks_replacement_after_isolation(self):
        from run_engine import report_archive
        run, _ = self.targeted()
        preview = report_archive.retire(self.project, run, "public")
        path = scheduler.attempt_path(self.project, run, preview["attempt"]) / "candidate.txt"
        rename = type(path).rename

        def replace_before_move(source, destination):
            source.write_bytes(b"replacement")
            return rename(source, destination)

        with mock.patch.object(type(path), "rename", replace_before_move), self.assertRaises(ValueError):
            report_archive.retire(self.project, run, "public", approval=preview["id"])
        isolated = path.parent / ("retiring-" + preview["id"]) / path.name
        self.assertEqual(isolated.read_bytes(), b"replacement")

    def test_retirement_invalidates_capture_without_refunding_allowance(self):
        run, _ = self.targeted(preserve=True)
        status = memory.preservation_status(self.project, run, "public")
        pin, = status["checkpoints"]
        self.assertEqual(status["remaining"], 0)
        preview = runs.perform(self.project, "report-retirement", dict(id=run, job="public"))
        self.assertEqual(preview["affected"]["checkpoint_records"]["count"], 1)
        runs.perform(self.project, "report-retirement", dict(id=run, job="public", approval=preview["id"]))
        status = memory.preservation_status(self.project, run, "public")
        self.assertEqual(status["remaining"], 0)
        self.assertEqual(status["retired"], 1)
        with self.assertRaisesRegex(ValueError, "outside current scope"):
            memory.verify_preservation(self.project, run, "public", pin["id"])

    def test_removal_during_lookup_cannot_return_a_deleted_record(self):
        ticket = self.assignment(profile="Delivery")
        job = dict(id="reader", kind="harness", seat="worker-2", instruction="Inspect", paths=["source.txt"])
        run = self.approve(self.plan(ticket, [job]))
        view = memory.inspect(self.project, run, "reader")
        key = memory.save(self.project, run, "reader", approval=view["id"], claims=[])["id"]
        inspect = memory.inspect

        def racing_read(*args, **kwargs):
            result = inspect(*args, **kwargs)
            memory.remove(self.project, run, "reader", key)
            return result

        with mock.patch.object(memory, "inspect", side_effect=racing_read), self.assertRaisesRegex(ValueError, "Unknown"):
            memory.load(self.project, run, "reader", key)


class RepositoryScopeTests(TestCase):
    def test_import_alias_reverse_lookup_and_ambiguous_binding(self):
        scope = dict(run="r", job="j")
        def mapped(body):
            files = []
            for path, text in (("lib.py", "def deliver(): pass"),
                               ("worker.py", "from lib import deliver as send\n" + body)):
                entry = dict(path=path, blob="a" * 40)
                files.append(dict(entry, symbols=repository_map.analyze(scope, entry, text, foundation.symbols)))
            return repository_map.build(files, "b" * 40, scope=scope, query="deliver")
        result = mapped("send()")
        self.assertEqual(result["lookup"]["calls"][0]["callee"], "send")
        self.assertEqual(result["lookup"]["calls"][0]["inferred_definition"]["path"], "lib.py")
        for body in ("send = other\nsend()", "def f(send): send()", "from dynamic import *\nsend()"):
            changed = mapped(body)
            self.assertFalse(changed["lookup"]["calls"])
            self.assertNotIn("inferred_definition", changed["calls"][0])
        broken = mapped("def broken(")
        self.assertTrue(broken["lookup"]["incomplete"])

    def test_retirement_during_analysis_does_not_restore_the_cache(self):
        scope = dict(run="race", job="reader")
        entry = dict(path="main.py", blob="a" * 40)
        def invalidate(path, text):
            repository_map.invalidate(scope["run"], scope["job"])
            return foundation.symbols(path, text)
        repository_map.analyze(scope, entry, "def a(): pass", invalidate)
        with mock.patch.object(foundation, "symbols", wraps=foundation.symbols) as parser:
            repository_map.analyze(scope, entry, "def a(): pass", parser)
            self.assertEqual(parser.call_count, 1)
