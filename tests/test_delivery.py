import json
import io
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orchestrate import RUNS, main
from run_engine import adapters, amendment, delivery, edits, journal, planner, preparation, process, recovery, registration, review
from tests.codex_fixture import mock_cli, mock_invocation
from run_engine import acceptance, scheduler
from team_builder import plan_drafts
from team_builder.model import ROLE_INSTRUCTIONS, SEAT_PREVIEW_FIELDS
from team_builder.runs import perform as api
from team_builder.store import Conflict, perform
from tool_catalog import project_checks
from tool_catalog.checks import digest
from tool_catalog.registry import manage


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="apollo-delivery-regression-")
        self.addCleanup(scratch.cleanup)
        self.area = Path(scratch.name).resolve()
        self.codex_fixture = mock_cli(self, self.area)
        self.project = self.area / "project"
        (self.project / RUNS).mkdir(parents=True)
        for name, content in {
            ".gitignore": ".orchestrate/\n",
            "table.txt": "page=25\nexport=25\n",
            "download-contract.txt": "FIXTURE_DOWNLOAD_SOURCE_ONLY\n",
            "query.txt": "normalize=false\n",
            "private.txt": "FIXTURE_SOURCE_CANARY\n",
            "check.py": ("import json\nfrom pathlib import Path\n"
                         "table = dict(line.split('=') for line in Path('table.txt').read_text().splitlines())\n"
                         "count = int(table['export'])\n"
                         "print(json.dumps(dict(count=count, other='FIXTURE_CHECK_CANARY')))\n"
                         "raise SystemExit(0 if count == 33 else 1)\n"),
        }.items():
            (self.project / name).write_bytes(content.encode())
        self.git("init", "-q", "--template=")
        self.git("add", ".")
        self.git("commit", "-qm", "Fixture base")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        for patch in (mock.patch.object(registration, "account_state_dir", return_value=self.area / "account"),
                      mock.patch.object(project_checks, "require_execution")):
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *args, cwd=None):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "core.autocrlf=false", *args], cwd=cwd or self.project, env=env,
        )

    def run_candidate(self, *, conflict=False, acceptance_result="complete", pause_after_check=False,
                      preview=False, export_count=33, restricted=False, legacy=False, optional_setup=False,
                      check_exit_override=None):
        ref = "delivery-fixture@1.0.0"
        ticket = perform(self.project, "create", dict(title="CSV export fixture", criteria="Export all 33 rows",
                                                      profile="Delivery"))
        for seat in ticket["team"]["nodes"]:
            if seat["id"] == "reviewer-4":
                seat["tools"] = [ref]
            if seat["id"] in ("worker-2", "worker-3", "reviewer-4"):
                seat["settings"] = dict(harness="codex", provider="chatgpt")
        reviewer = "reviewer-4"
        report_seat = "worker-2"
        if optional_setup:
            report_seat = reviewer
            ticket["team"]["nodes"][-1].update(
                instructions_override=dict(mode="add", text="Capture the exact reported row count."),
                context_override=dict(mode="replace", inputs=["dependency_outputs"]),
                note="EXCLUDED_ASSIGNMENT_NOTE", scope="EXCLUDED_WRITTEN_SCOPE")
        if restricted:
            reviewer = "reviewer-5"
            report_seat = "coordinator-1"
            report = ticket["team"]["nodes"][0]
            report.update(context=dict(version=1, mode="standard", inputs=["role_instructions"]),
                          instructions="INCLUDED_ROLE_GUIDANCE", note="EXCLUDED_ASSIGNMENT_NOTE",
                          scope="EXCLUDED_WRITTEN_SCOPE", tools=[ref], settings=dict(harness="codex"))
            ticket["team"]["nodes"].append(dict(
                id=reviewer, role="reviewer", parent=report_seat, name_mode="custom", name="Fixture acceptance",
                instructions="EXCLUDED_ACCEPTANCE_INSTRUCTIONS", note="EXCLUDED_ACCEPTANCE_NOTE",
                scope="EXCLUDED_ACCEPTANCE_SCOPE", tools=[ref], settings=dict(harness="codex"),
                context_mode="source-blind-acceptance",
                context_override=dict(mode="replace", inputs=["source", "assignment_note", "native_tool"]),
                instructions_override=dict(mode="replace", text="EXCLUDED_ACCEPTANCE_OVERRIDE")))
        ticket = perform(self.project, "update", ticket)
        definition = dict(ref=ref, description="Check the delivery fixture", commit=self.base, script="check.py",
                          paths=["table.txt", "query.txt", "extra.txt"],
                          limits=dict(timeout_seconds=5, output_bytes=4096, work_bytes=65536, work_entries=16))
        pin = manage(self.project, "prepare-project", dict(definition=definition))
        manage(self.project, "approve", dict(digest=digest(pin["tool"])))
        other = "table.txt" if conflict else "query.txt"
        jobs = [
            dict(id="edit-table", kind="edit", seat="worker-2", instruction="Export all rows",
                 paths=["table.txt"], write_paths=["table.txt"]),
            dict(id="edit-query", kind="edit", seat="worker-3", instruction="Normalize group and add an output",
                 paths=[other], write_paths=[other], new_paths=["extra.txt"]),
            dict(id="check-csv", kind="tool", seat="reviewer-4", instruction="Check the exact tree",
                 tool=ref, candidate=True, input={}, needs=["edit-table", "edit-query"]),
            dict(id="verify-csv", kind="harness", seat=reviewer, instruction="Assess available evidence",
                 acceptance={"check-csv": ["count"]}, needs=["check-csv"]),
            dict(id="report-csv", kind="harness", seat=report_seat, instruction="Report the project check result",
                 paths=["private.txt"] if restricted or optional_setup else ["table.txt"], needs=["check-csv"]),
        ]
        spec = dict(jobs=jobs, review=dict(authors=["edit-table", "edit-query"], reviewer=reviewer,
                    criteria=[dict(id="rows", requested="Export 33 rows", evidence=["check-csv", "verify-csv"])]))
        self.spec, self.assignment = spec, ticket
        plan = planner.make_plan(self.project, ticket["id"], spec)
        if legacy:
            for seat in plan["assignment"]["team"]["nodes"]:
                for field in SEAT_PREVIEW_FIELDS:
                    seat.pop(field)
            for job in plan["jobs"]:
                job.pop("context", None)
                job.pop("seat_instructions", None)
                job.pop("acceptance_instructions", None)
        run = digest(plan)
        if preview:
            self.verify_previews(ticket, spec, run)
        journal.save_approval(self.project, plan, run)
        self.prompt_hashes = {}

        def adapter(seat, *, prompt, cwd, output_path, source_blind=False, isolated_context=False):
            self.assertEqual(list(cwd.iterdir()), [])
            self.assertNotIn("FIXTURE_SOURCE_CANARY", prompt)
            context = json.loads(prompt.split("\n\n")[-1])
            key = "acceptance" if source_blind else seat["id"]
            self.prompt_hashes[key] = hashlib.sha256(prompt.encode()).hexdigest()
            if source_blind:
                self.assertEqual(seat["tools"], [])
                self.assertNotIn(self.project, cwd.parents)
                self.assertEqual(set(context), {"assignment", "criteria", "task", "observations"})
                self.assertEqual(context["observations"][0]["observations"], {"count": 33})
                self.assertNotIn("FIXTURE_CHECK_CANARY", prompt)
                self.assertNotIn("EXCLUDED_ACCEPTANCE", prompt)
                content = b"Observed 33 rows."
            elif output_path.name == "candidate.txt":
                if restricted or optional_setup:
                    if restricted:
                        self.assertEqual(context["instructions"], "INCLUDED_ROLE_GUIDANCE")
                        self.assertNotIn("dependencies", context)
                    else:
                        self.assertEqual(context["instructions"], ROLE_INSTRUCTIONS["reviewer"] +
                                         "\n\nCapture the exact reported row count.")
                        self.assertEqual(context["dependencies"][0]["job"], "check-csv")
                        self.assertEqual(context["criteria"], "Export all 33 rows")
                        self.assertEqual(context["job"], "Report the project check result")
                    self.assertTrue({"source", "note", "seat_scope", "approved_mcp"}.isdisjoint(context))
                    self.assertTrue(isolated_context)
                    self.assertNotIn(self.project, cwd.parents)
                    self.assertFalse((output_path.parent / "inputs").exists())
                    self.assertEqual(seat["tools"], [])
                else:
                    self.assertEqual(context["instructions"], "" if legacy else ROLE_INSTRUCTIONS["worker"])
                    self.assertEqual(context["source"], {"table.txt": "page=25\nexport=25\n"})
                    receipt = json.loads(context["dependencies"][0]["content"])
                    self.assertRegex(receipt["candidate"], "^[0-9a-f]{64}$")
                    self.assertEqual(json.loads(receipt["outputs"]["stdout"])["count"], 33)
                content = b"Ordinary report observed 33 rows."
            else:
                self.assertEqual(context["instructions"], "" if legacy else ROLE_INSTRUCTIONS["worker"])
                changes = {"table.txt": f"page=25\nexport={count}\n"} if seat["id"] == "worker-2" else {
                    context["write_paths"][0]: "normalize=true\n", "extra.txt": "new\n"}
                content = json.dumps(dict(changes=[dict(path=path, content=value)
                                                  for path, value in changes.items()])).encode()
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={},
                                   permission_profile=adapters.ACCEPTANCE_PROFILE if source_blind else "fixture",
                                   content=content, capture_stdout=False, source_blind=source_blind)

        def execute(invocation, *, output, stdout, started, **options):
            self.assertTrue(started())
            output.write_bytes(invocation.content)
            if invocation.source_blind and acceptance_result != "empty":
                observed = invocation.content.decode() if acceptance_result != "mismatch" else "Different text"
                for event in (
                    dict(type="thread.started", thread_id="fixture"),
                    dict(type="turn.started"),
                    dict(type="item.completed", item=dict(type="agent_message", id="item_0", text=observed)),
                    dict(type="turn.completed", usage=dict(input_tokens=18, output_tokens=8)),
                ):
                    stdout((json.dumps(event) + "\n").encode())
            return "passed", None

        def project_observer(argv, *, cwd, started, **options):
            self.assertTrue(started())
            self.assertEqual((cwd / "table.txt").read_bytes(), f"page=25\nexport={count}\n".encode())
            self.assertEqual((cwd / "query.txt").read_bytes(), b"normalize=true\n")
            self.assertEqual((cwd / "extra.txt").read_bytes(), b"new\n")
            self.assertFalse((cwd / "private.txt").exists())
            if pause_after_check:
                pause = recovery.control(self.project, active, "pause", revision=journal.status(self.project, active)["revision"])
                self.assertEqual(pause["control"]["outcome"], "accepted")
            finished = subprocess.run(argv, cwd=cwd, env=options["env"], capture_output=True, timeout=5, check=False)
            # Inject a contradictory exit only in the explicit comparison fixture.
            exit_status = finished.returncode if check_exit_override is None else check_exit_override
            return dict(state="exit", exit_status=exit_status,
                        output_bytes=len(finished.stdout) + len(finished.stderr),
                        stdout=finished.stdout.decode(), stderr=finished.stderr.decode())

        ready = {job["id"]: {"ready": True} for job in jobs}
        active, count = None, None

        def execute_fixture(run_id, export=33):
            nonlocal active, count
            active, count = run_id, export
            with mock.patch.object(planner, "readiness", return_value=ready), \
                    mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter)), \
                    mock.patch.object(process, "execute", side_effect=execute), \
                    mock.patch.object(process, "observe", side_effect=project_observer):
                return scheduler.execute(self.project, run_id)

        self.execute_fixture = execute_fixture
        return run, execute_fixture(run, export_count)

    def test_dispatch_communication_records_only_the_supplied_content(self):
        run, parent = "1" * 64, "2" * 64
        candidate = "3" * 64
        plan = dict(jobs=[dict(id="carried", seat="worker-1"), dict(id="empty", seat="worker-2")])
        sources = [dict(job="carried", origin_run=parent), dict(job="empty")]
        supplied = [
            dict(job="carried", attempt="a-1", candidate=candidate, content="café", excerpt=True),
            dict(job="empty", attempt="a-2", candidate="4" * 64, content="", excerpt=True),
        ]
        self.assertEqual(scheduler.dispatch_communications(plan, run, supplied, sources), [dict(
            kind="candidate-report", origin=dict(run=parent, job="carried", attempt="a-1", seat="worker-1"),
            sha256=hashlib.sha256("café".encode()).hexdigest(), bytes=5, truncated=True,
            references=dict(candidate=candidate))])

    def test_optional_setup_freezes_and_delivers_independent_context_and_guidance(self):
        run, status = self.run_candidate(optional_setup=True)
        self.assertEqual(status["state"], "completed")
        with mock.patch.object(adapters, "probe_seat", return_value={"harness": "codex", "ready": True}), \
                mock.patch.object(process, "available", return_value=True):
            planned = api(self.project, "plan", dict(assignment=self.assignment["id"],
                                                    revision=self.assignment["revision"], spec=self.spec))
        jobs = {job["id"]: job for job in planned["plan"]["jobs"]}
        self.assertEqual(planned["id"], run)
        self.assertEqual(jobs["edit-table"]["seat_instructions"], ROLE_INSTRUCTIONS["worker"])
        reviewer = jobs["report-csv"]
        self.assertEqual(reviewer["seat_instructions"], ROLE_INSTRUCTIONS["reviewer"] +
                         "\n\nCapture the exact reported row count.")
        self.assertEqual(reviewer["context"]["selected"], ["dependency_outputs"])
        self.assertEqual(reviewer["files"], [])
        self.assertEqual(jobs["verify-csv"]["seat_instructions"], "")
        self.assertIn("observed outputs", jobs["verify-csv"]["acceptance_instructions"])
        self.assertEqual(review.inspect(self.project, run)["handoff"]["issues"], [])

    def test_acceptance_guidance_survives_a_new_default_protocol(self):
        run, status = self.run_candidate()
        self.assertEqual(status["state"], "completed")
        frozen = planner.make_plan(self.project, self.assignment["id"], self.spec)
        job = next(job for job in frozen["jobs"] if job["id"] == "verify-csv")
        guidance = job["acceptance_instructions"]
        original = review.inspect(self.project, run)
        observations = [dict(observations=dict(count=33))]
        prompt = scheduler.instruction(self.project, frozen, job, {}, observations)
        legacy = {key: value for key, value in job.items() if key != "acceptance_instructions"}
        [attempt] = status["jobs"]["verify-csv"]["attempts"]
        proof = attempt["result"]["acceptance_proof"]
        self.assertEqual(proof["instructions_sha256"], hashlib.sha256(guidance.encode("utf-8")).hexdigest())
        spec_file = self.area / "execution.json"
        spec_file.write_text(json.dumps(self.spec), encoding="utf-8")
        cli = io.StringIO()
        args = ["orchestrate.py", "plan", self.assignment["id"], "--project", str(self.project), "--file", str(spec_file)]
        with mock.patch.object(sys, "argv", args), mock.patch.object(planner, "readiness", return_value={}), \
                redirect_stdout(cli):
            self.assertEqual(main(), 0)
        raw_plan = json.loads(cli.getvalue())["plan"]
        self.assertEqual(digest(raw_plan), run)
        self.assertEqual(next(item for item in raw_plan["jobs"] if item["id"] == "verify-csv")
                         ["acceptance_instructions"], guidance)

        replacement = "codex-tool-free-turn@2"
        new_guidance = "Evaluate the approved observations and identify gaps for the human reviewer."
        with mock.patch.dict(acceptance.INSTRUCTIONS, {replacement: new_guidance}), \
                mock.patch.object(acceptance, "DEFAULT_PROTOCOL", replacement):
            revised = planner.make_plan(self.project, self.assignment["id"], self.spec)
            new_job = next(job for job in revised["jobs"] if job["id"] == "verify-csv")
            self.assertEqual(new_job["acceptance_instructions"], new_guidance)
            self.assertNotEqual(digest(revised), run)
            self.assertEqual(digest(frozen), run)
            self.assertEqual(scheduler.instruction(self.project, frozen, job, {}, observations), prompt)
            self.assertEqual(scheduler.instruction(self.project, frozen, legacy, {}, observations), prompt)
            checked = review.inspect(self.project, run)
            self.assertEqual(checked["handoff_id"], original["handoff_id"])
            self.assertEqual(checked["handoff"]["issues"], [])
            viewed = api(self.project, "status", dict(id=run))
            planned = next(item for item in viewed["plan"]["jobs"] if item["id"] == "verify-csv")
            self.assertEqual(planned["acceptance_instructions"], guidance)

        bad_job = dict(job, acceptance_instructions="Arbitrary text from a seat override.")
        invalid = dict(frozen, jobs=[bad_job if item is job else item for item in frozen["jobs"]])
        with self.assertRaisesRegex(ValueError, "instructions differ from the approved protocol"):
            journal.save_approval(self.project, invalid, digest(invalid))
        raw = next(item for item in self.spec["jobs"] if item["id"] == "verify-csv")
        arbitrary = dict(raw, acceptance_instructions=bad_job["acceptance_instructions"])
        spec = dict(self.spec, jobs=[arbitrary if item is raw else item for item in self.spec["jobs"]])
        with self.assertRaisesRegex(ValueError, "Invalid source-blind acceptance job fields"):
            planner.make_plan(self.project, self.assignment["id"], spec)

    def test_context_plan_dispatch_review_and_retry_enforce_exact_inputs(self):
        run, status = self.run_candidate(restricted=True)
        self.assertEqual(status["state"], "completed")
        plan = planner.make_plan(self.project, self.assignment["id"], self.spec)
        jobs = {job["id"]: job for job in plan["jobs"]}
        report = jobs["report-csv"]
        self.assertEqual(report["files"], [])
        self.assertEqual(report["paths"], [])
        self.assertEqual(report["context"]["order_only_dependencies"], ["check-csv"])
        self.assertEqual(report["context"]["effective"],
                         ["assignment_intent", "job_instruction", "seat_identity", "commit", "role_instructions"])
        self.assertEqual(preparation.scope(report)["context"], report["context"])
        self.assertEqual(jobs["verify-csv"]["context"]["effective"],
                         ["assignment_intent", "job_instruction", "acceptance_observations"])
        self.assertFalse(any(event["kind"] == "dependency-handoff" and event.get("job") == "report-csv"
                             for event in status["events"]))
        dispatch = {event["job"]: event["details"] for event in status["events"]
                    if event["kind"] == "attempt-dispatched"}
        self.assertEqual(dispatch["report-csv"]["communications"], [])
        self.assertNotIn("communications", dispatch["check-csv"])
        [communication] = dispatch["verify-csv"]["communications"]
        supplied = journal.encoded({"count": 33}).encode()
        [check] = status["jobs"]["check-csv"]["attempts"]
        self.assertEqual(communication, dict(
            kind="approved-observations", origin=dict(run=run, job="check-csv", attempt=check["id"], seat="reviewer-4"),
            sha256=hashlib.sha256(supplied).hexdigest(), bytes=len(supplied), truncated=False,
            references=dict(receipt=check["result"]["receipt"]["id"]), observation_keys=["count"]))
        self.assertNotIn("FIXTURE_CHECK_CANARY", json.dumps(dispatch))
        inspected = review.inspect(self.project, run)
        self.assertEqual(inspected["handoff"]["issues"], [])
        observations = inspected["handoff"]["jobs"]
        for job, key in (("report-csv", "coordinator-1"), ("verify-csv", "acceptance")):
            proof = observations[job]["observation"]["context_proof"]
            self.assertEqual(proof["prompt_sha256"], self.prompt_hashes[key])
            self.assertEqual(proof["input_manifest_sha256"], digest(jobs[job]))
        status_view = api(self.project, "status", dict(id=run))
        [attempt] = status_view["jobs"]["report-csv"]["attempts"]
        self.assertEqual(attempt["context_proof"]["prompt_sha256"], self.prompt_hashes["coordinator-1"])
        self.assertEqual(attempt["inputs"], [])
        with journal.connection(self.project, write=True) as db:
            result = json.loads(db.execute("SELECT result FROM attempts WHERE id=?", (attempt["id"],)).fetchone()[0])
            result["context_proof"]["prompt_sha256"] = "0" * 64
            db.execute("UPDATE attempts SET result=? WHERE id=?", (journal.encoded(result), attempt["id"]))
        altered = api(self.project, "status", dict(id=run))
        self.assertNotIn("context_proof", altered["jobs"]["report-csv"]["attempts"][0])
        self.assertFalse(any("context_proof" in event["details"] for event in altered["events"]
                             if event["attempt"] == attempt["id"]))
        rejected = review.inspect(self.project, run)
        self.assertIn("report-csv: approved context proof could not be verified", rejected["handoff"]["issues"])
        review.decide(self.project, run, handoff=rejected["handoff_id"], verdict="changes-requested",
                      by="Fixture reviewer", note="Rebuild the report with verifiable context", jobs=["report-csv"])
        retry = recovery.control(self.project, run, "retry", job="report-csv",
                                 revision=journal.status(self.project, run)["revision"], dispatch=False)
        self.assertEqual(retry["control"]["outcome"], "accepted")
        self.assertEqual(self.execute_fixture(run)["state"], "completed")
        self.assertEqual(review.inspect(self.project, run)["handoff"]["issues"], [])
        check_passed = next(event for event in status["events"]
                            if event["kind"] == "attempt-passed" and event["job"] == "check-csv")
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE events SET cursor=(SELECT MAX(cursor)+1 FROM events) WHERE id=?",
                       (check_passed["id"],))
        out_of_order = review.inspect(self.project, run)
        self.assertIn("report-csv: order-only prerequisite did not pass before this attempt",
                      out_of_order["handoff"]["issues"])
        with journal.connection(self.project, write=True) as db:
            db.execute("UPDATE events SET cursor=? WHERE id=?", (check_passed["cursor"], check_passed["id"]))

        draft = self.assignment
        draft["team"]["nodes"][0]["context"]["inputs"] = []
        perform(self.project, "update", draft)
        changed = review.inspect(self.project, run)
        proposal = amendment.perform(self.project, run, handoff=changed["handoff_id"], spec=self.spec)
        revised = next(item for item in proposal["jobs"] if item["job"] == "report-csv")
        self.assertEqual(revised["disposition"], "rebuild")
        self.assertIn("seat_instructions", [item["field"] for item in revised["input_changes"]])

    def test_policy_rejects_broader_routes_and_hidden_manifests(self):
        self.run_candidate(restricted=True)
        spec = self.spec
        ordinary = dict(id="other", kind="harness", seat="reviewer-5", paths=["private.txt"], instruction="Review")
        for candidate in (ordinary, dict(ordinary, kind="edit", write_paths=["private.txt"]),
                          dict(id="other", kind="tool", seat="reviewer-5", tool="delivery-fixture@1.0.0",
                               input={}, instruction="Run check")):
            with self.assertRaisesRegex(ValueError, "requires a source-blind acceptance job"):
                planner.make_plan(self.project, self.assignment["id"], dict(spec, jobs=[*spec["jobs"], candidate]),
                                  allow_unready=True)
        native = dict(ordinary, seat="coordinator-1", mcp=dict(tool="applied-check@1.0.0", input={}))
        with self.assertRaisesRegex(ValueError, "excludes native tool calls"):
            planner.make_plan(self.project, self.assignment["id"], dict(spec, jobs=[*spec["jobs"], native]),
                              allow_unready=True)
        plan = planner.make_plan(self.project, self.assignment["id"], spec)
        next(job for job in plan["jobs"] if job["id"] == "verify-csv").pop("context")
        with self.assertRaisesRegex(ValueError, "differs from the approved seat policy"):
            journal.save_approval(self.project, plan, digest(plan))

    def test_approved_contextless_run_preserves_legacy_review_and_retry(self):
        run, status = self.run_candidate(legacy=True)
        self.assertEqual(status["state"], "completed")
        self.assertFalse(any("context_proof" in event["details"] for event in status["events"]))
        [attempt] = status["jobs"]["verify-csv"]["attempts"]
        self.assertNotIn("instructions_sha256", attempt["result"]["acceptance_proof"])
        original = review.inspect(self.project, run)
        self.assertEqual(original["handoff"]["issues"], [])
        review.decide(self.project, run, handoff=original["handoff_id"], verdict="changes-requested",
                      by="Fixture reviewer", note="Rebuild the report", jobs=["report-csv"])
        retry = recovery.control(self.project, run, "retry", job="report-csv",
                                 revision=journal.status(self.project, run)["revision"], dispatch=False)
        self.assertEqual(retry["control"]["outcome"], "accepted")
        self.assertEqual(self.execute_fixture(run)["state"], "completed")
        current = review.inspect(self.project, run)
        self.assertEqual(current["handoff"]["issues"], [])
        proposal = amendment.perform(self.project, run, handoff=current["handoff_id"], spec=self.spec)
        self.assertEqual(next(item for item in proposal["jobs"] if item["job"] == "report-csv")["disposition"],
                         "rebuild")

    def revised_download(self):
        spec = json.loads(json.dumps(self.spec))
        spec["jobs"][0]["instruction"] = "Export the complete filtered result independently of rendering 25 rows"
        spec["jobs"][0]["paths"].append("download-contract.txt")
        return spec

    def test_selective_amendment_keeps_query_and_open_review_findings(self):
        run, status = self.run_candidate(export_count=26)
        self.assertEqual(status["state"], "failed")
        first = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=first["handoff_id"], verdict="changes-requested",
                      by="Fixture reviewer", note="The download is limited by pagination.", jobs=["edit-table"])
        original_query = first["handoff"]["jobs"]["edit-query"]
        self.assertTrue(original_query["observation"]["scope"])
        args = dict(id=run, handoff=first["handoff_id"])
        with self.assertRaisesRegex(ValueError, "unchanged"):
            api(self.project, "amendment-preview", dict(args, spec=self.spec))
        spec = self.revised_download()
        ticket = self.assignment
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 0, spec)
        preview = api(self.project, "amendment-preview", args)
        impact = {job["job"]: job for job in preview["jobs"]}
        self.assertEqual(impact["edit-query"]["disposition"], "carried")
        self.assertEqual(impact["edit-query"]["previous"]["attempt"], original_query["attempt"])
        inputs = {item["field"]: item for item in impact["edit-table"]["input_changes"]}
        self.assertEqual(inputs["instruction"]["previous"]["text"], "Export all rows")
        self.assertEqual(inputs["instruction"]["proposed"]["text"], spec["jobs"][0]["instruction"])
        self.assertIn("download-contract.txt", inputs["paths"]["proposed"]["text"])
        self.assertNotIn("FIXTURE_DOWNLOAD_SOURCE_ONLY", json.dumps(preview))
        self.assertEqual({job for job, item in impact.items() if item["disposition"] == "rebuild"},
                         {"edit-table", "check-csv", "verify-csv", "report-csv"})
        [criterion] = preview["criteria"]
        self.assertEqual(criterion["disposition"], "re-evaluate")
        self.assertTrue(any("pagination" in finding["note"] for finding in preview["findings"]))
        other = self.revised_download()
        other["jobs"][0]["instruction"] += " with another input revision"
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, other)
        with self.assertRaisesRegex(Conflict, "amendment changed"):
            api(self.project, "amendment-apply", {**args, "digest": preview["digest"]})
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 2, spec)
        preview = api(self.project, "amendment-preview", args)
        apply = {**args, "digest": preview["digest"]}
        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda _: api(self.project, "amendment-apply", apply), range(2)))
        self.assertEqual(results[0], results[1])
        successor = results[0]["successor"]
        parent = review.inspect(self.project, run)
        self.assertEqual(parent["superseded_by"], successor)
        self.assertEqual(parent["handoff_id"], first["handoff_id"])
        self.assertEqual(parent["verdict"]["verdict"], "changes-requested")
        with self.assertRaisesRegex(ValueError, "superseded"):
            review.decide(self.project, run, handoff=first["handoff_id"], verdict="changes-requested",
                          by="Fixture reviewer", note="The download is limited by pagination.", jobs=["edit-table"])
        corrected = self.execute_fixture(successor)
        self.assertEqual(corrected["state"], "completed")
        self.assertEqual(corrected["jobs"]["edit-query"]["attempts"], [])
        self.assertEqual(corrected["jobs"]["edit-query"]["origin"]["attempt"], original_query["attempt"])
        report = review.inspect(self.project, successor)
        self.assertEqual(report["handoff"]["issues"], [])
        self.assertIsNone(report["verdict"])
        handoff = report["handoff"]
        self.assertEqual(handoff["jobs"]["edit-query"]["observation"], original_query["observation"])
        self.assertEqual(handoff["jobs"]["edit-query"]["origin"]["run"], run)
        self.assertEqual(handoff["jobs"]["check-csv"]["observation"]["receipt"]["plan_revision"], successor)
        self.assertEqual(handoff["join"]["carried"][run]["disposition"], "pass")
        self.assertNotEqual(handoff["delivery"]["target"], first["handoff"]["delivery"]["target"])
        self.assertEqual(handoff["amendment"]["findings"], preview["findings"])
        resolutions = handoff["amendment"]["resolutions"]
        [open_finding] = [finding for finding in handoff["amendment"]["findings"] if finding["id"] not in resolutions]
        self.assertEqual(open_finding["kind"], "reviewer")
        self.assertIn("pagination", open_finding["note"])
        key = original_query["observation"]["patch"]["id"]
        self.assertEqual(api(self.project, "evidence", dict(id=successor, kind="patch",
                         attempt=original_query["attempt"], sha256=key))["id"], run)
        with self.assertRaisesRegex(ValueError, "handoff changed"):
            review.decide(self.project, successor, handoff=first["handoff_id"], verdict="approved",
                          by="Fixture reviewer", note="Observed")
        action = dict(handoff=report["handoff_id"], verdict="approved", by="Fixture reviewer", note="Verified amended CSV")
        with self.assertRaisesRegex(ValueError, "each|every open finding"):
            review.decide(self.project, successor, **action)
        dispositions = {open_finding["id"]: "The amended run's exact-tree check observed all 33 rows."}
        review.decide(self.project, successor, dispositions=dispositions, **action)
        patch = review.inspect(self.project, successor, export_patch=report["handoff_id"])
        proof = review.progress_receipt(self.project, successor)
        self.assertEqual(proof["candidate"]["edits"], handoff["delivery"]["edits"])
        self.assertEqual(proof["candidate"]["id"], handoff["delivery"]["id"])
        self.assertEqual(delivery.reproduce(self.project, patch)["target"], handoff["delivery"]["target"])

    def test_amendment_can_carry_proven_edit_from_conflicted_candidate(self):
        run, status = self.run_candidate(conflict=True)
        self.assertEqual(status["state"], "failed")
        report = review.inspect(self.project, run)
        self.assertIsNone(report["handoff"]["delivery"])
        self.assertTrue(any("Edit conflict on table.txt" in issue for issue in report["handoff"]["issues"]))
        attempt = status["jobs"]["edit-table"]["attempts"][0]
        self.assertEqual(attempt["state"], "passed")
        self.spec["jobs"][1].update(paths=["query.txt"], write_paths=["query.txt"])
        args = dict(handoff=report["handoff_id"], spec=self.spec)
        preview = amendment.perform(self.project, run, **args)
        intent = {item["job"]: item for item in preview["jobs"]}
        for job, disposition in (("edit-table", "carried"), ("edit-query", "rebuild"), ("check-csv", "rebuild")):
            self.assertEqual(intent[job]["disposition"], disposition)
        reference = intent["edit-table"]["previous"]
        self.assertEqual(reference["attempt"], attempt["id"])
        self.assertEqual(reference["evidence"]["scope"], attempt["result"]["scope"]["id"])
        workspace = journal.location(self.project)
        forged = dict(attempt["result"], scope=dict(attempt["result"]["scope"], id="0" * 64))
        with journal.transaction(workspace) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?", (journal.encoded(forged), attempt["id"]))
        with self.assertRaisesRegex(Conflict, "handoff changed"):
            amendment.perform(self.project, run, **args)
        forged_handoff = review.inspect(self.project, run)["handoff_id"]
        unverified = amendment.perform(self.project, run, handoff=forged_handoff, spec=self.spec)
        self.assertEqual(next(item for item in unverified["jobs"] if item["job"] == "edit-table")["disposition"],
                         "rebuild")
        with journal.transaction(workspace) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?", (journal.encoded(attempt["result"]), attempt["id"]))
        successor = amendment.perform(self.project, run, approval=preview["digest"], **args)["successor"]
        self.assertEqual(self.execute_fixture(successor)["state"], "completed")
        handoff = review.inspect(self.project, successor)["handoff"]
        self.assertEqual(handoff["issues"], [])
        self.assertEqual(handoff["jobs"]["edit-table"]["origin"], reference)
        self.assertEqual(handoff["jobs"]["check-csv"]["observation"]["receipt"]["plan_revision"], successor)

    def test_disposition_survives_retry_and_later_amendment(self):
        run, status = self.run_candidate(export_count=26)
        for note in ("Verify the query format", "Verify the download rows"):
            report = review.inspect(self.project, run)
            review.decide(self.project, run, handoff=report["handoff_id"], verdict="changes-requested",
                          by="Fixture reviewer", note=note, jobs=["edit-table"])
            if "query" in note:
                latest = journal.status(self.project, run)
                recovery.control(self.project, run, "retry", revision=latest["revision"], job="edit-table", dispatch=False)
                self.assertEqual(self.execute_fixture(run, 27)["state"], "failed")
        spec = self.revised_download()
        args = dict(handoff=report["handoff_id"], spec=spec)
        preview = amendment.perform(self.project, run, **args)
        successor = amendment.perform(self.project, run, approval=preview["digest"], **args)["successor"]
        self.assertEqual(self.execute_fixture(successor)["state"], "completed")
        report = review.inspect(self.project, successor)
        findings = {item["note"]: item["id"] for item in report["handoff"]["amendment"]["findings"]}
        first, second = findings["Verify the query format"], findings["Verify the download rows"]
        decision = dict(handoff=report["handoff_id"], verdict="changes-requested", by="Independent reviewer",
                        note="Confirm the second concern after retry", jobs=["edit-table"],
                        dispositions={first: "Original query evidence verifies format"})
        review.decide(self.project, successor, **decision)
        self.assertEqual(review.inspect(self.project, successor)["handoff_id"], report["handoff_id"])
        latest = journal.status(self.project, successor)
        recovery.control(self.project, successor, "retry", revision=latest["revision"], job="edit-table", dispatch=False)
        self.assertEqual(self.execute_fixture(successor)["state"], "completed")
        retried = review.inspect(self.project, successor)
        self.assertIsNone(retried["verdict"])
        history = retried["handoff"]["amendment"]["dispositions"]
        self.assertEqual(set(history), {first})
        self.assertEqual(history[first]["handoff"], decision["handoff"])
        self.assertEqual(history[first]["run"], successor)
        self.assertEqual(history[first]["note"], decision["dispositions"][first])
        spec["jobs"][0]["instruction"] += " in original order"
        args = dict(handoff=retried["handoff_id"], spec=spec)
        later = amendment.perform(self.project, successor, **args)
        self.assertEqual(later["dispositions"], history)
        self.assertIn(second, {item["id"] for item in later["findings"]})
        third = amendment.perform(self.project, successor, approval=later["digest"], **args)["successor"]
        self.assertEqual(self.execute_fixture(third)["state"], "completed")
        handed = review.inspect(self.project, third)
        self.assertIsNone(handed["verdict"])
        self.assertEqual(handed["handoff"]["amendment"]["dispositions"], history)
        action = dict(handoff=handed["handoff_id"], verdict="approved", by="Independent reviewer", note="Reviewed")
        with self.assertRaisesRegex(ValueError, "every open finding"):
            review.decide(self.project, third, **action)
        snapshot = handed["handoff"]["amendment"]
        verdict = review.decide(self.project, third, **action, dispositions={
            item["id"]: "Verified against the latest combined candidate" for item in snapshot["findings"]
            if item["id"] != first and item["id"] not in snapshot["resolutions"]})
        self.assertEqual(verdict["verdict"]["verdict"], "approved")

    def test_approved_predecessor_export_is_disabled_after_amendment(self):
        run, status = self.run_candidate()
        self.assertEqual(status["state"], "completed")
        original = review.inspect(self.project, run)
        handoff = original["handoff_id"]
        review.decide(self.project, run, handoff=handoff, verdict="approved", by="Fixture reviewer", note="Observed")
        spec = self.revised_download()
        spec_file = self.area / "revised.json"
        spec_file.write_text(json.dumps(spec), encoding="utf-8")
        argv = ["orchestrate.py", "amend", run, "--project", str(self.project), "--handoff", handoff,
                "--file", str(spec_file)]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(), 0)
            preview = json.loads(output.getvalue())
        self.assertEqual(preview, amendment.perform(self.project, run, handoff=handoff, spec=spec))
        with mock.patch.object(sys, "argv", [*argv, "--apply", preview["digest"]]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(), 0)
            self.assertEqual(json.loads(output.getvalue())["successor"], preview["successor"])
        self.assertEqual(review.inspect(self.project, run)["verdict"]["verdict"], "approved")
        for name in ("export_patch", "export_handoff"):
            with self.assertRaisesRegex(ValueError, "current approved"):
                review.inspect(self.project, run, **{name: handoff})

    def verify_previews(self, ticket, spec, run):
        args = {"assignment": ticket["id"], "revision": ticket["revision"]}
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 0, spec)
        with mock.patch.object(adapters, "probe_seat", return_value={"harness": "codex", "ready": True}), \
                mock.patch.object(process, "available", return_value=True):
            first = api(self.project, "plan", {**args, "draft_revision": 1})
            changed = json.loads(json.dumps(spec))
            next(job for job in changed["jobs"] if job["id"] == "verify-csv")["acceptance"] = {"check-csv": ["other"]}
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, changed)
            second = api(self.project, "plan", {**args, "draft_revision": 2})
        self.assertEqual(first["id"], run)
        self.assertNotEqual(first["id"], second["id"])
        for preview, fields in ((first, ["count"]), (second, ["other"])):
            check = preview["readiness"]["verify-csv"]
            self.assertEqual(check["route"]["profile"], adapters.ACCEPTANCE_PROFILE)
            self.assertEqual(check["scope"]["acceptance"], {"check-csv": fields})
            job = next(job for job in preview["plan"]["jobs"] if job["id"] == "verify-csv")
            self.assertEqual(job["acceptance_profile"], adapters.ACCEPTANCE_PROFILE)
            self.assertEqual(job["acceptance"], {"check-csv": fields})

    def test_exact_review_export_and_tampered_attempt_rejection(self):
        run, status = self.run_candidate(preview=True)
        self.assertEqual(status["state"], "completed")
        original = review.inspect(self.project, run)
        self.assertEqual(original["handoff"]["issues"], [])
        self.assertEqual(len(original["handoff"]["join"]["received"]), 4)
        self.assertEqual(status["jobs"]["report-csv"]["state"], "passed")
        outer = status["jobs"]["verify-csv"]["attempts"][0]
        self.assertEqual(original["handoff"]["jobs"]["verify-csv"]["observation"]["acceptance_proof"],
                         outer["result"]["acceptance_proof"])
        handoff = original["handoff_id"]
        with self.assertRaisesRegex(ValueError, "current approved"):
            review.inspect(self.project, run, export_patch=handoff)
        review.decide(self.project, run, handoff=handoff, verdict="approved", by="Fixture reviewer", note="Observed")
        patch = review.inspect(self.project, run, export_patch=handoff)
        self.assertEqual(api(self.project, "export-patch", dict(id=run, handoff=handoff))["patch"].encode(), patch)
        clone = self.area / "second"
        self.git("clone", "--local", "-q", str(self.project), str(clone))
        target = original["handoff"]["delivery"]["target"]
        self.assertEqual(delivery.reproduce(clone, patch)["target"], target)
        self.assertEqual(self.git("status", "--porcelain", cwd=clone), b"")
        with self.assertRaisesRegex(ValueError, "bytes changed"):
            delivery.reproduce(clone, patch.replace(b"+new\n", b"+bad\n"))
        self.assertFalse((self.project / "extra.txt").exists())
        workspace = journal.location(self.project)
        input_job = {"needs": ["check-csv"], "acceptance": {"check-csv": ["count"]}}
        self.assertEqual(len(scheduler.dependency_results(workspace, run, input_job)), 1)
        ordinary = {"needs": ["check-csv"]}
        [observed] = scheduler.dependency_results(workspace, run, ordinary, candidate_checks={"check-csv"})
        with self.assertRaisesRegex(ValueError, "different combined tree"):
            scheduler.dependency_content(self.project, status["plan"], run, [dict(observed, delivery="0" * 64)],
                                         combined=original["handoff"]["delivery"])
        with journal.transaction(workspace) as db:
            db.execute("INSERT INTO attempts(id,run,job,state,result) VALUES (?,?,?,?,'{}')",
                       ("stale-attempt", run, "check-csv", "failed"))
        with self.assertRaisesRegex(ValueError, "currently passing dependency"):
            scheduler.dependency_results(workspace, run, input_job)
        with journal.transaction(workspace) as db:
            db.execute("DELETE FROM attempts WHERE id='stale-attempt'")
            tampered = dict(outer["result"], acceptance_proof={})
            db.execute("UPDATE attempts SET result=? WHERE id=?", (journal.encoded(tampered), outer["id"]))
        self.assertIn("verify-csv: source-blind acceptance proof or permission profile could not be verified",
                      review.inspect(self.project, run)["handoff"]["issues"])
        with journal.transaction(workspace) as db:
            db.execute("UPDATE attempts SET result=? WHERE id=?", (journal.encoded(outer["result"]), outer["id"]))
        with journal.transaction(workspace) as db:
            delivery.seal(db, run, original["handoff"]["delivery"])
            duplicate = journal.revision(db, run)
        self.assertIn("Missing, stale or duplicate combined candidate seal", review.inspect(
            self.project, run)["handoff"]["issues"])
        with journal.transaction(workspace) as db:
            db.execute("DELETE FROM events WHERE id=?", (duplicate,))
        attempt = status["jobs"]["edit-query"]["attempts"][0]["id"]
        patch_file = scheduler.attempt_path(self.project, run, attempt) / edits.PATCH
        patch_file.write_bytes(patch_file.read_bytes().replace(b"+new\n", b"+bad\n"))
        with self.assertRaisesRegex(ValueError, "invalid or stale"):
            review.inspect(self.project, run, received=original)
        with self.assertRaisesRegex(ValueError, "current approved"):
            review.inspect(self.project, run, export_patch=handoff)

    def test_conflicting_edits_stop_before_candidate_checks(self):
        run, status = self.run_candidate(conflict=True)
        self.assertEqual(status["state"], "failed")
        self.assertIn("Edit conflict on table.txt", status["reason"])
        self.assertIsNone(review.inspect(self.project, run)["handoff"]["delivery"])
        self.assertIsNone(status["jobs"]["check-csv"]["attempts"][0]["result"].get("receipt"))

    def test_interacting_paths_conflict_even_with_different_spelling(self):
        for left, right in (("new", "new/child"), ("new/child", "new"), ("Docs/a", "docs/b"),
                            ("Café/one", "Cafe\u0301/other")):
            with self.subTest(left=left, right=right), self.assertRaisesRegex(ValueError, "paths conflict"):
                changes, prefixes = {}, {}
                for key, path in (("first", left), ("second", right)):
                    delivery.merge_paths({"id": key}, {"changes": [{"path": path}]}, changes, prefixes)

    def test_source_blind_rejects_incomplete_turn_and_different_response(self):
        for condition, missing in (("empty", "complete tool-free"), ("mismatch", "differs from the observed")):
            with self.subTest(condition=condition):
                run, status = self.run_candidate(acceptance_result=condition)
                job = status["jobs"]["verify-csv"]
                self.assertEqual(job["state"], "failed")
                self.assertIn(missing, job["reason"])
                self.assertNotIn("acceptance_proof", job["attempts"][0]["result"])
                self.assertIsNone(review.inspect(self.project, run)["handoff"]["jobs"]["verify-csv"]["observation"])

    def test_paused_candidate_check_receipt_can_be_viewed_before_final_seal(self):
        run, status = self.run_candidate(pause_after_check=True)
        self.assertEqual(status["state"], "paused")
        self.assertFalse(any(item["kind"] == delivery.SEAL for item in status["events"]))
        [attempt] = status["jobs"]["check-csv"]["attempts"]
        reference = dict(id=run, kind="receipt", sha256=attempt["result"]["receipt"]["id"], attempt=attempt["id"])
        self.assertIn("count", api(self.project, "evidence", reference)["preview"]["text"])


if __name__ == "__main__":
    unittest.main()
