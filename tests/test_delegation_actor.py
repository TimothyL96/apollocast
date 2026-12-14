"""Per-actor local capability revocation preserves scoped attribution."""

import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from run_engine import delegation, journal, scheduler
from team_builder.store import Conflict
from tests import test_delegation_mcp as fixture


class ActorRevocationTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    prepare = fixture.DelegationTests.prepare
    git = fixture.DelegationTests.git
    new_project = fixture.DelegationTests.new_project
    scope_job = fixture.DelegationTests.scope_job
    assignment = fixture.DelegationTests.assignment
    saved = fixture.DelegationTests.saved
    grant = fixture.DelegationTests.grant
    connect = fixture.DelegationTests.connect
    propose = fixture.DelegationTests.propose

    def test_revoked_requester_cannot_reconnect_or_initiate_but_recipient_keeps_status(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        grant_id = issued["grant"]["id"]
        requester = self.connect(issued)
        recipient = self.connect(issued, "consumer")
        proposal = self.propose(requester)
        preview = delegation.revoke_actor(self.project, grant_id, "requester")
        self.assertTrue(preview["lease_recorded"])
        self.assertFalse(preview["revoked"])
        self.assertNotIn(issued["credentials"]["requester"], repr(preview))
        result = delegation.revoke_actor(self.project, grant_id, "requester", approval=preview["id"])
        self.assertTrue(result["revoked"])
        self.assertIn("error", requester.reply(fixture.request(3, "tools/list")))
        with self.assertRaises(ValueError):
            delegation.Connection(self.project, issued["credentials"]["requester"])
        self.assertEqual(recipient.connection.status(proposal["id"])["state"], "awaiting-human-approval")
        self.assertTrue(fixture.call(recipient, "apollo_propose_task", correlation="forged")["isError"])
        self.assertIsNone(journal.binding(self.project))
        # A separate human decision can still approve the pending proposal.
        plan = delegation.preview(self.project, proposal["id"])
        delegation.preview(self.project, proposal["id"], approval=plan["id"])
        self.assertEqual(recipient.connection.status(proposal["id"])["state"], "approved")
        with self.assertRaises(ValueError):
            delegation.rotate(self.project, grant_id, "requester")
        recipient_preview = delegation.revoke_actor(self.project, grant_id, "consumer")
        delegation.revoke_actor(self.project, grant_id, "consumer", approval=recipient_preview["id"])
        with self.assertRaises(ValueError):
            recipient.connection.status(proposal["id"])
        self.assertEqual(scheduler.execute(self.project, plan["id"])["state"], "completed")

    def test_preview_rejects_changed_lease_and_allows_expired_cleanup(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        grant_id = issued["grant"]["id"]
        requester = self.connect(issued)
        preview = delegation.revoke_actor(self.project, grant_id, "requester")
        requester.connection.close()
        with self.assertRaises(Conflict):
            delegation.revoke_actor(self.project, grant_id, "requester", approval=preview["id"])
        with self.assertRaises(ValueError):
            delegation.revoke_actor(self.project, grant_id, "outsider")
        with mock.patch.object(delegation.time, "time", return_value=issued["grant"]["expires"] + 1):
            preview = delegation.revoke_actor(self.project, grant_id, "requester")
            result = delegation.revoke_actor(self.project, grant_id, "requester", approval=preview["id"])
            self.assertTrue(result["revoked"])
            self.assertEqual(result["expires"], issued["grant"]["expires"])

    def test_rotation_and_whole_grant_revocation_invalidate_actor_preview(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        grant_id = issued["grant"]["id"]
        old_preview = delegation.revoke_actor(self.project, grant_id, "requester")
        rotation = delegation.rotate(self.project, grant_id, "requester")
        rotated = delegation.rotate(self.project, grant_id, "requester", approval=rotation["id"])
        with self.assertRaises(Conflict):
            delegation.revoke_actor(self.project, grant_id, "requester", approval=old_preview["id"])
        current = delegation.revoke_actor(self.project, grant_id, "requester")
        delegation.revoke(self.project, grant_id)
        with self.assertRaises(Conflict):
            delegation.revoke_actor(self.project, grant_id, "requester", approval=current["id"])
        current = delegation.revoke_actor(self.project, grant_id, "requester")
        self.assertTrue(current["grant_revoked"])
        self.assertTrue(delegation.revoke_actor(self.project, grant_id, "requester", approval=current["id"])["revoked"])
        with self.assertRaises(ValueError):
            delegation.Connection(self.project, rotated["credential"])

    def test_same_actor_loses_both_roles_with_one_credential(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket, recipient="requester")
        self.assertEqual(set(issued["credentials"]), {"requester"})
        session = self.connect(issued)
        proposal = self.propose(session)
        preview = delegation.revoke_actor(self.project, issued["grant"]["id"], "requester")
        delegation.revoke_actor(self.project, issued["grant"]["id"], "requester", approval=preview["id"])
        with self.assertRaises(ValueError):
            session.connection.status(proposal["id"])
        with self.assertRaises(ValueError):
            session.connection.result(proposal["id"])

    def test_cli_preview_and_exact_actor_revocation(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        requester = self.connect(issued)
        recipient = self.connect(issued, "consumer")
        proposal = self.propose(requester)
        script = Path(__file__).resolve().parents[1] / "orchestrate.py"
        command = [sys.executable, "-I", "-B", str(script), "mcp", "--project", str(self.project),
                   "revoke-actor", issued["grant"]["id"], "--actor", "requester"]
        preview_process = subprocess.run(command, text=True, capture_output=True, timeout=30)
        self.assertEqual(preview_process.returncode, 0, preview_process.stderr)
        preview = json.loads(preview_process.stdout)
        self.assertFalse(preview["revoked"])
        self.assertTrue(preview["lease_recorded"])
        self.assertNotIn(issued["credentials"]["requester"], preview_process.stdout)
        denied = subprocess.run(command + ["--approve", "0" * 64], text=True, capture_output=True, timeout=30)
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(recipient.connection.status(proposal["id"])["state"], "awaiting-human-approval")
        approved = subprocess.run(command + ["--approve", preview["id"]], text=True, capture_output=True, timeout=30)
        self.assertEqual(approved.returncode, 0, approved.stderr)
        self.assertTrue(json.loads(approved.stdout)["revoked"])
        with self.assertRaises(ValueError):
            requester.connection.status(proposal["id"])
        self.assertEqual(recipient.connection.status(proposal["id"])["state"], "awaiting-human-approval")

    def test_registration_cli_is_preview_only_and_does_not_print_credentials(self):
        script = Path(__file__).resolve().parents[1] / "orchestrate.py"
        token = "private-test-token-" + "x" * 24
        before = self.git(self.project, "status", "--porcelain")
        for harness in ("codex", "claude", "copilot", "cline", "opencode", "other"):
            with self.subTest(harness=harness):
                command = [sys.executable, "-I", "-B", str(script), "mcp", "--project", str(self.project),
                           "registration", "--harness", harness]
                output = subprocess.run(command, text=True, capture_output=True, timeout=30,
                                        env=dict(os.environ, APOLLO_MCP_TOKEN=token))
                self.assertEqual(output.returncode, 0, output.stderr)
                result = json.loads(output.stdout)
                self.assertEqual(result["status"], "manual-unqualified")
                self.assertEqual(result["harness"], harness)
                self.assertEqual(result["args"][-1], "serve")
                self.assertNotIn(token, output.stdout + output.stderr)
        self.assertEqual(self.git(self.project, "status", "--porcelain"), before)
        self.assertEqual(delegation.list_proposals(self.project), [])

    def test_rotation_preview_and_old_session_fail_at_exact_expiry(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        requester = self.connect(issued)
        proposal = self.propose(requester)
        preview = delegation.rotate(self.project, issued["grant"]["id"], "requester")
        with mock.patch.object(delegation.time, "time", return_value=issued["grant"]["expires"]):
            with self.assertRaises(ValueError):
                delegation.rotate(self.project, issued["grant"]["id"], "requester", approval=preview["id"])
            with self.assertRaises(ValueError):
                requester.connection.status(proposal["id"])
            with self.assertRaises(ValueError):
                delegation.Connection(self.project, issued["credentials"]["requester"])

    def test_concurrent_identical_proposals_are_idempotent_and_changed_kind_is_refused(self):
        ticket, _ = self.saved()
        issued = self.grant(ticket)
        requester = self.connect(issued)
        with ThreadPoolExecutor(max_workers=4) as pool:
            proposals = list(pool.map(lambda _: requester.connection.propose("same-request", "review"), range(4)))
        self.assertTrue(all(item == proposals[0] for item in proposals))
        with self.assertRaises(ValueError):
            requester.connection.propose("same-request", "task")
        with self.assertRaises(ValueError):
            requester.connection.propose("different-request", "review")
        stored = delegation.list_proposals(self.project)
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["proposal"]["id"], proposals[0]["id"])
        self.assertIsNone(journal.binding(self.project))
