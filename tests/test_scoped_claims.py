"""Replay targeted prompts and operator citations without widening disclosure."""
import json
from types import SimpleNamespace
from unittest import TestCase, mock

from run_engine import adapters, foundation, journal, memory, planner, process, repository_map, scheduler
from team_builder import runs
from team_builder.store import perform
from tests import test_foundation
from tool_catalog.checks import digest


class ScopedClaimTests(TestCase):
    for name in ("setUp", "prepare", "git", "new_project", "assignment", "approve", "plan"):
        locals()[name] = getattr(test_foundation.FoundationTests, name)
    del name

    def targeted(self):
        (self.project / "scope.py").write_text("def undisclosed_symbol(): pass\n# NEEDLE north\n# NEEDLE " +
                                               "a" * 620 + "\n# NEEDLE east\n# NEEDLE south\n# NEEDLE omitted\n")
        self.git(self.project, "add", "scope.py")
        self.git(self.project, "commit", "-qm", "Targeted evidence")
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"]:
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id=key, kind="harness", seat=seat, instruction=key, paths=["scope.py"])
                for key, seat in (("private", "worker-2"), ("public", "worker-3"), ("reader", "coordinator-1"))]
        jobs[-1].update(needs=["private", "public"], disclose=["public"], retrieval_query="NEEDLE")
        plan = planner.make_plan(self.project, ticket["id"], dict(jobs=jobs), allow_unready=True)
        run = self.approve(plan)
        waiting = memory.inspect(self.project, run, "reader")
        self.assertEqual(waiting["view"]["targeted_selection"]["phase"], "waiting-for-inputs")
        self.assertFalse(waiting["view"]["archive"])
        prompts = {}

        def adapter(seat, *, prompt, **kwargs):
            prompts[seat["id"]] = prompt
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile="fixture", capture_stdout=False, seat=seat["id"])

        def execute(invocation, *, output, started, **kwargs):
            self.assertTrue(started())
            text = {"worker-2": "NEEDLE private_fact", "worker-3": "uncited_fact\nNEEDLE west",
                    "coordinator-1": "Read north and west"}
            output.write_text(text[invocation.seat], encoding="utf-8")
            return "passed", None

        ready = {job["id"]: {"ready": True} for job in jobs}
        with mock.patch.object(planner, "readiness", return_value=ready), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=adapter), \
                mock.patch.object(process, "execute", side_effect=execute):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        return run, prompts["coordinator-1"]

    def test_targeted_map_archive_and_search_preserve_recipient_scope(self):
        run, prompt = self.targeted()
        args = dict(id=run, job="reader", query="uncited_fact")
        view = runs.perform(self.project, "memory", args)
        mapped = runs.perform(self.project, "context-map", args)
        self.assertEqual(mapped["targeted_selection"]["phase"], "dispatch-recorded")
        self.assertEqual(mapped["matches_returned"], 0)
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
