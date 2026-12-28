import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # Also exercised through Python's isolated test runner.

from run_engine import adapters, claude, journal, planner, process, provider_keys, recovery, registration, review, scheduler, trace
from team_builder import plan_drafts, runs
from team_builder.model import new_seat, validate_team
from team_builder.store import perform
from tests import patched_environment
from tests.codex_fixture import help_result, mock_cli, schema_result, script_help
from tool_catalog.checks import SCOPE, digest
from tool_catalog.registry import manage


class RunEngineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="apollo-engine-")
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name).resolve()
        self.codex_fixture = mock_cli(self, self.workspace)
        self.account = self.workspace / "account-state"
        patch = mock.patch.object(registration, "account_state_dir", return_value=self.account)
        patch.start()
        self.addCleanup(patch.stop)
        self.prepare(self.workspace)
        self.project = self.new_project("first")

    def clear_synthetic_auth_hold(self, harness):
        # Independent scenarios share the fixture registry. Explicitly settle
        # the earlier sign-in failure before exercising another launch.
        from run_engine import usage_limits
        route = "native/" + harness
        held = usage_limits.status(self.project)["holds"][route]
        self.assertEqual(held["reason"], "authentication")
        usage_limits.clear(route, held["version"])

    def prepare(self, project):
        subprocess.run([sys.executable, "-I", str(ROOT / "orchestrate.py"), "prepare", "--project", str(project),
                        "--select", "workspace", "--apply"], check=True, stdout=subprocess.DEVNULL)

    def git(self, project, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", "-c", "user.name=Apollo Test", "-c", "user.email=test@example.invalid",
                                        *args], cwd=project, env=env, text=True).strip()

    def new_project(self, name):
        project = self.workspace / name
        project.mkdir()
        self.prepare(project)
        self.git(project, "init", "-q", "--template=")
        (project / "fixture.json").write_text('{"before":["--format"],"after":["--format"]}', encoding="utf-8")
        (project / "source.txt").write_text("approved source", encoding="utf-8")
        self.git(project, "add", "fixture.json", "source.txt")
        self.git(project, "commit", "-qm", "approved fixture")
        return project

    def scope_job(self, project=None, job="scope", seat="local-check", *, needs=()):
        rev = self.git(project or self.project, "rev-parse", "HEAD")
        return dict(id=job, seat=seat, kind="tool", instruction="Check approved source paths",
                    tool=SCOPE, input=dict(base=rev, head=rev, allowed=["source.txt"]), needs=list(needs))

    def assignment(self, project=None, profile="Checks only"):
        return perform(project or self.project, "create", dict(title="Keep --format supported", profile=profile,
                                                              criteria="No CLI flag removed from fixture"))

    def preview(self, ticket, jobs, project=None, **opts):
        spec = dict(jobs=jobs, satisfaction=opts.pop("satisfaction", []))
        return planner.make_plan(project or self.project, ticket["id"], spec, **opts)

    def approve(self, plan, project=None):
        run = digest(plan)
        journal.save_approval(project or self.project, plan, run)
        return run

    def child(self, code, *arguments):
        prefix = ("import sys; from pathlib import Path; root, account, project, executable, *args=sys.argv[1:]; "
                  "sys.path.insert(0,root); from run_engine import registration; "
                  "registration.account_state_dir=lambda: Path(account); project=Path(project); "
                  "from tests.codex_fixture import fixture_overrides; fixture=fixture_overrides(Path(executable))\n")
        return subprocess.Popen([sys.executable, "-I", "-B", "-c", prefix + code,
                                 str(ROOT), str(self.account), str(self.project), str(self.codex_fixture), *arguments],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def run_cli(self, run, *args, code=0):
        child = self.child("from orchestrate import main\n"
                           "sys.argv=['orchestrate.py','run',args[0],'--project',str(project),*args[1:]]\n"
                           "sys.exit(main())", run, *args)
        stdout, stderr = child.communicate(timeout=20)
        self.assertEqual(child.returncode, code, stderr or stdout)
        return json.loads(stdout)

    def wait_for(self, check, child=None):
        expire = time.monotonic() + 15
        while time.monotonic() < expire:
            if check():
                return
            if child is not None and child.poll() is not None:
                self.fail(child.communicate())
            time.sleep(0.03)
        self.fail("Timed out waiting for fixture work to begin")

    def test_cli_preview_approval_dispatch_and_cursor(self):
        ticket, spec = self.assignment(), dict(jobs=[self.scope_job()])

        def cli(*args, expected=0, document=None):
            script = ("import sys; from pathlib import Path; root, state, *args=sys.argv[1:]; "
                      "sys.path.insert(0,root); from run_engine import registration; "
                      "registration.account_state_dir=lambda: Path(state); "
                      "from orchestrate import main; sys.argv=['orchestrate.py', *args]; sys.exit(main())")
            completed = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT), str(self.account),
                                        args[0], "--project", str(self.project), *args[1:]], capture_output=True, text=True,
                                       input=json.dumps(document) if document else None, timeout=20)
            self.assertEqual(completed.returncode, expected, completed.stderr)
            return json.loads(completed.stdout) if completed.stdout else completed.stderr

        preview = cli("plan", ticket["id"], "--file", "-", document=spec)
        run = preview["id"]
        self.assertFalse(preview["approved"])
        self.assertEqual(preview["workspace_registry"], str(self.account / "workspaces.sqlite3"))
        self.assertFalse(self.account.exists())
        self.assertFalse((self.project / ".orchestrate" / "runs" / "execution.sqlite3").exists())
        cli("run", run, expected=1)
        cli("plan", ticket["id"], "--file", "-", "--approve", "0" * 64, document=spec, expected=1)
        self.assertTrue(cli("plan", ticket["id"], "--file", "-", "--approve", run, document=spec)["approved"])
        self.assertTrue((self.account / "workspaces.sqlite3").is_file())
        actual = cli("run", run)
        self.assertEqual(actual["state"], "completed")
        receipt = actual["jobs"]["scope"]["attempts"][0]["result"]["receipt"]
        self.assertEqual(receipt["plan_revision"], run)
        self.assertEqual(receipt["revision"], preview["plan"]["commit"])
        self.assertEqual(receipt["seat"], "local-check")
        self.assertEqual(cli("tool", "receipt", receipt["id"]), {k: v for k, v in receipt.items() if k != "id"})
        cursor = actual["events"][-2]["cursor"]
        incremental = cli("run", run, "--status", "--after", str(cursor))
        self.assertEqual(incremental["events"], actual["events"][-1:])
        self.assertEqual(cli("run", run), actual)

    def test_500_seats_and_useful_jobs_can_be_saved_approved_and_inspected(self):
        draft = self.assignment(profile="Custom")
        team = draft["team"]
        team["nodes"].extend(new_seat("worker", f"worker-{n}", "coordinator-1") for n in range(2, 501))
        team.update(slots=500, next_id=501)
        for seat in team["nodes"]:
            seat["tools"] = [SCOPE]
        with self.assertRaisesRegex(ValueError, "at most 500 seats"):
            validate_team(dict(team, nodes=[*team["nodes"], new_seat("worker", "extra", "coordinator-1")]))
        with self.assertRaisesRegex(ValueError, "between 1 and 500"):
            validate_team(dict(team, slots=501))
        ticket = perform(self.project, "update", draft)
        sample = self.scope_job()
        jobs = [dict(sample, id=f"check-{n}", seat=seat["id"], instruction="檢查已核准範圍 " * 100)
                for n, seat in enumerate(ticket["team"]["nodes"], 1)]
        jobs[-1]["needs"] = [job["id"] for job in jobs[:-1]]
        spec = dict(jobs=jobs)
        assignment, revision = ticket["id"], ticket["revision"]
        draft_size = len(json.dumps(spec, ensure_ascii=False).encode("utf-8"))
        self.assertGreater(draft_size, 1024 * 1024)
        saved = plan_drafts.save(self.project, assignment, revision, 0, spec)
        self.assertEqual(plan_drafts.spec_for_plan(self.project, assignment), saved)
        too_many = dict(jobs=[*jobs, dict(sample, id="extra")])
        with self.assertRaisesRegex(ValueError, "up to 500 jobs"):
            plan_drafts.save(self.project, assignment, revision, 1, too_many)
        with self.assertRaisesRegex(ValueError, "one to 500 useful jobs"):
            planner.make_plan(self.project, assignment, too_many)
        for caps in (dict(workspace_slots=501), dict(workspace_slots=499, project_slots=500)):
            with self.subTest(caps=caps), self.assertRaisesRegex(ValueError, "workspace slots <= 500"):
                planner.make_plan(self.project, assignment, spec, **caps)

        default = planner.make_plan(self.project, assignment, spec)
        self.assertEqual((default["workspace_slots"], default["project_slots"], default["run_slots"]), (2, 2, 500))
        plan = planner.make_plan(self.project, assignment, saved["spec"], workspace_slots=500, project_slots=500)
        run = digest(plan)
        journal.save_approval(self.project, plan, run, draft_revision=saved["revision"])
        status = runs.read_status(self.project, run)
        self.assertEqual(len(status["jobs"]), 500)
        self.assertEqual(len(status["plan"]["assignment"]["seats"]), 500)
        self.assertEqual(status["capacity"], {scope: dict(active=0, limit=500)
                                             for scope in ("workspace", "project", "run")})
        self.assertEqual(len(trace.read(self.project, run)["ordering"][-1]["requires"]), 499)
        with self.assertRaisesRegex(ValueError, "already configured as 500"):
            planner.make_plan(self.project, assignment, spec, workspace_slots=499)

    def test_simultaneous_check_completions_publish_distinct_receipts(self):
        count = 12
        ticket = self.assignment(profile="Custom")
        team = ticket["team"]
        team["nodes"].extend(new_seat("worker", f"worker-{n}", "coordinator-1") for n in range(2, count + 1))
        team.update(slots=count, next_id=count + 1)
        candidate = manage(self.project, "prepare", {"instruction": "list removed CLI options"})
        pin = manage(self.project, "approve", {"digest": candidate["digest"]})["registered"]
        jobs = []
        for seat in team["nodes"]:
            seat["tools"] = [pin]
            flag = "--" + seat["id"]
            jobs.append(dict(id=seat["id"], seat=seat["id"], kind="tool", instruction="Check " + flag,
                             tool=pin, input=dict(before=[flag], after=[flag, "--format"])))
        ticket = perform(self.project, "update", ticket)
        run = self.approve(self.preview(ticket, jobs, workspace_slots=count, project_slots=count))
        evaluate = scheduler.evaluate
        gate = threading.Barrier(count, timeout=30)

        def finish_together(*args):
            gate.wait()
            return evaluate(*args)

        with mock.patch.object(scheduler, "evaluate", finish_together):
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed")
        receipts = {job["attempts"][0]["result"]["receipt"]["id"] for job in result["jobs"].values()}
        self.assertEqual(len(receipts), count)
        starts = [e["details"]["active"]["run"] for e in result["events"] if e["kind"] == "attempt-started"]
        self.assertEqual(max(starts), count)

    def test_stale_assignment_or_git_commit_cannot_start(self):
        ticket = self.assignment()
        run = self.approve(self.preview(ticket, [self.scope_job()]))
        perform(self.project, "update", dict(ticket, title="Edited assignment"))
        with self.assertRaisesRegex(ValueError, "assignment changed"):
            scheduler.execute(self.project, run)
        self.assertEqual(journal.status(self.project, run)["state"], "approved")
        self.git(self.project, "commit", "--allow-empty", "-qm", "second commit")
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            scheduler.execute(self.project, run)
        self.assertEqual(len(journal.status(self.project, run)["events"]), 1)

    def test_inputs_changed_while_waiting_for_admission_require_a_new_plan(self):
        for change in ("assignment", "HEAD"):
            with self.subTest(change=change):
                ticket = self.assignment()
                run = self.approve(self.preview(ticket, [self.scope_job()]))
                transaction = journal.transaction
                changed = False

                def change_before_admission(workspace):
                    nonlocal changed
                    if not changed:
                        changed = True
                        if change == "assignment":
                            perform(self.project, "update", dict(ticket, title="Edited while starting run"))
                        else:
                            self.git(self.project, "commit", "--allow-empty", "-qm", "New HEAD while starting run")
                    return transaction(workspace)

                with mock.patch.object(journal, "transaction", side_effect=change_before_admission):
                    with self.assertRaisesRegex(ValueError, change + " changed"):
                        scheduler.execute(self.project, run)
                status = journal.status(self.project, run)
                self.assertEqual(status["state"], "approved")
                self.assertEqual(status["jobs"]["scope"]["attempts"], [])
                self.assertEqual([item["kind"] for item in status["events"]], ["plan-approved"])

    def test_real_seat_named_local_check_still_requires_tool_grants(self):
        ticket = self.assignment(profile="Custom")
        ticket["team"]["nodes"][0]["id"] = "local-check"
        ticket = perform(self.project, "update", ticket)
        job = self.scope_job()
        with self.assertRaisesRegex(ValueError, "Seat local-check does not grant"):
            self.preview(ticket, [job])
        # Approvals made before the planner enforced the grant must also fail closed.
        with mock.patch.object(planner, "require_tool_grant"):
            old_run = self.approve(self.preview(ticket, [job]))
        with mock.patch.object(scheduler, "evaluate") as evaluate:
            result = scheduler.execute(self.project, old_run)
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["jobs"]["scope"]["attempts"], [])
        evaluate.assert_not_called()

        ticket["team"]["nodes"][0]["tools"] = [SCOPE]
        ticket = perform(self.project, "update", ticket)
        run = self.approve(self.preview(ticket, [job]))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")

    def test_scope_requires_real_commits_before_admission(self):
        ticket = self.assignment()
        job = self.scope_job()
        missing = "f" * len(job["input"]["base"])
        with self.assertRaisesRegex(ValueError, "existing Git commit"):
            self.preview(ticket, [dict(job, input=dict(job["input"], base=missing))])
        plan = self.preview(ticket, [job])
        run = self.approve(plan)
        with mock.patch.object(planner.source, "require_commit", side_effect=ValueError("Commit unavailable")):
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["jobs"]["scope"]["state"], "blocked")
        self.assertEqual(result["jobs"]["scope"]["reason"], "Commit unavailable")
        self.assertEqual(result["jobs"]["scope"]["attempts"], [])

    def test_csv_satisfaction_uses_the_commit_containing_its_criteria(self):
        ticket = self.assignment()
        (self.project / "members.csv").write_text("id\nm01\n", encoding="utf-8")
        gate = dict(id="gate", seat="local-check", kind="tool", instruction="Check member IDs",
                    tool="csv-rows@1.0.0", input_file="criteria.json")
        for expected, satisfied in ((["m01"], True), (["m02"], False)):
            with self.subTest(expected=expected):
                (self.project / "criteria.json").write_text(json.dumps(dict(
                    path="members.csv", column="id", expected=expected)), encoding="utf-8")
                self.git(self.project, "add", "members.csv", "criteria.json")
                self.git(self.project, "commit", "-qm", "Record member criteria")
                plan = self.preview(ticket, [gate, self.scope_job()], satisfaction=["gate"])
                self.assertEqual(plan["jobs"][0]["inputs"]["commit"], plan["commit"])
                result = scheduler.execute(self.project, self.approve(plan))
                self.assertEqual(result["state"], "satisfied" if satisfied else "completed")
                self.assertEqual(len(result["jobs"]["scope"]["attempts"]), 0 if satisfied else 1)

    def test_satisfaction_validates_committed_input_and_starts_no_harness_or_probe(self):
        ticket = self.assignment(profile="Delivery")
        proposal = manage(self.project, "prepare", {"instruction": "list removed CLI options"})
        ref = manage(self.project, "approve", {"digest": proposal["digest"]})["registered"]
        ticket["team"]["nodes"][0]["tools"] = [ref]
        ticket["team"]["nodes"][1]["settings"] = {"harness": "codex"}
        ticket = perform(self.project, "update", ticket)
        check = dict(id="criterion", seat="coordinator-1", kind="tool", instruction="Verify no flags removed",
                     tool=ref, input_file="fixture.json")
        report = dict(id="report", seat="worker-2", kind="harness", instruction="Suggest handling removed flags",
                      paths=["source.txt"])
        ad_hoc = dict(id="bad", seat="coordinator-1", kind="tool", tool=ref, instruction="Ad hoc flags",
                      input={"before": ["--x"], "after": ["--x"]})
        with self.assertRaisesRegex(ValueError, "Satisfaction requires"):
            self.preview(ticket, [ad_hoc, report], satisfaction=["bad"])
        plan = self.preview(ticket, [check, report], satisfaction=["criterion"])
        (self.project / "fixture.json").write_text('{"before":["--format"],"after":[]}', encoding="utf-8")
        run = self.approve(plan)
        with mock.patch.object(adapters, "probe_seat") as probe, mock.patch.object(process, "execute") as launch:
            result = scheduler.execute(self.project, run)
        probe.assert_not_called()
        launch.assert_not_called()
        self.assertEqual(result["state"], "satisfied")
        self.assertEqual(result["jobs"]["report"]["state"], "skipped")
        self.assertEqual(result["jobs"]["report"]["attempts"], [])
        self.assertNotIn("attempt-dispatched", [e["kind"] for e in result["events"]])

    def test_blocked_seat_preserves_independent_receipts_and_handoff(self):
        ticket = self.assignment(profile="Delivery")
        for seat in ticket["team"]["nodes"][:2]:
            seat["tools"] = [SCOPE]
        ticket["team"]["nodes"][2]["settings"] = {"harness": "unsupported"}
        ticket = perform(self.project, "update", ticket)
        report = dict(id="report", seat="worker-3", kind="harness", instruction="Prepare source report", paths=["source.txt"])
        plan = self.preview(ticket, [report, self.scope_job(job="first", seat="coordinator-1"),
                                     self.scope_job(job="next", seat="worker-2", needs=["first"])])
        with mock.patch.object(process, "available", return_value=True):
            result = scheduler.execute(self.project, self.approve(plan))
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["jobs"]["report"]["attempts"], [])
        self.assertEqual(result["jobs"]["next"]["state"], "passed")
        handoff = next(e for e in result["events"] if e["kind"] == "dependency-handoff")
        dependency = result["jobs"]["first"]["attempts"][0]
        self.assertEqual(handoff["details"]["inputs"], [dict(job="first", attempt=dependency["id"],
                                                               receipt=dependency["result"]["receipt"]["id"])])

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_posix_native_codex_fixture_routes_report_through_scheduler(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        cli = self.workspace / "codex"
        cli.write_text(script_help(f"#!{sys.executable}\n" +
                       "import sys\nfrom pathlib import Path\n"
                       "if sys.argv[1:] == ['--version']:\n print('codex-cli " + adapters.CODEX_VERSION + "')\n"
                       "elif sys.argv[1:] == ['login', 'status']:\n print('Logged in using ChatGPT')\n"
                       "else:\n"
                       " assert '--ignore-user-config' in sys.argv and '--ephemeral' in sys.argv\n"
                       " assert 'approved source' in sys.stdin.read()\n"
                       " output = Path(sys.argv[sys.argv.index('--output-last-message') + 1])\n"
                       " output.write_text('Synthetic report from approved source', encoding='utf-8')\n"),
                       encoding="utf-8")
        cli.chmod(0o700)
        codex_home = self.workspace / "codex-home"
        codex_home.mkdir()
        job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source",
                   paths=["source.txt"], timeout_seconds=8)
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(cli), "CODEX_HOME": str(codex_home)}):
            plan = self.preview(ticket, [job])
            self.assertEqual(planner.readiness(plan, self.project)["report"]["status"], "checks-required")
            run = self.approve(plan)
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["jobs"]["report"]["state"], "passed", result)
        attempt = result["jobs"]["report"]["attempts"][0]
        self.assertEqual((scheduler.attempt_path(self.project, run, attempt["id"]) / "candidate.txt").read_text(),
                         "Synthetic report from approved source")
        with journal.connection(journal.location(self.project)) as db:
            evidence = db.execute("SELECT evidence FROM attempts WHERE id=?", (attempt["id"],)).fetchone()[0]
        self.assertTrue(evidence.startswith("posix-group-v1:"))
        self.assertTrue(process.attempt_stopped(attempt["id"], evidence))
        self.assertTrue(any(event["kind"] == "attempt-dispatched" and event["attempt"] == attempt["id"]
                            for event in result["events"]))

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_codex_final_gate_refuses_policy_drift_before_vendor_payload(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        cli = self.workspace / "codex"
        marker = self.workspace / "vendor-received-input"
        cli.write_text(script_help(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                       "if sys.argv[1:] == ['--version']:\n print('codex-cli " + adapters.CODEX_VERSION + "')\n"
                       "elif sys.argv[1:] == ['login', 'status']:\n print('Logged in using ChatGPT')\n"
                       f"else:\n Path({str(marker)!r}).touch()\n"), encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source",
                   paths=["source.txt"], timeout_seconds=8)
        original = process.execute
        def changed(invocation, **options):
            (home / "AGENTS.md").touch()
            return original(invocation, **options)
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(cli), "CODEX_HOME": str(home)}), \
                mock.patch.object(process, "execute", side_effect=changed):
            run = self.approve(self.preview(ticket, [job]))
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["jobs"]["report"]["state"], "blocked", result)
        self.assertIn("Global Codex instructions", result["jobs"]["report"]["reason"])
        self.assertFalse(marker.exists())
        self.assertFalse(any(e["kind"] == "attempt-dispatched" for e in result["events"]))

    def test_interrupted_dispatch_pin_mismatch_retains_lease(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="codex")
        ticket = perform(self.project, "update", ticket)
        job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source", paths=["source.txt"])
        run = self.approve(self.preview(ticket, [job]))
        workspace = journal.location(self.project)
        plan, admission = scheduler.start_run(self.project, workspace, run)
        attempt = scheduler.claim(workspace, run, plan, plan["jobs"][0], admission)
        scheduler.begin_work(workspace, attempt, plan["jobs"][0], admission)
        self.assertTrue(scheduler.dispatch_started(workspace, run, plan["jobs"][0], attempt, admission, {}))
        scheduler.close_run(workspace, run, "interrupted", admission)
        with journal.transaction(workspace) as db:
            event, = journal.matching_events(db, run, attempt=attempt, kind="attempt-dispatched")
            original = journal.encoded(event)
            event["details"]["lifecycle"]["sha256"] = "0" * 64
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        status = journal.status(self.project, run)
        with mock.patch.object(process, "owner_state", return_value="stopped"), \
                mock.patch.object(process, "attempt_stopped", return_value=True) as exited:
            blocked = recovery.control(self.project, run, "recover", revision=status["revision"], dispatch=False)
            self.assertEqual(blocked["control"]["outcome"], "unknown")
            exited.assert_not_called()
            with journal.transaction(workspace) as db:
                db.execute("UPDATE events SET document=? WHERE id=?", (original, event["id"]))
            restored = recovery.control(self.project, run, "recover", revision=blocked["revision"], dispatch=False)
        self.assertEqual(restored["control"]["outcome"], "accepted")
        self.assertEqual(restored["state"], "paused")

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_managed_copilot_acp_report_through_scheduler(self):
        from run_engine import integration
        from tests.test_acp_stdio import FIXTURE

        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="copilot", provider="native")
        ticket = perform(self.project, "update", ticket)
        cli = self.workspace / "copilot"
        fixture = FIXTURE.replace("mode = sys.argv[1]", """if sys.argv[1:] == ['--version']:
    assert os.environ.get('COPILOT_AUTO_UPDATE') == 'false'
    assert 'COPILOT_PROVIDER_API_KEY' not in os.environ
    print('copilot 1.2.3'); sys.exit(0)
assert '--available-tools=ask_user' in sys.argv and '--sync-session=off' in sys.argv
assert '--deny-tool=read,write,shell,url,memory' in sys.argv
assert 'COPILOT_ALLOW_ALL' not in os.environ
assert os.environ.get('COPILOT_PROVIDER_API_KEY') == 'synthetic-native-secret'
assert os.environ.get('COPILOT_AUTO_UPDATE') == 'false'
assert not any(os.path.exists(os.path.join(parent, '.git')) for parent in [os.getcwd(), os.path.dirname(os.getcwd()), '/tmp'])
mode = 'success'""").replace("== 'approved fixture'", ".find('approved source') >= 0")
        cli.write_text(f"#!{sys.executable}\n" + fixture, encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "copilot-home"
        home.mkdir()
        job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source",
                   paths=["source.txt"], timeout_seconds=8)
        with patched_environment({"APOLLO_COPILOT_EXECUTABLE": str(cli), "APOLLO_COPILOT_ACP_VERSION": "1.2.3",
                                  "COPILOT_HOME": str(home), "COPILOT_PROVIDER_API_KEY": "synthetic-native-secret",
                                  "COPILOT_ALLOW_ALL": "true"}):
            plan = self.preview(ticket, [job])
            self.assertEqual(plan["jobs"][0]["native_profile"], integration.copilot_profile())
            with patched_environment({"COPILOT_HOME": str(self.workspace / "different-home")}):
                self.assertFalse(planner.readiness(plan, self.project)["report"]["ready"])
            self.assertNotIn(str(home), repr(plan["jobs"][0]["native_profile"]))
            report = planner.readiness(plan, self.project)["report"]
            self.assertTrue(report["ready"], report)
            self.assertIsNone(report["confirmed"]["provider"])
            run = self.approve(plan)
            result = scheduler.execute(self.project, run)
            # An already frozen plan cannot silently launch a replaced CLI.
            cli.write_text(cli.read_text() + "\n# replacement\n", encoding="utf-8")
            self.assertFalse(planner.readiness(plan, self.project)["report"]["ready"])
        self.assertEqual(result["jobs"]["report"]["state"], "passed", result)
        attempt = result["jobs"]["report"]["attempts"][0]
        self.assertEqual((scheduler.attempt_path(self.project, run, attempt["id"]) / "candidate.txt").read_bytes(),
                         "Candidate result \u2211".encode())
        with journal.connection(journal.location(self.project)) as db:
            evidence = db.execute("SELECT evidence FROM attempts WHERE id=?", (attempt["id"],)).fetchone()[0]
        self.assertTrue(evidence.startswith("posix-group-v1:"))
        self.assertTrue(process.attempt_stopped(attempt["id"], evidence))
        dispatched = next(event for event in result["events"] if event["kind"] == "attempt-dispatched")
        self.assertEqual(dispatched["details"]["protocol"], "acp-v1")
        self.assertNotIn("synthetic-native-secret", repr(result))
        milestones = [event["details"] for event in result["events"] if event["kind"] == "attempt-progress"]
        self.assertTrue(any(item.get("provisional") and item["stage"] == "turn-completed" for item in milestones))
        self.assertIn(dict(coverage="unknown", calls=[]), [item.get("tool_calls") for item in milestones])

    @unittest.skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_cline_and_opencode_reports_through_scheduler(self):
        from run_engine import integration
        from tests.test_acp_stdio import FIXTURE

        for kind, version in (("cline", "3.0.1"), ("opencode", "2.2.6")):
            with self.subTest(harness=kind):
                ticket = self.assignment(profile="Delivery")
                settings = dict(harness=kind, provider="native", model="provider/model")
                if kind == "cline":
                    settings["reasoning"] = "high"
                ticket["team"]["nodes"][1]["settings"] = settings
                ticket = perform(self.project, "update", ticket)
                cli = self.workspace / kind
                assertions = ("assert sys.argv[1:] == ['--acp','--auto-approve','false','--model','provider/model','--thinking','high']\n"
                              "assert os.environ.get('CLINE_API_KEY') == 'synthetic-native-key'\n"
                              "assert 'CLINE_AUTO_APPROVE' not in os.environ\n" if kind == "cline" else
                              "assert sys.argv[1:] == ['acp']\n"
                              "cfg=json.loads(os.environ['OPENCODE_CONFIG_CONTENT'])\n"
                              "assert cfg['model']=='provider/model' and cfg['default_agent']=='apollo-report'\n"
                              "assert all(p['effect']=='deny' for p in cfg['policies'])\n"
                              "assert os.environ.get('OPENAI_API_KEY') == 'synthetic-native-key'\n"
                              "assert 'OPENCODE_PERMISSION' not in os.environ\n")
                fixture = FIXTURE.replace("mode = sys.argv[1]", f"""if sys.argv[1:] == ['--version']:
    assert 'CLINE_API_KEY' not in os.environ and 'OPENAI_API_KEY' not in os.environ
    print('{version}'); sys.exit(0)
{assertions}mode = 'success'""").replace("== 'approved fixture'", ".find('approved source') >= 0")
                cli.write_text(f"#!{sys.executable}\n" + fixture, encoding="utf-8")
                cli.chmod(0o700)
                job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source",
                           paths=["source.txt"], timeout_seconds=8)
                with patched_environment({"APOLLO_" + kind.upper() + "_EXECUTABLE": str(cli),
                                          "APOLLO_" + kind.upper() + "_ACP_VERSION": version,
                                          "CLINE_API_KEY": "synthetic-native-key", "OPENAI_API_KEY": "synthetic-native-key",
                                          "CLINE_AUTO_APPROVE": "true", "OPENCODE_PERMISSION": "allow"}):
                    plan = self.preview(ticket, [job])
                    self.assertEqual(plan["jobs"][0]["native_profile"], integration.native_profile(kind))
                    self.assertTrue(planner.readiness(plan, self.project)["report"]["ready"])
                    run = self.approve(plan)
                    result = scheduler.execute(self.project, run)
                    cli.write_text(cli.read_text() + "\n# replacement\n", encoding="utf-8")
                    self.assertFalse(planner.readiness(plan, self.project)["report"]["ready"])
                self.assertEqual(result["jobs"]["report"]["state"], "passed", result)
                attempt = result["jobs"]["report"]["attempts"][0]
                self.assertEqual((scheduler.attempt_path(self.project, run, attempt["id"]) / "candidate.txt").read_bytes(),
                                 "Candidate result \u2211".encode())
                self.assertNotIn("synthetic-native-key", repr(result))

    @unittest.skipUnless(os.name == "nt", "Windows Claude Code process contract")
    def test_claude_report_routes_committed_scope_and_bounded_results_through_scheduler(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="claude", provider="anthropic",
                                                     model="claude-sonnet-4-6")
        ticket = perform(self.project, "update", ticket)
        hidden = self.project / ".claude"
        hidden.mkdir()
        (hidden / "settings.json").write_text('{"uncaptured":"synthetic-config-canary"}', encoding="utf-8")
        (self.project / "private.txt").write_text("unapproved repository canary", encoding="utf-8")
        self.git(self.project, "add", "-f", ".claude/settings.json", "private.txt")
        self.git(self.project, "commit", "-qm", "separate unrelated canaries")
        (self.project / "source.txt").write_text("unsaved local edit", encoding="utf-8")
        saved_key = "sk-ant-api03-" + "c" * 90
        key_revision = provider_keys.save(self.project, saved_key, expected_revision=None)["revision"]
        fixture = (ROOT / "tests" / "fixtures" / "claude-report.jsonl").read_text(encoding="utf-8")
        auth_error = json.dumps(dict(type="assistant", error="authentication_failed", message=saved_key))
        echo = fixture.replace("Keep --format as a supported export flag.", saved_key)
        cli = str(self.workspace / "claude.exe")
        Path(cli).write_text("synthetic native executable", encoding="utf-8")
        version = subprocess.CompletedProcess([cli, "--version"], 0, f"{claude.VERSION} (Claude Code)\n", "")
        original_data = process.execution_data
        remove_scratch = claude.shutil.rmtree
        timeout_lock = None
        delete_denials = []

        def fixture_data(invocation):
            nonlocal timeout_lock
            self.assertEqual(invocation.kind, "claude")
            self.assertEqual(invocation.argv[0], cli)
            self.assertNotIn(str(self.project), str(invocation.cwd))
            self.assertEqual(invocation.env["ANTHROPIC_BASE_URL"], claude.ENDPOINT)
            self.assertEqual(invocation.env["CLAUDE_CONFIG_DIR"], str(invocation.cwd))
            self.assertEqual(invocation.env[claude.CREDENTIAL], saved_key)
            self.assertNotIn(saved_key, repr(invocation))
            self.assertNotIn(saved_key, invocation.stdin)
            self.assertFalse(list(invocation.cwd.iterdir()))
            scratch_dirs.append(invocation.cwd.parent)
            if key == "timeout":
                timeout_lock = (invocation.cwd / "transient.lock").open("wb")
                self.addCleanup(timeout_lock.close)
            spec = json.loads(original_data(invocation))
            spec["argv"] = [sys.executable, "-I", "-B", "-c", command]
            return json.dumps(spec).encode("ascii")

        def release_on_delete_denial(path, *args, **kwargs):
            try:
                return remove_scratch(path, *args, **kwargs)
            except PermissionError as error:
                if timeout_lock is not None and not timeout_lock.closed and path == scratch_dirs[-1]:
                    delete_denials.append(error.winerror)
                    timeout_lock.close()
                raise

        command_start = ("import os, sys, time\n"
                         "prompt = sys.stdin.read()\n"
                         "assert 'approved source' in prompt\n"
                         "assert all(canary not in prompt for canary in ('unsaved local edit', "
                         "'synthetic-config-canary', 'unapproved repository canary', 'credential-canary'))\n"
                         "assert os.environ['ANTHROPIC_API_KEY'] == 'sk-ant-api03-' + 'c' * 90\n")
        scratch_dirs = []
        project_temp = self.project / "redirected-temp"
        project_temp.mkdir()
        cases = (
            ("success", f"sys.stdout.write({fixture!r})\n", "passed", None),
            ("auth", f"sys.stdout.write({auth_error!r})\nsys.exit(1)\n", "failed", "authenticate"),
            ("echo", f"sys.stdout.write({echo!r})\n", "failed", "credential material"),
            ("large", "sys.stdout.write('x' * 300000)\nsys.stdout.flush()\ntime.sleep(10)\n", "failed", "byte limit"),
            ("timeout", "time.sleep(10)\n", "failed", "time limit"),
        )
        with mock.patch.object(adapters, "_executable", return_value=cli), \
                mock.patch.object(claude, "managed_policy_problem", return_value=None), \
                mock.patch.object(process, "probe", return_value=version) as probe, \
                mock.patch.object(provider_keys, "credential_for_run", wraps=provider_keys.credential_for_run) as read_key, \
                patched_environment({"ANTHROPIC_API_KEY": "credential-canary",
                                     "ANTHROPIC_BASE_URL": "https://example.invalid",
                                     **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(project_temp))}), \
                mock.patch.object(tempfile, "tempdir", str(project_temp)), \
                mock.patch.object(claude.shutil, "rmtree", side_effect=release_on_delete_denial), \
                mock.patch.object(process, "execution_data", side_effect=fixture_data):
            for key, response, expected, reason in cases:
                with self.subTest(case=key):
                    read_key.reset_mock()
                    command = command_start + response
                    report = dict(id=key, seat="worker-2", kind="harness", instruction="Review the approved source",
                                  paths=["source.txt"], timeout_seconds=2 if key == "timeout" else 10)
                    plan = self.preview(ticket, [report])
                    readiness = planner.readiness(plan, self.project)[key]
                    self.assertEqual(readiness["route"]["credential_status"], "present")
                    self.assertEqual(readiness["route"]["credential_source"], "saved-project")
                    self.assertEqual(readiness["route"]["sign_in_status"], "unverified")
                    self.assertEqual(readiness["route"]["live_inference"], "unverified")
                    run = self.approve(plan)
                    read_key.assert_not_called()
                    result = scheduler.execute(self.project, run)
                    read_key.assert_called_once_with(self.project, expected_revision=key_revision)
                    self.assertEqual(result, journal.status(self.project, run))
                    job = result["jobs"][key]
                    self.assertEqual(job["state"], expected, job.get("reason"))
                    if key == "auth":
                        self.clear_synthetic_auth_hold("claude")
                    attempt = job["attempts"][0]
                    self.assertTrue(any(event["kind"] == "attempt-dispatched" and event["attempt"] == attempt["id"]
                                        for event in result["events"]))
                    self.assertTrue(process.containment_empty(attempt["id"]))
                    artifacts = scheduler.attempt_path(self.project, run, attempt["id"])
                    self.assertEqual((artifacts / "inputs" / "source.txt").read_text(), "approved source")
                    self.assertEqual(list((artifacts / "inputs").iterdir()), [artifacts / "inputs" / "source.txt"])
                    self.assertNotIn("credential-canary", json.dumps(result))
                    self.assertNotIn(saved_key, json.dumps(result))
                    if reason:
                        self.assertIn(reason, job["reason"])
                        self.assertFalse((artifacts / "candidate.txt").exists())
                    else:
                        candidate = attempt["result"]["candidate"]
                        self.assertEqual((self.project / candidate["path"]).read_text(),
                                         "Keep --format as a supported export flag.")
                        self.assertEqual(attempt["result"]["confirmed"], dict(harness="claude", provider="anthropic",
                                                                              model="claude-sonnet-4-6", reasoning=None))
        self.assertEqual(len(scratch_dirs), len(cases))
        self.assertTrue(all(not path.exists() for path in scratch_dirs))
        self.assertEqual(delete_denials, [32])
        self.assertTrue(all(path.parent == self.account for path in scratch_dirs))
        self.assertTrue(all(self.project not in call.kwargs["cwd"].parents for call in probe.call_args_list))
        self.assertTrue(all(claude.CREDENTIAL not in call.kwargs["env"] for call in probe.call_args_list))
        self.assertFalse(list(project_temp.iterdir()))
        self.assertEqual((self.project / "source.txt").read_text(), "unsaved local edit")

    def interrupted_claude_report(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="claude", provider="anthropic")
        ticket = perform(self.project, "update", ticket)
        report = dict(id="report", seat="worker-2", kind="harness", instruction="Review the approved source",
                      paths=["source.txt"])
        with patched_environment({"ANTHROPIC_API_KEY": "credential-canary"}):
            run = self.approve(self.preview(ticket, [report]))
        cli = str(self.workspace / "claude.exe")
        Path(cli).write_text("synthetic native executable", encoding="utf-8")
        version = subprocess.CompletedProcess([cli, "--version"], 0, f"{claude.VERSION} (Claude Code)\n", "")

        def containment_lost(_invocation, *, stdout, started, **_):
            self.assertTrue(started())
            stdout(b'{"type":"system","subtype":"init","session_id":"transient provider stdout"}\n')
            raise process.ContainmentLost("A descendant still holds the scratch file")

        with mock.patch.object(adapters, "_executable", return_value=cli), \
                mock.patch.object(claude, "managed_policy_problem", return_value=None), \
                mock.patch.object(process, "probe", return_value=version), \
                mock.patch.object(process, "execute", side_effect=containment_lost), \
                patched_environment({"ANTHROPIC_API_KEY": "credential-canary"}), \
                mock.patch.object(claude, "discard_scratch", side_effect=PermissionError("File is locked")) as cleanup:
            interrupted = scheduler.execute(self.project, run)
            cleanup.assert_not_called()
        self.assertEqual(interrupted["state"], "interrupted")
        attempt = interrupted["jobs"]["report"]["attempts"][0]
        self.assertEqual(attempt["state"], "lease-unconfirmed")
        scratch = self.account / ("claude-" + attempt["id"])
        self.assertTrue(scratch.exists())
        self.assertEqual([x["stage"] for x in attempt["progress"]], ["session-opened"])
        self.assertEqual(list(scratch.rglob("*.jsonl")), [])
        return run, interrupted, scratch

    @unittest.skipUnless(os.name == "nt", "Windows Claude Code containment recovery")
    def test_claude_containment_loss_defers_scratch_cleanup_until_recovery(self):
        run, interrupted, scratch = self.interrupted_claude_report()
        with mock.patch.object(process, "owner_state", return_value="stopped"), \
                mock.patch.object(process, "containment_empty", return_value=False) as empty:
            waiting = recovery.control(self.project, run, "recover", revision=interrupted["revision"])
            self.assertEqual(waiting["control"]["outcome"], "unknown")
            self.assertTrue(scratch.exists())
            empty.return_value = True
            recovered = recovery.control(self.project, run, "recover", revision=waiting["revision"])
        self.assertEqual(recovered["state"], "paused")
        self.assertEqual(recovered["jobs"]["report"]["attempts"][0]["state"], "interrupted")
        self.assertFalse(scratch.exists())

    @unittest.skipUnless(os.name == "nt", "Windows Claude Code containment recovery")
    def test_claude_recovery_records_locked_scratch_after_one_delete_attempt(self):
        run, interrupted, scratch = self.interrupted_claude_report()
        attempt = interrupted["jobs"]["report"]["attempts"][0]["id"]
        with (scratch / "held.txt").open("wb"), \
                mock.patch.object(process, "owner_state", return_value="stopped"), \
                mock.patch.object(process, "containment_empty", return_value=True), \
                mock.patch.object(claude.shutil, "rmtree", wraps=claude.shutil.rmtree) as delete:
            recovered = recovery.control(self.project, run, "recover", revision=interrupted["revision"])
        delete.assert_called_once_with(scratch)
        self.assertEqual(recovered["state"], "paused")
        self.assertTrue(scratch.exists())
        self.assertEqual([event["attempt"] for event in recovered["events"]
                          if event["kind"] == "attempt-scratch-retained"], [attempt])
        claude.discard_scratch(self.account, attempt)

    @unittest.skipUnless(os.name == "nt", "Windows harness stream and containment")
    def test_both_harnesses_keep_bounded_diagnostics_in_cli_replay_and_share(self):
        secret = "synthetic-trace-secret-7FA2"
        private = "outside-approved-source-BC51"
        (self.project / "private.txt").write_text(private, encoding="utf-8")
        self.git(self.project, "add", "private.txt")
        self.git(self.project, "commit", "-qm", "Keep private fixture outside approved paths")
        command = ""

        def fixture_data(invocation):
            spec = json.loads(original_data(invocation))
            spec["argv"] = [sys.executable, "-I", "-B", "-c", command]
            if invocation.kind == "codex":
                spec["argv"].append(invocation.argv[invocation.argv.index("--output-last-message") + 1])
            return json.dumps(spec).encode("ascii")

        def codex_executable(argv, _cwd, *, env=None, trusted_posix=False):
            self.assertTrue(trusted_posix)
            if "--help" in argv:
                self.assertIsNotNone(env)
                return help_result()
            if "generate-json-schema" in argv:
                self.assertIsNotNone(env)
                return schema_result(argv)
            self.assertEqual(env is None, "--version" not in argv)
            message = f"codex-cli {adapters.CODEX_VERSION}" if "--version" in argv else "Logged in using ChatGPT"
            return subprocess.CompletedProcess(argv, 0, message, "")

        original_data = process.execution_data
        fixture = ROOT / "tests" / "fixtures" / "claude-report.jsonl"
        claude_init, claude_response, claude_complete = (json.loads(line) for line in fixture.read_text().splitlines())
        for event in (claude_init, claude_response, claude_complete):
            event["session_id"] = secret
            event["unapproved_context"] = private
        claude_response["message"]["content"][0]["text"] = private + secret
        codex_opened = dict(type="thread.started", thread_id=secret, cwd=private)
        codex_started = dict(type="turn.started", prompt=private)
        codex_answer = dict(type="item.completed", item=dict(type="agent_message", text=private + secret))
        codex_complete = {"type": "turn.completed", "usage": {"input_tokens": 18, "output_tokens": 8,
                                                              "cached_input_tokens": False, "secret": secret}}

        for kind in ("codex", "claude"):
            (self.workspace / (kind + ".exe")).write_text("synthetic executable", encoding="utf-8")
        with mock.patch.object(adapters, "_executable", side_effect=lambda kind: str(self.workspace / (kind + ".exe"))), \
                mock.patch.object(adapters, "_probe", side_effect=codex_executable), \
                mock.patch.object(claude, "managed_policy_problem", return_value=None), \
                mock.patch.object(process, "probe", return_value=subprocess.CompletedProcess(
                    ["claude.exe"], 0, f"{claude.VERSION} (Claude Code)", "")), \
                mock.patch.object(process, "execution_data", side_effect=fixture_data), \
                patched_environment({claude.CREDENTIAL: secret, "CODEX_HOME": str(self.account)}):
            for harness in ("codex", "claude"):
                ticket = self.assignment(profile="Delivery")
                seat = ticket["team"]["nodes"][1]
                seat["settings"] = dict(harness=harness)
                if harness == "claude":
                    seat["settings"].update(provider="anthropic", model="claude-sonnet-4-6")
                ticket = perform(self.project, "update", ticket)
                for outcome in ("success", "failure", "interruption"):
                    with self.subTest(harness=harness, outcome=outcome):
                        # Success and authentication failure require the fixture to exit.
                        # Only the interruption path deliberately waits for termination.
                        job = dict(id=outcome, seat=seat["id"], kind="harness", instruction="Review the approved fixture",
                                   paths=["source.txt"], timeout_seconds=5 if outcome == "interruption" else 10)
                        plan = planner.make_plan(self.project, ticket["id"], dict(jobs=[job], review=dict(
                            authors=[outcome], criteria=[dict(id="report", requested="Read the report", evidence=[outcome])])),
                            workspace=self.workspace)
                        run = self.approve(plan)
                        if harness == "claude":
                            events = [claude_init, claude_response]
                            output = claude_complete
                            failure = dict(type="result", subtype="error_during_execution", error="authentication_failed",
                                           is_error=True, errors=[secret, private], usage=dict(input_tokens=18),
                                           total_cost_usd=0)
                        else:
                            events = [codex_opened, codex_started, codex_answer]
                            output = codex_complete
                            failure = {"type": "turn.failed", "error": {"message":
                                f"unexpected status 401 Unauthorized: {private} {secret}"}}
                        if outcome != "interruption":
                            events.append(output if outcome == "success" else failure)
                        trace = "".join(json.dumps(event) + "\n" for event in events)
                        command = ("from pathlib import Path\nimport sys, time\n"
                                   "prompt = sys.stdin.read()\n"
                                   f"assert 'approved source' in prompt and {private!r} not in prompt\n"
                                   f"sys.stderr.write({(private + secret)!r})\n"
                                   f"sys.stdout.write({trace!r})\nsys.stdout.flush()\n")
                        if outcome == "success" and harness == "codex":
                            command += "Path(sys.argv[1]).write_text('Approved fixture report.', encoding='utf-8')\n"
                        if outcome == "failure":
                            if harness == "codex":
                                command += f"Path(sys.argv[1]).write_text({secret!r}, encoding='utf-8')\n"
                            command += "sys.exit(1)\n"
                        if outcome == "interruption":
                            command += "time.sleep(30)\n"

                        containment = mock.patch.object(process.Job, "drain", side_effect=process.ContainmentLost(
                            "Harness exit could not be verified")) if outcome == "interruption" else nullcontext()
                        with containment:
                            status = scheduler.execute(self.project, run)
                        if outcome == "interruption":
                            self.assertEqual(status["state"], "interrupted")
                            with mock.patch.object(process, "owner_state", return_value="stopped"):
                                recovered = recovery.control(self.project, run, "recover", revision=status["revision"])
                            self.assertEqual(recovered["control"]["outcome"], "accepted")
                        cli = self.run_cli(run, "--status")
                        replay = runs.read_status(self.project, run)
                        details = cli["jobs"][outcome]["attempts"][0]
                        self.assertEqual(details["state"], {"success": "passed", "failure": "failed",
                                                           "interruption": "interrupted"}[outcome])
                        self.assertEqual(details["progress"], replay["jobs"][outcome]["attempts"][0]["progress"])
                        self.assertEqual(details["usage"], replay["jobs"][outcome]["attempts"][0]["usage"])
                        self.assertGreaterEqual(details["elapsed_ms"], 0)
                        self.assertEqual(details["progress"][0]["stage"], "session-opened")
                        self.assertIn("response-received", [step["stage"] for step in details["progress"]])
                        if outcome == "success":
                            self.assertEqual(details["usage"]["tokens"]["output_tokens"], 8)
                            self.assertIsNone(details["usage"]["cost"])
                            self.assertEqual(details["usage"].get("reported_cost_usd"), 0.01 if harness == "claude" else None)
                            handled = review.inspect(self.project, run)
                            review.decide(self.project, run, handoff=handled["handoff_id"], verdict="approved",
                                          by="Fixture reviewer", note="Read the generated report.")
                            share = review.inspect(self.project, run, export_handoff=handled["handoff_id"])
                            self.assertIn(b"Monetary model cost **unknown**", share)
                        else:
                            handled = review.inspect(self.project, run)
                            share = json.dumps(handled).encode()
                            with self.assertRaisesRegex(ValueError, "current approved review handoff"):
                                review.inspect(self.project, run, export_handoff=handled["handoff_id"])
                            self.assertNotIn("candidate", details["result"])
                            if outcome == "failure":
                                self.assertIn("authenticate", details["reason"])
                                self.clear_synthetic_auth_hold(harness)
                                self.assertEqual(details["usage"].get("reported_cost_usd"), 0 if harness == "claude" else None)
                            else:
                                self.assertIsNone(details["usage"]["tokens"])
                        self.assertTrue(any(item["kind"] == "attempt-progress" for item in replay["events"]))
                        root = scheduler.attempt_path(self.project, run, details["id"])
                        self.assertFalse(list(root.rglob("*.jsonl")))
                        for value in (secret, private):
                            self.assertNotIn(value, json.dumps(cli))
                            self.assertNotIn(value, json.dumps(replay))
                            self.assertNotIn(value.encode(), share)
                        for state in (self.workspace / ".orchestrate", self.project / ".orchestrate", self.account):
                            for file in state.rglob("*"):
                                if file.is_file():
                                    for value in (secret, private):
                                        self.assertNotIn(value.encode(), file.read_bytes(), str(file))

    def test_claude_edit_capability_blocks_in_plan_readiness(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="claude", provider="anthropic")
        ticket = perform(self.project, "update", ticket)
        edit = dict(id="edit", seat="worker-2", kind="edit", instruction="Revise the source",
                    paths=["source.txt"], write_paths=["source.txt"])
        plan = self.preview(ticket, [edit])
        with mock.patch.object(adapters, "_executable") as locate:
            report = planner.readiness(plan, self.project)["edit"]
            locate.assert_not_called()
        self.assertFalse(report["ready"])
        self.assertTrue(report["approval_blocked"])
        self.assertIn("report jobs only", report["reason"])

    def test_multiple_invocations_observe_project_and_workspace_caps(self):
        second = self.new_project("second")
        caps = dict(workspace=self.workspace, workspace_slots=2, project_slots=1)
        runs = [(self.project, self.approve(self.preview(self.assignment(), [self.scope_job(job=name)], **caps)))
                for name in ("a", "b")]
        runs.append((second, self.approve(self.preview(self.assignment(second), [self.scope_job(second, "c")],
                                                       project=second, **caps), project=second)))
        release = self.workspace / "release-cap-fixture"
        entered = [self.workspace / ("entered-" + run) for _, run in runs]
        script = """
import sys
import time
from pathlib import Path
root, state, project, run, entered, release = sys.argv[1:]
sys.path.insert(0, root)
from run_engine import registration, scheduler

registration.account_state_dir = lambda: Path(state)
original = scheduler.run_tool

def wait_after_dispatch(*args):
    Path(entered).touch()
    deadline = time.monotonic() + 25
    while not Path(release).exists():
        if time.monotonic() >= deadline:
            raise RuntimeError("The capacity fixture did not release its dispatched check")
        time.sleep(0.03)
    return original(*args)

scheduler.run_tool = wait_after_dispatch
assert scheduler.execute(Path(project), run)["state"] == "completed"
"""
        children = [subprocess.Popen([sys.executable, "-I", "-B", "-c", script, str(ROOT), str(self.account),
                                      str(project), run, str(marker), str(release)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    for (project, run), marker in zip(runs, entered)]
        try:
            self.wait_for(lambda: entered[2].exists() and any(marker.exists() for marker in entered[:2]))
            release.touch()
            for child in children:
                _, stderr = child.communicate(timeout=30)
                self.assertEqual(child.returncode, 0, stderr.decode(errors="replace"))
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        events = sorted((e for project, run in runs for e in journal.status(project, run)["events"]),
                        key=lambda event: event["cursor"])
        starts = [e for e in events if e["kind"] == "attempt-started"]
        self.assertEqual(len(starts), 3)
        self.assertEqual(max(e["details"]["active"]["workspace"] for e in starts), 2)
        self.assertEqual(max(e["details"]["active"]["project"] for e in starts), 1)
        a, b = [e for e in starts if e["job"] != "c"]
        self.assertLess(next(e["cursor"] for e in events if e["kind"] == "attempt-passed" and e["job"] == a["job"]),
                        b["cursor"])

    def test_overlapping_workspace_approvals_and_legacy_starts_fail_closed(self):
        second = self.new_project("second")
        child = self.preview(self.assignment(), [self.scope_job()])
        parent = self.preview(self.assignment(second), [self.scope_job(second)], project=second,
                              workspace=self.workspace)
        child_run = self.approve(child)
        with self.assertRaisesRegex(ValueError, "contains a different configured workspace"):
            self.approve(parent, project=second)
        # Exercise the start path with overlapping approvals stored by an older build.
        with mock.patch.object(registration, "approve", side_effect=lambda _: nullcontext()):
            parent_run = self.approve(parent, project=second)
        for project, run in ((self.project, child_run), (second, parent_run)):
            with self.assertRaisesRegex(ValueError, "different configured workspace"):
                scheduler.execute(project, run)
            self.assertEqual(journal.status(project, run)["state"], "approved")

    def test_legacy_approved_plan_can_register_without_changing_its_digest(self):
        plan = self.preview(self.assignment(), [self.scope_job()])
        with mock.patch.object(registration, "approve", side_effect=lambda _: nullcontext()):
            run = self.approve(plan)
        self.assertEqual(journal.status(self.project, run)["state"], "approved")
        with self.assertRaisesRegex(ValueError, "Workspace registration is required"):
            scheduler.execute(self.project, run)
        self.assertFalse(self.account.exists())
        self.assertEqual(self.approve(plan), run)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")

    def test_approval_and_start_ignore_unusable_or_disappearing_sibling_directories(self):
        unusable, disappearing = (self.workspace / name for name in ("unusable", "disappearing"))
        unusable.mkdir()
        self.prepare(unusable)
        disappearing.mkdir()
        plan = self.preview(self.assignment(), [self.scope_job()], workspace=self.workspace)
        scan = os.scandir

        def unrelated_directory(path):
            if path == unusable:
                raise PermissionError(path)
            if path == disappearing:
                raise FileNotFoundError(path)
            return scan(path)

        with mock.patch.object(os, "scandir", side_effect=unrelated_directory):
            run = self.approve(plan)
            self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        self.assertEqual(list((unusable / ".orchestrate" / "runs").iterdir()), [])

    def test_concurrent_overlapping_approvals_have_only_one_winner(self):
        second = self.new_project("second")
        child = self.preview(self.assignment(), [self.scope_job()])
        parent = self.preview(self.assignment(second), [self.scope_job(second)], project=second,
                              workspace=self.workspace)
        barrier = threading.Barrier(2, timeout=5)

        def attempt(project, plan):
            barrier.wait()
            try:
                return self.approve(plan, project=project)
            except ValueError as error:
                self.assertIn("different configured workspace", str(error))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(attempt, self.project, child)
            second_result = pool.submit(attempt, second, parent)
        self.assertEqual(sum(item.result() is not None for item in (first, second_result)), 1)

    def test_approval_retires_only_positively_missing_inactive_roots(self):
        journal_child = self.new_project("journal-child")
        parent_project = self.new_project("parent-project")
        child = self.approve(self.preview(self.assignment(), [self.scope_job()]))
        self.assertEqual(scheduler.execute(self.project, child)["state"], "completed")
        self.approve(self.preview(self.assignment(journal_child), [self.scope_job(journal_child)],
                                  project=journal_child), project=journal_child)
        parent = self.preview(self.assignment(parent_project), [self.scope_job(parent_project)],
                              project=parent_project, workspace=self.workspace)

        # Move the disposable project out of its registered location without destroying its contents.
        self.project.rename(self.workspace / "removed-project")
        journal_file = journal.path_for(journal_child)
        journal_file.unlink()
        sidecar = journal_file.with_name(journal_file.name + "-wal")
        sidecar.touch()
        with self.assertRaisesRegex(ValueError, "different configured workspace"):
            self.approve(parent, project=parent_project)
        sidecar.unlink()

        lstat = Path.lstat

        def unreadable(path, *args, **kwargs):
            if path == journal_file:
                raise PermissionError(path)
            return lstat(path, *args, **kwargs)

        with mock.patch.object(Path, "lstat", unreadable):
            with self.assertRaisesRegex(ValueError, "different configured workspace"):
                self.approve(parent, project=parent_project)
        run = self.approve(parent, project=parent_project)
        self.assertEqual(scheduler.execute(parent_project, run)["state"], "completed")

    def test_removed_active_child_retains_workspace_reservation(self):
        second = self.new_project("second")
        run = self.approve(self.preview(self.assignment(), [self.scope_job()]))
        parent = self.preview(self.assignment(second), [self.scope_job(second)], project=second,
                              workspace=self.workspace)
        _, admitted = scheduler.start_run(self.project, self.project, run)
        self.assertTrue(admitted)
        self.assertEqual(journal.status(self.project, run)["state"], "running")

        journal.path_for(self.project).unlink()
        with self.assertRaisesRegex(ValueError, "different configured workspace"):
            self.approve(parent, project=second)
        self.project.rename(self.workspace / "removed-active-project")
        with self.assertRaisesRegex(ValueError, "different configured workspace"):
            self.approve(parent, project=second)

    def test_same_root_journal_replacement_cannot_bypass_active_admission(self):
        first = self.preview(self.assignment(), [self.scope_job(job="first")], workspace_slots=1)
        second = self.preview(self.assignment(), [self.scope_job(job="second")], workspace_slots=1)
        first_id = self.approve(first)
        second_id = self.approve(second)
        path = journal.path_for(self.project)
        stale_copy = path.read_bytes()
        plan, admitted = scheduler.start_run(self.project, self.project, first_id)
        self.assertTrue(admitted)
        self.assertIsNotNone(scheduler.claim(self.project, first_id, plan, plan["jobs"][0], admitted))
        self.assertEqual(self.approve(second), second_id)  # Same-root approval on the intact ledger.

        path.rename(path.with_name("original-execution.sqlite3"))
        with self.assertRaisesRegex(ValueError, "workspace journal is missing"):
            self.approve(second)
        self.assertFalse(path.exists())

        # A stale copy retains the original generation and approved run rows, but has no active attempt.
        path.write_bytes(stale_copy)
        with self.assertRaisesRegex(ValueError, "no longer matches its active admissions"):
            self.approve(second)
        with self.assertRaisesRegex(ValueError, "no longer matches its active admissions"):
            scheduler.execute(self.project, second_id)
        self.assertEqual(journal.status(self.project, second_id)["state"], "approved")
        self.assertEqual(journal.status(self.project, second_id)["jobs"]["second"]["attempts"], [])

    def test_same_file_journal_rollback_cannot_release_or_bypass_an_active_attempt(self):
        first = self.approve(self.preview(self.assignment(), [self.scope_job(job="first")], workspace_slots=1))
        second = self.approve(self.preview(self.assignment(), [self.scope_job(job="second")], workspace_slots=1))
        plan, admission = scheduler.start_run(self.project, self.project, first)
        path = journal.path_for(self.project)
        stale = path.read_bytes()
        identity = path.stat().st_ino
        self.assertIsNotNone(scheduler.claim(self.project, first, plan, plan["jobs"][0], admission))
        path.write_bytes(stale)
        self.assertEqual(path.stat().st_ino, identity)
        current = journal.status(self.project, first)["revision"]
        with self.assertRaisesRegex(ValueError, "no longer matches its active admissions"):
            recovery.control(self.project, first, "recover", revision=current)
        self.assertIn("no longer matches", journal.status(self.project, first)["recovery_blocker"])
        with self.assertRaisesRegex(ValueError, "no longer matches its active admissions"):
            scheduler.execute(self.project, second)

    def test_normal_cli_pause_resume_stale_control_and_replay(self):
        run = self.approve(self.preview(self.assignment(), [self.scope_job(job="first"),
                                self.scope_job(job="next", needs=("first",))], workspace_slots=1))
        entered, release = threading.Event(), threading.Event()
        original = scheduler.run_tool

        def wait_for_pause(*args):
            entered.set()
            # The CLI calls have deadlines and release this worker in finally.
            # Keep the revision stable until the stale command has returned.
            release.wait()
            return original(*args)

        with mock.patch.object(scheduler, "run_tool", side_effect=wait_for_pause), ThreadPoolExecutor() as pool:
            future = pool.submit(scheduler.execute, self.project, run)
            try:
                self.assertTrue(entered.wait(timeout=15))
                revision = self.run_cli(run, "--status")["revision"]
                paused = self.run_cli(run, "--pause", "--revision", revision)
                self.assertEqual(paused["state"], "pausing")
                stale = self.run_cli(run, "--cancel", "--revision", revision, code=1)
                self.assertEqual(stale["control"]["outcome"], "rejected")
                self.assertIn("Stale", stale["control"]["reason"])
                self.assertEqual(stale["revision"], paused["revision"])
            finally:
                release.set()
            settled = future.result(timeout=20)
        self.assertEqual(settled["state"], "paused")
        self.assertEqual(settled["jobs"]["next"]["attempts"], [])
        completed = self.run_cli(run, "--resume", "--revision", settled["revision"])
        replay = self.run_cli(run, "--resume", "--revision", settled["revision"])
        self.assertEqual(completed, replay)
        self.assertEqual(completed["jobs"]["first"], settled["jobs"]["first"])
        self.assertEqual(len(completed["jobs"]["next"]["attempts"]), 1)
        self.assertEqual(sum(item["kind"] == "control-stale" for item in completed["events"]), 1)

    def test_retry_preserves_siblings_and_same_command_cannot_dispatch_twice(self):
        specs = [self.scope_job(job="sibling"), self.scope_job(job="retry-me"),
                 self.scope_job(job="dependent", needs=("retry-me",))]
        run = self.approve(self.preview(self.assignment(), specs))
        original = scheduler.run_tool
        gate, release = threading.Event(), threading.Event()

        def fail_target(*args):
            if args[3]["id"] == "retry-me":
                raise ValueError("One failed fixture attempt")
            return original(*args)

        def hold_retry(*args):
            if args[3]["id"] == "retry-me":
                gate.set()
                if not release.wait(timeout=15):
                    raise ValueError("Fixture barrier timed out")
            return original(*args)

        with mock.patch.object(scheduler, "run_tool", side_effect=fail_target):
            initial = scheduler.execute(self.project, run)
        self.assertEqual(initial["state"], "failed")
        self.assertEqual(initial["jobs"]["dependent"]["state"], "blocked")
        with mock.patch.object(scheduler, "run_tool", side_effect=hold_retry), ThreadPoolExecutor() as pool:
            kwargs = dict(revision=initial["revision"], job="retry-me")
            first = pool.submit(recovery.control, self.project, run, "retry", **kwargs)
            try:
                self.assertTrue(gate.wait(timeout=15))
                duplicate = pool.submit(recovery.control, self.project, run, "retry", **kwargs).result(timeout=10)
                self.assertEqual(duplicate["state"], "running")
            finally:
                release.set()
            actual = first.result(timeout=20)
        self.assertEqual(actual["control"], duplicate["control"])
        self.assertEqual(actual["state"], "completed")
        self.assertEqual(actual["jobs"]["sibling"], initial["jobs"]["sibling"])
        self.assertEqual([a["state"] for a in actual["jobs"]["retry-me"]["attempts"]], ["failed", "passed"])
        self.assertEqual([a["state"] for a in actual["jobs"]["dependent"]["attempts"]], ["passed"])

    def test_repeated_pause_before_dispatch_keeps_execution_attempt_budget(self):
        run = self.approve(self.preview(self.assignment(), [self.scope_job()]))
        claimed, resume_worker = threading.Event(), threading.Event()
        original = scheduler.begin_work

        def before_dispatch(*args):
            claimed.set()
            if not resume_worker.wait(timeout=15):
                raise ValueError("Fixture barrier timed out")
            return original(*args)

        with mock.patch.object(scheduler, "begin_work", side_effect=before_dispatch), ThreadPoolExecutor() as pool:
            pending = pool.submit(scheduler.execute, self.project, run)
            for cycle in range(journal.MAX_ATTEMPTS):
                try:
                    self.assertTrue(claimed.wait(timeout=15))
                    current = journal.status(self.project, run)
                    pause = recovery.control(self.project, run, "pause", revision=current["revision"])
                    self.assertEqual(pause["control"]["outcome"], "accepted")
                finally:
                    resume_worker.set()
                paused = pending.result(timeout=20)
                self.assertEqual(paused["state"], "paused")
                if cycle + 1 < journal.MAX_ATTEMPTS:
                    claimed.clear()
                    resume_worker.clear()
                    pending = pool.submit(recovery.control, self.project, run, "resume", revision=paused["revision"])
        complete = recovery.control(self.project, run, "resume", revision=paused["revision"])
        attempts = complete["jobs"]["scope"]["attempts"]
        self.assertEqual(complete["state"], "completed")
        self.assertEqual([attempt["state"] for attempt in attempts], ["deferred"] * journal.MAX_ATTEMPTS + ["passed"])
        self.assertEqual(len({attempt["id"] for attempt in attempts}), journal.MAX_ATTEMPTS + 1)

    def test_attempt_limit_and_changed_inputs_hold_retry_and_resume(self):
        ticket = self.assignment()
        run = self.approve(self.preview(ticket, [self.scope_job()]))
        with mock.patch.object(scheduler, "run_tool", side_effect=ValueError("Fixture failure")):
            state = scheduler.execute(self.project, run)
            for _ in range(2):
                state = recovery.control(self.project, run, "retry", revision=state["revision"], job="scope")
        rejected = recovery.control(self.project, run, "retry", revision=state["revision"], job="scope")
        self.assertEqual(rejected["control"]["reason"], "Attempt limit reached")
        self.assertEqual(len(rejected["jobs"]["scope"]["attempts"]), 3)
        second = self.approve(self.preview(ticket, [self.scope_job(job="other")]))
        current = journal.status(self.project, second)
        paused = recovery.control(self.project, second, "pause", revision=current["revision"])
        perform(self.project, "update", dict(ticket, title="Edited between pause and resume"))
        result = recovery.control(self.project, second, "resume", revision=paused["revision"])
        self.assertEqual(result["state"], "paused")
        self.assertIn("assignment changed", result["control"]["reason"])
        self.assertEqual(result["jobs"]["other"]["attempts"], [])

    def test_cancel_intent_survives_reconciliation_and_remains_idempotent(self):
        run = self.approve(self.preview(self.assignment(), [self.scope_job(job="reserved"),
                                self.scope_job(job="queued", needs=("reserved",))], workspace_slots=1))
        plan, admission = scheduler.start_run(self.project, self.project, run)
        self.assertIsNotNone(scheduler.claim(self.project, run, plan, plan["jobs"][0], admission))
        current = journal.status(self.project, run)
        cancelling = self.run_cli(run, "--cancel", "--revision", current["revision"])
        self.assertEqual(cancelling["state"], "cancelling")
        scheduler.close_run(self.project, run, "interrupted", admission)
        interrupted = journal.status(self.project, run)
        self.assertEqual(interrupted["state"], "cancelling")
        with mock.patch.object(process, "owner_state", return_value="stopped"):
            final = recovery.control(self.project, run, "recover", revision=interrupted["revision"])
        self.assertEqual(final["state"], "cancelled")
        self.assertEqual([item["state"] for item in final["jobs"]["reserved"]["attempts"]], ["cancelled"])
        self.assertEqual(final["jobs"]["queued"]["state"], "cancelled")
        replay = self.run_cli(run, "--cancel", "--revision", current["revision"])
        self.assertEqual(replay["control"], cancelling["control"])
        self.assertEqual(replay["state"], "cancelled")

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "Requires authenticated process identity")
    def test_unknown_attempt_exit_preserves_capacity_after_real_owner_exit(self):
        run = self.approve(self.preview(self.assignment(), [self.scope_job()], workspace_slots=1))
        other = self.approve(self.preview(self.assignment(), [self.scope_job(job="other")]))
        marker = self.workspace / "entered"
        child = self.child("import time\nfrom run_engine import scheduler\n"
                           "def pause_check(*unused):\n"
                           " Path(args[1]).touch()\n time.sleep(60)\n"
                           "scheduler.run_tool=pause_check\n"
                           "scheduler.execute(project,args[0])", run, str(marker))
        try:
            self.wait_for(marker.exists, child)
        finally:
            child.kill()
            child.communicate(timeout=10)
        status = journal.status(self.project, run)
        result = recovery.control(self.project, run, "recover", revision=status["revision"])
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(result["control"]["outcome"], "unknown")
        before, = status["jobs"]["scope"]["attempts"]
        after, = result["jobs"]["scope"]["attempts"]
        self.assertGreaterEqual(after["elapsed_ms"], before["elapsed_ms"])
        self.assertEqual(dict(before, elapsed_ms=after["elapsed_ms"]), after)
        plan, admission = scheduler.start_run(self.project, self.project, other)
        self.assertIsNone(scheduler.claim(self.project, other, plan, plan["jobs"][0], admission))
        scheduler.close_run(self.project, other, "cancelled", admission)

    @unittest.skipUnless(os.name == "nt", "Windows interrupted process-tree trial")
    def test_named_containment_reconciles_after_the_owner_and_descendants_exit(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][0]["tools"] = [SCOPE]
        ticket["team"]["nodes"][1]["settings"] = {"harness": "codex"}
        ticket = perform(self.project, "update", ticket)
        report = dict(id="report", seat="worker-2", kind="harness", instruction="Create a fixture report",
                      paths=["source.txt"], needs=["scope"])
        run = self.approve(self.preview(ticket, [self.scope_job(seat="coordinator-1"), report], workspace_slots=1))
        heartbeat = self.workspace / "heartbeat"
        payload = ("import pathlib,sys,time\np=pathlib.Path(sys.argv[1])\nn=0\n"
                   "while True:\n n+=1\n p.write_text(str(n))\n time.sleep(.04)")
        canary = "synthetic-owner-exit-trace-secret"
        trace = json.dumps(dict(type="thread.started", thread_id=canary))
        wrapper = ("import subprocess,sys,time\n"
                   f"print({trace!r}, flush=True)\n"
                   "subprocess.Popen([sys.executable,'-I','-c',sys.argv[1],sys.argv[2]])\ntime.sleep(60)")
        script = ("import os\nfrom types import SimpleNamespace\nfrom run_engine import adapters,scheduler\n"
                  "adapters.probe_seat=lambda *a,**k:dict(ready=True)\n"
                  "adapters.prepare_adapter=lambda *a,**k:SimpleNamespace("
                  "kind='codex',version='fixture',requested={},confirmed={},permission_profile='fixture',"
                  "compatibility=adapters.codex_expected_profile('report',adapters.codex_executable_revision()),"
                  "argv=[sys.executable,'-I','-c',args[1],args[2],args[3]],cwd=k['cwd'],"
                  "env=dict(os.environ),stdin='',capture_stdout=True)\n"
                  "scheduler.execute(project,args[0])")
        child = self.child(script, run, wrapper, payload, str(heartbeat))

        def observed_progress():
            return heartbeat.exists() and any(event["kind"] == "attempt-progress"
                                              for event in journal.status(self.project, run)["events"])

        try:
            self.wait_for(observed_progress, child)
            live = journal.status(self.project, run)
            rejected = recovery.control(self.project, run, "recover", revision=live["revision"])
            self.assertIn("still alive", rejected["control"]["reason"])
        finally:
            child.kill()
            child.communicate(timeout=10)
        recovered = recovery.control(self.project, run, "recover", revision=rejected["revision"])
        self.assertEqual(recovered["state"], "paused")
        self.assertEqual(recovered["control"]["outcome"], "accepted")
        self.assertEqual(recovered["jobs"]["scope"], live["jobs"]["scope"])
        attempt = recovered["jobs"]["report"]["attempts"][0]
        self.assertEqual(attempt["state"], "interrupted")
        self.assertEqual([event["stage"] for event in attempt["progress"]], ["session-opened"])
        self.assertNotIn(canary, json.dumps(recovered))
        self.assertNotIn(canary.encode(), journal.path_for(self.project).read_bytes())
        self.assertTrue(process.containment_empty(attempt["id"]))
        after = heartbeat.stat().st_mtime_ns
        time.sleep(.2)
        self.assertEqual(heartbeat.stat().st_mtime_ns, after)
        replay = recovery.control(self.project, run, "recover", revision=rejected["revision"])
        self.assertEqual(recovered, replay)

    @unittest.skipUnless(os.name == "nt", "Windows process-tree trial")
    def test_cancel_drains_descendants_before_returning_a_slot(self):
        out = self.project / "candidate.txt"
        child = "import pathlib,time; p=pathlib.Path('alive'); n=0\nwhile True:\n n+=1; p.write_text(str(n)); time.sleep(.03)"
        script = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-I','-c'," + repr(child) + "]); time.sleep(50)"
        invocation = SimpleNamespace(argv=[sys.executable, "-I", "-c", script], cwd=self.project,
                                     env=dict(os.environ), stdin="report", capture_stdout=True)
        heartbeat = self.project / "alive"
        status, _ = process.execute(invocation, output=out, stdout=lambda _: None, cancel=heartbeat.exists,
                                    timeout=6, started=lambda: True)
        self.assertEqual(status, "cancelled")
        after = heartbeat.stat().st_mtime_ns
        time.sleep(.2)
        self.assertEqual(heartbeat.stat().st_mtime_ns, after)

    @unittest.skipUnless(os.name == "nt", "Windows process-tree trial")
    def test_unconfirmed_drain_closes_job_before_wait_and_retains_uncertainty(self):
        child = None
        script = ("import os,pathlib,sys,time; "
                  "(pathlib.Path(sys.argv[1]) / f'alive-{os.getpid()}').touch(); time.sleep(20)")
        # A descendant may still hold its working directory while Windows finishes killing the job.
        invocation = SimpleNamespace(argv=[sys.executable, "-I", "-c", script, str(self.project)], cwd=ROOT,
                                     env=dict(os.environ), stdin="report", capture_stdout=True)

        def cancel():
            nonlocal child
            heartbeat = next(self.project.glob("alive-*"), None)
            if heartbeat is None:
                return False
            pid = int(heartbeat.name.partition("-")[2])
            child = pid, process.process_identity(pid)
            return True

        before = time.monotonic()
        with mock.patch.object(process.Job, "drain", side_effect=process.ContainmentLost("Probe failed")):
            with self.assertRaisesRegex(process.ContainmentLost, "Probe failed"):
                process.execute(invocation, output=self.project / "candidate.txt",
                                stdout=lambda _: None, cancel=cancel,
                                timeout=6, started=lambda: True)
        self.assertIsNotNone(child)
        pid, (state, identity) = child
        self.assertEqual(state, "alive")
        self.assertIsNotNone(identity)
        self.assertLess(time.monotonic() - before, 12)
        deadline = time.monotonic() + 5
        while process.owner_state(pid, identity) != "stopped":
            self.assertLess(time.monotonic(), deadline, "The fixture child did not stop")
            time.sleep(0.03)


if __name__ == "__main__":
    unittest.main()
