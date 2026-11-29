import json
import socket
import ssl
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from team_builder import mcp_check


ENDPOINT = "http://127.0.0.1:8123/mcp"


def http(body=b"", status=200, *, headers=(), media_type="application/json", chunked=False):
    fields = [f"HTTP/1.1 {status} Response", f"Content-Type: {media_type}",
              "Transfer-Encoding: chunked" if chunked else f"Content-Length: {len(body)}"]
    fields.extend(f"{key}: {value}" for key, value in headers)
    if chunked:
        size = 7
        body = b"".join(b"%x\r\n%s\r\n" % (len(body[index:index + size]), body[index:index + size])
                        for index in range(0, len(body), size)) + b"0\r\n\r\n"
    return "\r\n".join(fields).encode("ascii") + b"\r\n\r\n" + body


def reply(request_id, **result):
    return json.dumps(dict(jsonrpc="2.0", id=request_id, result=result)).encode("ascii")


def initialize(version="2025-11-25", capabilities=None):
    return reply(1, protocolVersion=version, capabilities={"tools": {}} if capabilities is None else capabilities,
                 serverInfo=dict(name="Example", version="1"), instructions="untrusted-instructions")


def tool_list(request_id, *names, **fields):
    return reply(request_id, tools=[dict(name=name, description="untrusted-description") for name in names], **fields)


def address_record(address, port=443):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    target = (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", target


class MockSocket:
    def __init__(self, response, maximum_read=1024):
        self.response = bytearray(response) if isinstance(response, bytes) else response
        self.maximum_read = maximum_read
        self.requests = []
        self.timeouts = []
        self.destination = None
        self.closed = False

    def settimeout(self, duration):
        self.timeouts.append(duration)

    def connect(self, target):
        self.destination = target
        if isinstance(self.response, Exception):
            raise self.response

    def sendall(self, data):
        headers, body = data.split(b"\r\n\r\n", 1)
        headers = headers.decode("ascii").split("\r\n")
        self.requests.append((headers[0], dict(header.split(": ", 1) for header in headers[1:]), json.loads(body)))

    def recv_into(self, target, length):
        size = min(len(self.response), length, self.maximum_read)
        target[:size] = self.response[:size]
        del self.response[:size]
        return size

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *ignored):
        self.close()


class McpCheckTests(unittest.TestCase):
    def setUp(self):
        self.connections = []
        self.factory = self.enter(mock.patch.object(mcp_check.socket, "socket", side_effect=self.make_socket))
        self.dns = self.enter(mock.patch.object(mcp_check.socket, "getaddrinfo",
                                                side_effect=AssertionError("Unexpected DNS query")))
        self.tls_context = mock.Mock()
        self.tls_context.wrap_socket.side_effect = lambda plain, **kwargs: plain
        self.tls = self.enter(mock.patch.object(mcp_check.ssl, "SSLContext", return_value=self.tls_context))
        self.responses = iter(())

    def enter(self, manager):
        self.addCleanup(manager.stop)
        return manager.start()

    def make_socket(self, family, kind):
        response = next(self.responses)
        connection = MockSocket(response)
        self.connections.append(connection)
        return connection

    def check(self, *responses, endpoint=ENDPOINT):
        self.responses = iter(responses)
        return mcp_check.check_endpoint(endpoint)

    def requests(self):
        return [request for connection in self.connections for request in connection.requests]

    def methods(self):
        return [body["method"] for _, _, body in self.requests()]

    def test_loopback_json_and_cursor_forwarding_remain_on_one_destination(self):
        result = self.check(http(initialize("2025-06-18"), headers=[("Mcp-Session-Id", "private-session-id")]),
                            http(status=202), http(tool_list(2, "Get-user", "report.csv", nextCursor="private-cursor")),
                            http(tool_list(3, "DATA_EXPORT_v2")))
        self.assertEqual(result, dict(status="reachable", tools=["Get-user", "report.csv", "DATA_EXPORT_v2"],
                                      complete=True, note="MCP tool discovery completed."))
        self.assertEqual(self.methods(), ["initialize", "notifications/initialized", "tools/list", "tools/list"])
        for index, (target, headers, body) in enumerate(self.requests()):
            self.assertEqual(target, "POST /mcp HTTP/1.1")
            self.assertEqual(headers["Host"], "127.0.0.1:8123")
            self.assertEqual(headers["Accept"], "application/json, text/event-stream")
            self.assertFalse({"Authorization", "Proxy-Authorization", "Cookie"}.intersection(headers))
            if index:
                self.assertEqual(headers["Mcp-Session-Id"], "private-session-id")
                self.assertEqual(headers["MCP-Protocol-Version"], "2025-06-18")
            else:
                self.assertEqual(body["params"]["capabilities"], {})
        self.assertEqual(self.requests()[-1][2]["params"], {"cursor": "private-cursor"})
        self.assertTrue(all(connection.closed for connection in self.connections))
        self.assertTrue(all(connection.destination == ("127.0.0.1", 8123) for connection in self.connections))
        self.dns.assert_not_called()
        self.tls.assert_not_called()

    def test_unsafe_or_uncheckable_endpoints_never_connect(self):
        for endpoint in (None, "http://localhost:9000/mcp", "http://tools.example.com/mcp", "http://127.0.0.1/mcp",
                         "https://192.168.0.1/mcp", "https://10.0.0.1:443/mcp", "http://127.1:1/mcp",
                         "http://127.000.0.1:8123/mcp", "http://2130706433:8123/mcp", "http://[::ffff:7f00:1]:1/mcp",
                         "http://127.0.0.1:0/mcp", "http://127.0.0.1:65536/mcp", "http://[::1%25scope]:1/mcp",
                         "https://secret@tools.example.com/mcp", "https://tools.example.com/mcp?secret=x",
                         "https://tools.example.com/mcp#secret", "https://tools.example.com//path",
                         "https://tools.example.com/../path", "https://tools.example.com/%0d%0a",
                         "https://tools.example.com/mcp\r\n", "https://tools.example.com\\@elsewhere.example.com/mcp",
                         "https://tools.local/mcp", "http://127.0.0.1:8123/mcp?", "http://127.0.0.1:8123/mcp#"):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ValueError):
                    mcp_check.validate_endpoint(endpoint)
                result = mcp_check.check_endpoint(endpoint)
                self.assertEqual(result["status"], "unknown")
                self.assertFalse(result["complete"])
                self.assertIsNone(result["tools"])
        self.factory.assert_not_called()
        self.dns.assert_not_called()

    def test_ipv6_loopback_and_no_advertised_tools(self):
        result = self.check(http(initialize(capabilities={})), http(status=202), endpoint="http://[::1]:8123/mcp")
        self.assertEqual(result, dict(status="reachable", tools=[], complete=True,
                                      note="MCP initialized with no tools capability."))
        self.assertEqual(self.requests()[0][1]["Host"], "[::1]:8123")
        self.factory.assert_called_with(socket.AF_INET6, socket.SOCK_STREAM)
        self.dns.assert_not_called()

    def test_public_https_pins_one_address_and_verifies_original_hostname(self):
        self.dns.side_effect = None
        self.dns.return_value = [address_record("93.184.216.34"), address_record("2606:4700::1111")]
        result = self.check(http(initialize()), http(status=202), http(tool_list(2, "read_items")),
                            endpoint="https://Tools.example.com/mcp")
        self.assertTrue(result["complete"])
        self.dns.assert_called_once_with("tools.example.com.", 443, socket.AF_UNSPEC, socket.SOCK_STREAM,
                                         socket.IPPROTO_TCP)
        self.tls.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
        self.tls_context.load_default_certs.assert_called_once_with(ssl.Purpose.SERVER_AUTH)
        self.assertEqual(self.tls_context.wrap_socket.call_args_list,
                         [mock.call(connection, server_hostname="tools.example.com") for connection in self.connections])
        self.assertTrue(all(connection.destination == ("93.184.216.34", 443) for connection in self.connections))
        self.assertEqual({headers["Host"] for _, headers, _ in self.requests()}, {"tools.example.com:443"})

    def test_public_https_tries_another_address_only_before_the_first_request(self):
        self.dns.side_effect = None
        self.dns.return_value = [address_record("2606:4700::1111"), address_record("93.184.216.34")]
        endpoint = "https://tools.example.com/mcp"
        result = self.check(TimeoutError("address timed out"), http(initialize()), http(status=202),
                            http(tool_list(2, "read_items")), endpoint=endpoint)
        self.assertTrue(result["complete"])
        self.assertEqual([item.destination for item in self.connections],
                         [("2606:4700::1111", 443)] + [("93.184.216.34", 443)] * 3)
        self.assertEqual(self.methods(), ["initialize", "notifications/initialized", "tools/list"])
        self.assertEqual(self.connections[0].requests, [])
        self.assertTrue(all(item.closed for item in self.connections))

    def test_public_https_does_not_replay_a_post_or_switch_after_initialization(self):
        self.dns.side_effect = None
        self.dns.return_value = [address_record("93.184.216.34"), address_record("2606:4700::1111")]
        endpoint = "https://tools.example.com/mcp"
        result = self.check(b"", endpoint=endpoint)
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(result["complete"])
        self.assertEqual(self.methods(), ["initialize"])
        self.assertEqual(len(self.connections), 1)
        self.connections.clear()
        result = self.check(http(initialize()), ConnectionRefusedError(), endpoint=endpoint)
        self.assertEqual(result["status"], "reachable")
        self.assertFalse(result["complete"])
        self.assertEqual(self.methods(), ["initialize"])
        self.assertEqual([item.destination for item in self.connections], [("93.184.216.34", 443)] * 2)

    def test_mixed_and_nonpublic_dns_answers_are_rejected_before_any_socket(self):
        self.dns.side_effect = None
        for address in ("127.0.0.1", "192.168.1.5", "169.254.169.254", "224.0.0.1", "::1", "::ffff:8.8.8.8",
                        "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::", "2001:db8::1", "fc00::1"):
            with self.subTest(address=address):
                self.dns.return_value = [address_record("93.184.216.34"), address_record(address)]
                result = self.check(endpoint="https://tools.example.com/mcp")
                self.assertEqual(result["status"], "unknown")
                self.assertIn("nonpublic", result["note"])
                self.assertNotIn(address, result["note"])
        self.factory.assert_not_called()
        self.tls.assert_not_called()

    def test_certificate_failure_does_not_send_http_or_expose_tls_error(self):
        self.tls_context.wrap_socket.side_effect = ssl.SSLCertVerificationError("private certificate detail")
        result = self.check(b"", endpoint="https://127.0.0.1:8123/mcp")
        self.assertEqual(result["status"], "unknown")
        self.assertIn("certificate", result["note"])
        self.assertNotIn("private", result["note"])
        self.assertEqual(self.requests(), [])
        self.dns.assert_not_called()

    def test_sse_handles_chunking_comments_multiline_and_unrelated_messages(self):
        events = (b": heartbeat\r\nid: private-event\r\ndata:\r\n\r\n"
                  b"event: message\r\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"ping\",\"id\":1}\r\n\r\n"
                  b"event: message\r\ndata: " + initialize().replace(b'"result": ', b'\r\ndata: "result": ', 1)
                  + b"\r\n\r\n")
        result = self.check(http(events, media_type="text/event-stream; charset=utf-8", chunked=True),
                            http(status=202), http(tool_list(2, "read")))
        self.assertTrue(result["complete"])
        self.assertEqual(result["tools"], ["read"])
        self.assertEqual(self.methods(), ["initialize", "notifications/initialized", "tools/list"])

    def test_notification_accepts_empty_chunked_body_and_rejects_chunked_data(self):
        accepted = self.check(http(initialize()), http(status=202, chunked=True), http(tool_list(2, "read")))
        self.assertTrue(accepted["complete"])
        self.assertEqual(self.methods(), ["initialize", "notifications/initialized", "tools/list"])
        self.connections.clear()
        rejected = self.check(http(initialize()), http(b"nonempty", status=202, chunked=True))
        self.assertEqual(rejected["status"], "reachable")
        self.assertFalse(rejected["complete"])
        self.assertEqual(self.methods(), ["initialize", "notifications/initialized"])

    def test_http_reachability_is_distinct_from_mcp_discovery(self):
        for response, note in ((http(status=401), "authentication"), (http(status=403), "refused"),
                               (http(status=302, headers=[("Location", "https://secret.example.com")]), "redirected"),
                               (http(status=404), "did not accept"), (http(b"private HTML", media_type="text/html"),
                                                                      "Streamable HTTP MCP response"),
                               (http(initialize("2099-01-01")), "unsupported"),
                               (http(b'{"jsonrpc":"2.0","id":1,"error":{"message":"private details"}}'), "rejected")):
            with self.subTest(note=note):
                before = len(self.requests())
                result = self.check(response)
                self.assertEqual(result["status"], "reachable")
                self.assertFalse(result["complete"])
                self.assertIsNone(result["tools"])
                self.assertIn(note, result["note"])
                self.assertNotIn("private", result["note"])
                self.assertEqual(len(self.requests()), before + 1)
        result = self.check(ConnectionRefusedError("private connection detail"))
        self.assertEqual(result["status"], "unreachable")
        self.assertNotIn("private", result["note"])

    def test_response_validation_stops_before_noninitialized_or_ambiguous_messages(self):
        invalid = (
            http(initialize(), headers=[("Mcp-Session-Id", "one"), ("Mcp-Session-Id", "two")]),
            http(initialize(), headers=[("Mcp-Session-Id", "one two")]),
            http(initialize(), headers=[("Content-Encoding", "gzip")]),
            http(initialize().replace(b'"id": 1', b'"id": 2')),
            http(initialize().replace(b'"id": 1', b'"id": true')),
            http(initialize().replace(b'"id": 1', b'"id": 1, "id": 1')),
            http(initialize().replace(b'"version": "1"', b'"version": ' + b'1' * 200)),
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 999\r\n\r\n" + initialize(),
            http(b"a" * (mcp_check._MAX_BODY + 1)),
        )
        for response in invalid:
            with self.subTest(response=response[:100]):
                before = len(self.requests())
                result = self.check(response)
                self.assertEqual(result["status"], "reachable")
                self.assertFalse(result["complete"])
                self.assertIsNone(result["tools"])
                self.assertEqual(len(self.requests()), before + 1)

    def test_invalid_names_and_repeated_cursor_are_incomplete_and_sanitized(self):
        result = self.check(http(initialize()), http(status=202),
                            http(tool_list(2, "read", "invalid\nname", "é", "x" * 129, None, nextCursor="cursor")),
                            http(tool_list(3, "read", "other", nextCursor="cursor")))
        self.assertEqual(result["status"], "reachable")
        self.assertEqual(result["tools"], ["read", "other"])
        self.assertFalse(result["complete"])
        self.assertNotIn("cursor", result["note"])
        self.assertEqual(len(self.requests()), 4)

    def test_discovery_caps_pages_and_tool_count(self):
        pages = [http(tool_list(index + 2, f"tool_{index}", nextCursor=f"cursor_{index}"))
                 for index in range(mcp_check._MAX_PAGES)]
        result = self.check(http(initialize()), http(status=202), *pages)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["tools"]), mcp_check._MAX_PAGES)
        names = [f"tool_{index}" for index in range(mcp_check._MAX_TOOLS + 1)]
        result = self.check(http(initialize()), http(status=202), http(tool_list(2, *names)))
        self.assertFalse(result["complete"])
        self.assertEqual(result["tools"], names[:-1])

    def test_dns_wait_timeout_does_not_connect(self):
        running, unblock, ended = threading.Event(), threading.Event(), threading.Event()

        def resolve(*args):
            running.set()
            try:
                unblock.wait(3)
                raise socket.gaierror("private DNS error")
            finally:
                ended.set()

        self.dns.side_effect = resolve
        try:
            with mock.patch.object(mcp_check, "_PREPARE_SECONDS", 0.05):
                result = self.check(endpoint="https://tools.example.com/mcp")
            self.assertTrue(running.is_set())
            self.assertEqual(result["status"], "unknown")
            self.assertIn("timed out", result["note"])
            self.factory.assert_not_called()
        finally:
            unblock.set()
            self.assertTrue(ended.wait(1))

    def test_wire_deadline_is_recomputed_before_each_read(self):
        connection = MockSocket(b"abc", maximum_read=1)
        with mock.patch.object(mcp_check.time, "monotonic", side_effect=[1, 1.5, 2.0]):
            reader = mcp_check._ResponseReader(connection, 2)
            buffer = bytearray(2)
            self.assertEqual(reader.readinto(buffer), 1)
            self.assertEqual(reader.readinto(buffer), 1)
            with self.assertRaises(TimeoutError):
                reader.readinto(buffer)
        self.assertEqual(connection.timeouts, [1, 0.5])


if __name__ == "__main__":
    unittest.main()
