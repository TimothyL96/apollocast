import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import adapters, journal, planner, process, recovery, registration, review, scheduler
from team_builder.store import database, perform
from tests.codex_fixture import mock_cli, mock_invocation
from tool_catalog.checks import CSV_ROWS, SCOPE, digest
from tool_catalog.registry import invoke, manage, publish


class JournalEventTests(unittest.TestCase):
    def test_filters_attempts_and_counts_admitted_retries_without_sqlite_json(self):
        def authorize(action, _table, function, _database, _source):
            if action == sqlite3.SQLITE_FUNCTION and function == "json_extract":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.set_authorizer(authorize)
            journal.initialize(db)
            db.executemany("INSERT INTO execution(id,project,plan,state) VALUES (?, 'project', '{}', 'running')",
                           [("run",), ("other-run",)])
            started = journal.event(db, "run", "attempt-started", attempt="a-target")
            first = journal.event(db, "run", "attempt-passed", attempt="a-target")
            second = journal.event(db, "run", "attempt-passed", attempt="a-target")
            journal.event(db, "run", "attempt-passed", attempt="a-other", attempted="a-target")
            journal.event(db, "other-run", "attempt-passed", attempt="a-target")
            journal.event(db, "run", "run-started", intent="accepted")
            journal.event(db, "run", "run-paused", intent="wrong-kind")
            journal.event(db, "other-run", "run-started", intent="wrong-run")
            for intent in ("accepted", "wrong-kind", "wrong-run", "not-started"):
                response = json.dumps(dict(outcome="accepted", pending_admission=True, event=intent))
                db.execute("INSERT INTO controls(run,action,expected,job,response) VALUES ('run','retry',?,'edit',?)",
                           (intent, response))

            matching = journal.matching_events(db, "run", attempt="a-target")
            self.assertEqual([event["id"] for event in matching], [started, first, second])
            report = journal.matching_events(db, "run", attempt="a-target", kind="attempt-passed")
            self.assertEqual([event["id"] for event in report], [first, second])
            self.assertEqual(recovery.retry_counts(db, "run"), {"edit": 1})


class RunReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="apollo-review-")
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name).resolve()
        self.project = directory / "project"
        self.project.mkdir()
        self.account = directory / "account"
        self.executable = mock_cli(self, directory)
        patch = mock.patch.object(registration, "account_state_dir", return_value=self.account)
        patch.start()
        self.addCleanup(patch.stop)
        self.cli("prepare", "--select", "workspace", "--apply", raw=True)
        self.git("init", "-q", "--template=")
        self.write("src/query.sql", "SELECT member FROM filtered_members LIMIT 25;\n")
        self.write("src/download.js", "export const download = (page) => csv(page);\n")
        self.write("review/combined.csv", self.csv(25))
        self.write("review/visible.csv", self.csv(25))
        self.write("review/flags.json", '{"before":["--format"],"after":["--format"]}\n')
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD")

    @staticmethod
    def ids(count):
        return [f"m{value:02}" for value in range(1, count + 1)]

    @classmethod
    def csv(cls, count):
        return "member\n" + "\n".join(cls.ids(count)) + "\n"

    def write(self, relative, text):
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Apollo Review", "-c", "user.email=review@example.invalid",
                                        "-c", "core.autocrlf=false", *args], cwd=self.project, env=env, text=True).strip()

    def commit(self, note):
        self.git("add", "src", "review")
        self.git("commit", "-qm", note)

    def cli(self, command, *args, expected=0, data=None, raw=False):
        script = ("import sys; from pathlib import Path; root, state, executable, *args=sys.argv[1:]; "
                  "sys.path.insert(0,root); from run_engine import registration; "
                  "registration.account_state_dir=lambda: Path(state); "
                  "from tests.codex_fixture import fixture_overrides; fixture=fixture_overrides(Path(executable)); "
                  "from orchestrate import main; sys.argv=['orchestrate.py', *args]; sys.exit(main())")
        # A run executes several real Git checks, each with its own timeout.
        timeout = 60 if command == "run" else 20
        response = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT), str(self.account), str(self.executable),
                                   command, "--project", str(self.project), *args], capture_output=True,
                                  input=json.dumps(data).encode("utf-8") if data is not None else None, timeout=timeout)
        self.assertEqual(response.returncode, expected, response.stderr.decode("utf-8"))
        if expected == 1:
            return response.stderr.decode("utf-8")
        return response.stdout if raw else json.loads(response.stdout)

    def plan(self, *, row_count=33):
        self.write("src/query.sql", "SELECT member FROM filtered_members;\n")
        self.write("src/download.js", "export const download = async (allFiltered) => csv(await allFiltered());\n")
        self.write("review/combined.csv", self.csv(row_count))
        self.commit("combine query, download and candidate evidence")
        commit = self.git("rev-parse", "HEAD")
        candidate = manage(self.project, "prepare", {"instruction": "list removed CLI options"})
        flags = manage(self.project, "approve", {"digest": candidate["digest"]})["registered"]
        ticket = perform(self.project, "create", dict(title="Export all filtered rows", profile="Delivery",
                                                       criteria="Download all 33 filtered members while the UI shows 25."))
        for seat, tool in zip(ticket["team"]["nodes"][1:], (SCOPE, flags, CSV_ROWS)):
            seat["tools"] = [tool]
        ticket = perform(self.project, "update", ticket)
        query = dict(id="query-scope", seat="worker-2", kind="tool", tool=SCOPE,
                     instruction="Check the combined commit stays within the approved slices",
                     input=dict(base=self.base, head=commit, allowed=["src/query.sql", "src/download.js", "review/combined.csv"]))
        download = dict(id="download-options", seat="worker-3", kind="tool", tool=flags,
                        instruction="Check that the download keeps its format option", input_file="review/flags.json")
        def observation(name, count, path):
            return dict(id=name, seat="reviewer-4", kind="tool", tool=CSV_ROWS,
                        instruction="Compare exact committed row identities with the approved expectation",
                        needs=[query["id"], download["id"]],
                        input=dict(commit=commit, path=path, column="member", expected=self.ids(count)))
        export = observation("review-export", 33, "review/combined.csv")
        visible = observation("review-visible", 25, "review/visible.csv")
        review_spec = dict(authors=[query["id"], download["id"]], reviewer="reviewer-4",
                           candidates=["review/combined.csv"],
                           criteria=[dict(id="all-filtered", requested="The export contains all 33 filtered identities.",
                                          evidence=[export["id"]]),
                                     dict(id="visible-page", requested="The visible page contains 25 identities.",
                                          evidence=[visible["id"]])])
        return ticket, dict(jobs=[query, download, export, visible], review=review_spec)

    def run_fixture(self, *, row_count=33, expected=0):
        ticket, specification = self.plan(row_count=row_count)
        preview = self.cli("plan", ticket["id"], "--file", "-", data=specification)
        run = preview["id"]
        self.cli("plan", ticket["id"], "--file", "-", "--approve", run, data=specification)
        self.cli("run", run, expected=expected)
        return ticket, specification, run

    def verdict(self, run, report, *extra, expected=0, verdict="approved", by="Quinn"):
        return self.cli("review", run, "--verdict", verdict, "--handoff", report["handoff_id"], "--by", by,
                        "--note", "Verified the candidate and criteria.", *extra, expected=expected)

    def test_real_tools_handoff_human_decision_replay_and_export(self):
        _, _, run = self.run_fixture()
        self.assertTrue(self.cli("tool", "test", CSV_ROWS)["passed"])
        self.write("review/combined.csv", self.csv(1))
        tracked = self.git("status", "--porcelain", "--untracked-files=no")
        report = self.cli("review", run)
        handoff = report["handoff"]
        self.assertEqual(handoff["reviewer"], "reviewer-4")
        self.assertEqual(handoff["issues"], [])
        self.assertEqual(handoff["join"]["disposition"], "pass")
        self.assertEqual(len(handoff["join"]["expected"]), 4)
        self.assertEqual([item["state"] for item in handoff["criteria"]], ["passed", "passed"])
        for key, count in (("review-export", 33), ("review-visible", 25)):
            observation = handoff["jobs"][key]["observation"]
            self.assertEqual(observation["receipt"]["plan_revision"], run)
            self.assertEqual(observation["receipt"]["outputs"]["observed"], self.ids(count))
            self.assertEqual(observation["inputs"]["expected"], self.ids(count))
        self.assertEqual(self.cli("review", run, "--verify", "-", data=report), report)
        for value in (True, 1.0):
            typed_change = dict(report, handoff=dict(report["handoff"], schema=value))
            with self.assertRaisesRegex(ValueError, "invalid or stale"):
                review.inspect(self.project, run, received=typed_change)
        with self.assertRaisesRegex(ValueError, "invalid or stale"):
            review.inspect(self.project, run, received=dict(report, extra="field"))
        self.cli("review", run, "--export-candidate", "review/combined.csv", expected=1)
        self.cli("review", run, "--export-handoff", report["handoff_id"], expected=1)
        self.assertIn("independent", self.verdict(run, report, by="Worker-2", expected=1))
        with ThreadPoolExecutor(max_workers=2) as pool:
            approvals = [pool.submit(self.verdict, run, report) for _ in range(2)]
            approved, replayed = [task.result(timeout=20) for task in approvals]
        self.assertEqual(replayed, approved)
        proof = review.progress_receipt(self.project, run)
        self.assertEqual(proof["verdict"], "approved")
        self.assertEqual(proof["state"], "checks-passed")
        self.assertEqual(proof["handoff"], report["handoff_id"])
        self.assertNotIn("combined.csv", json.dumps(proof))
        self.assertEqual(self.cli("review", run, "--verify", "-", data=report), approved)
        forged = dict(approved, verdict=dict(approved["verdict"], by="Another Reviewer"))
        self.assertIn("invalid or stale", self.cli("review", run, "--verify", "-", data=forged, expected=1))
        self.assertEqual(self.cli("review", run, "--export-candidate", "review/combined.csv", raw=True),
                         self.csv(33).encode("utf-8"))
        self.assertIn("Export the exact current", self.cli("review", run, "--export-handoff", "0" * 64, expected=1))
        handoff_text = self.cli("review", run, "--export-handoff", report["handoff_id"], raw=True).decode("utf-8")
        for expected in (run, handoff["commit"], report["handoff_id"], "| `all-filtered` | **passed** |",
                         "33 expected, 33 observed, 0 missing", "25 expected, 25 observed, 0 missing",
                         "Monetary model cost **unknown**", handoff["candidates"][0]["sha256"]):
            self.assertIn(expected, handoff_text)
        for private in ("SELECT member", "m33", "review/combined.csv", "src/query.sql", "Quinn",
                        "Verified the candidate and criteria", "The export contains all 33 filtered identities."):
            self.assertNotIn(private, handoff_text)
        self.cli("review", run, "--export-candidate", "src/query.sql", expected=1)
        self.assertIn("already recorded", self.verdict(run, report, verdict="changes-requested", expected=1))
        events = journal.status(self.project, run)["events"]
        self.assertEqual([event["kind"] for event in events].count("review-verdict"), 1)
        self.assertEqual(tracked, self.git("status", "--porcelain", "--untracked-files=no"))

    def test_failed_actual_observation_can_be_returned(self):
        _, _, run = self.run_fixture(row_count=32, expected=1)
        report = self.cli("review", run, expected=2)
        handoff = report["handoff"]
        self.assertIn("all-filtered: criterion failed", handoff["issues"])
        self.assertEqual(review.progress_receipt(self.project, run)["state"], "failed")
        self.assertEqual(handoff["jobs"]["review-export"]["observation"]["receipt"]["outputs"]["missing"], ["m33"])
        self.assertIn("Approval requires verified evidence", self.verdict(run, report, expected=1))
        returned = self.verdict(run, report, "--return-job", "review-export", verdict="changes-requested")
        self.assertEqual(returned["verdict"]["jobs"], ["review-export"])
        self.assertTrue(returned["verdict"]["note"])

    def test_retry_serializes_with_verdict_and_rebuilds_dependency_evidence(self):
        _, _, run = self.run_fixture()
        old = self.cli("review", run)
        before_review = journal.status(self.project, run)["revision"]
        returned = self.verdict(run, old, "--return-job", "query-scope", verdict="changes-requested")
        stale = recovery.control(self.project, run, "retry", revision=before_review, job="query-scope")
        self.assertEqual(stale["control"]["outcome"], "rejected")
        self.assertEqual(review.inspect(self.project, run), returned)
        retried = recovery.control(self.project, run, "retry", revision=stale["revision"], job="query-scope")
        self.assertEqual(retried["control"]["outcome"], "accepted")
        self.assertEqual(retried["state"], "completed")
        new = self.cli("review", run)
        self.assertFalse(new["handoff"]["issues"])
        for key in ("query-scope", "review-export", "review-visible"):
            self.assertNotEqual(old["handoff"]["jobs"][key]["attempt"], new["handoff"]["jobs"][key]["attempt"])
        self.assertEqual(old["handoff"]["jobs"]["download-options"], new["handoff"]["jobs"]["download-options"])
        self.assertIsNone(new["verdict"])
        self.assertIn("invalid or stale", self.cli("review", run, "--verify", "-", data=old, expected=1))
        self.assertIn("handoff changed", self.verdict(run, old, expected=1))
        self.assertEqual(self.verdict(run, new)["verdict"]["verdict"], "approved")

    def test_retry_keeps_all_returned_siblings_in_one_generation(self):
        ticket, specification = self.plan()
        specification["jobs"].append(dict(specification["jobs"][0], id="unrelated-scope"))
        plan = planner.make_plan(self.project, ticket["id"], specification)
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        before = scheduler.execute(self.project, run)
        report = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=report["handoff_id"], verdict="changes-requested",
                      by="Quinn", note="Return both author jobs.", jobs=["query-scope", "download-options"])
        current = journal.status(self.project, run)
        queued = recovery.control(self.project, run, "retry", revision=current["revision"], job="query-scope",
                                  dispatch=False)
        self.assertTrue(queued["launch_pending"])
        self.assertEqual(queued["control"]["retry_jobs"], ["download-options", "query-scope"])
        self.assertEqual(queued["jobs"]["download-options"], before["jobs"]["download-options"])
        self.assertEqual(queued["jobs"]["unrelated-scope"], before["jobs"]["unrelated-scope"])
        result = scheduler.execute(self.project, run, expected=queued["control"]["event"])
        revised = review.inspect(self.project, run)
        for job in ("download-options", "query-scope", "review-export", "review-visible"):
            self.assertEqual(len(result["jobs"][job]["attempts"]), 2)
        self.assertEqual(result["jobs"]["unrelated-scope"], before["jobs"]["unrelated-scope"])
        self.assertEqual(review.decide(self.project, run, handoff=revised["handoff_id"], verdict="approved",
                                      by="Quinn", note="Verified both replacements.")["verdict"]["verdict"], "approved")

    def test_historical_return_cannot_be_cleared_by_retrying_another_job(self):
        _, _, run = self.run_fixture()
        original = review.inspect(self.project, run)
        self.verdict(run, original, "--return-job", "query-scope", "--return-job", "download-options",
                     verdict="changes-requested")
        # Reproduce the older behavior where retry queued just the selected returned root.
        with mock.patch.object(recovery, "returned_jobs", return_value={"query-scope"}):
            retried = recovery.control(self.project, run, "retry", revision=journal.status(self.project, run)["revision"],
                                       job="query-scope")
        self.assertEqual(retried["state"], "completed")
        current = self.cli("review", run, expected=2)
        obligation = "download-options: returned job needs a fresh verified successful attempt"
        self.assertIn(obligation, current["handoff"]["issues"])
        self.assertIn("requires verified evidence", self.verdict(run, current, expected=1))
        returned = self.verdict(run, current, "--return-job", "query-scope", verdict="changes-requested")
        self.assertIn(obligation, returned["handoff"]["issues"])
        again = recovery.control(self.project, run, "retry", revision=journal.status(self.project, run)["revision"],
                                 job="query-scope")
        self.assertEqual(again["state"], "completed")
        self.assertIn(obligation, self.cli("review", run, expected=2)["handoff"]["issues"])

    def test_satisfaction_run_cannot_return_a_skipped_job(self):
        ticket, specification = self.plan()
        specification["jobs"].append(dict(specification["jobs"][1], id="precheck"))
        specification["satisfaction"] = ["precheck"]
        preview = self.cli("plan", ticket["id"], "--file", "-", data=specification)
        run = preview["id"]
        self.cli("plan", ticket["id"], "--file", "-", "--approve", run, data=specification)
        self.assertEqual(self.cli("run", run)["state"], "satisfied")
        report = self.cli("review", run, expected=2)
        self.assertIn("skipped", self.verdict(run, report, "--return-job", "review-visible",
                                              verdict="changes-requested", expected=1))

    def test_missing_altered_duplicate_and_legacy_receipts_are_not_current_evidence(self):
        ticket, specification, run = self.run_fixture()
        baseline = review.inspect(self.project, run)["handoff"]
        original = review.progress_receipt(self.project, run)
        job = baseline["jobs"]["review-export"]
        receipt = job["observation"]["receipt"]
        document = {key: value for key, value in receipt.items() if key != "id"}
        with database(self.project) as db, db:
            db.execute("DELETE FROM tool_receipts WHERE key=?", (receipt["id"],))
        self.assertIn("missing stored tool receipt", " ".join(review.inspect(self.project, run)["handoff"]["issues"]))
        self.assertEqual(review.progress_receipt(self.project, run)["state"], "unverified")
        with self.assertRaisesRegex(ValueError, "changed"):
            review.progress_receipt(self.project, run, expected=original["id"])
        with database(self.project) as db, db:
            db.execute("INSERT INTO tool_receipts VALUES (?,?)", (receipt["id"], json.dumps(dict(document, outputs={}))))
        self.assertIn("invalid tool receipt", " ".join(review.inspect(self.project, run)["handoff"]["issues"]))
        with database(self.project) as db, db:
            db.execute("UPDATE tool_receipts SET document=? WHERE key=?", (json.dumps(document), receipt["id"]))

        substituted = dict(document, outputs=dict(document["outputs"], observed=["m99"]))
        substitute_id = digest(substituted)
        with database(self.project) as db, db:
            publish(db, "tool_receipts", substitute_id, substituted)
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?",
                       (json.dumps(dict(receipt=dict(substituted, id=substitute_id))), job["attempt"]))
        self.assertIn("invalid attempt result event", " ".join(review.inspect(self.project, run)["handoff"]["issues"]))

        duplicate = baseline["jobs"]["review-visible"]["observation"]["receipt"]
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?", (json.dumps(dict(receipt=duplicate)), job["attempt"]))
        issues = " ".join(review.inspect(self.project, run)["handoff"]["issues"])
        self.assertIn("duplicate receipt", issues)
        self.assertIn("stale tool receipt", issues)

        approved = specification["jobs"][2]["input"]
        legacy = invoke(self.project, CSV_ROWS, approved, dict(assignment=ticket["id"], plan_revision=ticket["revision"],
                       seat="reviewer-4", attempt=job["attempt"], revision=approved["commit"], grants={CSV_ROWS: approved}))
        self.assertIsInstance(legacy["plan_revision"], int)
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?", (json.dumps(dict(receipt=legacy)), job["attempt"]))
        self.assertIn("stale receipt plan revision", " ".join(review.inspect(self.project, run)["handoff"]["issues"]))

    def test_missing_handoff_invalidates_transitive_evidence_in_any_plan_order(self):
        ticket, specification = self.plan()
        query, download, export, visible = specification["jobs"]
        final = dict(visible, id="review-final", needs=[export["id"]])
        specification["jobs"] = [final, visible, export, query, download]
        specification["review"]["criteria"].append(dict(id="final-check", requested="Recheck dependent evidence.",
                                                       evidence=[final["id"]]))
        plan = planner.make_plan(self.project, ticket["id"], specification)
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        report = self.cli("review", run)
        self.assertEqual([item["state"] for item in report["handoff"]["criteria"]], ["passed"] * 3)

        attempt = report["handoff"]["jobs"][export["id"]]["attempt"]
        with journal.transaction(journal.location(self.project)) as db:
            events = journal.matching_events(db, run, attempt=attempt, kind="dependency-handoff")
            event, = events
            db.execute("DELETE FROM events WHERE run=? AND id=?", (run, event["id"]))
        handoff = self.cli("review", run, expected=2)["handoff"]
        self.assertEqual([item["state"] for item in handoff["criteria"]], ["unverified", "passed", "unverified"])
        self.assertIsNone(handoff["jobs"][final["id"]]["observation"])
        self.assertIn("review-export: missing, stale or duplicate prerequisite handoff", handoff["issues"])
        self.assertIn("review-final: prerequisite evidence could not be verified", handoff["issues"])

    def test_plan_rejects_self_review_or_missing_reviewer_tool_grant(self):
        ticket, specification = self.plan()
        with self.assertRaisesRegex(ValueError, "cannot own an author"):
            planner.make_plan(self.project, ticket["id"], dict(specification, review=dict(specification["review"],
                              authors=["review-export"])))
        with self.assertRaisesRegex(ValueError, "independent of the authors"):
            planner.make_plan(self.project, ticket["id"], dict(specification, review=dict(specification["review"],
                              reviewer="worker-2")))
        bad = dict(specification["jobs"][2], seat="worker-2")
        with self.assertRaisesRegex(ValueError, "Seat worker-2 does not grant"):
            planner.make_plan(self.project, ticket["id"], dict(specification, jobs=specification["jobs"][:2] + [bad]))

    def test_harness_report_digest_and_current_assignment_are_verified(self):
        ticket, specification = self.plan()
        ticket["team"]["nodes"][1]["tools"] = []
        ticket["team"]["nodes"][1]["settings"] = dict(harness="codex")
        ticket = perform(self.project, "update", ticket)
        job = dict(id="query-scope", seat="worker-2", kind="harness", instruction="Produce a candidate report",
                   paths=["src/query.sql"])
        specification["jobs"][0] = job
        del specification["review"]["reviewer"]
        specification["review"]["criteria"].append(dict(id="report", requested="Read the query worker's report.",
                                                       evidence=["query-scope"]))
        preview = self.cli("plan", ticket["id"], "--file", "-", data=specification)
        run = preview["id"]
        self.cli("plan", ticket["id"], "--file", "-", "--approve", run, data=specification)
        invocation = SimpleNamespace(kind="codex", version="test", requested={}, confirmed={}, permission_profile="test")

        def adapter_output(_invocation, *, output, started, **_options):
            self.assertTrue(started())
            output.write_bytes(b"candidate report\n")
            return "passed", None

        with mock.patch.object(process, "available", return_value=True), mock.patch.object(adapters, "probe_seat",
                return_value={"ready": True}), mock.patch.object(adapters, "prepare_adapter",
                side_effect=mock_invocation(lambda *_args, **_opts: invocation)), \
                mock.patch.object(process, "execute", side_effect=adapter_output):
            self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        report = review.inspect(self.project, run)
        self.assertEqual(report["handoff"]["issues"], [])
        self.assertEqual(report["handoff"]["criteria"][-1]["state"], "reported")
        artifact = report["handoff"]["jobs"]["query-scope"]["observation"]["report"]
        self.verdict(run, report)
        handoff_text = self.cli("review", run, "--export-handoff", report["handoff_id"], raw=True).decode("utf-8")
        self.assertIn("| `report` | **reported** |", handoff_text)
        self.assertIn(f"Report SHA-256 `{artifact['sha256']}` ({artifact['bytes']} bytes)", handoff_text)
        self.assertNotIn("candidate report", handoff_text)
        (self.project / artifact["path"]).write_bytes(b"modified artifact\n")
        self.assertIn("report or approved inputs", " ".join(review.inspect(self.project, run)["handoff"]["issues"]))
        self.assertIn("current approved", self.cli("review", run, "--export-handoff", report["handoff_id"], expected=1))
        self.assertIn("handoff changed", self.verdict(run, report, expected=1))
        perform(self.project, "update", dict(ticket, title="A later assignment revision"))
        current = review.inspect(self.project, run)
        self.assertIn("stale assignment revision", current["handoff"]["issues"])
        self.assertIn("approved project inputs changed", self.verdict(run, current, verdict="changes-requested", expected=1))
