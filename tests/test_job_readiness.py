import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import adapters, direct, planner, preparation, registration, scheduler, source
from team_builder import plan_drafts, runs
from team_builder.store import Conflict, database, perform
from tool_catalog.checks import CSV_ROWS, SCOPE, digest
from tool_catalog.registry import manage, stored


class JobReadinessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="apollo-grant-")
        self.addCleanup(temporary.cleanup)
        self.account = Path(temporary.name, "account")
        account_scope = mock.patch.object(registration, "account_state_dir", return_value=self.account)
        account_scope.start()
        self.addCleanup(account_scope.stop)
        self.project = Path(temporary.name, "project").resolve()
        self.project.mkdir()
        self.cli("prepare", "--select", "workspace", "--apply", raw=True)
        self.git("init", "-q", "--template=")
        (self.project / "rows.csv").write_text("id,name\none,One\n", encoding="utf-8")
        self.git("add", "rows.csv")
        self.git("commit", "-qm", "Disposable readiness fixture")
        self.commit = source.head(self.project)
        self.ticket = perform(self.project, "create", dict(title="Check the committed rows", profile="Custom"))
        self.job = dict(id="rows", seat="coordinator-1", kind="tool", tool=CSV_ROWS,
                        instruction="Check the committed CSV", input=dict(commit=self.commit, path="rows.csv",
                                                                           column="id", expected=["one"]))

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        result = subprocess.run(["git", "-c", "user.name=Apollo Test", "-c", "user.email=test@example.invalid", *args],
                                cwd=self.project, env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def cli(self, command, *args, spec=None, raw=False, exit_code=0):
        script = ("import sys; from pathlib import Path; root, account, *args = sys.argv[1:]; "
                  "sys.path.insert(0, root); from run_engine import registration; "
                  "registration.account_state_dir=lambda: Path(account); "
                  "from orchestrate import main; sys.argv=['orchestrate.py', *args]; sys.exit(main())")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT), str(self.account), command,
                                 "--project", str(self.project), *args], input=json.dumps(spec) if spec else None,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, exit_code, result.stderr or result.stdout)
        return (result.stdout or result.stderr) if raw or exit_code else json.loads(result.stdout)

    def plan_cli(self, *args, jobs=None, **kwargs):
        return self.cli("plan", self.ticket["id"], "--file", "-", *args,
                        spec={"jobs": jobs if jobs is not None else [self.job]}, **kwargs)

    def plan(self, *jobs):
        return planner.make_plan(self.project, self.ticket["id"], {"jobs": list(jobs) or [self.job]}, allow_unready=True)

    def test_claude_edit_is_blocked_at_preview_and_approval_through_cli_and_api(self):
        self.ticket["team"]["nodes"][0]["settings"] = dict(harness="claude", provider="anthropic")
        self.ticket = perform(self.project, "update", self.ticket)
        job = dict(id="edit", seat="coordinator-1", kind="edit", instruction="Update the committed rows",
                   paths=["rows.csv"], write_paths=["rows.csv"])
        preview = self.plan_cli(jobs=[job])
        self.assertTrue(preview["readiness"]["edit"]["approval_blocked"])
        self.assertIn("report jobs only", self.plan_cli("--approve", preview["id"], jobs=[job], exit_code=1))
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec=dict(jobs=[job]))
        result = runs.plan_inputs(self.project, args, False)
        self.assertEqual(result["id"], preview["id"])
        self.assertTrue(result["readiness"]["edit"]["approval_blocked"])
        with self.assertRaisesRegex(ValueError, "report jobs only"):
            runs.plan_inputs(self.project, dict(args, digest=result["id"]), True)

    def test_direct_preview_explains_settings_limits_and_redacts_query(self):
        seat = self.ticket["team"]["nodes"][0]
        seat["settings"] = dict(harness="direct", model="fixture-model")
        self.ticket = perform(self.project, "update", self.ticket)
        limits = dict(max_calls=2, max_input_bytes=8192, max_output_tokens=64)
        job = dict(id="report", seat=seat["id"], kind="harness", instruction="Summarize approved rows",
                   paths=["rows.csv"], retrieval_query="row identifier", direct=limits)
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec=dict(jobs=[job]))
        account = "a" * 64
        with mock.patch.object(direct, "account_revision", return_value=account):
            incomplete = runs.plan_inputs(self.project, args, False)
            report = incomplete["readiness"]["report"]
            self.assertTrue(report["approval_blocked"])
            self.assertIn("Choose provider openai", report["reason"])
            self.assertEqual(incomplete["plan"]["jobs"][0]["retrieval_query"], "row identifier")
            self.assertNotIn("task_recipients", incomplete["plan"])

            self.ticket["team"]["nodes"][0]["settings"]["provider"] = "openai"
            self.ticket = perform(self.project, "update", self.ticket)
            args["revision"] = self.ticket["revision"]
            job["retrieval_query"] = "Authorization: Bearer fixture-value"
            result = runs.plan_inputs(self.project, args, False)
            status_job, = runs.plan_view(self.plan(job))["jobs"]
            del job["retrieval_query"]
            ordinary = runs.plan_inputs(self.project, args, False)
            plan = self.plan(job)
            for pin, state in (("b" * 64, "changed"), (None, "unverified")):
                plan["jobs"][0]["direct"]["tools_sha256"] = pin
                capabilities = preparation.readiness(self.project, plan)["report"]["effective_capabilities"]
                self.assertEqual(capabilities["readiness"], "held")
                contract = capabilities["controls"]["scoped_local_tools"]
                self.assertEqual(contract["state"], state)
                self.assertNotIn("names", contract)
        self.assertNotIn("retrieval_query", status_job)
        planned_job, = result["plan"]["jobs"]
        self.assertEqual(planned_job["retrieval_query"], "[redacted]")
        self.assertEqual(planned_job["direct"]["limits"], limits)
        self.assertEqual(result["advice"]["blocked"], [])
        self.assertEqual(result["advice"]["warnings"], ["Task readiness lists the checks due at approval or Start."])
        report = result["readiness"]["report"]
        self.assertFalse(report["approval_blocked"])
        self.assertEqual(report["status"], "checks-required")
        self.assertEqual(report["requested"]["model"], "fixture-model")
        self.assertEqual(report["route"]["account_revision"], account)
        self.assertEqual(report["route"]["credential_reference"], direct.CREDENTIAL)
        self.assertEqual(report["route"]["credential_status"], "unverified")
        self.assertEqual(report["route"]["billing"], "OpenAI API account")
        capabilities = report["effective_capabilities"]
        self.assertEqual(capabilities["readiness"], "checks-required")
        self.assertEqual(capabilities["tools"], [])
        self.assertEqual(capabilities["controls"]["scoped_local_tools"], dict(
            state="not-granted", source="frozen-direct-adapter", sha256=planned_job["direct"]["tools_sha256"], names=[]))
        ordinary_job, = ordinary["plan"]["jobs"]
        ordinary_capabilities = ordinary["readiness"]["report"]["effective_capabilities"]
        self.assertEqual(ordinary_capabilities["controls"]["scoped_local_tools"], dict(
            state="pending-plan-approval", source="frozen-direct-adapter", sha256=ordinary_job["direct"]["tools_sha256"],
            names=[schema["name"] for schema in direct.tool_schemas(ordinary_job)]))

    @contextmanager
    def pause(self, module, name):
        entered, release = threading.Event(), threading.Event()
        original = getattr(module, name)

        def paused(*args, **kwargs):
            entered.set()
            if not release.wait(15):
                raise TimeoutError(f"Timed out waiting to resume {name}")
            return original(*args, **kwargs)

        with mock.patch.object(module, name, side_effect=paused):
            try:
                yield entered
            finally:
                release.set()

    def test_cli_requires_exact_selected_scope_and_repeats_without_writes(self):
        database_file = self.project / ".orchestrate" / "builder.sqlite3"
        before = database_file.read_bytes()
        pending = self.plan_cli("--prepare-job", "rows")
        self.assertEqual(pending["readiness"]["rows"]["tools"][0]["grant"], "missing")
        effective = pending["readiness"]["rows"]["effective_capabilities"]
        self.assertEqual(effective["tools"][0]["availability"]["authorized"]["state"], "not-granted")
        self.assertEqual(effective["readiness"], "held")
        self.assertEqual(effective["ambient_native"], "not-applicable")
        change, = pending["preparation"]["changes"]
        grant = change["grant"]
        self.assertEqual(grant["scope"]["files"], ["rows.csv"])
        self.assertEqual(grant["seat"], "coordinator-1")
        self.assertEqual(grant["commit"], self.commit)
        self.assertEqual(grant["input_sha256"], digest(self.job["input"]))
        self.assertEqual(grant["plan"], pending["id"])
        self.assertIn("does not grant", self.plan_cli("--approve", pending["id"], exit_code=1))
        self.assertFalse(self.account.exists())
        digest_arg = pending["preparation"]["digest"]
        bad_scope = dict(self.job, input=dict(self.job["input"], expected=["another"]))
        self.assertIn("preview changed", self.plan_cli("--prepare-job", "rows", "--apply-grant", digest_arg,
                                                       "--grant", change["selection"], jobs=[bad_scope], exit_code=1))
        self.assertEqual(database_file.read_bytes(), before)
        args = ("--prepare-job", "rows", "--apply-grant", digest_arg, "--grant", change["selection"])
        prepared = self.plan_cli(*args)
        self.assertEqual(prepared["preparation"]["applied"], [change])
        self.assertEqual(prepared["id"], pending["id"])
        self.assertTrue(prepared["readiness"]["rows"]["ready"])
        effective = prepared["readiness"]["rows"]["effective_capabilities"]
        self.assertEqual(effective["tools"][0]["availability"]["authorized"]["state"], "prepared-job")
        self.assertEqual(effective["tools"][0]["availability"]["observed"]["state"], "unknown")
        applied = database_file.read_bytes()
        self.assertEqual(self.plan_cli("--prepare-job", "rows")["preparation"]["changes"], [])
        self.assertEqual(self.plan_cli(*args)["preparation"]["applied"], [])
        self.assertEqual(database_file.read_bytes(), applied)
        self.assertEqual(perform(self.project, "get", {"id": self.ticket["id"]})["team"]["nodes"][0]["tools"], [])
        self.assertTrue(self.plan_cli("--approve", pending["id"])["approved"])
        actual = self.cli("run", pending["id"])
        self.assertEqual(actual["state"], "completed")
        self.assertEqual(actual["jobs"]["rows"]["attempts"][0]["result"]["receipt"]["input_sha256"],
                         grant["input_sha256"])

    def test_capability_cli_uses_exact_metadata_actions(self):
        request = dict(team=[], seat=[], task=[], approved=True)
        self.assertEqual(self.cli("capability", "shared-guidance-compose", "--file", "-", spec=request),
                         runs.perform(self.project, "shared-guidance-compose", request))
        self.cli("capability", "shared-guidance-compose", "--file", "-", spec=dict(request, approved=False), exit_code=1)
        self.cli("capability", "shared-guidance-compose", "--file", "-", spec=dict(request, extra=True), exit_code=1)
        self.assertFalse(self.account.exists())

    def test_unregistered_pin_and_unresolved_prerequisite_stay_held(self):
        jobs = [dict(self.job, tool="unregistered@1.0.0"), dict(self.job, id="second", needs=["unplanned"])]
        result = self.plan_cli(jobs=jobs)
        self.assertEqual(result["readiness"]["rows"]["tools"][0]["status"], "unverified")
        self.assertEqual(result["readiness"]["second"]["dependencies"], [{"job": "unplanned", "status": "unresolved"}])
        for key in ("rows", "second"):
            report = self.plan_cli("--prepare-job", key, jobs=jobs)["preparation"]
            self.assertFalse(report["ready"])
            self.assertIsNone(report["digest"])
        self.assertIn("not registered", self.plan_cli("--approve", result["id"], jobs=jobs, exit_code=1))
        self.assertFalse(self.account.exists())

    def test_changed_saved_draft_refuses_old_preview_even_after_restoring_contents(self):
        spec = {"jobs": [self.job]}
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"])
        prior = plan_drafts.save(self.project, args["assignment"], args["revision"], 0, spec)
        visible = runs.perform(self.project, "plan", args)
        args.update(job="rows", plan_id=visible["id"])
        preview = runs.perform(self.project, "prepare-job", args)
        change = dict(args, digest=preview["digest"], selection=preview["changes"][0]["selection"])
        newer = plan_drafts.save(self.project, args["assignment"], args["revision"], prior["revision"],
                                 {"jobs": [dict(self.job, instruction="Changed work")]})
        plan_drafts.save(self.project, args["assignment"], args["revision"], newer["revision"], spec)
        with self.assertRaisesRegex(Conflict, "preview changed"):
            runs.perform(self.project, "prepare-job", change)
        with self.assertRaisesRegex(Conflict, "draft changed"):
            preparation.prepare(self.project, self.plan(), "rows", approval=preview["digest"],
                                selection=change["selection"], draft_revision=prior["revision"])
        self.assertFalse(planner.readiness(self.plan(), self.project)["rows"]["ready"])

    def test_browser_grant_preview_and_apply_require_the_displayed_plan(self):
        candidate = manage(self.project, "prepare", {"instruction": "list removed CLI options"})
        tool = manage(self.project, "approve", {"digest": candidate["digest"]})["registered"]
        job = dict(self.job, tool=tool, input={"before": ["--one"], "after": ["--one"]})
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec={"jobs": [job]})
        visible = runs.perform(self.project, "plan", args)
        args.update(job="rows", plan_id=visible["id"])
        grant = runs.perform(self.project, "prepare-job", args)
        database_file = self.project / ".orchestrate" / "builder.sqlite3"
        before = database_file.read_bytes()
        self.git("commit", "--allow-empty", "-qm", "New project commit")
        for approval in ({}, dict(digest=grant["digest"], selection=grant["changes"][0]["selection"])):
            with self.assertRaisesRegex(Conflict, "Preview the current plan"):
                runs.perform(self.project, "prepare-job", {**args, **approval})
        self.assertEqual(database_file.read_bytes(), before)

    def test_browser_preserves_exact_relative_paths_and_redacts_free_text(self):
        paths = ["app/(portal)/public/one.csv", "app/(portal)/private/two.csv"]
        job = dict(self.job, tool=SCOPE, instruction="Use /home/fixture/private.txt",
                   input=dict(base=self.commit, head=self.commit, allowed=paths))
        args = dict(assignment=self.ticket["id"], revision=self.ticket["revision"], spec={"jobs": [job]})
        visible = runs.perform(self.project, "plan", args)
        self.assertEqual(visible["readiness"]["rows"]["scope"]["allowed_paths"], paths)
        self.assertIn("[local path redacted]", visible["plan"]["jobs"][0]["instruction"])
        prepared = runs.perform(self.project, "prepare-job", dict(args, job="rows", plan_id=visible["id"]))
        self.assertEqual(prepared["changes"][0]["grant"]["scope"]["allowed_paths"], paths)

    def test_concurrent_save_completes_during_a_readiness_probe(self):
        report = dict(id="report", seat="coordinator-1", kind="harness", paths=["rows.csv"], instruction="Read the CSV")
        plan = self.plan(self.job, report)
        with ThreadPoolExecutor(1) as pool:
            with self.pause(adapters, "probe_seat") as entered:
                result = pool.submit(planner.readiness, plan, self.project)
                self.assertTrue(entered.wait(10))
                saved = plan_drafts.save(self.project, self.ticket["id"], self.ticket["revision"], 0,
                                         {"jobs": [self.job]})
                self.assertEqual(saved["revision"], 1)
            self.assertIn("report", result.result(timeout=10))

    def test_concurrent_save_invalidates_preparation_after_git_check(self):
        revision = self.ticket["revision"]
        ticket = self.ticket["id"]
        draft = plan_drafts.save(self.project, ticket, revision, 0, {"jobs": [self.job]})
        plan = self.plan()
        preview = preparation.prepare(self.project, plan, "rows", draft_revision=draft["revision"])
        with ThreadPoolExecutor(1) as pool:
            with self.pause(preparation, "tool_inputs") as entered:
                result = pool.submit(preparation.prepare, self.project, plan, "rows", approval=preview["digest"],
                                     selection="grant-tool", draft_revision=draft["revision"])
                self.assertTrue(entered.wait(10))
                plan_drafts.save(self.project, ticket, revision, draft["revision"],
                                 {"jobs": [dict(self.job, instruction="Inspect the revised scope")]})
            with self.assertRaisesRegex(Conflict, "draft changed"):
                result.result(timeout=10)
        self.assertEqual(planner.readiness(plan, self.project)["rows"]["tools"][0]["grant"], "missing")

    def test_prepare_rechecks_head_after_waiting_for_the_project_writer(self):
        plan = self.plan()
        preview = preparation.prepare(self.project, plan, "rows")
        initial_head_checked = threading.Event()
        require_head = preparation.require_head

        def observe_head(*args):
            require_head(*args)
            initial_head_checked.set()

        with ThreadPoolExecutor(1) as pool, mock.patch.object(preparation, "require_head", side_effect=observe_head):
            with database(self.project) as db:
                db.execute("BEGIN IMMEDIATE")
                result = pool.submit(preparation.prepare, self.project, plan, "rows", approval=preview["digest"],
                                     selection="grant-tool")
                self.assertTrue(initial_head_checked.wait(10))
                self.git("commit", "--allow-empty", "-qm", "HEAD moved during the writer wait")
            with self.assertRaisesRegex(Conflict, "project HEAD changed"):
                result.result(timeout=10)
        self.assertEqual(planner.readiness(plan, self.project)["rows"]["tools"][0]["grant"], "missing")

    def test_concurrent_save_and_grant_removal_during_evaluation(self):
        plan = self.plan()
        run = digest(plan)
        preview = preparation.prepare(self.project, plan, "rows")
        preparation.prepare(self.project, plan, "rows", approval=preview["digest"], selection="grant-tool")
        with ThreadPoolExecutor(1) as pool:
            with self.pause(scheduler, "evaluate") as entered:
                result = pool.submit(scheduler.run_tool, self.project, plan, run, plan["jobs"][0], "a-save")
                self.assertTrue(entered.wait(10))
                plan_drafts.save(self.project, self.ticket["id"], self.ticket["revision"], 0, {"jobs": [self.job]})
            passed, published = result.result(timeout=10)
            self.assertTrue(passed)
            self.assertEqual(manage(self.project, "receipt", {"id": published["id"]})["attempt"], "a-save")

            with self.pause(scheduler, "evaluate") as entered:
                result = pool.submit(scheduler.run_tool, self.project, plan, run, plan["jobs"][0], "a-revoked")
                self.assertTrue(entered.wait(10))
                with database(self.project) as db:
                    db.execute(f"DELETE FROM {preparation.TABLE}")
            with self.assertRaisesRegex(ValueError, "does not grant"):
                result.result(timeout=10)
        with database(self.project, read_only=True) as db:
            keys = db.execute("SELECT key FROM tool_receipts").fetchall()
            self.assertEqual(keys, [(published["id"],)])
            self.assertEqual(stored(db, "tool_receipts", published["id"])["plan_revision"], run)

    def test_changed_pin_and_grant_hold_an_already_approved_job(self):
        candidate = manage(self.project, "prepare", {"instruction": "list removed CLI options"})
        tool = manage(self.project, "approve", {"digest": candidate["digest"]})["registered"]
        self.job.update(tool=tool, input={"before": ["--one"], "after": ["--one"]})
        preview = self.plan_cli("--prepare-job", "rows")
        prep = preview["preparation"]
        self.plan_cli("--prepare-job", "rows", "--apply-grant", prep["digest"], "--grant", "grant-tool")
        self.plan_cli("--approve", preview["id"])
        with database(self.project) as db:
            db.execute(f"UPDATE {preparation.TABLE} SET document = '{{}}'")
        self.assertIn("grant changed", self.plan_cli("--approve", preview["id"], exit_code=1))
        with database(self.project) as db:
            changed = dict(candidate["tool"], dependencies=["External runtime"])
            db.execute("UPDATE tool_registry SET document = ? WHERE key = ?", (json.dumps(changed), tool))
        run = json.loads(self.cli("run", preview["id"], exit_code=1))
        self.assertEqual(run["jobs"]["rows"]["attempts"], [])
        self.assertIn("contract changed", run["jobs"]["rows"]["reason"])
        ready = self.plan_cli("--prepare-job", "rows")
        self.assertEqual(ready["readiness"]["rows"]["requirements"],
                         [{"name": "External runtime", "status": "unverified"}])
        self.assertFalse(ready["preparation"]["changes"])
        self.assertIn("Unverified catalog dependencies", self.plan_cli("--approve", ready["id"], exit_code=1))
