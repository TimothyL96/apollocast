"""Exercise a corrected coding task across restart, repair and review without a provider account."""

import hashlib
import json
import unittest
from unittest import mock

from run_engine import journal, planner, responses, review, scheduler, task_context, task_inbox, task_routing, tasks
from team_builder.store import Conflict, database, perform
from tests import test_direct, test_run_engine
from tool_catalog.checks import digest
from tool_catalog.registry import manage


class DirectTaskLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_direct.DirectExecutionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project

    def approved_fixture(self):
        (self.project / "draft.py").write_bytes(b"limit = 1\n")
        (self.project / "check.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "candidate = Path(sys.argv[1]) / 'draft.py'\n"
            "assert candidate.read_bytes() == b'limit = 2\\n'\n", encoding="utf-8")
        self.fixture.git(self.project, "add", "draft.py", "check.py")
        self.fixture.git(self.project, "commit", "-qm", "Commit the limit and independent check fixture")
        commit = self.fixture.git(self.project, "rev-parse", "HEAD")
        ref = "exact-limit@1.0.0"
        tool = dict(ref=ref, description="Independently verify exact corrected source", commit=commit, script="check.py",
                    paths=["draft.py"], limits=dict(timeout_seconds=5, output_bytes=4096, work_bytes=65536, work_entries=16))
        proposal = manage(self.project, "prepare-project", dict(definition=tool))
        manage(self.project, "approve", dict(digest=digest(proposal["tool"])))
        ticket = self.fixture.ticket()
        ticket["team"]["nodes"][-1]["tools"] = [ref]
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id="edit", kind="edit", seat="worker-2", paths=["draft.py"], write_paths=["draft.py"],
                     instruction="Correct the retry limit within the approved source."),
                dict(id="check", kind="tool", seat="reviewer-4", tool=ref, candidate=True, input={}, needs=["edit"],
                     instruction="Verify the exact changed source independently.")]
        spec = dict(jobs=jobs, review=dict(authors=["edit"], reviewer="reviewer-4", criteria=[
            dict(id="limit", requested="The committed Python source changes the retry limit to two.", evidence=["check"])]))
        return ticket, spec

    def test_corrected_task_survives_cold_restart_and_closes_both_obligations(self):
        ticket, spec = self.approved_fixture()
        task = tasks.create(self.project, title="Correct the retry limit", agent="worker-2",
                            role_version=tasks.assigned_role(self.project, ticket["id"], "worker-2"))
        task_id = task["id"]
        correction, question = "Set the retry limit to two. ", "Why is three no longer correct?"
        received = task_inbox.send(self.project, task_id, conversation=task["conversation"], client_request="correction",
                                   mode="steer", text=correction + question, clauses=[
                                       dict(start=0, end=len(correction), kind="work"),
                                       dict(start=len(correction), end=len(correction + question), kind="answer")])
        note_text = "Retired planning note: prefer three attempts."
        retained_text = "Keep the existing public API signature."
        current = tasks.get_task(self.project, task_id)
        note = task_context.change_note(self.project, task_id, current["revision"], text=note_text)
        retained = task_context.change_note(self.project, task_id, current["revision"], text=retained_text)
        selection = [note["id"], retained["id"]]
        context = task_context.inspect(self.project, task_id, selected=selection)
        task_context.inspect(self.project, task_id, selected=selection, approval=context["id"])

        with self.fixture.config():
            expired = planner.make_plan(self.project, ticket["id"], spec, task=task_id)
            old_run = digest(expired)
            journal.save_approval(self.project, expired, old_run)
            self.assertIn(note_text, task_context.render(self.project, expired, expired["jobs"][0]))
            row = tasks.get_task(self.project, task_id)
            child = test_run_engine.RunEngineTests.child(self.fixture, "from orchestrate import main\n"
                "sys.argv=['orchestrate.py','task','restart',*args,'--project',str(project)]\nsys.exit(main())",
                task_id, "--revision", row["revision"])
            output, error = child.communicate(timeout=25)
            self.assertEqual(child.returncode, 0, error or output)
            reopened = json.loads(output)
            self.assertEqual(reopened["generation"], task["generation"] + 1)
            self.assertNotEqual(reopened["conversation"], task["conversation"])
            task_context.change_note(self.project, task_id, reopened["revision"], note=note["id"], version=note["version"], forget=True)
            with self.assertRaisesRegex(Conflict, "current task owner|selected note|task context"):
                journal.save_approval(self.project, expired, old_run)
            with mock.patch.object(responses, "request") as provider:
                with self.assertRaisesRegex(ValueError, "current task owner|selected note|task context"):
                    scheduler.execute(self.project, old_run)
                provider.assert_not_called()
            self.assertEqual(journal.status(self.project, old_run)["jobs"]["edit"]["attempts"], [])
            chosen = task_context.inspect(self.project, task_id, selected=[retained["id"]])
            task_context.inspect(self.project, task_id, selected=[retained["id"]], approval=chosen["id"])
            fresh = planner.make_plan(self.project, ticket["id"], spec, task=task_id)
            run = digest(fresh)
            self.assertNotEqual(run, old_run)
            self.assertEqual([item["id"] for item in fresh["task_context"]["notes"]], [retained["id"]])
            [received_input] = fresh["task_inputs"]["messages"]
            self.assertEqual(received_input["id"], received["id"])
            self.assertEqual(received_input["text"], correction + "\n" + question)
            self.assertNotIn(note_text, json.dumps(fresh))
            with mock.patch.object(responses, "request") as provider:
                with self.assertRaisesRegex(ValueError, "No approved run"):
                    scheduler.execute(self.project, run)
                provider.assert_not_called()
            journal.save_approval(self.project, fresh, run)
            self.run_repaired_edit(run, correction, question, retained_text, note_text)

        view = task_routing.requirements(self.project, task_id)
        work, answer = view["requirements"]
        self.assertEqual([(item["kind"], item["state"]) for item in (work, answer)], [("work", "open"), ("answer", "open")])
        report = review.inspect(self.project, run)
        handoff = report["handoff_id"]
        self.assertFalse(report["handoff"]["issues"])
        work_proof = dict(requirement=work["id"], version=work["version"], run=run, handoff=handoff,
                          criterion="limit", revision=view["revision"], steering_revision=view["steering_revision"])
        with self.assertRaisesRegex(Conflict, "exact independent approval"):
            task_routing.verify_work(self.project, task_id, **work_proof)
        with self.assertRaisesRegex(ValueError, "must be independent"):
            review.decide(self.project, run, handoff=handoff, verdict="approved", by="worker-2", note="Self review")
        verdict = review.decide(self.project, run, handoff=handoff, verdict="approved", by="Fixture reviewer",
                                note="The protected check ran on the exact corrected Python bytes.")
        self.assertEqual(verdict["verdict"]["verdict"], "approved")
        task_routing.verify_work(self.project, task_id, **work_proof)
        view = task_routing.requirements(self.project, task_id)
        text = "Three was the old proposal. The approved correction sets the limit to two, and the independent check verified those bytes."
        part = dict(id=answer["id"], version=answer["version"], start=0, end=len(text))
        published = task_routing.publish_answer(self.project, task_id, client_request="exact-answer", revision=view["revision"],
                                                steering_revision=view["steering_revision"], text=text, parts=[part])
        completed = task_routing.requirements(self.project, task_id)
        self.assertEqual(completed["answers"], [published])
        self.assertEqual(published["state"], "published-locally")
        self.assertEqual(published["owner"]["generation"], reopened["generation"])
        verified, answered = completed["requirements"]
        self.assertEqual((verified["state"], answered["state"]), ("verified", "answered"))
        self.assertEqual(verified["outcome"]["run"], run)
        self.assertEqual(verified["outcome"]["handoff"], handoff)
        self.assertEqual(verified["outcome"]["criterion"], "limit")
        self.assertTrue(verified["outcome"]["checks"])
        self.assertEqual(answered["outcome"]["answer"], published["id"])
        self.assertEqual(answered["outcome"]["text"], text)
        [resolved] = task_inbox.read_inbox(self.project, task_id)["messages"]
        self.assertEqual((resolved["id"], resolved["state"]), (received["id"], "resolved"))
        self.assertEqual((self.project / "draft.py").read_bytes(), b"limit = 1\n")
        # Closing both obligations keeps the proof usable. New queued work has no effect on release.
        self.assertEqual(review.inspect(self.project, run)["handoff_id"], handoff)
        task_inbox.send(self.project, task_id, conversation=reopened["conversation"], client_request="next",
                        mode="queue", text="Check the older reader later.")
        self.assertTrue(review.inspect(self.project, run, export_patch=handoff))
        task_inbox.send(self.project, task_id, conversation=reopened["conversation"], client_request="later-edit",
                        mode="steer", text="Keep the old limit after all.")
        with self.assertRaisesRegex(ValueError, "current approved"):
            review.inspect(self.project, run, export_patch=handoff)
        with self.assertRaisesRegex(ValueError, "handoff changed"):
            review.decide(self.project, run, handoff=handoff, verdict="approved", by="Second reviewer", note="OK")
        self.check_historical_proof(run, handoff, task_id, retained)

    def check_historical_proof(self, run, handoff, task, note):
        def historical():
            with journal.connection(self.project) as db, database(self.project, read_only=True) as project_db:
                row = journal.get_run(db, self.project, self.project, run)
                return review.build_handoff(self.project, db, project_db, run, row, historical=True)

        def select(ids):
            pending = task_context.inspect(self.project, task, selected=ids)
            task_context.inspect(self.project, task, selected=ids, approval=pending["id"])

        select([])
        self.assertEqual(historical()["handoff_id"], handoff)
        current = tasks.get_task(self.project, task)
        revised = task_context.change_note(self.project, task, current["revision"], note=note["id"],
                                           version=note["version"], text="Use the current public API signature.")
        select([revised["id"]])
        self.assertEqual(historical()["handoff_id"], handoff)
        self.assertIn("edit: approved context proof could not be verified", review.inspect(self.project, run)["handoff"]["issues"])
        current = tasks.get_task(self.project, task)
        task_context.change_note(self.project, task, current["revision"], note=revised["id"], version=revised["version"], forget=True)
        archived = historical()
        self.assertNotEqual(archived["handoff_id"], handoff)
        self.assertIn("edit: approved context proof could not be verified", archived["handoff"]["issues"])
        with journal.connection(self.project) as db:
            self.assertEqual(db.execute("SELECT count(body) FROM project_notes WHERE id=?", (note["id"],)).fetchone()[0], 0)

    def run_repaired_edit(self, run, correction, question, retained, revoked):
        requests, checks = [], []

        def provider(body, _credential, **_options):
            document = json.loads(body)
            requests.append(hashlib.sha256(body).hexdigest())
            index = len(requests)
            self.assertIn(correction.strip(), document["input"][0]["content"])
            self.assertIn(question, document["input"][0]["content"])
            self.assertIn(retained, document["input"][0]["content"])
            self.assertNotIn(revoked, body.decode())
            if index == 1:
                candidate = document["instructions"].split("starting candidate revision is ")[1][:-1]
                item = test_direct.tool(index, "stage_file", dict(path="draft.py", content="limit = (\n", candidate=candidate))
            else:
                prior = json.loads(document["input"][-1]["output"])
                if index in (2, 4):
                    item = test_direct.tool(index, "check_candidate", dict(candidate=prior["candidate"]))
                elif index == 3:
                    self.assertEqual(prior["check"], "python-syntax")
                    self.assertEqual(prior["state"], "failed")
                    item = test_direct.tool(index, "stage_file", dict(path="draft.py", content="limit = 2\n", candidate=prior["candidate"]))
                else:
                    self.assertEqual(prior["state"], "passed")
                    checks.append(prior)
                    item = test_direct.message("Set the approved limit to two and checked the candidate.")
            yield from test_direct.complete(index, item)

        with mock.patch.object(responses, "request", side_effect=provider):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status["jobs"])
        self.assertEqual(len(requests), 5)
        self.assertEqual([event["details"]["request_sha256"] for event in status["events"]
                          if event["kind"] == "direct-call-intent"], requests)
        result = status["jobs"]["edit"]["attempts"][0]["result"]
        self.assertEqual(result["patch"]["sha256"], checks[0]["patch_sha256"])
        self.assertEqual(result["direct_candidate_check"]["tree"], checks[0]["tree"])
        self.assertEqual(status["jobs"]["check"]["state"], "passed")
