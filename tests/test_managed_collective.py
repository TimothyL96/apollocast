"""Managed report handoffs and independently acquired decision inputs."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, mock, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import (adapters, delegation, delegation_mcp, journal, managed_requests,
                        planner, process, review, scheduler, structured_reports)
from team_builder import plan_drafts
from team_builder.model import new_seat
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tool_catalog.checks import digest


class ManagedRequestsTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    child = test_run_engine.RunEngineTests.child

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_managed_report_to_reviewed_reply_without_live_wait(self):
        ticket = self.assignment()
        origin, target = [new_seat("worker", key, None) for key in ("origin", "target")]
        for seat in (origin, target):
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        origin["context"] = dict(version=1, mode="standard", inputs=["role_instructions"])
        ticket["team"].update(nodes=[origin, target], next_id=3, architecture=dict(version=1, groups=[], edges=[
            dict(id="request", kind="request", source="origin", target="target", pass_on="none"),
            dict(id="reply", kind="reply", source="target", target="origin", pass_on="full-authorized")]))
        ticket = perform(self.project, "update", ticket)
        request = dict(version=1, kind="task", correlation="ask-1", assignment=ticket["id"], target="target", recipient="origin", job="respond")
        exe = self.workspace / "codex"
        exe.write_text(f"#!{sys.executable}\n" + '''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read()
 if 'CONTINUE-FIXTURE' in text:
  import json
  supplied=json.loads(text.split('\\n\\n')[-1])
  assert 'Reviewed response' in supplied['managed_reply']['selection']['matches'][0]['text'], supplied
  assert 'PRIVATE_CHILD' not in text and 'source' not in supplied and 'dependencies' not in supplied, supplied
 content= ''' + repr(json.dumps(request)) + ''' if 'REQUEST-FIXTURE' in text else ('Continuation complete' if 'CONTINUE-FIXTURE' in text else 'Reviewed response\\nPRIVATE_CHILD')
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(content, encoding='utf-8')
''', encoding="utf-8")
        exe.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()

        def spec(key, seat, instruction):
            return dict(jobs=[dict(id=key, seat=seat, kind="harness", instruction=instruction, paths=[], timeout_seconds=90)],
                        review=dict(authors=[key], criteria=[dict(id="result", requested="Verify report", evidence=[key])]))

        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(exe), "CODEX_HOME": str(home)}), mock.patch.object(adapters, "PROBE_TIMEOUT", 30):
            run = self.approve(planner.make_plan(self.project, ticket["id"], spec("request", "origin", "REQUEST-FIXTURE")))
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 0, spec("respond", "target", "Respond"))
            params = dict(requester="origin", target="target", recipient="origin", ttl=900,
                          managed_source=dict(run=run, job="request"), evidence_queries=True, request_kind="request")
            with self.assertRaises(ValueError):
                delegation.issue(self.project, ticket["id"], **dict(params, managed_source=dict(run=run, job="missing")))
            pin = delegation.issue(self.project, ticket["id"], **params)
            issued = delegation.issue(self.project, ticket["id"], **params, approval=pin["digest"])
            grant = issued["grant"]["id"]
            connection = delegation.Connection(self.project, issued["credentials"]["origin"])
            self.addCleanup(connection.close)
            self.assertNotIn("apollo_propose_task", delegation_mcp.Session(connection).tools(connection.inspect()))
            with self.assertRaisesRegex(ValueError, "operator collection"):
                connection.propose("ask-1", "task")
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant)
            result = scheduler.execute(self.project, run)
            self.assertEqual(result["state"], "completed", result)
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant)
            h = review.inspect(self.project, run)
            review.decide(self.project, run, handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review typed request")
            proposed = managed_requests.collect(self.project, grant)
            self.assertFalse(proposed["collected"])
            self.assertIsNone(delegation.list_proposals(self.project)[0]["proposal"])
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant, approval="0" * 64)
            selected = managed_requests.collect(self.project, grant, approval=proposed["id"])
            self.assertEqual(selected, managed_requests.collect(self.project, grant, approval=proposed["id"]))
            proposal = selected["proposal"]
            self.assertEqual(proposal["origin"]["run"], run)
            self.assertEqual(connection.status(proposal["id"])["state"], "awaiting-human-approval")
            pending = delegation.preview(self.project, proposal["id"])
            attempt = result["jobs"]["request"]["attempts"][0]["id"]
            report_path = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
            original = report_path.read_bytes()
            report_path.write_bytes(original + b" ")
            with self.assertRaises(ValueError):
                delegation.preview(self.project, proposal["id"], approval=pending["id"])
            report_path.write_bytes(original)
            delegation.preview(self.project, proposal["id"], approval=pending["id"])
            report_path.write_bytes(original + b" ")
            with self.assertRaises(ValueError):
                scheduler.execute(self.project, pending["id"])
            self.assertEqual(journal.status(self.project, pending["id"])["state"], "approved")
            report_path.write_bytes(original)
            child = scheduler.execute(self.project, pending["id"])
            self.assertEqual(child["state"], "completed", child)
            self.assertEqual(connection.result(proposal["id"])["state"], "not-reviewed")
            h = review.inspect(self.project, pending["id"])
            review.decide(self.project, pending["id"], handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review response")
            self.assertEqual(connection.result(proposal["id"])["state"], "reviewed")
            from run_engine import evidence_exchange, trace
            query = evidence_exchange.request(connection, proposal["id"], "query-1", "Reviewed")
            continuation = spec("continue", "origin", "CONTINUE-FIXTURE")
            continuation["jobs"][0]["managed_reply"] = dict(proposal=proposal["id"], query=query["id"])
            continuation["work_contract"] = dict(max_activations=1, max_attempts_per_job=1)
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], continuation)
            release = evidence_exchange.preview(self.project, query["id"])
            evidence_exchange.preview(self.project, query["id"], approval=release["id"])
            fresh = planner.make_plan(self.project, ticket["id"], continuation)
            self.assertNotIn("PRIVATE_CHILD", json.dumps(fresh))
            # The result is not a general lookup; only the designated original recipient may consume it.
            wrong = json.loads(json.dumps(continuation))
            wrong["jobs"][0]["seat"] = "target"
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], wrong)
            from team_builder import runs
            self.assertEqual(runs.perform(self.project, "managed-inbox", {"id":run})["entries"][0]["admitted"]["id"], pending["id"])
            with self.assertRaises(ValueError):
                runs.perform(self.project, "managed-collect", {"id":pending["id"], "grant":grant})
            connection.close()
            resumed = delegation.Connection(self.project, issued["credentials"]["origin"])
            self.addCleanup(resumed.close)
            self.assertEqual(resumed.result(proposal["id"])["correlation"], proposal["correlation"])
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, continuation)
            args = dict(assignment=ticket["id"], revision=ticket["revision"], draft_revision=2)
            displayed = runs.perform(self.project, "plan", args)
            self.assertEqual(displayed["id"], digest(fresh))
            self.assertIn("selection", displayed["plan"]["jobs"][0]["managed_reply"])
            self.assertNotIn("selection", runs.plan_view(fresh)["jobs"][0]["managed_reply"])
            with self.assertRaises(ValueError):
                resumed.result(proposal["id"])
            runs.perform(self.project, "approve", dict(args, digest=displayed["id"]))
            continued = displayed["id"]
            status = scheduler.execute(self.project, continued)
            self.assertEqual(status["state"], "completed", status)
            self.assertFalse(review.inspect(self.project, continued)["handoff"]["issues"])
            observed = [e["managed_reply"] for e in trace.read(self.project, continued, limit=100)["events"] if "managed_reply" in e]
            self.assertEqual(len(observed), 1)
            self.assertEqual(observed[0]["correlation"], proposal["correlation"])
            self.assertNotIn("Reviewed response", json.dumps(observed))
            self.assertEqual(journal.status(self.project, run)["state"], "completed")
            delegation.revoke(self.project, grant)
            with self.assertRaises(ValueError):
                resumed.result(proposal["id"])
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], continuation)
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 2, spec("respond", "target", "Respond"))
            pin = delegation.issue(self.project, ticket["id"], **params)
            again = delegation.issue(self.project, ticket["id"], **params, approval=pin["digest"])
            other = managed_requests.collect(self.project, again["grant"]["id"])
            with self.assertRaisesRegex(ValueError, "already collected"):
                managed_requests.collect(self.project, again["grant"]["id"], approval=other["id"])

    def test_strict_json_rejects_duplicate_and_nonfinite_fields(self):
        for raw in (b'{"kind":1,"kind":2}', b'{"kind":NaN}', b'{"kind":1e999}', b'[]', b'x', b' ' * 8193):
            with self.subTest(raw=raw[:32]), self.assertRaises(ValueError):
                structured_reports.strict_object(raw)
        self.assertEqual(structured_reports.strict_object(b'{"version":1}'), {"version":1})


class ReportBallotTests(TestCase):
    from tests.test_collective_completion import CandidateLifecycleTests as Fixture
    setUp = Fixture.setUp
    git = Fixture.git
    candidate = Fixture.candidate

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_acquire_reviewed_ballots_deduplicate_and_revalidate(self):
        from run_engine import ballots, selection
        from team_builder import runs
        from tool_catalog.checks import digest
        (self.project / "merge-check.py").write_text(
            "from pathlib import Path\n"
            "assert Path('table.txt').read_text() in ('page=25\\nexport=25\\n', 'page=25\\nexport=33\\n')\n"
            "assert Path('query.txt').read_text() in ('normalize=false\\n', 'normalize=true\\n')\n"
            "print('valid')\n", encoding="utf-8")
        self.git("add", "merge-check.py")
        self.git("commit", "-qm", "Pin comparison check")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        first, _ = self.candidate("table.txt", "page=25\nexport=33\n")
        second, _ = self.candidate("query.txt", "normalize=true\n")
        pool = [first, second]
        prompt = runs.perform(self.project, "candidate-ballot-input", dict(id=first, alternatives=[second]))
        self.assertEqual(prompt, ballots.prepare(self.project, pool))
        self.assertEqual(prompt["coverage"], "candidate-metadata-only")
        ticket = perform(self.project, "create", dict(title="Compare checked candidates", criteria="Return a bounded preference or abstain", profile="Checks only"))
        voters = [new_seat("worker", key, None) for key in ("judge-a", "judge-b", "judge-c")]
        for seat in voters:
            seat.update(settings=dict(harness="codex", provider="chatgpt"), context=dict(version=1, mode="standard", inputs=["role_instructions"]))
        ticket["team"].update(nodes=voters, next_id=4, architecture=dict(version=1, groups=[], edges=[]))
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id=seat["id"], seat=seat["id"], kind="harness", instruction=prompt["instruction"], paths=[], timeout_seconds=90) for seat in voters]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=3, max_attempts_per_job=1),
                    review=dict(authors=[j["id"] for j in jobs], criteria=[dict(id="ballot-"+str(i), requested="Inspect ballot JSON", evidence=[j["id"]]) for i,j in enumerate(jobs)]))
        exe = self.area / "codex"
        exe.write_text(f"#!{sys.executable}\n" + '''import sys,json
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 supplied=json.loads(sys.stdin.read().split('\\n\\n')[-1])
 assert 'source' not in supplied and 'dependencies' not in supplied
 manifest=json.loads(supplied['job'].split('\\n')[-1]); ids=[x['run'] for x in manifest['candidates']]
 ranking=ids if supplied['seat']!='judge-c' else list(reversed(ids))
 value=dict(version=1,kind='candidate-ballot',pool=manifest['pool'],ranking=ranking,veto=[])
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(json.dumps(value, indent=2 if supplied['seat']=='judge-b' else None), encoding='utf-8')
''', encoding="utf-8")
        exe.chmod(0o700)
        home = self.area / "codex-home"
        home.mkdir()
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(exe), "CODEX_HOME": str(home)}), mock.patch.object(adapters, "PROBE_TIMEOUT", 30):
            plan = planner.make_plan(self.project, ticket["id"], spec)
            run = digest(plan)
            journal.save_approval(self.project, plan, run)
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        references = [dict(run=run, job=j["id"]) for j in jobs]
        requested = dict(method="ranked", report_ballots=references, required_voters=[j["id"] for j in jobs], minimum_sources=2)
        with self.assertRaisesRegex(ValueError, "human-approved"):
            selection.preview(self.project, pool, requested)
        h = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review typed preferences")
        result = runs.perform(self.project, "candidate-decision", dict(id=first, alternatives=[second], policy=requested))
        outcome = result["outcome"]
        self.assertEqual(len(outcome["report_sources"]), 3)
        self.assertEqual(len({x["attempt"] for x in outcome["report_sources"]}), 3)
        self.assertEqual(outcome["distinct_contributing_sources"], 2)
        self.assertEqual(outcome["reason"], "abstain-tied-or-no-preference")
        self.assertFalse(outcome["ballots"][1]["counted_source"])
        self.assertIsNone(outcome["selected_tree"])
        with self.assertRaisesRegex(ValueError, "Duplicate ballot"):
            selection.preview(self.project, pool, dict(requested, report_ballots=[references[0], references[0]]))
        with self.assertRaisesRegex(ValueError, "exact pool instruction"):
            selection.preview(self.project, list(reversed(pool)), requested)
        with self.assertRaises(ValueError):
            selection.preview(self.project, pool, dict(requested, ballots=[]))
        saved = selection.save(self.project, pool, requested, approval=result["id"])
        self.assertTrue(saved["saved"])
        self.assertTrue(selection.load(self.project, first, result["id"])["current"])
        attempt = status["jobs"]["judge-b"]["attempts"][0]["id"]
        report_path = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
        original = report_path.read_bytes()
        report_path.write_bytes(original + b" ")
        self.assertFalse(selection.load(self.project, first, result["id"])["current"])
        with self.assertRaises(ValueError):
            selection.save(self.project, pool, requested, approval=result["id"])
        report_path.write_bytes(original)
        self.assertTrue(selection.load(self.project, first, result["id"])["current"])
        self.assertIsNone(review.inspect(self.project, first)["verdict"])
