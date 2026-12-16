"""G05 real journal/stdio checks without native inference or registration."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from run_engine import delegation, delegation_mcp, journal, review, scheduler
from team_builder import plan_drafts, runs
from team_builder.store import database, perform
from tests import test_run_engine
from tool_catalog.checks import digest
from tool_catalog.mcp import VERSION


def request(key, method, **params):
    return dict(jsonrpc="2.0", id=key, method=method, params=params)


def initialize(session):
    reply = session.reply(request(1, "initialize", protocolVersion=VERSION, capabilities={}, clientInfo={}))
    assert reply["result"]["protocolVersion"] == VERSION
    assert session.reply(dict(jsonrpc="2.0", method="notifications/initialized")) is None


def call(session, name, **args):
    reply = session.reply(request(2, "tools/call", name=name, arguments=args))
    return reply.get("result", reply)


class DelegationTests(unittest.TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    assignment = test_run_engine.RunEngineTests.assignment

    def saved(self, project=None):
        project = project or self.project
        ticket = self.assignment(project)
        spec = dict(jobs=[self.scope_job(project)], review=dict(authors=["scope"], criteria=[dict(
            id="criterion", requested="Check exact approved paths", evidence=["scope"])], candidates=["source.txt"]))
        plan_drafts.save(project, ticket["id"], ticket["revision"], 0, spec)
        return ticket, spec

    def grant(self, ticket, recipient="consumer", project=None, **kwargs):
        project = project or self.project
        params = dict(requester="requester", target="local-check", recipient=recipient, ttl=300, **kwargs)
        preview = delegation.issue(project, ticket["id"], **params)
        self.assertFalse(preview["issued"])
        result = delegation.issue(project, ticket["id"], **params, approval=preview["digest"])
        return result

    def connect(self, grant, actor="requester", project=None):
        connection = delegation.Connection(project or self.project, grant["credentials"][actor])
        self.addCleanup(connection.close)
        session = delegation_mcp.Session(connection)
        initialize(session)
        return session

    def propose(self, session):
        result = call(session, "apollo_request_review", correlation="review-1")
        self.assertFalse(result["isError"], result)
        self.assertTrue(result["structuredContent"]["requires_human_approval"])
        return result["structuredContent"]["proposal"]

    def test_reviewed_round_trip_with_separate_recipient_and_no_launch_before_approval(self):
        ticket, _ = self.saved()
        grant = self.grant(ticket)
        requester = self.connect(grant)
        receiver = self.connect(grant, "consumer")
        self.assertFalse(call(requester, "apollo_list_team")["isError"])
        self.assertTrue(call(receiver, "apollo_propose_task", correlation="forged")["isError"])
        proposal = self.propose(requester)
        self.assertEqual(proposal, self.propose(requester))  # idempotent replay
        self.assertTrue(call(requester, "apollo_propose_task", correlation="other")["isError"])
        self.assertTrue(call(requester, "apollo_request_review", correlation="review-1", target="other")["isError"])
        self.assertTrue(call(requester, "apollo_get_result", proposal=proposal["id"])["isError"])
        self.assertEqual(receiver.connection.status(proposal["id"])["state"], "awaiting-human-approval")
        self.assertEqual(receiver.connection.result(proposal["id"])["state"], "not-reviewed")
        self.assertIsNone(journal.binding(self.project))
        preview = delegation.preview(self.project, proposal["id"])
        run = preview["id"]
        self.assertEqual(preview["plan"]["work_contract"]["max_activations"], 1)
        self.assertEqual(preview["plan"]["delegation"], proposal)
        with self.assertRaises(ValueError):
            scheduler.execute(self.project, run)
        with self.assertRaises(ValueError):
            delegation.preview(self.project, proposal["id"], approval="0" * 64)
        self.assertIsNone(journal.binding(self.project))
        approved = delegation.preview(self.project, proposal["id"], approval=run)
        self.assertTrue(approved["approved"])
        self.assertEqual(requester.connection.status(proposal["id"])["state"], "approved")
        self.assertEqual(runs.read_status(self.project, run)["plan"]["delegation"], proposal)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        self.assertEqual(receiver.connection.result(proposal["id"])["state"], "not-reviewed")
        handoff = review.inspect(self.project, run)
        self.assertEqual(handoff["handoff"]["issues"], [])
        review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator",
                      note="Human verified fixture")
        result = receiver.connection.result(proposal["id"])
        self.assertEqual(result["state"], "reviewed")
        self.assertEqual(result["handoff"], handoff["handoff_id"])
        self.assertEqual(result["correlation"], digest("review-1"))
        self.assertEqual(result["criteria"], [{"id": "criterion", "state": "passed"}])
        self.assertIn("receipt", result["evidence"])
        self.assertNotIn("source.txt", json.dumps(result))
        self.assertNotIn("Human verified fixture", json.dumps(result))
        self.assertNotIn("approved source", json.dumps(result))
        self.assertEqual(delegation.preview(self.project, proposal["id"], approval=run)["id"], run)
        with journal.connection(journal.location(self.project)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM delegation_admissions").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM attempts WHERE run=?", (run,)).fetchone()[0], 1)
        delegation.revoke(self.project, grant["grant"]["id"])
        with self.assertRaises(ValueError):
            receiver.connection.result(proposal["id"])
        self.assertEqual(journal.status(self.project, run)["state"], "completed")

    def test_graph_delegation_requires_explicit_request_and_result_directions(self):
        from team_builder.model import new_seat
        ticket, spec = self.saved()
        requester = new_seat("worker", "requester", None)
        target = new_seat("worker", "target", None)
        target["tools"] = [spec["jobs"][0]["tool"]]
        consumer = new_seat("worker", "consumer", None)
        ticket["team"].update(nodes=[requester, target, consumer], next_id=4,
                              architecture=dict(version=1, groups=[], edges=[
                                  dict(id="delegate", kind="delegate", source="requester", target="target", pass_on="none"),
                                  dict(id="reply", kind="reply", source="target", target="requester", pass_on="full-authorized")]))
        ticket = perform(self.project, "update", ticket)
        spec["jobs"][0]["seat"] = "target"
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, spec)
        with self.assertRaisesRegex(ValueError, "result channel"):
            delegation.issue(self.project, ticket["id"], requester="requester", target="target", recipient="consumer", ttl=300)
        with self.assertRaisesRegex(ValueError, "delegation channel"):
            delegation.issue(self.project, ticket["id"], requester="consumer", target="target", recipient="consumer", ttl=300)
        params = dict(requester="requester", target="target", recipient="requester", ttl=300)
        preview = delegation.issue(self.project, ticket["id"], **params)
        grant = delegation.issue(self.project, ticket["id"], **params, approval=preview["digest"])
        requester = self.connect(grant)
        proposal = self.propose(requester)
        self.assertEqual(proposal["graph_route"]["request"], "delegate")
        self.assertEqual(proposal["graph_route"]["result"], "reply")
        plan = delegation.preview(self.project, proposal["id"])
        run = plan["id"]
        delegation.preview(self.project, proposal["id"], approval=run)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        handoff = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator", note="Reviewed graph fixture")
        self.assertEqual(requester.connection.result(proposal["id"])["state"], "reviewed")

    def test_revision_bound_grant_revocation_and_stale_preview(self):
        ticket, spec = self.saved()
        grant = self.grant(ticket)
        requester = self.connect(grant)
        proposal = self.propose(requester)
        plan = delegation.preview(self.project, proposal["id"])
        spec["jobs"][0]["instruction"] = "Changed check instruction"
        plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, spec)
        with self.assertRaises(ValueError):
            delegation.preview(self.project, proposal["id"], approval=plan["id"])
        self.assertIn("error", requester.reply(request(3, "tools/list")))
        with self.assertRaises(ValueError):
            journal.save_approval(self.project, plan["plan"], plan["id"], draft_revision=1)
        self.assertIsNone(journal.binding(self.project))
        next_grant = self.grant(ticket)
        next_requester = self.connect(next_grant)
        next_proposal = self.propose(next_requester)
        next_plan = delegation.preview(self.project, next_proposal["id"])
        delegation.revoke(self.project, next_grant["grant"]["id"])
        with self.assertRaises(ValueError):
            journal.save_approval(self.project, next_plan["plan"], next_plan["id"], draft_revision=2)
        self.assertIsNone(journal.binding(self.project))

    def test_scope_and_session_boundaries(self):
        ticket, _ = self.saved()
        grant = self.grant(ticket)
        requester = self.connect(grant)
        with self.assertRaises(ValueError):
            delegation.Connection(self.project, grant["credentials"]["requester"])
        other = self.new_project("other")
        with self.assertRaises(ValueError):
            delegation.Connection(other, grant["credentials"]["requester"])
        self.assertTrue(call(requester, "apollo_get_status", proposal="0" * 64)["isError"])
        self.assertTrue(call(requester, "apollo_approve", correlation="review-1")["isError"])
        self.assertIsNone(requester.reply(dict(jsonrpc="2.0", method="tools/call", params={"name": "apollo_propose_task"})))
        self.assertIsNone(delegation.list_proposals(self.project)[0]["proposal"])
        with database(self.project, read_only=True) as db:
            all_rows = repr(list(db.execute("SELECT * FROM delegation_credentials")))
            for token in grant["credentials"].values():
                self.assertNotIn(token, all_rows)
        with mock.patch.object(delegation.time, "time", return_value=grant["grant"]["expires"] + 1):
            self.assertIn("error", requester.reply(request(3, "tools/list")))
        requester.connection.close()
        reopened = self.connect(grant)
        self.assertTrue(call(requester, "apollo_list_team").get("error"))
        self.assertFalse(call(reopened, "apollo_list_team")["isError"])

    def test_rotation_recovers_one_lease_without_new_proposal_or_expiry(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        key = issued["grant"]["id"]
        requester = self.connect(issued)
        receiver = self.connect(issued, "consumer")
        proposal = self.propose(requester)
        with self.assertRaises(ValueError):
            delegation.rotate(self.project, key, "outsider")
        pin = delegation.rotate(self.project, key, "requester")
        self.assertTrue(pin["lease_recorded"])
        self.assertNotIn("credential", pin)
        requester.connection.close()
        with self.assertRaisesRegex(ValueError, "preview changed"):
            delegation.rotate(self.project, key, "requester", approval=pin["id"])
        old = self.connect(issued)
        pin = delegation.rotate(self.project, key, "requester")
        rotated = delegation.rotate(self.project, key, "requester", approval=pin["id"])
        self.assertEqual(rotated["expires"], issued["grant"]["expires"])
        self.assertNotEqual(rotated["credential"], issued["credentials"]["requester"])
        self.assertIn("error", old.reply(request(3, "tools/list")))
        with self.assertRaises(ValueError):
            delegation.Connection(self.project, issued["credentials"]["requester"])
        with self.assertRaises(ValueError):
            delegation.rotate(self.project, key, "requester", approval=pin["id"])
        new = self.connect(dict(credentials={"requester": rotated["credential"]}))
        old.connection.close()  # Cannot clear the replacement lease.
        self.assertEqual(self.propose(new), proposal)
        self.assertEqual(receiver.connection.status(proposal["id"])["state"], "awaiting-human-approval")
        self.assertIsNone(journal.binding(self.project))
        with database(self.project, read_only=True) as db:
            self.assertNotIn(rotated["credential"], repr(list(db.execute("SELECT * FROM delegation_credentials"))))
            self.assertEqual(db.execute("SELECT count(*) FROM delegation_credentials").fetchone()[0], 2)
        delegation.revoke(self.project, key)
        with self.assertRaises(ValueError):
            delegation.rotate(self.project, key, "requester")

    def test_operator_queue_pages_and_does_not_admit_or_disclose_credentials(self):
        ticket, _ = self.saved()
        grant = self.grant(ticket)
        session = self.connect(grant)
        proposal = self.propose(session)
        delegation.revoke(self.project, grant["grant"]["id"])
        second = self.grant(ticket)
        page = delegation.operator_queue(self.project, limit=1)
        self.assertEqual(page["entries"][0]["grant"]["id"], second["grant"]["id"])
        old = delegation.operator_queue(self.project, before=page["next_before"], limit=1)
        self.assertEqual(old["entries"][0]["proposal"], proposal)
        self.assertEqual(old["entries"][0]["state"], "revoked")
        self.assertIsNone(old["next_before"])
        self.assertIsNone(journal.binding(self.project))
        for token in [*grant["credentials"].values(), *second["credentials"].values()]:
            self.assertNotIn(token, json.dumps([page, old]))
        self.assertEqual(delegation.operator_queue(self.new_project("empty"))["entries"], [])
        with self.assertRaises(ValueError):
            delegation.operator_queue(self.project, limit=1000)

    def test_ambiguous_stdio_frames_cannot_create_proposals(self):
        ticket, _ = self.saved()
        grant = self.grant(ticket, recipient="requester")
        messages = [request(1, "initialize", protocolVersion=VERSION, capabilities={}, clientInfo={}),
                    dict(jsonrpc="2.0", method="notifications/initialized")]
        payload = "".join(json.dumps(item) + "\n" for item in messages)
        payload += '{"jsonrpc":"2.0","id":2,"method":"ping","method":"tools/call","params":{"name":"apollo_propose_task","arguments":{"correlation":"duplicate"}}}\n'
        payload += '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"apollo_propose_task","arguments":{"correlation":"ambiguous","correlation":"second"}}}\n'
        payload += '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"apollo_propose_task","arguments":{"correlation":"nan"},"_meta":{"value":NaN}}}\n'
        env = dict(os.environ, APOLLO_MCP_TOKEN=grant["credentials"]["requester"])
        child = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "orchestrate.py"), "mcp", "--project", str(self.project), "serve"],
                               input=payload, text=True, capture_output=True, env=env, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        replies = [json.loads(line) for line in child.stdout.splitlines()]
        self.assertEqual(len(replies), 4)
        self.assertTrue(all(item["error"]["code"] == -32700 for item in replies[1:]))
        self.assertIsNone(delegation.list_proposals(self.project)[0]["proposal"])

    def test_actual_stdio_cli_and_eof_lease(self):
        ticket, _ = self.saved()
        grant = self.grant(ticket, recipient="requester")
        messages = [request(1, "initialize", protocolVersion=VERSION, capabilities={}, clientInfo={}),
                    dict(jsonrpc="2.0", method="notifications/initialized"), request(2, "tools/list"),
                    request(3, "tools/call", name="apollo_propose_task", arguments={"correlation": "local-wire"}),
                    request(4, "tools/call", name="apollo_get_result", arguments={"proposal": "0" * 64})]
        payload = "".join(json.dumps(item) + "\n" for item in messages)
        env = dict(os.environ, APOLLO_MCP_TOKEN=grant["credentials"]["requester"])
        command = [sys.executable, "-I", "-B", str(ROOT / "orchestrate.py"), "mcp", "--project", str(self.project), "serve"]
        child = subprocess.run(command, input=payload, text=True, capture_output=True, env=env, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        responses = [json.loads(line) for line in child.stdout.splitlines()]
        self.assertEqual(len(responses), 4)
        self.assertEqual(len(responses[1]["result"]["tools"]), 5)
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertTrue(responses[3]["result"]["isError"])
        self.assertNotIn(env["APOLLO_MCP_TOKEN"], child.stdout + child.stderr)
        # Complete the same actual wire request through the ordinary operator
        # approval, execution and verdict, then reconnect to receive its evidence.
        proposal = responses[2]["result"]["structuredContent"]["proposal"]
        preview = delegation.preview(self.project, proposal["id"])
        run = preview["id"]
        delegation.preview(self.project, proposal["id"], approval=run)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        handoff = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=handoff["handoff_id"], verdict="approved", by="Operator",
                      note="Reviewed local wire fixture")
        result_payload = "".join(json.dumps(item) + "\n" for item in messages[:2] + [
            request(5, "tools/call", name="apollo_get_result", arguments={"proposal": proposal["id"]})])
        child = subprocess.run(command, input=result_payload, text=True, capture_output=True, env=env, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        result = json.loads(child.stdout.splitlines()[-1])["result"]["structuredContent"]
        self.assertEqual(result["state"], "reviewed")
        self.assertEqual(result["handoff"], handoff["handoff_id"])
        self.assertNotIn("Reviewed local wire fixture", child.stdout)
        reopened = self.connect(grant)
        self.assertFalse(call(reopened, "apollo_list_team")["isError"])
        # A legitimate historical result must not be returned as current after
        # the grant's pinned source changes.
        (self.project / "source.txt").write_text("changed", encoding="utf-8")
        self.git(self.project, "commit", "-qam", "changed approved source")
        self.assertIn("error", reopened.reply(request(6, "tools/call", name="apollo_get_result",
                                                    arguments={"proposal": proposal["id"]})))
        denied = subprocess.run(command, input=payload, text=True, capture_output=True,
                                env=dict(env, APOLLO_MCP_TOKEN="bad"), timeout=20)
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(denied.stdout, "")

    def test_bound_registration_uses_the_selected_actor_and_rotates_with_credential(self):
        from team_builder import runs
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        grant = issued["grant"]["id"]
        options = dict(grant=grant, actor="requester", harness="codex")
        preview = runs.perform(self.project, "delegation-registration", options)
        self.assertIn("apollo_propose_task", preview["tools"])
        self.assertNotIn("apollo_get_result", preview["tools"])
        self.assertFalse(preview["lease_recorded"])
        self.assertNotIn(issued["credentials"]["requester"], json.dumps(preview))
        self.assertNotIn("apollo_propose_task", runs.perform(self.project, "delegation-registration",
                         dict(options, actor="consumer"))["tools"])
        with self.assertRaises(ValueError):
            runs.perform(self.project, "delegation-registration", dict(options, actor="outsider"))

        def launch(token):
            return subprocess.run([preview["command"], *preview["args"]], input="", text=True,
                capture_output=True, timeout=20, env=dict(os.environ, APOLLO_MCP_TOKEN=token))

        self.assertNotEqual(launch(issued["credentials"]["consumer"]).returncode, 0)
        self.assertEqual(launch(issued["credentials"]["requester"]).returncode, 0)
        pin = delegation.rotate(self.project, grant, "requester")
        rotated = delegation.rotate(self.project, grant, "requester", approval=pin["id"])
        self.assertNotEqual(launch(rotated["credential"]).returncode, 0)
        preview = runs.perform(self.project, "delegation-registration", options)
        self.assertEqual(launch(rotated["credential"]).returncode, 0)
        self.assertEqual([row["proposal"] for row in delegation.list_proposals(self.project)], [None])

    def test_registration_preview_no_secret_or_mutation(self):
        for harness in ("codex", "claude", "copilot", "cline", "opencode"):
            result = delegation_mcp.registration_preview(self.project, harness)
            self.assertEqual(result["status"], "manual-unqualified")
            self.assertEqual(result["args"][-1], "serve")
            self.assertEqual(result["required_environment"], ["APOLLO_MCP_TOKEN"])
        self.assertEqual(delegation.list_proposals(self.project), [])
