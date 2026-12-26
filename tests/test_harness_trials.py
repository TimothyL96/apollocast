import json
from pathlib import Path
import unittest

from run_engine import attention, decisions, journal, planner, research, scheduler, task_inbox, trials
from tests import test_run_engine
from team_builder import runs


class ReplayTests(unittest.TestCase):
    def test_replay_correspondence_and_sanitization(self):
        sample = Path(__file__).resolve().parents[1] / "examples" / "input-replay.json"
        spec = json.loads(sample.read_text(encoding="utf-8"))
        result = research.perform(None, {}, "replay-input", spec)
        self.assertTrue(result["same_projection"])
        for row in result["rows"]:
            self.assertEqual(row["mechanism"], "pass")
            self.assertEqual(row["task"], "unknown")
            self.assertEqual((row["unique_receipts"], row["transport_retries"]), (5, 1))
        self.assertNotIn("column", json.dumps(result))
        self.assertEqual(result, research.perform(None, {}, "replay-input", spec))
        spec["expected"]["steer"].pop()
        for row in research.perform(None, {}, "replay-input", spec)["rows"]:
            self.assertEqual(row["mechanism"], "fail")
        spec["events"][2]["text"] = "An unrelated request under a reused ID"
        with self.assertRaises(ValueError):
            research.perform(None, {}, "replay-input", spec)

    def test_contradictory_near_duplicates_keep_both_receipts_without_bulk_promotion(self):
        from run_engine import message_groups
        owner = dict(id="task", conversation="thread", generation=1)
        def message(identifier, text):
            return dict(id=identifier, text=text, mode="queue", state="waiting", routing="routed", targets=["task"],
                        conversation="thread", generation=1, position=int(identifier), version=1)
        for second in ["Do not remove the legacy parser flag", "Keep the legacy parser flag"]:
            pair = [message("1", "Remove the legacy parser flag"), message("2", second)]
            group, = message_groups.suggestions(pair, owner, {})
            self.assertTrue(group["review_change"])
            self.assertIsNone(group["approval"])
            self.assertEqual([m["message"] for m in group["members"]], ["1", "2"])
        self.assertFalse(message_groups.possible_reversal("Add parser tests.", "Do not discard empty strings."))

    def test_waits_replayed_and_separate_from_grants(self):
        scope = dict(
            run="r",
            project="p",
            question="start",
            action="start",
            owner="a",
            effect="start",
            payer="local",
            revision="1",
            audience="operator",
        )
        rows = [dict(scope=scope, jobs=[str(job)], priority=1, visible=True) for job in range(500)]
        rows.append(dict(scope=dict(scope, question="grant-1"), jobs=["grant"], priority=1, visible=True))
        rows.append(dict(scope=scope, jobs=["hidden"], priority=0, visible=False))
        groups = decisions.groups(rows * 3)
        self.assertEqual([len(group["jobs"]) for group in groups], [500, 1])
        for field in scope:
            split = dict(rows[0], scope={**scope, field: "different"})
            self.assertEqual(len(decisions.groups([rows[0], split])), 2)


class HarnessTrialTests(unittest.TestCase):
    def setUp(self):
        f = self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        other = f.new_project("treatment")
        f.git(other, "fetch", "--no-tags", str(f.project), "HEAD")
        f.git(other, "reset", "--hard", "FETCH_HEAD")
        pair = dict(repeat="one")
        for name, project in (("baseline", f.project), ("treatment", other)):
            ticket = f.assignment(project)
            plan = planner.make_plan(
                project, ticket["id"], dict(jobs=[f.scope_job(project)], work_contract=dict(max_activations=1))
            )
            pair[name] = dict(project=project.name, run=f.approve(plan, project), evaluator="scope")
        self.spec = dict(version=3, pairs=[pair], max_activations=2)
        self.root = f.workspace
        self.run_id = pair["baseline"]["run"]

    def test_project_attention_groups_blocked_dependents_under_failed_producer(self):
        f = self.fixture
        before = f.git(f.project, "rev-parse", "HEAD")
        (f.project / "source.txt").write_text("new content", encoding="utf-8")
        f.git(f.project, "commit", "-qam", "Change source")
        source = f.scope_job(job="producer")
        source["input"].update(base=before, allowed=["fixture.json"])
        jobs = [source, f.scope_job(job="first", needs=["producer"]), f.scope_job(job="second", needs=["producer"])]
        run = f.approve(planner.make_plan(f.project, f.assignment()["id"], dict(jobs=jobs)))
        status = scheduler.execute(f.project, run)
        self.assertEqual(status["state"], "failed")
        entry, = [row for row in attention.page(f.project)["items"] if row["run"] == run]
        self.assertEqual(entry["reason"], "producer failed · 3 jobs affected")
        self.assertEqual(entry["decision"], journal.status(f.project, run)["decisions"][0]["id"])

    def test_distinct_execution_and_replay(self):
        initial = trials.inspect(self.root, self.spec)
        first = trials.inspect(self.root, self.spec, approval=initial["id"])
        self.assertEqual(first["attributed_count"], 2)
        self.assertEqual({row["observation"] for row in first["rows"]}, {"fresh"})
        replay = trials.inspect(self.root, self.spec, record=True, expected=initial["id"])
        self.assertEqual({row["observation"] for row in replay["rows"]}, {"replay"})
        self.assertEqual([r["cell"] for r in first["rows"]], [r["cell"] for r in replay["rows"]])
        with self.assertRaises(ValueError):
            trials.inspect(self.root, self.spec, approval=initial["id"])

    def test_late_queue_change_blocks_fresh_trial_and_decisions_agree(self):
        preview = trials.inspect(self.root, self.spec)
        project = self.fixture.project
        cli = journal.status(project, self.run_id)
        office = runs.read_status(project, self.run_id)
        self.assertEqual(cli["decisions"], office["decisions"])
        self.assertEqual(cli["decisions"][0]["action"], "start")
        owner = cli["task"]["current"]
        task_inbox.send(
            project,
            owner["id"],
            conversation=owner["conversation"],
            client_request="followup",
            mode="queue",
            text="Check the next fixture",
        )
        with self.assertRaisesRegex(ValueError, "queue changed"):
            trials.inspect(self.root, self.spec, approval=preview["id"])
        self.assertEqual(journal.status(project, self.run_id)["state"], "approved")
