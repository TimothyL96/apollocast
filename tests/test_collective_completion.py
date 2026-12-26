"""G08 completion: bounded evidence exchange and candidate lifecycle."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, skipUnless, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import adapters, delegation, delegation_mcp, evidence_exchange, journal, process, review, scheduler
from team_builder import plan_drafts
from team_builder.model import new_seat
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import mock_invocation, script_help
from tests.test_delegation_mcp import call, initialize


class EvidenceExchangeTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    child = test_run_engine.RunEngineTests.child

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_progressive_release_real_report_and_reconnect(self):
        ticket = self.assignment()
        requester = new_seat("worker", "requester", None)
        target = new_seat("worker", "target", None)
        target["settings"] = dict(harness="codex", provider="chatgpt")
        ticket["team"].update(nodes=[requester, target], next_id=3, architecture=dict(version=1, groups=[], edges=[
            dict(id="ask", kind="delegate", source="requester", target="target", pass_on="none"),
            dict(id="reply", kind="reply", source="target", target="requester", pass_on="targeted")]))
        ticket = perform(self.project, "update", ticket)
        spec = dict(jobs=[dict(id="report", seat="target", kind="harness", instruction="Produce fixture report", paths=[], timeout_seconds=90)],
                    review=dict(authors=["report"], criteria=[dict(id="criterion", requested="Report the answer", evidence=["report"])]))
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 0, spec)
        executable = self.workspace / "codex"
        executable.write_text(script_help(f"#!{sys.executable}\n" + '''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 sys.stdin.read()
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('answer: first finding\\nanswer: second finding\\nsecret=answer PRIVATE_CREDENTIAL\\nUnrelated PRIVATE_REPORT_LINE\\n<thinking>answer PRIVATE_REASONING</thinking>\\n', encoding='utf-8')
'''), encoding="utf-8")
        executable.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()
        params = dict(requester="requester", target="target", recipient="requester", ttl=900)
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(executable), "CODEX_HOME": str(home)}), mock.patch.object(adapters, "PROBE_TIMEOUT", 30):
            with self.assertRaisesRegex(ValueError, "result channel"):
                delegation.issue(self.project, ticket["id"], **params)
            params["evidence_queries"] = True
            grant_preview = delegation.issue(self.project, ticket["id"], **params)
            issued = delegation.issue(self.project, ticket["id"], **params, approval=grant_preview["digest"])
            token = issued["credentials"]["requester"]
            connection = delegation.Connection(self.project, token)
            self.addCleanup(connection.close)
            session = delegation_mcp.Session(connection)
            initialize(session)
            self.assertIn("apollo_request_evidence", session.tools(connection.inspect()))
            proposal = connection.propose("task-1", "task")
            def ask(correlation, query):
                result = call(session, "apollo_request_evidence", proposal=proposal["id"], correlation=correlation, query=query)
                self.assertFalse(result["isError"], result)
                return result["structuredContent"]
            first = ask("info-1", "answer")
            key = first["id"]
            self.assertEqual(first, ask("info-1", "answer"))
            self.assertTrue(call(session, "apollo_request_evidence", proposal=proposal["id"], correlation="info-1", query="changed")["isError"])
            self.assertTrue(call(session, "apollo_request_evidence", proposal=proposal["id"], correlation="bad", query="secret=xyz")["isError"])
            self.assertEqual(evidence_exchange.fetch(connection, key)["state"], "awaiting-operator-release")
            self.assertEqual(evidence_exchange.list_requests(self.project, proposal["id"])[0]["id"], key)
            with self.assertRaises(ValueError):
                evidence_exchange.preview(self.project, key)
            self.assertIsNone(journal.binding(self.project))
            plan = delegation.preview(self.project, proposal["id"])
            run = plan["id"]
            delegation.preview(self.project, proposal["id"], approval=run)
            status = scheduler.execute(self.project, run)
            self.assertEqual(status["state"], "completed", status)
            with self.assertRaises(ValueError):
                evidence_exchange.preview(self.project, key)
            handoff = review.inspect(self.project, run)
            review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator", note="Verified fixture report")
            preview = evidence_exchange.preview(self.project, key)
            self.assertEqual([m["text"] for m in preview["selection"]["matches"]], ["answer: first finding", "answer: second finding"])
            self.assertNotIn("PRIVATE_", json.dumps(preview))
            self.assertEqual(evidence_exchange.fetch(connection, key)["state"], "awaiting-operator-release")
            with self.assertRaises(ValueError):
                evidence_exchange.preview(self.project, key, approval="0" * 64)
            self.assertTrue(evidence_exchange.preview(self.project, key, approval=preview["id"])["saved"])
            self.assertEqual(evidence_exchange.preview(self.project, key, approval=preview["id"])["id"], preview["id"])
            second = ask("info-2", "Unrelated")
            self.assertEqual(evidence_exchange.fetch(connection, second["id"])["state"], "awaiting-operator-release")
            ask("info-3", "absent")
            ask("info-4", "first")
            self.assertTrue(call(session, "apollo_request_evidence", proposal=proposal["id"], correlation="info-5", query="second")["isError"])
            connection.close()
            reopened = delegation.Connection(self.project, token)
            self.addCleanup(reopened.close)
            resumed = delegation_mcp.Session(reopened)
            initialize(resumed)
            response = call(resumed, "apollo_get_evidence", query=key)
            self.assertFalse(response["isError"], response)
            self.assertEqual(response["structuredContent"]["selection"], preview["selection"])
            self.assertNotIn("PRIVATE_", json.dumps(response))
            self.assertTrue(call(resumed, "apollo_get_evidence", query="1" * 64)["isError"])
            with journal.connection(journal.location(self.project)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM attempts WHERE run=?", (run,)).fetchone()[0], 1)
            # Tampering with canonical output must not serve previously released bytes.
            attempt = status["jobs"]["report"]["attempts"][0]["id"]
            report = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
            original = report.read_bytes()
            report.write_bytes(original + b"answer: forged\n")
            self.assertTrue(call(resumed, "apollo_get_evidence", query=key)["isError"])
            report.write_bytes(original)
            self.assertFalse(call(resumed, "apollo_get_evidence", query=key)["isError"])
            delegation.revoke(self.project, issued["grant"]["id"])
            with self.assertRaises(ValueError):
                evidence_exchange.fetch(reopened, key)


class CandidateLifecycleTests(TestCase):
    from tests.test_delivery import DeliveryTests as Fixture
    setUp = Fixture.setUp
    git = Fixture.git

    def test_concurrent_candidate_indexes_have_separate_writes_and_cleanup(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from run_engine import delivery, source

        rendezvous = Barrier(2, timeout=30)

        def propose(value):
            with delivery.repository(self.project, self.base) as root:
                patch = ("diff --git a/query.txt b/query.txt\n--- a/query.txt\n+++ b/query.txt\n"
                         "@@ -1 +1 @@\n-normalize=false\n+normalize=" + value + "\n").encode("ascii")
                tree = delivery.apply(root, self.base, patch)
                rendezvous.wait()
                self.assertEqual(source.git(root, "show", ":query.txt"), ("normalize=" + value + "\n").encode())
                return root, tree

        with ThreadPoolExecutor(max_workers=2) as pool:
            left, right = pool.map(propose, ["first", "second"])
        self.assertNotEqual(left[0], right[0])
        self.assertNotEqual(left[1], right[1])
        self.assertFalse(left[0].exists() or right[0].exists())
        self.assertEqual(source.git(self.project, "show", ":query.txt"), b"normalize=false\n")
        self.assertEqual((self.project / "query.txt").read_bytes(), b"normalize=false\n")
        with self.assertRaises(delivery.DeliveryError):
            with delivery.repository(self.project, self.base) as interrupted:
                delivery.apply(interrupted, self.base, b"invalid patch")
        self.assertFalse(interrupted.exists())

    def candidate(self, path, content, *, expected_state="completed"):
        """Use the real scheduler, scoped patch builder and protected Python check."""
        import subprocess
        from types import SimpleNamespace
        from run_engine import planner
        from tool_catalog import project_checks
        from tool_catalog.checks import digest
        from tool_catalog.registry import manage

        ref = "merge-fixture@1.0.0"
        ticket = perform(self.project, "create", dict(title="Improve two independent settings",
                                                      criteria="Keep both settings valid", profile="Delivery"))
        for seat in ticket["team"]["nodes"]:
            if seat["id"] == "worker-2":
                seat["settings"] = dict(harness="codex")
            if seat["id"] == "reviewer-4":
                seat["tools"] = [ref]
        ticket = perform(self.project, "update", ticket)
        definition = dict(ref=ref, description="Check both settings", commit=self.base, script="merge-check.py",
                          paths=["table.txt", "query.txt"], limits=dict(timeout_seconds=10, output_bytes=4096,
                                                                       work_bytes=65536, work_entries=16))
        pin = manage(self.project, "prepare-project", dict(definition=definition))
        manage(self.project, "approve", dict(digest=digest(pin["tool"])))
        jobs = [dict(id="edit", kind="edit", seat="worker-2", instruction="Improve one approved setting",
                     paths=[path], write_paths=[path]),
                dict(id="check", kind="tool", seat="reviewer-4", instruction="Verify candidate settings",
                     tool=ref, candidate=True, input={}, needs=["edit"])]
        spec = dict(jobs=jobs, work_contract=dict(max_native_parallel=1, max_native_activations=1,
                    max_activations=2, verification_reserve={"check":1}),
                    review=dict(authors=["edit"], reviewer="reviewer-4", criteria=[dict(
            id="valid", requested="Both settings valid", evidence=["check"])]))
        plan = planner.make_plan(self.project, ticket["id"], spec)
        run = digest(plan)
        journal.save_approval(self.project, plan, run)

        def adapter(seat, *, prompt, cwd, output_path, **kwargs):
            supplied = json.loads(prompt.split("\n\n")[-1])
            self.assertEqual(supplied["write_paths"], [path])
            self.assertEqual(list(cwd.iterdir()), [])
            return SimpleNamespace(kind="codex", version="fixture", requested={}, confirmed={}, permission_profile="fixture",
                                   content=json.dumps(dict(changes=[dict(path=path, content=content)])).encode(), capture_stdout=False,
                                   source_blind=False)

        def execute(invocation, *, output, stdout, started, **options):
            self.assertTrue(started())
            stdout(b'{"type":"thread.started","thread_id":"fixture-candidate-session"}\n')
            output.write_bytes(invocation.content)
            return "passed", None

        def observe(argv, *, cwd, started, **options):
            self.assertTrue(started())
            result = subprocess.run(argv, cwd=cwd, env=options["env"], capture_output=True, timeout=10, check=False)
            return dict(state="exit", exit_status=result.returncode, output_bytes=len(result.stdout) + len(result.stderr),
                        stdout=result.stdout.decode(), stderr=result.stderr.decode())

        with mock.patch.object(planner, "readiness", return_value={job["id"]: {"ready": True} for job in jobs}), \
                mock.patch.object(adapters, "prepare_adapter", side_effect=mock_invocation(adapter)), \
                mock.patch.object(process, "execute", side_effect=execute), \
                mock.patch.object(process, "observe", side_effect=observe):
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], expected_state, status)
        return run, status

    def test_checkpoint_prune_restore_verified_fork_and_disjoint_merge(self):
        from run_engine import candidate_lifecycle as life, edits, foundation, source
        from team_builder import runs
        (self.project / "merge-check.py").write_text(
            "from pathlib import Path\n"
            "assert Path('table.txt').read_text() in ('page=25\\nexport=25\\n', 'page=25\\nexport=33\\n')\n"
            "assert Path('query.txt').read_text() in ('normalize=false\\n', 'normalize=true\\n')\n"
            "print('valid')\n", encoding="utf-8")
        self.git("add", "merge-check.py")
        self.git("commit", "-qm", "Pin independent settings check")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        one, status = self.candidate("table.txt", "page=25\nexport=33\n")
        two, _ = self.candidate("query.txt", "normalize=true\n")
        three, _ = self.candidate("table.txt", "page=25\nexport=33\n")
        def capture(run):
            self.assertIsNone(life.history(self.project, run)["head"])
            preview = runs.perform(self.project, "candidate-checkpoint", dict(id=run, action="capture"))
            self.assertIsNone(life.history(self.project, run)["head"])
            with self.assertRaises(ValueError):
                life.save(self.project, run, "capture", approval="0" * 64)
            record = runs.perform(self.project, "candidate-checkpoint", dict(id=run, action="capture", approval=preview["id"]))
            self.assertTrue(life.history(self.project, run)["available"])
            return dict(run=run, checkpoint=record["id"])
        a, b, c = [capture(run) for run in (one, two, three)]
        before = foundation.read(self.project, one)
        editor, checker = before["attempts"]
        self.assertEqual((editor["job"], checker["job"]), ("edit", "check"))
        self.assertEqual(before["claim_replay"], "pass")
        self.assertEqual(before["reservation"]["remaining"], 0)
        self.assertNotEqual(editor["agent"], checker["agent"])
        self.assertNotEqual(editor["task"], checker["task"])
        self.assertEqual(len(editor["native_session"]), 64)
        self.assertIsNone(checker["native_session"])
        self.assertNotIn("fixture-candidate-session", json.dumps(before))
        replica = foundation.read(self.project, three)["attempts"][0]
        for field in ("agent", "task", "native_session", "id"):
            self.assertNotEqual(editor[field], replica[field])
        receipt = review.progress_receipt(self.project, one)
        self.assertEqual(receipt["candidate"]["edits"][0]["attempt"], editor["id"])
        proof, = receipt["checks"][0]["evidence"]
        self.assertEqual((proof["task"], proof["attempt"]), (checker["task"], checker["id"]))
        with self.assertRaisesRegex(ValueError, "human-approved"):
            life.fork_preview(self.project, one, a["checkpoint"])
        merged = runs.perform(self.project, "candidate-merge", dict(id=one, checkpoints=[a, b]))
        self.assertEqual(merged["paths"], ["query.txt", "table.txt"])
        self.assertFalse(merged["exportable"])
        self.assertEqual(merged["state"], "fresh-protected-checks-and-human-review-required")
        self.assertEqual(merged, life.merge_preview(self.project, [a, b]))
        with self.assertRaisesRegex(ValueError, "conflict"):
            life.merge_preview(self.project, [a, c])
        # The preview does not manufacture a review or change the actual checkout.
        self.assertIsNone(review.inspect(self.project, one)["verdict"])
        self.assertEqual(source.head(self.project), self.base)
        self.assertEqual((self.project / "table.txt").read_bytes(), b"page=25\nexport=25\n")
        self.assertEqual((self.project / "query.txt").read_bytes(), b"normalize=false\n")
        pruned = life.preview(self.project, one, "prune", parent=a["checkpoint"])
        life.save(self.project, one, "prune", parent=a["checkpoint"], approval=pruned["id"])
        self.assertFalse(life.history(self.project, one)["available"])
        with self.assertRaises(ValueError):
            life.merge_preview(self.project, [a, b])
        with self.assertRaises(ValueError):
            life.preview(self.project, one, "restore", parent=a["checkpoint"])
        attempt = status["jobs"]["edit"]["attempts"][0]["id"]
        path = scheduler.attempt_path(self.project, one, attempt) / edits.PATCH
        original = path.read_bytes()
        path.write_bytes(original + b"tamper\n")
        with self.assertRaises(ValueError):
            life.preview(self.project, one, "restore", parent=pruned["id"])
        path.write_bytes(original)
        restored = life.preview(self.project, one, "restore", parent=pruned["id"])
        life.save(self.project, one, "restore", parent=pruned["id"], approval=restored["id"])
        self.assertEqual(restored["snapshot"], pruned["snapshot"])
        self.assertTrue(life.history(self.project, one)["available"])
        self.assertEqual(len(life.history(self.project, one)["checkpoints"]), 3)
        handoff = review.inspect(self.project, one)
        review.decide(self.project, one, handoff=handoff["handoff_id"], verdict="approved", by="Operator", note="Checked independent candidate")
        with mock.patch.object(life.collective, "protected_observations", return_value=[]):
            with self.assertRaisesRegex(ValueError, "fresh protected checks"):
                life.fork_preview(self.project, one, restored["id"])
        fork = runs.perform(self.project, "candidate-fork-preview", dict(id=one, checkpoint=restored["id"]))
        with self.assertRaises(ValueError):
            life.fork(self.project, one, restored["id"], approval="0" * 64)
        raw = life.fork(self.project, one, restored["id"], approval=fork["id"])
        self.assertEqual([item["job"] for item in fork["checks"]], ["check"])
        self.assertEqual(fork["checks"][0]["disposition"], "pass")
        self.assertEqual(fork["checks"][0]["run"], one)
        candidate = restored["snapshot"]["candidate"]
        self.assertEqual(receipt["candidate"]["id"], candidate["id"])
        self.assertEqual(fork["checks"][0]["attempt"], checker["id"])
        after = foundation.read(self.project, one)
        self.assertEqual(after["attempts"], before["attempts"])
        self.assertEqual(after["contract"], before["contract"])
        self.assertEqual(after["reservation"], before["reservation"])
        with self.assertRaisesRegex(ValueError, "parent or tree"):
            life.verify_fork(self.project, raw, dict(candidate, target=self.base))
        with self.assertRaises(ValueError):
            life.verify_fork(self.project, raw[:-16], candidate)
        bundle = self.area / "candidate.bundle"
        bundle.write_bytes(raw)
        other = self.area / "forked-project"
        self.git("clone", "--quiet", "--no-checkout", str(self.project), str(other), cwd=self.area)
        self.git("bundle", "verify", str(bundle), cwd=other)
        self.git("fetch", "--quiet", str(bundle), life.FORK_REF + ":refs/heads/forked", cwd=other)
        self.assertEqual(self.git("rev-parse", "refs/heads/forked^{tree}", cwd=other).strip().decode(), restored["snapshot"]["candidate"]["target"])
        self.assertEqual(self.git("rev-parse", "refs/heads/forked^", cwd=other).strip().decode(), self.base)
        self.assertEqual(self.git("show", "refs/heads/forked:table.txt", cwd=other), b"page=25\nexport=33\n")
        self.assertEqual(source.head(self.project), self.base)
        self.assertEqual((self.project / "table.txt").read_bytes(), b"page=25\nexport=25\n")
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts WHERE run=?", (one,)).fetchone()[0], 2)
        # Execute a new ordinary reviewed plan, using the exact combined tree.
        # The merge job must never dispatch a native adapter or inherit a parent check.
        import subprocess
        from run_engine import delivery, planner
        from tool_catalog.checks import digest
        refs = [dict(run=one, checkpoint=restored["id"]), b]
        combined = life.merge_preview(self.project, refs)
        ticket = perform(self.project, "create", dict(title="Improve two independent settings",
                                                      criteria="Keep both settings valid", profile="Delivery"))
        for seat in ticket["team"]["nodes"]:
            if seat["id"] == "reviewer-4":
                seat["tools"] = ["merge-fixture@1.0.0"]
        ticket = perform(self.project, "update", ticket)
        job = dict(id="merge", kind="edit", seat="worker-2", instruction="Reconstruct exact disjoint edits",
                   paths=combined["edit"]["write_paths"], write_paths=combined["edit"]["write_paths"],
                   merge=dict(checkpoints=refs, approval=combined["id"]))
        check = dict(id="check", kind="tool", seat="reviewer-4", instruction="Verify candidate settings",
                     tool="merge-fixture@1.0.0", candidate=True, input={}, needs=["merge"])
        spec = dict(jobs=[job, check], review=dict(authors=["merge"], reviewer="reviewer-4", criteria=[dict(
            id="valid", requested="Both settings valid", evidence=["check"])]))
        plan = planner.make_plan(self.project, ticket["id"], spec)
        self.assertEqual(plan["jobs"][0]["merge"], combined)
        with mock.patch.object(adapters, "probe_seat", side_effect=AssertionError("No native preflight")):
            self.assertTrue(planner.readiness(plan, self.project)["merge"]["ready"])
        spec["review"]["criteria"][0]["requested"] = "Different protected criterion"
        with self.assertRaisesRegex(ValueError, "protected evaluator"):
            planner.make_plan(self.project, ticket["id"], spec)
        spec["review"]["criteria"][0]["requested"] = "Both settings valid"
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        def observe(argv, *, cwd, started, **options):
            self.assertTrue(started())
            self.assertEqual((cwd / "table.txt").read_bytes(), b"page=25\nexport=33\n")
            self.assertEqual((cwd / "query.txt").read_bytes(), b"normalize=true\n")
            result = subprocess.run(argv, cwd=cwd, env=options["env"], capture_output=True, timeout=10, check=False)
            return dict(state="exit", exit_status=result.returncode, output_bytes=len(result.stdout) + len(result.stderr),
                        stdout=result.stdout.decode(), stderr=result.stderr.decode())
        with mock.patch.object(adapters, "prepare_adapter", side_effect=AssertionError("No native dispatch")), \
                mock.patch.object(process, "observe", side_effect=observe):
            merged_status = scheduler.execute(self.project, run)
        self.assertEqual(merged_status["state"], "completed", merged_status)
        verified = review.inspect(self.project, run)
        self.assertEqual(verified["handoff"]["issues"], [])
        self.assertEqual(verified["handoff"]["delivery"]["target"], combined["target"])
        self.assertEqual(verified["handoff"]["jobs"]["merge"]["observation"]["merge"]["preview"], combined["id"])
        with self.assertRaises(ValueError):
            review.inspect(self.project, run, export_patch=verified["handoff_id"])
        review.decide(self.project, run, handoff=verified["handoff_id"], verdict="approved", by="Operator", note="Fresh combined checks")
        artifact = review.inspect(self.project, run, export_patch=verified["handoff_id"])
        self.assertEqual(delivery.reproduce(self.project, artifact)["target"], combined["target"])
        from run_engine import trace
        events = trace.read(self.project, run, limit=100)["events"]
        projections = [event["merge"] for event in events if "merge" in event]
        self.assertEqual(len(projections), 1)
        self.assertEqual(projections[0]["target"], combined["target"])
        self.assertFalse(any(e["kind"] == "attempt-dispatched" and e["job"] == "merge" for e in events))
        # An approved but not yet dispatched merge is blocked when its parent
        # is pruned; a previously checked child remains independently verifiable.
        next_ticket = perform(self.project, "create", dict(title="Improve two independent settings",
                                                           criteria="Keep both settings valid", profile="Delivery"))
        for seat in next_ticket["team"]["nodes"]:
            if seat["id"] == "reviewer-4":
                seat["tools"] = ["merge-fixture@1.0.0"]
        next_ticket = perform(self.project, "update", next_ticket)
        second_plan = planner.make_plan(self.project, next_ticket["id"], spec)
        second_run = digest(second_plan)
        journal.save_approval(self.project, second_plan, second_run)
        later_prune = life.preview(self.project, two, "prune", parent=b["checkpoint"])
        life.save(self.project, two, "prune", parent=b["checkpoint"], approval=later_prune["id"])
        self.assertFalse(planner.readiness(second_plan, self.project)["merge"]["ready"])
        with self.assertRaises(ValueError):
            journal.save_approval(self.project, second_plan, second_run)
        with mock.patch.object(adapters, "prepare_adapter", side_effect=AssertionError("No native dispatch")), \
                mock.patch.object(process, "observe", side_effect=AssertionError("No stale merge check")):
            blocked = scheduler.execute(self.project, second_run)
        self.assertNotEqual(blocked["state"], "completed")
        self.assertEqual(blocked["jobs"]["check"]["attempts"], [])
        self.assertEqual(delivery.reproduce(self.project, review.inspect(self.project, run, export_patch=verified["handoff_id"]))["target"], combined["target"])
        path.write_bytes(original + b"tamper\n")
        self.assertFalse(life.history(self.project, one)["current"])
        with self.assertRaises(ValueError):
            life.fork(self.project, one, restored["id"], approval=fork["id"])


class ObserverInterventionTests(TestCase):
    from tests.test_collective_runs import CollectiveRuns as Fixture
    setUp = Fixture.setUp
    prepare = Fixture.prepare
    git = Fixture.git
    new_project = Fixture.new_project
    scope_job = Fixture.scope_job
    assignment = Fixture.assignment
    approve = Fixture.approve
    run_cli = Fixture.run_cli
    child = Fixture.child
    graph_assignment = Fixture.graph_assignment

    def test_advisory_observation_can_only_apply_exact_preapproved_retry(self):
        from run_engine import collective, planner, policy, trace
        from team_builder import runs
        from tool_catalog.checks import SCOPE
        ticket = self.graph_assignment()
        alpha, beta, watch = ticket["team"]["nodes"]
        alpha["tools"] = [SCOPE]
        advisor = new_seat("worker", "advisor", None)
        advisor["custom_role"] = dict(label="Advisory observer", behaviors=["observe"])
        unrelated = new_seat("worker", "unrelated", None)
        unrelated["custom_role"] = dict(label="Other observer", behaviors=["observe"])
        ticket["team"]["nodes"].extend([advisor, unrelated])
        ticket["team"]["next_id"] = 6
        arch = ticket["team"]["architecture"]
        arch["edges"].extend([dict(id="advice", kind="observe", source="alpha", target="advisor", pass_on="none"),
                              dict(id="unrelated-watch", kind="observe", source="beta", target="unrelated", pass_on="none")])
        arch["observers"] = [dict(seat=key, mode=mode, cadence="final", events=["attempt-failed"], limit=50)
                             for key, mode in (("watch", "passive"), ("advisor", "advisory"), ("unrelated", "advisory"))]
        ticket = perform(self.project, "update", ticket)
        before = self.git(self.project, "rev-parse", "HEAD")
        (self.project / "source.txt").write_text("Private changed source", encoding="utf-8")
        self.git(self.project, "add", "source.txt")
        self.git(self.project, "commit", "-qm", "Change fixture")
        job = self.scope_job(seat="alpha")
        job["input"].update(base=before, allowed=["fixture.json"])
        spec = dict(jobs=[job], work_contract=dict(max_activations=2),
                    retry_policy=dict(mode="rule", jobs=[job["id"]], max_retries=1, repeat_failure_limit=2))
        plan = planner.make_plan(self.project, ticket["id"], spec)
        run = self.approve(plan)
        with self.assertRaises(ValueError):
            collective.retry_proposal(self.project, run, "advisor")
        self.assertEqual(scheduler.execute(self.project, run)["state"], "failed")
        for actor in ("watch", "unrelated", "missing"):
            with self.assertRaisesRegex(ValueError, "scoped failure"):
                collective.retry_proposal(self.project, run, actor)
        preview = runs.perform(self.project, "observer-retry", dict(id=run, observer="advisor"))
        self.assertEqual(preview, self.run_cli(run, "--observer-retry", "advisor"))
        self.assertEqual(preview["policy_proposal"], policy.inspect(self.project, run)["digest"])
        self.assertEqual(preview["observation"], preview["action"]["trigger_event"])
        self.assertNotIn("Private changed source", json.dumps(preview))
        with self.assertRaises(ValueError):
            collective.retry_observed(self.project, run, "advisor", "0" * 64)
        self.assertEqual(len(journal.status(self.project, run)["jobs"]["scope"]["attempts"]), 1)
        result = collective.retry_observed(self.project, run, "advisor", preview["id"])
        self.assertEqual(result["control"]["outcome"], "accepted")
        self.assertEqual(result["control"]["observer_proposal"], preview)
        self.assertEqual(len(result["jobs"]["scope"]["attempts"]), 2)
        observed = [event["observer_proposal"] for event in trace.read(self.project, run, limit=100)["events"] if "observer_proposal" in event]
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0]["id"], preview["id"])
        with self.assertRaises(ValueError):
            collective.retry_observed(self.project, run, "advisor", preview["id"])
