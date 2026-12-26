"""No-paid G07 checks on the real plan, journal, scheduler and lookup path."""

import copy
import json
import os
import sys
from collections import Counter
from pathlib import Path
from unittest import mock, TestCase, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import adapters, contracts, context, foundation, journal, planner, process, recovery, scheduler, trials
from team_builder import runs
from team_builder.store import perform
from tool_catalog.checks import digest
from tests import patched_environment
from tests.codex_fixture import script_help
from tests import test_run_engine


class ContractTests(TestCase):
    def setUp(self):
        self.plan = dict(assignment=dict(id="t", revision=1, title="Goal", criteria="Check", team={}),
                         commit="c" * 40, satisfaction=[], jobs=[dict(id="work", seat="one"),
                         dict(id="verify", seat="two")])
        self.plan["work_contract"] = contracts.freeze(self.plan, {"max_activations": 3})

    def test_contract_drift_and_unsupported_limits(self):
        contracts.require(self.plan)
        changed = copy.deepcopy(self.plan)
        changed["assignment"]["criteria"] = "Changed"
        with self.assertRaisesRegex(ValueError, "contract changed"):
            contracts.require(changed)
        for spec in ({"max_activations": 1}, {"max_attempts_per_job": True},
                     {"participation": "adaptive"}, {"token_limit": 100}, {"max_activations": True}):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                contracts.freeze(self.plan, spec)
        with self.assertRaises(ValueError):
            contracts.require(dict(self.plan, amendment={}))

    def test_native_parallel_and_retry_reservations(self):
        plan = dict(self.plan, run_slots=2, jobs=[dict(id="work", seat="one", kind="edit"),
                    dict(id="verify", seat="two", kind="harness", acceptance={}),
                    dict(id="local", seat="three", kind="tool")])
        limits = dict(max_native_parallel=1, max_native_activations=3, verification_reserve={"verify": 2})
        plan["work_contract"] = contracts.freeze(plan, limits)
        contracts.require(plan)
        self.assertEqual(plan["work_contract"]["native_jobs"], ["verify", "work"])
        for state in ("running", "lease-unconfirmed"):
            self.assertEqual(contracts.group_parallel_wait(plan, {"work": state}, "verify"), "runtime/native")
            self.assertIsNone(contracts.group_parallel_wait(plan, {"work": state}, "local"))
        self.assertIsNone(contracts.group_parallel_wait(plan, {"work": "passed"}, "verify"))
        self.assertIn("runtime/native", contracts.admission_problem(plan, Counter(work=1), ["work"]))
        self.assertIsNone(contracts.admission_problem(plan, Counter(work=1), ["verify", "verify", "local"]))
        for invalid in (dict(max_native_parallel=True), dict(max_native_parallel=3),
                        dict(max_native_activations=2), dict(max_native_activations=False)):
            with self.assertRaises(ValueError):
                contracts.freeze(plan, {**limits, **invalid})
        plan["work_contract"]["native_jobs"].remove("work")
        with self.assertRaises(ValueError):
            contracts.require(plan)

    def test_session_reference_is_scoped_and_redacted(self):
        from run_engine import diagnostics
        def opened(scope):
            events = []
            stream = diagnostics.Stream("codex", byte_limit=1024, publish=events.append, session_scope=scope)
            stream.feed(b'{"type":"thread.started","thread_id":"private-key"}\n')
            self.assertNotIn("private-key", json.dumps(events))
            return events[0].get("session_ref")
        self.assertIsNone(opened(None))
        self.assertEqual(opened("first"), opened("first"))
        self.assertNotEqual(opened("first"), opened("second"))
        events = []
        stream = diagnostics.Stream("codex", byte_limit=1024, publish=events.append, session_scope="first")
        stream.feed(b'{"type":"thread.started","thread_id":"private-key"}\n' * 3)
        self.assertEqual(events, [dict(stage="session-opened", session_ref=opened("first")),
                                  dict(stage="session-opened")])

    def test_duplicate_identity_or_changed_evaluator_cannot_rebind_a_contract(self):
        with self.assertRaisesRegex(ValueError, "Duplicate task"):
            contracts.freeze(dict(self.plan, jobs=self.plan["jobs"] * 2), {})
        for change in ({"review": {"criteria": []}}, {"commit": "d" * 40},
                       {"assignment": dict(self.plan["assignment"], revision=2)}):
            with self.assertRaisesRegex(ValueError, "contract changed"):
                contracts.require(dict(self.plan, **change))

    def test_protected_claim_and_stable_identity(self):
        used = Counter(work=1)
        self.assertIsNone(contracts.admission_problem(self.plan, used, ["work"]))
        self.assertIsNotNone(contracts.admission_problem(self.plan, Counter(work=2), ["work"]))
        self.assertIsNone(contracts.admission_problem(self.plan, Counter(work=2), ["verify"]))
        self.assertIsNotNone(contracts.admission_problem(self.plan, Counter(work=2, verify=1), ["verify"]))
        self.assertEqual(contracts.reservation(self.plan, used)["protected_unstarted"], 1)
        run = digest(self.plan)
        self.assertNotEqual(contracts.identity(self.plan, run, self.plan["jobs"][0])["agent"],
                            contracts.identity(self.plan, run, self.plan["jobs"][1])["agent"])
        self.assertNotEqual(contracts.identity(self.plan, run, self.plan["jobs"][0])["task"],
                            contracts.identity(self.plan, "b" * 64, self.plan["jobs"][0])["task"])

    def test_redaction_and_static_source(self):
        text = "<thinking>\nsecret planted phrase\n</thinking>\nvisible planted phrase\n"
        self.assertEqual([hit["text"] for hit in foundation.matches(text, "planted", 3)], ["visible planted phrase"])
        self.assertEqual(foundation.symbols("sample.py", "import sys\nclass Demo:\n def run(self): pass\n")["coverage"], "static-only")
        self.assertEqual(foundation.symbols("sample.py", "def !")["coverage"], "parse-failed")
        self.assertEqual(foundation.symbols("sample.go", "")["coverage"], "unsupported-language")


# Reuse the existing isolated real-Git fixture setup, not its inherited tests.
class FoundationTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    child = test_run_engine.RunEngineTests.child
    run_cli = test_run_engine.RunEngineTests.run_cli

    def plan(self, ticket, jobs, **fields):
        return planner.make_plan(self.project, ticket["id"], dict(jobs=jobs, **fields))

    def test_amendment_carries_spent_claims_and_preserves_verification(self):
        from run_engine import amendment, review
        ticket = self.assignment()
        jobs = [self.scope_job(job="scope"), self.scope_job(job="check")]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=4, max_attempts_per_job=2,
                    verification_reserve={"check": 2}), review=dict(authors=["scope"],
                    criteria=[dict(id="scope-check", requested="Check files", evidence=["check"])]))
        run = self.approve(self.plan(ticket, **spec))
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        handoff = review.inspect(self.project, run)["handoff_id"]
        receipt = review.progress_receipt(self.project, run)
        self.assertEqual(receipt["state"], "checks-passed")
        self.assertEqual(receipt["verdict"], None)
        proof, = receipt["checks"][0]["evidence"]
        self.assertEqual(proof["run"], run)
        self.assertEqual(proof["job"], "check")
        self.assertTrue(proof["attempt"].startswith("a-"))
        self.assertEqual(len(proof["task"]), 64)
        self.assertNotIn("source.txt", json.dumps(receipt))
        self.assertEqual(self.run_cli(run, "--progress-receipt", "--checkpoint", receipt["id"]), receipt)
        self.assertEqual(runs.perform(self.project, "progress-receipt", dict(id=run)), receipt)
        jobs[0]["instruction"] = "Reconfirm source scope"
        changed = copy.deepcopy(spec)
        changed["work_contract"]["max_attempts_per_job"] = 3
        with self.assertRaisesRegex(ValueError, "preserve"):
            amendment.perform(self.project, run, handoff=handoff, spec=changed)
        preview = amendment.perform(self.project, run, handoff=handoff, spec=spec)
        self.assertEqual(preview["reservation"]["claimed"], 2)
        self.assertEqual(preview["reservation"]["protected_unstarted"], 1)
        self.assertEqual(preview["reservation"]["protected_verification"], 1)
        child = amendment.perform(self.project, run, handoff=handoff, spec=spec, approval=preview["digest"])["successor"]
        with self.assertRaisesRegex(ValueError, "no longer current"):
            review.progress_receipt(self.project, run, expected=receipt["id"])
        self.assertEqual(review.progress_receipt(self.project, run)["state"], "superseded")
        self.assertEqual(scheduler.execute(self.project, child)["state"], "completed")
        view = foundation.read(self.project, child)
        self.assertEqual(view["claim_replay"], "pass")
        self.assertEqual(view["reservation"]["by_job"], {"scope": 2, "check": 1})
        self.assertEqual(view["reservation"]["discretionary"], 0)
        jobs[0]["instruction"] = "Try to exceed the original limit"
        with self.assertRaisesRegex(ValueError, "per-job"):
            amendment.perform(self.project, child, handoff=review.inspect(self.project, child)["handoff_id"], spec=spec)
        with journal.connection(journal.location(self.project), write=True) as db:
            db.execute("DELETE FROM task_actions WHERE run=? AND attempt IN "
                       "(SELECT id FROM attempts WHERE run=? AND job='scope')", (run, run))
            db.execute("DELETE FROM attempts WHERE run=? AND job='scope'", (run,))
        self.assertEqual(foundation.read(self.project, child)["claim_replay"], "fail")

    def test_cumulative_amendment_requires_intact_preview_and_both_approval_events(self):
        from run_engine import amendment, review
        ticket = self.assignment()
        jobs = [self.scope_job(job="scope"), self.scope_job(job="check")]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=4, max_attempts_per_job=2),
                    review=dict(authors=["scope"], criteria=[
                        dict(id="scope-check", requested="Check files", evidence=["check"])]))
        root = self.approve(self.plan(ticket, **spec))
        self.assertEqual(scheduler.execute(self.project, root)["state"], "completed")
        jobs[0]["instruction"] = "Reconfirm source scope"
        handoff = review.inspect(self.project, root)["handoff_id"]
        preview = amendment.perform(self.project, root, handoff=handoff, spec=spec)

        def apply():
            return amendment.perform(self.project, root, handoff=handoff, spec=spec, approval=preview["digest"])

        workspace = journal.location(self.project)
        with journal.connection(workspace, write=True) as db:
            record = next(journal.matching_events(db, root, kind="plan-approved"))
            db.execute("UPDATE events SET document=? WHERE id=?",
                       (journal.encoded(dict(record, details={})), record["id"]))
        with self.assertRaisesRegex(ValueError, "amendment root"):
            apply()
        with journal.connection(workspace, write=True) as db:
            self.assertIsNone(journal.superseded_by(db, root))
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(record), record["id"]))
        child = apply()["successor"]
        self.assertEqual(apply()["successor"], child)
        for owner, kind in ((root, "plan-approved"), (root, "run-superseded"),
                            (child, "amendment-approved"), (child, "job-carried")):
            with self.subTest(kind=kind):
                with journal.connection(workspace, write=True) as db:
                    event = next(journal.matching_events(db, owner, kind=kind))
                    db.execute("UPDATE events SET document=? WHERE id=?",
                               (journal.encoded(dict(event, details={})), event["id"]))
                self.assertEqual(foundation.read(self.project, child)["claim_replay"], "fail")
                with self.assertRaisesRegex(ValueError, "amendment"):
                    apply()
                with journal.connection(workspace, write=True) as db:
                    db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        with journal.connection(workspace, write=True) as db:
            db.execute("UPDATE amendments SET preview='{}' WHERE parent=?", (root,))
        with self.assertRaisesRegex(ValueError, "preview"):
            apply()
        with self.assertRaisesRegex(ValueError, "preview"):
            scheduler.execute(self.project, child)
        self.assertEqual(foundation.read(self.project, child)["claimed"], 0)
        with journal.connection(workspace, write=True) as db:
            db.execute("UPDATE amendments SET preview=? WHERE parent=?", (journal.encoded(preview), root))
        self.assertEqual(scheduler.execute(self.project, child)["state"], "completed")
        jobs[1]["instruction"] = "Reconfirm verifier"
        handoff2 = review.inspect(self.project, child)["handoff_id"]
        next_preview = amendment.perform(self.project, child, handoff=handoff2, spec=spec)
        successor = amendment.perform(self.project, child, handoff=handoff2, spec=spec,
                                      approval=next_preview["digest"])["successor"]
        self.assertEqual(scheduler.execute(self.project, successor)["state"], "completed")
        self.assertEqual(foundation.read(self.project, successor)["reservation"]["claimed"], 4)
        with journal.connection(workspace, write=True) as db:
            event = next(journal.matching_events(db, root, kind="run-superseded"))
            db.execute("DELETE FROM events WHERE id=?", (event["id"],))
        self.assertEqual(foundation.read(self.project, successor)["claim_replay"], "fail")
        self.assertTrue(review.inspect(self.project, successor)["handoff"]["issues"])

    def test_claim_deadline_blocks_start_and_replays_admitted_checks(self):
        ticket = self.assignment(self.project)
        jobs = [self.scope_job(self.project)]
        for value in (None, True, "2030-02-30T00:00:00Z", "2030-01-01T00:00:00"):
            with self.assertRaisesRegex(ValueError, "UTC"):
                self.plan(ticket, jobs, work_contract=dict(claim_before=value))
        expired = self.plan(ticket, jobs, work_contract=dict(claim_before="2000-01-01T00:00:00Z"))
        blocked = scheduler.execute(self.project, self.approve(expired))
        self.assertEqual(blocked["state"], "blocked")
        self.assertEqual(blocked["jobs"][jobs[0]["id"]]["attempts"], [])
        with journal.connection(journal.location(self.project)) as db:
            outcome, reason, _ = recovery.retry_plan(db, digest(expired), expired, jobs[0]["id"])
        self.assertEqual(outcome, "rejected")
        self.assertIn("deadline", reason)
        deadline = "2099-01-01T00:00:00Z"
        plan = self.plan(ticket, jobs, work_contract=dict(claim_before=deadline))
        run = self.approve(plan)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        evidence = foundation.read(self.project, run)
        self.assertEqual(evidence["claim_before"], deadline)
        self.assertEqual(evidence["claim_replay"], "pass")
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(iter(journal.matching_events(db, run, kind="attempt-started")))
            proof = event["details"]["claim_window"]
            self.assertEqual(event["at"], contracts.claim_timestamp(proof))
            late = dict(event, at="2099-01-01T00:00:00.000+00:00")
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(late), event["id"]))
        self.assertEqual(foundation.read(self.project, run)["claim_replay"], "fail")
        with journal.connection(journal.location(self.project), write=True) as db:
            del event["details"]["claim_window"]
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        self.assertEqual(foundation.read(self.project, run)["claim_replay"], "fail")

    def test_claim_clock_at_cutoff_and_journal_precision(self):
        before = "2030-01-01T00:00:00Z"
        cutoff = contracts.parse_cutoff(before)
        proof = dict(before=before, checked_at="2029-12-31T23:59:59.999999+00:00", open=True)
        event = dict(at="2029-12-31T23:59:59.999+00:00", details=dict(claim_window=proof))
        contracts.verify_window(cutoff, event)
        for stamp in ("2029-12-31T23:59:59.998+00:00", "2030-01-02T00:00:00.000+00:00", None):
            with self.assertRaisesRegex(ValueError, "Claim time"):
                contracts.verify_window(cutoff, dict(event, at=stamp))
        proof["checked_at"] = cutoff.isoformat()
        with self.assertRaisesRegex(ValueError, "Claim time"):
            contracts.verify_window(cutoff, dict(event, at=contracts.claim_timestamp(proof)))

    def test_actual_local_check_and_no_paid_repeats(self):
        observations = []
        for repeat in range(2):
            project = self.new_project("trial-" + str(repeat))
            ticket = self.assignment(project)
            plan = planner.make_plan(project, ticket["id"], dict(jobs=[self.scope_job(project)],
                        work_contract=dict(max_activations=1)))
            run = self.approve(plan, project)
            actual = scheduler.execute(project, run)
            self.assertEqual(actual["state"], "completed")
            evidence = foundation.read(project, run)
            self.assertEqual(evidence["participation"]["passed"], ["scope"])
            self.assertEqual(evidence["claimed"], 1)
            self.assertEqual(evidence["reservation"]["remaining"], 0)
            self.assertEqual(evidence["outstanding"], 0)
            self.assertEqual(evidence["mechanism_acceptance"], "not-evaluated")
            self.assertEqual(evidence["task_outcome"], "not-evaluated")
            self.assertEqual(evidence["usage"]["model_requests"]["observed"], 0)
            self.assertEqual(evidence["usage"]["cost"]["reported_usd"], None)
            self.assertEqual(foundation.read(project, run), evidence)
            self.assertEqual(runs.perform(project, "foundation", {"id": run}), evidence)
            observations.append((project, run, evidence))
        self.assertNotEqual(observations[0][1], observations[1][1])
        self.assertNotEqual(observations[0][2]["identities"], observations[1][2]["identities"])
        with self.assertRaises(ValueError):
            foundation.read(observations[0][0], observations[1][1])

    def test_retry_rejected_at_total_claim_limit(self):
        ticket = self.assignment()
        job = self.scope_job()
        # Existing scope evaluator returns a deterministic failed disposition.
        self.project.joinpath("source.txt").write_text("changed", encoding="utf-8")
        self.git(self.project, "add", "source.txt")
        base = job["input"]["base"]
        self.git(self.project, "commit", "-qm", "change fixture")
        job["input"].update(base=base, head=self.git(self.project, "rev-parse", "HEAD"), allowed=["fixture.json"])
        plan = self.plan(ticket, [job], work_contract=dict(max_activations=1))
        run = self.approve(plan)
        actual = scheduler.execute(self.project, run)
        self.assertEqual(actual["state"], "failed")
        with journal.connection(journal.location(self.project)) as db:
            outcome, reason, _ = recovery.retry_plan(db, run, plan, "scope")
        self.assertEqual(outcome, "rejected")
        self.assertIn("activation limit", reason)
        evidence = foundation.read(self.project, run)
        self.assertEqual(evidence["participation"]["missing"], ["scope"])
        self.assertEqual(evidence["reservation"]["remaining"], 0)
        observed = trials.observation(self.project, dict(run=run, evaluator="scope",
                                      work_contract=plan["work_contract"], repeat="failure", variant="baseline"))
        self.assertEqual(observed["task_outcome"], "fail", observed)
        self.assertEqual(observed["mechanism_outcome"], "pass", observed)

    def test_exact_approved_scope_and_checkpoint(self):
        ticket = self.assignment(profile="Delivery")
        job = dict(id="report", seat="worker-2", kind="harness", instruction="Review approved source",
                   paths=["source.txt"])
        plan = self.plan(ticket, [job], work_contract={})
        run = self.approve(plan)
        view = foundation.scoped(self.project, run, "report", query="approved")
        self.assertEqual([item["path"] for item in view["source"]], ["source.txt"])
        self.assertEqual(view["source"][0]["matches"][0]["text"], "approved source")
        from run_engine import memory, collective
        node = collective.inspect(self.project, run)["execution"]["nodes"][0]
        self.assertTrue(node["scope"]["lookup"])
        self.assertIn("source", node["scope"]["context"])
        self.assertNotIn("approved source", json.dumps(node))
        current = memory.inspect(self.project, run, "report")
        evidence = [dict(artifact=current["view"]["archive"][0]["id"], line=1)]
        claim = dict(kind="hypothesis", evidence=evidence, opposes=[])
        counter = dict(kind="counterexample", evidence=evidence, opposes=[digest(claim)])
        stored = memory.save(self.project, run, "report", approval=current["id"], claims=[claim, counter])
        loaded = memory.load(self.project, run, "report", stored["id"])
        self.assertEqual(loaded["relationships"][digest(claim)],
                         dict(opposed_by=[digest(counter)], files=["source.txt"], holders=[]))
        self.assertEqual(runs.perform(self.project, "memory-load", dict(
            id=run, job="report", view_id=stored["id"])), loaded)
        self.assertEqual(foundation.scoped(self.project, run, "report", query="approved", checkpoint=view["checkpoint"]), view)
        self.assertEqual(runs.perform(self.project, "context-map", dict(id=run, job="report", query="approved")), view)
        self.assertEqual(self.run_cli(run, "--context-map", "report", "--query", "approved"), view)
        self.assertEqual(self.run_cli(run, "--foundation"), foundation.read(self.project, run))
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "other")
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "report", checkpoint="0" * 64)
        self.project.joinpath("source.txt").write_text("unapproved working tree", encoding="utf-8")
        self.assertEqual(foundation.scoped(self.project, run, "report", query="unapproved")["matches_returned"], 0)
        self.git(self.project, "add", "source.txt")
        self.git(self.project, "commit", "-qm", "new revision")
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            memory.load(self.project, run, "report", stored["id"])
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            foundation.scoped(self.project, run, "report")

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_real_synthetic_report_handoff_with_order_only_private_fact(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="codex", provider="chatgpt")
        ticket = perform(self.project, "update", ticket)
        cli = self.workspace / "codex"
        cli.write_text(script_help(f"#!{sys.executable}\n" + '''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read()
 out=Path(sys.argv[sys.argv.index('--output-last-message')+1])
 if 'PRIVATE-JOB' in text:
  out.write_text('HIDDEN-FACT')
 elif 'PUBLIC-JOB' in text:
  out.write_text('PUBLIC-FACT')
 else:
  assert 'PUBLIC-FACT' in text and 'HIDDEN-FACT' not in text
  out.write_text('Validated complementary PUBLIC-FACT')
'''), encoding="utf-8")
        cli.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        def job(key, instruction, **fields):
            return dict(id=key, seat="worker-2", kind="harness", instruction=instruction,
                        paths=["source.txt"], timeout_seconds=8, **fields)
        jobs = [job("private", "PRIVATE-JOB"), job("public", "PUBLIC-JOB"),
                job("reader", "Use selected report", needs=["private", "public"], disclose=["public"])]
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(cli), "CODEX_HOME": str(home)}):
            plan = self.plan(ticket, jobs, work_contract=dict(max_activations=3))
            run = self.approve(plan)
            with self.assertRaisesRegex(ValueError, "Disclosure"):
                self.plan(ticket, jobs[:2] + [dict(jobs[2], disclose=["unknown"])])
            result = scheduler.execute(self.project, run)
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(context.content_dependencies(plan["jobs"][2]), ["public"])
        view = foundation.scoped(self.project, run, "reader", query="FACT")
        self.assertEqual(view["order_only"], ["private"])
        self.assertEqual([item["job"] for item in view["handoffs"]], ["public"])
        self.assertEqual(view["handoffs"][0]["matches"][0]["text"], "PUBLIC-FACT")
        self.assertNotIn("HIDDEN-FACT", json.dumps(view))
        attempts = foundation.read(self.project, run)["attempts"]
        self.assertEqual(len({item["agent"] for item in attempts}), 1)
        self.assertEqual(len({item["task"] for item in attempts}), 3)
        # Tampering with the retained artifact is not treated as fresh evidence.
        public_attempt = result["jobs"]["public"]["attempts"][0]["id"]
        scheduler.attempt_path(self.project, run, public_attempt).joinpath("candidate.txt").write_text("STALE-FACT")
        with self.assertRaises(ValueError):
            foundation.scoped(self.project, run, "reader", query="FACT")

    def test_versioned_configuration_components_and_explicit_restore(self):
        ticket = self.assignment(profile="Delivery")
        team = ticket["team"]
        team["next_id"] = 100
        worker = team["nodes"][1]
        worker.update(note="assignment only", scope="source.txt", tools=["scope-check@1.0.0"],
                      settings=dict(harness="codex"), instructions="Reusable fixture guidance")
        ticket = perform(self.project, "update", ticket)
        perform(self.project, "save-profile", dict(name="Pinned fixture", id=ticket["id"], revision=ticket["revision"]))
        exported = perform(self.project, "export", dict(name="Pinned fixture"))
        pinned = perform(self.project, "profile-pin", dict(name="Pinned fixture"))
        self.assertEqual(pinned, perform(self.project, "profile-pin", dict(name="Pinned fixture")))
        def get(key):
            return perform(self.project, "profile-version", dict(version_id=key))
        def put(kind, definition):
            return perform(self.project, "profile-put", dict(definition=dict(kind=kind, definition=definition)))
        roster = get(pinned["definition"]["team"])
        self.assertEqual(roster["definition"]["next_id"], 100)
        agent = get(roster["definition"]["nodes"][1]["agent"])
        role = get(agent["definition"]["role"])
        from team_builder import configurations
        self.assertEqual(configurations.role_version(worker), role["id"])
        sources = configurations.agent_lineage(ticket["team"])[worker["id"]]
        self.assertEqual(sources["agent_sha256"], agent["id"])
        self.assertEqual(sources["setting_sources"]["harness"], "seat")
        layered = copy.deepcopy(ticket["team"])
        layered["defaults"] = {"harness": "claude", "model": "first"}
        layered["role_defaults"][worker["role"]] = {"model": "second"}
        effective = configurations.agent_lineage(layered)[worker["id"]]
        self.assertEqual(effective["setting_sources"], {"harness":"seat", "model":"role"})
        self.assertNotEqual(sources["agent_sha256"], effective["agent_sha256"])
        layered["nodes"][1].update(instructions_override=dict(mode="add", text="Check a private canary."),
                                   context_override=dict(mode="replace", inputs=["source"]))
        overridden = configurations.agent_lineage(layered)[worker["id"]]
        self.assertEqual(overridden["overrides"], {"instructions_override":"add", "context_override":"replace"})
        self.assertEqual(overridden["instructions_default"], "profile")
        self.assertNotIn("private canary", json.dumps(overridden))
        self.assertNotEqual(effective["agent_sha256"], overridden["agent_sha256"])
        self.assertEqual(role["definition"]["instructions"], "Reusable fixture guidance")
        updated = put("role", dict(role["definition"], instructions="Revised fixture guidance"))
        self.assertNotEqual(role["id"], updated["id"])
        self.assertEqual(get(role["id"]), role)
        with self.assertRaises(ValueError):
            put("agent", dict(role=roster["id"], settings={}))
        with self.assertRaises(ValueError):
            put("agent", dict(role=role["id"], settings={}, tools=["scope-check@1.0.0"]))
        with self.assertRaises(ValueError):
            put("workflow", dict(participation="adaptive", max_attempts_per_job=1))
        result = perform(self.project, "profile-restore", dict(version_id=pinned["id"], name="Restored fixture"))
        self.assertEqual(result["work_contract_defaults"]["participation"], "exact")
        restored = perform(self.project, "export", dict(name="Restored fixture"))["team"]
        self.assertEqual(restored["next_id"], 100)
        self.assertEqual(restored["nodes"][1]["instructions"], "Reusable fixture guidance")
        self.assertEqual(restored["nodes"][1]["settings"]["harness"], "codex")
        self.assertEqual(restored["nodes"][1]["tools"], [])
        self.assertEqual(restored["nodes"][1]["note"], "")
        self.assertEqual(perform(self.project, "export", dict(name="Pinned fixture")), exported)
        other = self.new_project("other-profile")
        with self.assertRaises(ValueError):
            perform(other, "profile-version", dict(version_id=pinned["id"]))

    def test_paired_local_trial_manifest_execution_and_replay(self):
        other = self.new_project("trial-treatment")
        self.git(other, "fetch", "--no-tags", str(self.project), "HEAD")
        self.git(other, "reset", "--hard", "FETCH_HEAD")
        pair = dict(repeat="repeat-1")
        for variant, project in (("baseline", self.project), ("treatment", other)):
            ticket = self.assignment(project)
            plan = planner.make_plan(project, ticket["id"], dict(jobs=[self.scope_job(project)],
                                     work_contract=dict(max_activations=1)))
            run = self.approve(plan, project)
            pair[variant] = dict(project=project.name, run=run, evaluator="scope")
        spec = dict(version=1, pairs=[pair], max_activations=2)
        preview = trials.inspect(self.workspace, spec)
        self.assertEqual(preview["manifest"]["reserved_activations"], 2)
        self.assertNotIn("rows", preview)
        with self.assertRaises(ValueError):
            trials.inspect(self.workspace, spec, approval="0" * 64)
        for item in preview["manifest"]["variants"]:
            self.assertEqual(foundation.read(self.workspace / item["project"], item["run"])["claimed"], 0)
        with self.assertRaises(ValueError):
            trials.inspect(self.workspace, dict(spec, max_activations=1))
        with self.assertRaises(ValueError):
            trials.inspect(self.workspace, dict(spec, pairs=[dict(pair, treatment=pair["baseline"])]))
        # Legacy preview is preserved; the v2 route adds exact settings and
        # environment metadata to the same ordinary local-check plans.
        spec = dict(spec, version=2)
        preview = trials.inspect(self.workspace, spec)
        self.assertIn("git", preview["manifest"]["environment"])
        self.assertIn("job_spec_sha256", preview["manifest"]["variants"][0])
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            trials.inspect(self.workspace, spec, record=True, expected="0"*64)
        result = trials.inspect(self.workspace, spec, approval=preview["id"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["task_pass"], 2, result)
        self.assertEqual(result["mechanism_pass"], 2, result)
        self.assertEqual(result["attributed_count"], 2)
        for obs in result["rows"]:
            trace = obs["mechanism_evidence"]
            self.assertEqual(trace["settlement"], obs["run_revision"])
            self.assertEqual(trace["failed"], [])
            self.assertEqual(trace["cause"], "none")
        self.assertEqual(result["attributed_task_pass"], 2)
        self.assertEqual(result["attributed_mechanism_pass"], 2)
        self.assertTrue(all(receipt["trial"] for receipt in result["launches"]))
        replay = trials.inspect(self.workspace, spec, record=True, expected=preview["id"])
        self.assertTrue(replay["manifest_revalidated"])
        self.assertEqual(result["rows"], replay["rows"])
        self.assertTrue(all(row["admission_time"]["coverage"] == "complete" for row in replay["rows"]))
        with self.assertRaises(ValueError):
            trials.inspect(self.workspace, spec, approval=preview["id"])
        self.assertEqual(sum(row["claimed"] for row in result["rows"]), 2)


    def test_task_pass_does_not_waive_injected_claim_violation(self):
        ticket = self.assignment()
        jobs = [self.scope_job(job="scope"), self.scope_job(job="second")]
        plan = self.plan(ticket, jobs, work_contract=dict(max_activations=2, max_attempts_per_job=1))
        run = self.approve(plan)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        item = dict(run=run, evaluator="scope", work_contract=plan["work_contract"],
                    repeat="fault", variant="treatment")
        self.assertEqual(trials.observation(self.project, item)["mechanism_outcome"], "pass")
        with journal.connection(journal.location(self.project),write=True) as db:
            event = next(e for e in journal.matching_events(db,run,kind="attempt-passed") if e["job"] == "second")
            original = journal.encoded(event)
            event["kind"] = "attempt-failed"
            db.execute("UPDATE events SET document=? WHERE id=?",(journal.encoded(event),event["id"]))
            with self.assertRaisesRegex(ValueError,"claims or occupancy"):
                contracts.verify_group_limits(db,run,plan)
        tampered = trials.observation(self.project,item)
        self.assertEqual(tampered["task_outcome"],"pass")
        self.assertEqual(tampered["mechanism_outcome"],"fail")
        with journal.connection(journal.location(self.project),write=True) as db:
            db.execute("UPDATE events SET document=? WHERE id=?",(original,event["id"]))
        # Explicit fault injection, not a supported way to create an attempt.
        with journal.connection(journal.location(self.project), write=True) as db:
            db.execute("INSERT INTO attempts(id,run,job,state) VALUES (?,?,?,?)",
                       ("a-injected-fault", run, "second", "failed"))
        result = trials.observation(self.project, item)
        self.assertEqual(result["task_outcome"], "pass", result)
        self.assertEqual(result["mechanism_outcome"], "fail", result)
        self.assertEqual(result["mechanism_criteria"]["retained-journal-coverage"], "unknown")
        fault = trials.observation(self.project, item, extended=True)["mechanism_evidence"]
        self.assertEqual(fault["cause"], "unknown")
        self.assertIn("journal-claim-bound", fault["failed"])
        self.assertIn("retained-journal-coverage", fault["unknown"])
        self.assertEqual(fault["checkpoint"], result["checkpoint"])
