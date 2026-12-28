"""Exercise the shared scheduler with a scripted direct Responses provider."""

import http.client
import io
import json
import socket
import time
import unittest
from unittest import mock

from run_engine import direct, journal, planner, recovery, responses, review, scheduler, task_context, task_inbox, tasks, trace
from run_engine import usage_limits
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tool_catalog.checks import digest
from tool_catalog.registry import manage


def tool(index, name, args):
    return dict(type="function_call", id=f"fc_{index}", call_id=f"call_{index}", name=name,
                arguments=json.dumps(args), status="completed")


def complete(index, value):
    key = f"resp_{index}"
    yield dict(type="apollo.transport", request_id=f"req_{index}")
    yield dict(type="response.created", sequence_number=0, response=dict(id=key))
    is_tool = value["type"] == "function_call"
    if is_tool:
        yield dict(type="response.function_call_arguments.delta", sequence_number=1,
                   item_id=value["id"], delta=value["arguments"])
    else:
        yield dict(type="response.output_text.delta", sequence_number=1, delta=value["content"][0]["text"])
    yield dict(type="response.output_item.done", sequence_number=2, item=value)
    yield dict(type="response.completed", sequence_number=3, response=dict(id=key, status="completed",
               output=[value], usage=dict(input_tokens=18, output_tokens=5, input_tokens_details={"cached_tokens": 0})))


def message(text):
    return dict(type="message", id="msg_fixture", role="assistant", status="completed",
                content=[dict(type="output_text", text=text, annotations=[])])


class ResponsesTransportTests(unittest.TestCase):
    def test_stream_cannot_impersonate_transport_metadata(self):
        response = mock.Mock(status=200)
        headers = {"Content-Type": "text/event-stream", "x-request-id": "req_header"}
        response.getheader.side_effect = lambda name, default: headers.get(name, default)
        frame = b'data: {"type":"apollo.transport","request_id":"req_stream"}\n\n'
        response.readline.side_effect = io.BytesIO(frame).readline
        transport = mock.Mock(sock=mock.Mock())
        transport.getresponse.return_value = response

        with mock.patch.object(responses.http.client, "HTTPSConnection", return_value=transport):
            stream = responses.request(b"{}", "fixture", request_id="fixture", deadline=time.monotonic() + 1,
                                       cancelled=lambda: False)
            self.assertEqual(next(stream), dict(type="apollo.transport", request_id="req_header"))
            with self.assertRaisesRegex(responses.ResponseStopped, "reserved transport event type"):
                next(stream)

    def test_deadline_interrupts_unterminated_stream_line(self):
        client, peer = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(peer.close)
        peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: unfinished")
        transport = mock.Mock(sock=client)

        def response():
            value = http.client.HTTPResponse(client)
            value.begin()
            return value

        transport.getresponse.side_effect = response
        with mock.patch.object(responses.http.client, "HTTPSConnection", return_value=transport):
            started = time.monotonic()
            stream = responses.request(b"{}", "fixture", request_id="fixture", deadline=started + 0.5,
                                       cancelled=lambda: False)
            self.assertEqual(next(stream)["type"], "apollo.transport")
            with self.assertRaises(responses.ResponseStopped) as stopped:
                next(stream)
        self.assertTrue(stopped.exception.uncertain)
        self.assertLess(time.monotonic() - started, 3)


class DirectExecutionTests(unittest.TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment

    def config(self):
        return patched_environment({direct.ACCOUNT_REVISION: "fixture-account", direct.CREDENTIAL: "fixture-provider-key"})

    def ticket(self):
        ticket = self.assignment(profile="Delivery")
        ticket["team"]["nodes"][1]["settings"] = dict(harness="direct", provider="openai", model="fixture-model")
        return perform(self.project, "update", ticket)

    def approve(self, ticket, spec, *, task=None):
        plan = planner.make_plan(self.project, ticket["id"], spec, task=task)
        run = digest(plan)
        journal.save_approval(self.project, plan, run)
        self.assertTrue(all(not item["attempts"] for item in journal.status(self.project, run)["jobs"].values()))
        return run

    def test_scoped_read_and_reports_settle_shared_usage(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Report the approved file")
        calls = []

        def request(body, credential, **_options):
            self.assertEqual(credential, "fixture-provider-key")
            self.assertNotIn(credential.encode(), body)
            decoded = json.loads(body)
            calls.append(decoded)
            self.assertFalse(decoded["store"])
            if len(calls) == 1:
                yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=2)))
            else:
                output = decoded["input"][-1]
                self.assertEqual(output["call_id"], f"call_{len(calls) - 1}")
                self.assertEqual(json.loads(output["output"])["lines"], ["approved source"])
                if len(calls) == 2:
                    yield from complete(2, tool(2, "read_lines", dict(path="source.txt", start=1, end=2)))
                else:
                    yield from complete(3, message("The approved file contains the expected source."))

        with self.config(), mock.patch.object(responses, "request", side_effect=request):
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status["jobs"])
        timeline = trace.read(self.project, run, limit=100)
        self.assertEqual(timeline["summary"]["coverage"], "complete", timeline["summary"])
        notices = [event for event in timeline["events"] if event["kind"].startswith("direct-")]
        self.assertEqual(sum(event["kind"] == "direct-call-settled" for event in notices), 3)
        self.assertTrue(all(event["authority"] == "metadata-only" for event in notices))
        self.assertNotIn("The approved file contains", json.dumps(notices))
        self.assertEqual(len(calls), 3)
        self.assertRegex(calls[0]["prompt_cache_key"], r"^[a-f0-9]{64}$")
        for call in calls[1:]:
            self.assertEqual(call["prompt_cache_key"], calls[0]["prompt_cache_key"])
            self.assertEqual(call["instructions"], calls[0]["instructions"])
            self.assertEqual(call["input"][0], calls[0]["input"][0])
        receipts = [event["details"] for event in status["events"] if event["kind"] == "direct-call-settled"]
        self.assertEqual(len(receipts), 3)
        self.assertEqual([item["fresh_input_tokens"] for item in receipts], [18, 18, 18])
        self.assertIsNone(receipts[0]["first_text_ms"])
        self.assertLessEqual(0, receipts[-1]["first_text_ms"])
        self.assertLessEqual(receipts[-1]["first_text_ms"], receipts[-1]["elapsed_ms"])
        text = [event["details"]["text"] for event in status["events"]
                if event["kind"] == "direct-stream" and event["details"]["stage"] == "text"]
        self.assertEqual("".join(text), "The approved file contains the expected source.")
        self.assertEqual([event["details"]["cache_hit"] for event in status["events"]
                          if event["kind"] == "direct-tool"], [False, True])
        self.assertNotIn("fixture-provider-key", json.dumps(status))
        usage = usage_limits.report(self.project, 0, int(time.time()) + 1)["groups"]
        self.assertEqual(usage[0]["observed"]["cached_input_tokens"], 0)
        self.assertEqual(usage[0]["observed"]["input_tokens"], 54)

    def test_short_report_flushes_at_completion(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=[], instruction="Return a short report")
        with self.config(), mock.patch.object(responses, "request", side_effect=lambda *_a, **_kw: complete(1, message("Done."))):
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status["jobs"])
        text = [event["details"]["text"] for event in status["events"]
                if event["kind"] == "direct-stream" and event["details"]["stage"] == "text"]
        self.assertEqual(text, ["Done."])

    def test_credential_in_split_text_and_ids_is_never_recorded(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")
        key = "fixture-provider-key"

        def request(*_args, **_options):
            item = dict(tool(1, "read_lines", dict(path="source.txt", start=1, end=1)), call_id="call_" + key)
            events = list(complete(1, item))
            events[0]["request_id"] = "req_" + key
            events[1]["response"]["id"] = events[-1]["response"]["id"] = "resp_" + key
            events[-1]["response"]["output"].append(message("Before " + key + " after."))
            chunks = [dict(type="response.output_text.delta", delta=part) for part in ("Before " + key[:-3], key[-3:] + " after.")]
            events[2:2] = chunks
            yield events[0]
            for sequence, event in enumerate(events[1:]):
                yield dict(event, sequence_number=sequence)

        with self.config(), mock.patch.object(responses, "request", side_effect=request):
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "failed")
        self.assertIn("returned credential material", status["jobs"]["answer"]["reason"])
        self.assertNotIn(key, json.dumps(status))
        self.assertFalse(any(event["kind"] == "direct-tool-intent" for event in status["events"]))
        [tool_event] = [event["details"] for event in status["events"] if event["kind"] == "direct-tool"]
        self.assertEqual(tool_event["outcome"], "skipped")
        text = [event["details"]["text"] for event in status["events"]
                if event["kind"] == "direct-stream" and event["details"]["stage"] == "text"]
        self.assertEqual("".join(text), "Before [credential redacted] after.")

    def test_completed_turn_requires_every_argument_delta_to_match_a_tool(self):
        item = tool(1, "read_lines", dict(path="source.txt", start=1, end=1))
        for case in ("orphaned", "mismatched", "refused"):
            with self.subTest(case=case):
                events = list(complete(1, item))
                if case == "mismatched":
                    events[2]["delta"] += " "
                else:
                    events[2]["item_id"] = "fc_orphan"
                    if case == "refused":
                        refused = dict(message(""), content=[dict(type="refusal", refusal="I cannot help.")])
                        events[-1]["response"]["output"].insert(0, refused)
                with self.assertRaisesRegex(responses.ResponseStopped, "inconsistent tool arguments|uncommitted calls"):
                    direct.consume(iter(events), mock.Mock())

    def test_optional_argument_completion_matches_fragments_and_finished_tool(self):
        item = tool(1, "read_lines", dict(path="source.txt", start=1, end=1))
        done = dict(type="response.function_call_arguments.done", item_id=item["id"], arguments=item["arguments"])
        events = list(complete(1, item))
        delta = events[2]

        def consume_arguments(*arguments):
            provider_events = [events[1], *arguments, *events[3:]]
            return direct.consume(iter([events[0], *(dict(event, sequence_number=seq)
                                  for seq, event in enumerate(provider_events))]), mock.Mock())

        self.assertEqual(consume_arguments(delta, done).calls, [item])
        self.assertEqual(consume_arguments(done).calls, [item])
        for arguments in ((delta, dict(done, arguments="{}")), (dict(done, arguments="{}"),),
                          (delta, done, done), (done, delta), (delta, dict(done, item_id="fc_orphan"))):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(responses.ResponseStopped, "tool arguments|uncommitted calls"):
                consume_arguments(*arguments)

    def test_targeted_report_exposes_only_selected_text_and_admits_no_tools(self):
        (self.project / "source.txt").write_text("Search marker: selected excerpt\nPrivate detail outside the selection\n",
                                                  encoding="utf-8")
        self.git(self.project, "add", "source.txt")
        self.git(self.project, "commit", "-qm", "Add targeted context fixture")
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], retrieval_query="Search marker",
                   instruction="Report selected context")
        output = message("The selected excerpt is present.")

        def request(body, _key, **_options):
            self.assertIn(b"selected excerpt", body)
            self.assertNotIn(b"Private detail", body)
            self.assertEqual(json.loads(body)["tools"], [])
            yield from complete(1, output)

        with self.config(), mock.patch.object(responses, "request", side_effect=request) as provider:
            plan = planner.make_plan(self.project, ticket["id"], {"jobs": [job]})
            [frozen] = plan["jobs"]
            self.assertEqual(frozen["direct"]["tools_sha256"], digest([]))
            legacy = dict(frozen, direct=dict(frozen["direct"], tools_sha256=digest(direct.READ_TOOLS)))
            self.assertIn("tool contract changed", direct.problem(legacy, plan["assignment"]["team"]["nodes"][1]["effective"]))
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
            self.assertEqual(status["state"], "completed", status["jobs"])
            output = tool(1, "read_lines", dict(path="source.txt", start=2, end=2))
            rejected = self.approve(ticket, {"jobs": [dict(job, id="another")]})
            status = scheduler.execute(self.project, rejected)
        self.assertEqual(provider.call_count, 2)
        self.assertEqual(status["state"], "failed")
        self.assertIn("tool outside the approved scope", status["jobs"]["another"]["reason"])
        self.assertFalse(any(event["kind"] == "direct-tool-intent" for event in status["events"]))

    def test_incomplete_arguments_leave_usage_uncertain_and_no_tool_effect(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=[], instruction="Return a report")

        def interrupted(*_args, **_options):
            yield dict(type="response.created", sequence_number=0, response={"id": "resp_fixture"})
            yield dict(type="response.output_text.delta", sequence_number=1,
                       delta="Visible progress here. fixture-provider-ke")
            yield dict(type="response.function_call_arguments.delta", sequence_number=2, item_id="fc_cut", delta="{")

        with self.config(), mock.patch.object(responses, "request", side_effect=interrupted):
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "failed")
        self.assertFalse(any(event["kind"] == "direct-tool" for event in status["events"]))
        text = [event["details"]["text"] for event in status["events"]
                if event["kind"] == "direct-stream" and event["details"]["stage"] == "text"]
        self.assertEqual(text, ["Visible progress here. "])
        usage = usage_limits.report(self.project, 0, int(time.time()) + 1)["groups"]
        self.assertEqual(usage[0]["uncertain"], 1)
        self.assertEqual(usage_limits.status(self.project)["holds"][direct.ROUTE]["reason"], "unknown")

    def test_malformed_unicode_records_uncertain_settlement(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=[], instruction="Return a report")
        with self.config(), mock.patch.object(responses, "request",
                                              side_effect=lambda *_a, **_kw: complete(1, message("malformed \ud800"))):
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "failed")
        self.assertIn("invalid Unicode", status["jobs"]["answer"]["reason"])
        [settled] = [event["details"] for event in status["events"] if event["kind"] == "direct-call-settled"]
        self.assertTrue(settled["uncertain"])

    def test_cancellation_after_first_response_skips_completed_tool(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")

        def interrupted(*_args, **_options):
            status = journal.status(self.project, run)
            stopped = recovery.control(self.project, run, "cancel", revision=status["revision"])
            self.assertEqual(stopped["control"]["outcome"], "accepted")
            yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=1)))

        with self.config(), mock.patch.object(responses, "request", side_effect=interrupted) as provider:
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "cancelled")
        self.assertEqual(provider.call_count, 1)
        [tool_event] = [event for event in status["events"] if event["kind"] == "direct-tool"]
        self.assertEqual(tool_event["details"]["outcome"], "skipped")

    def test_next_call_obeys_shared_request_limit(self):
        ticket = self.ticket()
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")
        rules = [dict(name="one", routes=[direct.ROUTE], seconds=60, starts=1, parallel=1)]
        usage_limits.update(rules, approve=usage_limits.update(rules)["digest"])

        def request(*_args, **_options):
            yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=1)))

        # Both requests must land in the same quota window, even across a real minute boundary.
        with self.config(), mock.patch.object(usage_limits, "time") as clock, \
                mock.patch.object(responses, "request", side_effect=request) as provider:
            clock.time.return_value = 100
            run = self.approve(ticket, {"jobs": [job]})
            status = scheduler.execute(self.project, run)
        self.assertEqual(provider.call_count, 1)
        self.assertIn("launch allowance", status["jobs"]["answer"]["reason"])

    def test_new_steering_closes_direct_tool_and_next_request_admission(self):
        ticket = self.ticket()
        role = tasks.assigned_role(self.project, ticket["id"], "worker-2")
        task = tasks.create(self.project, title="Review bounded report", agent="worker-2", role_version=role)
        task_inbox.send(self.project, task["id"], conversation=task["conversation"], client_request="approved",
                        mode="steer", text="Look for the source value.")
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")

        def request(body, _key, **_options):
            self.assertIn(b"Look for the source value.", body)
            self.assertNotIn(b"Prefer the new direction.", body)
            task_inbox.send(self.project, task["id"], conversation=task["conversation"], client_request="new",
                            mode="steer", text="Prefer the new direction.")
            yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=1)))

        with self.config(), mock.patch.object(responses, "request", side_effect=request) as provider:
            run = self.approve(ticket, {"jobs": [job]}, task=task["id"])
            status = scheduler.execute(self.project, run)
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(status["state"], "paused")
        [tool_event] = [event for event in status["events"] if event["kind"] == "direct-tool"]
        self.assertEqual(tool_event["details"]["outcome"], "skipped")
        inbox = task_inbox.read_inbox(self.project, task["id"])
        old, pending = inbox["messages"]
        self.assertEqual((old["delivery"], old["delivery_scope"]), ("included", "historical"))
        self.assertEqual((pending["state"], pending["delivery"]), ("waiting", None))
        [settled] = [event for event in status["events"] if event["kind"] == "direct-call-settled"]
        [proof] = [event for event in tasks.get_task(self.project, task["id"])["events"]
                   if event["kind"] == "input-included"]
        self.assertEqual(proof["details"]["proof_event"], settled["id"])

    def test_revoked_note_stops_in_flight_tool_and_is_absent_from_fresh_context(self):
        ticket = self.ticket()
        role = tasks.assigned_role(self.project, ticket["id"], "worker-2")
        task = tasks.create(self.project, title="Review bounded report", agent="worker-2", role_version=role)
        note = task_context.change_note(self.project, task["id"], task["revision"], text="Remember the older consumer.")
        proposed = task_context.inspect(self.project, task["id"], selected=[note["id"]])
        task_context.inspect(self.project, task["id"], selected=[note["id"]], approval=proposed["id"])
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")

        def request(body, _key, **_options):
            self.assertIn(b"Remember the older consumer.", body)
            row = tasks.get_task(self.project, task["id"])
            task_context.change_note(self.project, task["id"], row["revision"], note=note["id"], version=note["version"], forget=True)
            yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=1)))

        with self.config(), mock.patch.object(responses, "request", side_effect=request) as provider:
            run = self.approve(ticket, {"jobs": [job]}, task=task["id"])
            status = scheduler.execute(self.project, run)
            refresh = task_context.inspect(self.project, task["id"], selected=[])
            task_context.inspect(self.project, task["id"], selected=[], approval=refresh["id"])
            next_plan = planner.make_plan(self.project, ticket["id"], {"jobs": [job]}, task=task["id"])
        self.assertEqual(provider.call_count, 1)
        self.assertNotEqual(run, digest(next_plan))
        self.assertNotIn("Remember the older consumer.", task_context.render(self.project, next_plan, next_plan["jobs"][0]))
        [tool_event] = [event for event in status["events"] if event["kind"] == "direct-tool"]
        self.assertEqual(tool_event["details"]["outcome"], "skipped")

    def test_task_stop_withholds_an_already_admitted_local_result(self):
        ticket = self.ticket()
        role = tasks.assigned_role(self.project, ticket["id"], "worker-2")
        task = tasks.create(self.project, title="Stop a bounded report", agent="worker-2", role_version=role)
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")
        original = direct.ScopedTools.invoke_read_cache

        def request(*_args, **_options):
            yield from complete(1, tool(1, "read_lines", dict(path="source.txt", start=1, end=1)))

        def stopped(adapter, *args):
            task_inbox.stop(self.project, task["id"], conversation=task["conversation"], client_request="stop")
            return original(adapter, *args)

        with self.config(), mock.patch.object(responses, "request", side_effect=request) as provider, \
                mock.patch.object(direct.ScopedTools, "invoke_read_cache", autospec=True, side_effect=stopped):
            run = self.approve(ticket, {"jobs": [job]}, task=task["id"])
            status = scheduler.execute(self.project, run)
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(tasks.get_task(self.project, task["id"])["state"], "stopped")
        self.assertEqual(status["state"], "cancelled")
        [intent] = [event for event in status["events"] if event["kind"] == "direct-tool-intent"]
        [tool_event] = [event for event in status["events"] if event["kind"] == "direct-tool"]
        self.assertEqual(tool_event["details"]["tool_call"], intent["details"]["tool_call"])
        self.assertEqual(tool_event["details"]["outcome"], "withheld")

    def test_steering_during_connection_holds_request_before_http_release(self):
        self.assert_connection_release_denied("steer")

    def test_revoked_note_during_connection_holds_request_before_http_release(self):
        self.assert_connection_release_denied("revoke")

    def assert_connection_release_denied(self, change):
        ticket = self.ticket()
        role = tasks.assigned_role(self.project, ticket["id"], "worker-2")
        task = tasks.create(self.project, title="Check the transport release", agent="worker-2", role_version=role)
        note = task_context.change_note(self.project, task["id"], task["revision"], text="Keep the current stored context.")
        selected = task_context.inspect(self.project, task["id"], selected=[note["id"]])
        task_context.inspect(self.project, task["id"], selected=[note["id"]], approval=selected["id"])
        job = dict(id="answer", seat="worker-2", kind="harness", paths=["source.txt"], instruction="Return a report")
        transport = mock.Mock(sock=mock.Mock())

        def connect():
            if change == "steer":
                task_inbox.send(self.project, task["id"], conversation=task["conversation"], client_request="late-steer",
                                mode="steer", text="Use the revised approved wording.")
            else:
                row = tasks.get_task(self.project, task["id"])
                task_context.change_note(self.project, task["id"], row["revision"], note=note["id"],
                                         version=note["version"], forget=True)

        transport.connect.side_effect = connect
        with self.config(), mock.patch.object(responses.http.client, "HTTPSConnection", return_value=transport):
            run = self.approve(ticket, {"jobs": [job]}, task=task["id"])
            status = scheduler.execute(self.project, run)
        transport.connect.assert_called_once()
        transport.request.assert_not_called()
        self.assertFalse(any(event["kind"] == "direct-stream" for event in status["events"]))
        result = status["jobs"]["answer"]
        self.assertEqual(result["state"], "blocked")
        self.assertRegex(result["reason"], "pausing" if change == "steer" else "context|note")
        [receipt] = [event["details"] for event in status["events"] if event["kind"] == "direct-call-settled"]
        self.assertFalse(receipt["uncertain"])
        self.assertFalse(usage_limits.status(self.project)["holds"])

    def test_request_packing_keeps_latest_complete_exchange_and_mandatory_text(self):
        old = [tool(1, "search", {"query": "older"}),
               dict(type="function_call_output", call_id="call_1", output="a" * 1900)]
        new = [tool(2, "search", {"query": "latest"}),
               dict(type="function_call_output", call_id="call_2", output="z" * 450)]
        body, evidence = direct.request_body(dict(instructions="policy"), "Mandatory instructions", [old, new],
                                             "candidate", 1400)
        self.assertEqual(evidence["omitted"], 1)
        packed = json.loads(body)
        self.assertEqual(packed["instructions"], "policy")
        self.assertEqual(packed["input"][:-1], [dict(role="user", content="Mandatory instructions"), *new])
        self.assertIn("current candidate revision", packed["input"][-1]["content"])
        self.assertEqual(direct.request_body(dict(instructions="policy"), "Mandatory instructions", [new],
                                            "candidate", 300), (None, None))

    def test_candidate_syntax_failure_drives_repair_and_review(self):
        (self.project / "draft.py").write_text("value = 1\n", encoding="utf-8")
        (self.project / "check.py").write_text("import sys\nfrom pathlib import Path\n"
            "assert (Path(sys.argv[1]) / 'draft.py').read_text() == 'value = 2\\n'\n", encoding="utf-8")
        self.git(self.project, "add", "draft.py", "check.py")
        self.git(self.project, "commit", "-qm", "Add protected check fixture")
        commit = self.git(self.project, "rev-parse", "HEAD")
        ref = "repair-check@1.0.0"
        definition = dict(ref=ref, description="Check the exact edited file", commit=commit, script="check.py",
                          paths=["draft.py"], limits=dict(timeout_seconds=5, output_bytes=4096, work_bytes=65536, work_entries=16))
        pin = manage(self.project, "prepare-project", dict(definition=definition))
        manage(self.project, "approve", dict(digest=digest(pin["tool"])))
        ticket = self.ticket()
        ticket["team"]["nodes"][-1]["tools"] = [ref]
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id="edit", seat="worker-2", kind="edit", paths=["draft.py"], write_paths=["draft.py"],
                     instruction="Set the approved value to two"),
                dict(id="verify", seat="reviewer-4", kind="tool", tool=ref, candidate=True, input={}, needs=["edit"],
                     instruction="Independently check the proposed value")]
        spec = dict(jobs=jobs, review=dict(authors=["edit"], reviewer="reviewer-4", criteria=[
            dict(id="value", requested="Use the approved value", evidence=["verify"])]))
        calls = []

        def request(body, _key, **_options):
            call = json.loads(body)
            calls.append(call)
            index = len(calls)
            if index == 1:
                revision = call["instructions"].split("starting candidate revision is ")[1][:-1]
            else:
                previous = json.loads(call["input"][-1]["output"])
                revision = previous["candidate"]
            if index in (1, 3):
                if index == 3:
                    self.assertEqual(previous["state"], "failed")
                args = dict(path="draft.py", content="value = (\n" if index == 1 else "value = 2\n", candidate=revision)
                item = tool(index, "stage_file", args)
            elif index in (2, 4):
                item = tool(index, "check_candidate", dict(candidate=revision))
            else:
                self.assertEqual(previous["state"], "passed")
                item = message("Set the value and checked the exact candidate.")
            yield from complete(index, item)

        with self.config(), mock.patch.object(responses, "request", side_effect=request):
            run = self.approve(ticket, spec)
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status["jobs"])
        self.assertEqual(len(calls), 5)
        result = status["jobs"]["edit"]["attempts"][0]["result"]
        checked = json.loads(calls[-1]["input"][-1]["output"])
        self.assertEqual(checked["patch_sha256"], result["patch"]["sha256"])
        self.assertEqual(result["direct_candidate_check"]["tree"], checked["tree"])
        self.assertEqual((self.project / "draft.py").read_text(), "value = 1\n")
        self.assertFalse(review.inspect(self.project, run)["handoff"]["issues"])
