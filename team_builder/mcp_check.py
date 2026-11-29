"""On-demand Streamable HTTP discovery for one explicitly supplied MCP endpoint."""

import http.client
import io
import ipaddress
import json
import queue
import re
import socket
import ssl
import threading
import time
from contextlib import ExitStack, closing, nullcontext


_ENDPOINT = re.compile(r"(https?)://(\[[\da-fA-F:]+\]|[A-Za-z0-9.-]+)(?::([0-9]{1,5}))?(/[\w./~-]*)?", re.ASCII)
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_SESSION = re.compile(r"[\x21-\x7e]{1,256}")
_EVENT_LINE_END = re.compile(rb"\r\n?|\n")
_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
_MAX_BODY = 256 * 1024
_MAX_WIRE = _MAX_BODY + 64 * 1024
_MAX_PAGES = 5
_MAX_TOOLS = 128
_CHECK_SECONDS = 4
_REQUEST_SECONDS = 1.5
_PREPARE_SECONDS = 1.5
_PREPARATIONS = threading.BoundedSemaphore(4)
_NONPUBLIC_NAMES = ("example", "internal", "invalid", "local", "localhost", "test", "home.arpa")
_IPV6_LOOPBACK = ipaddress.ip_address("::1")
_PUBLIC_IPV6 = ipaddress.ip_network("2000::/3")
_SPECIAL_NETWORKS = tuple(ipaddress.ip_network(network) for network in
                          ("192.0.0.0/24", "192.88.99.0/24", "2001::/23", "2002::/16", "3fff::/20"))
_INVALID_ENDPOINT = "Use numeric loopback with an explicit HTTP port, or verified HTTPS with a simple path."
_INVALID_RESPONSE = "The HTTP endpoint returned an invalid MCP response."
_LIMIT_REACHED = "MCP discovery reached its response or listing limit."
_TRANSPORT_ERROR = "The HTTP endpoint did not return a usable response within the check limits."


class _CheckError(Exception):
    pass


def validate_endpoint(endpoint):
    """Validate endpoint syntax without connecting or resolving a name."""
    match = _ENDPOINT.fullmatch(endpoint) if isinstance(endpoint, str) and len(endpoint) <= 512 else None
    if not match:
        raise ValueError(_INVALID_ENDPOINT)
    scheme, host, port, path = match.groups()
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        address = None
    path = path or "/"
    port = int(port) if port is not None else (443 if scheme == "https" else 0)
    if not 1 <= port <= 65535 or path.startswith("//") or any(segment in (".", "..") for segment in path.split("/")):
        raise ValueError(_INVALID_ENDPOINT)
    if address is not None:
        if (not address.is_loopback or (address.version == 4 and host != str(address))
                or (address.version == 6 and address != _IPV6_LOOPBACK)):
            raise ValueError(_INVALID_ENDPOINT)
        return scheme, str(address), port, path, address
    host = host.lower()
    labels = host.split(".")
    if (scheme != "https" or len(host) > 253 or len(labels) < 2 or not labels[-1][0:1].isalpha()
            or not all(_DNS_LABEL.fullmatch(label) for label in labels)
            or any(host == suffix or host.endswith("." + suffix) for suffix in _NONPUBLIC_NAMES)):
        raise ValueError(_INVALID_ENDPOINT)
    return scheme, host, port, path, None


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError()
    return remaining


def _public_addresses(host, port):
    records = socket.getaddrinfo(host + ".", port, socket.AF_UNSPEC, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    if not 0 < len(records) <= 32:
        raise _CheckError("The HTTPS hostname returned an unsupported number of addresses.")
    addresses = {}
    for family, _, _, _, target in records:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        address = ipaddress.ip_address(target[0])
        if (not address.is_global or address.is_multicast or address.is_reserved
                or (address.version == 6 and address not in _PUBLIC_IPV6)
                or any(address in network for network in _SPECIAL_NETWORKS)):
            raise _CheckError("The HTTPS hostname resolved to a nonpublic address.")
        addresses[address] = None
    if not addresses:
        raise _CheckError("The HTTPS hostname did not resolve to an eligible address.")
    return tuple(addresses)


def _prepare_https(host, port, address, deadline):
    if not _PREPARATIONS.acquire(blocking=False):
        raise _CheckError("HTTPS discovery checks are currently busy.")
    result = queue.Queue(maxsize=1)

    def prepare():
        try:
            destinations = (address,) if address is not None else _public_addresses(host, port)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.load_default_certs(ssl.Purpose.SERVER_AUTH)
            result.put((destinations, tls, None))
        except _CheckError as error:
            result.put((None, None, str(error)))
        except (OSError, ValueError):
            result.put((None, None, "The check could not resolve the HTTPS hostname or prepare TLS verification."))
        finally:
            _PREPARATIONS.release()

    worker = threading.Thread(target=prepare, daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _PREPARATIONS.release()
        raise _CheckError("HTTPS discovery checks are currently busy.") from None
    try:
        destinations, tls, error = result.get(timeout=_remaining(deadline))
    except (TimeoutError, queue.Empty):
        raise _CheckError("The check timed out while resolving the HTTPS hostname or preparing TLS verification.") from None
    if error is not None:
        raise _CheckError(error)
    return destinations, tls


class _ResponseReader(io.RawIOBase):
    """Apply one deadline and wire-byte limit to headers, chunks, and body alike."""

    def __init__(self, connection, deadline):
        self.connection = connection
        self.deadline = deadline
        self.remaining = _MAX_WIRE

    def readable(self):
        return True

    def readinto(self, target):
        if not self.remaining:
            raise _CheckError(_LIMIT_REACHED)
        self.connection.settimeout(_remaining(self.deadline))
        count = self.connection.recv_into(target, min(len(target), self.remaining))
        self.remaining -= count
        return count


class _ResponseSocket:
    """Expose the bounded reader to the stdlib HTTP response parser."""

    def __init__(self, connection, deadline):
        self.connection = connection
        self.deadline = deadline

    def makefile(self, mode):
        return io.BufferedReader(_ResponseReader(self.connection, self.deadline))


def _only_header(response, name):
    values = response.headers.get_all(name, [])
    if len(values) > 1:
        raise _CheckError(_INVALID_RESPONSE)
    return values[0] if values else None


def _validate_body_headers(response):
    length = _only_header(response, "Content-Length")
    transfer = _only_header(response, "Transfer-Encoding")
    encoding = _only_header(response, "Content-Encoding")
    if (encoding is not None and encoding.lower() != "identity"
            or transfer is not None and (transfer.lower() != "chunked" or length is not None)):
        raise _CheckError(_INVALID_RESPONSE)
    if length is not None:
        if not re.fullmatch(r"[0-9]{1,6}", length):
            raise _CheckError(_INVALID_RESPONSE)
        if int(length) > _MAX_BODY:
            raise _CheckError(_LIMIT_REACHED)


def _read_body(response):
    remaining = _MAX_BODY
    while True:
        data = response.read1(min(8192, remaining + 1))
        if not data:
            if response.length:
                raise _CheckError(_INVALID_RESPONSE)
            return
        remaining -= len(data)
        if remaining < 0:
            raise _CheckError(_LIMIT_REACHED)
        yield data


def _event_lines(response):
    pending = bytearray()
    skip_lf = False
    for chunk in _read_body(response):
        if skip_lf and chunk.startswith(b"\n"):
            chunk = chunk[1:]
        skip_lf = chunk.endswith(b"\r")
        scanned = len(pending)
        pending.extend(chunk)
        start = 0
        for match in _EVENT_LINE_END.finditer(pending, scanned):
            yield pending[start:match.start()]
            start = match.end()
        del pending[:start]


def _event_data(response):
    fields = []
    for index, line in enumerate(_event_lines(response)):
        if index == 0 and line.startswith(b"\xef\xbb\xbf"):
            line = line[3:]
        if not line:
            data = b"\n".join(fields)
            fields.clear()
            if data:
                yield data
        elif line == b"data" or line.startswith(b"data:"):
            value = line[5:]
            fields.append(value[1:] if value.startswith(b" ") else value)


def _json_number(value):
    if len(value) > 64 or value in ("NaN", "Infinity", "-Infinity"):
        raise ValueError()
    return int(value) if not any(character in value for character in ".eE") else float(value)


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError()
    return result


def _rpc_result(response, request_id):
    media_type = (_only_header(response, "Content-Type") or "").partition(";")[0].strip().lower()
    if media_type == "application/json":
        messages = (b"".join(_read_body(response)),)
    elif media_type == "text/event-stream":
        messages = _event_data(response)
    else:
        raise _CheckError("The HTTP endpoint did not return a Streamable HTTP MCP response.")
    for data in messages:
        try:
            document = json.loads(data.decode("utf-8"), parse_int=_json_number, parse_float=_json_number,
                                  parse_constant=_json_number, object_pairs_hook=_json_object)
        except (ValueError, RecursionError):
            raise _CheckError(_INVALID_RESPONSE) from None
        if not isinstance(document, dict) or document.get("jsonrpc") != "2.0":
            raise _CheckError(_INVALID_RESPONSE)
        reply_id = document.get("id")
        if type(reply_id) is int and reply_id == request_id and "method" not in document:
            if "error" in document:
                raise _CheckError("The HTTP endpoint rejected the MCP discovery request.")
            if isinstance(document.get("result"), dict):
                return document["result"]
            raise _CheckError(_INVALID_RESPONSE)
        if media_type == "application/json":
            break
    raise _CheckError(_INVALID_RESPONSE)


class _Discovery:
    def __init__(self, endpoint):
        self.scheme, self.host, self.port, self.path, self.address = endpoint
        self.authority = f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"
        self.deadline = time.monotonic() + _CHECK_SECONDS
        self.connected = False
        self.reached = False
        self.version = None
        self.session = None
        self.tools = None
        self.tls = None
        self.addresses = ()

    def _connect(self, stack, deadline):
        addresses = (self.address,) if self.address is not None else self.addresses
        for index, address in enumerate(addresses):
            attempts_left = len(addresses) - index
            try:
                timeout = _remaining(deadline) / attempts_left
            except TimeoutError:
                if self.address is None:
                    raise _CheckError("The check timed out before trying all verified HTTPS addresses.") from None
                raise
            family = socket.AF_INET if address.version == 4 else socket.AF_INET6
            with ExitStack() as attempt:
                try:
                    connection = attempt.enter_context(socket.socket(family, socket.SOCK_STREAM))
                    connection.settimeout(timeout)
                    connection.connect((str(address), self.port))
                except OSError:
                    if attempts_left == 1:
                        raise
                    continue
                self.address = address
                self.connected = True
                stack.enter_context(attempt.pop_all())
                return connection
        raise _CheckError("The HTTPS hostname did not resolve to an eligible address.")

    def _post(self, method, request_id=None, params=None):
        message = dict(jsonrpc="2.0", method=method)
        if request_id is not None:
            message["id"] = request_id
        if params is not None:
            message["params"] = params
        body = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        headers = [f"POST {self.path} HTTP/1.1", f"Host: {self.authority}", "Connection: close",
                   "Accept: application/json, text/event-stream", "Content-Type: application/json",
                   f"Content-Length: {len(body)}"]
        if self.version is not None:
            headers.append(f"MCP-Protocol-Version: {self.version}")
        if self.session is not None:
            headers.append(f"Mcp-Session-Id: {self.session}")
        request = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body
        deadline = min(self.deadline, time.monotonic() + _REQUEST_SECONDS)
        with ExitStack() as stack:
            plain = self._connect(stack, deadline)
            if self.tls is not None:
                plain.settimeout(_remaining(deadline))
                connection = closing(self.tls.wrap_socket(plain, server_hostname=self.host))
            else:
                connection = nullcontext(plain)
            with connection as transport:
                transport.settimeout(_remaining(deadline))
                transport.sendall(request)
                reader = _ResponseSocket(transport, deadline)
                with http.client.HTTPResponse(reader, method="POST") as response:
                    response.begin()
                    self.reached = True
                    return self._result(response, method, request_id)

    def _result(self, response, method, request_id):
        if response.status in (401, 403, 407):
            raise _CheckError("The HTTP endpoint requires authentication or refused access.")
        if 300 <= response.status < 400:
            raise _CheckError("The HTTP endpoint redirected the discovery request.")
        if request_id is None and response.status == 202:
            _validate_body_headers(response)
            if any(_read_body(response)):
                raise _CheckError(_INVALID_RESPONSE)
            return None
        if request_id is None or response.status != 200:
            raise _CheckError("The HTTP endpoint did not accept Streamable HTTP MCP discovery.")
        _validate_body_headers(response)
        result = _rpc_result(response, request_id)
        if method == "initialize":
            session = _only_header(response, "Mcp-Session-Id")
            if session is not None and not _SESSION.fullmatch(session):
                raise _CheckError(_INVALID_RESPONSE)
            self.session = session
        return result

    def discover(self):
        if self.scheme == "https":
            self.addresses, self.tls = _prepare_https(self.host, self.port, self.address,
                                                     min(self.deadline, time.monotonic() + _PREPARE_SECONDS))
        initial = self._post("initialize", 1, dict(protocolVersion=_VERSIONS[0], capabilities={},
                                                   clientInfo=dict(name="apollo-cast-discovery", version="1.0.0")))
        version = initial.get("protocolVersion")
        capabilities = initial.get("capabilities")
        info = initial.get("serverInfo")
        if not isinstance(capabilities, dict) or not isinstance(info, dict) or any(
                not isinstance(info.get(key), str) or not info[key] for key in ("name", "version")):
            raise _CheckError(_INVALID_RESPONSE)
        if version not in _VERSIONS:
            raise _CheckError("The HTTP endpoint offered an unsupported MCP protocol version.")
        if "tools" in capabilities and not isinstance(capabilities["tools"], dict):
            raise _CheckError(_INVALID_RESPONSE)
        self.version = version
        self._post("notifications/initialized")
        if "tools" not in capabilities:
            self.tools = []
            return "MCP initialized with no tools capability."
        self._list_tools()
        return "MCP tool discovery completed."

    def _list_tools(self):
        names, cursors = {}, set()
        params = None
        complete = True
        for index in range(_MAX_PAGES):
            page = self._post("tools/list", index + 2, params)
            entries = page.get("tools")
            if not isinstance(entries, list):
                raise _CheckError(_INVALID_RESPONSE)
            for entry in entries:
                name = entry.get("name") if isinstance(entry, dict) else None
                if not isinstance(name, str) or not _NAME.fullmatch(name) or name in names:
                    complete = False
                elif len(names) < _MAX_TOOLS:
                    names[name] = None
                else:
                    self.tools = list(names)
                    raise _CheckError(_LIMIT_REACHED)
            self.tools = list(names)
            if "nextCursor" not in page:
                if not complete:
                    raise _CheckError("MCP returned invalid or duplicate tool names. Valid names are shown.")
                return
            cursor = page["nextCursor"]
            if not isinstance(cursor, str) or not 0 < len(cursor) <= 512 or cursor in cursors:
                raise _CheckError(_INVALID_RESPONSE)
            cursors.add(cursor)
            params = {"cursor": cursor}
        raise _CheckError(_LIMIT_REACHED)


def _result(status, note, tools=None, complete=False):
    return dict(status=status, tools=tools, complete=complete, note=note)


def check_endpoint(endpoint):
    """Return sanitized reachability and discovery evidence for this check only."""
    try:
        check = _Discovery(validate_endpoint(endpoint))
    except ValueError:
        return _result("unknown", _INVALID_ENDPOINT)
    try:
        note = check.discover()
    except _CheckError as error:
        return _result("reachable" if check.reached else "unknown", str(error), check.tools)
    except ssl.SSLCertVerificationError:
        return _result("reachable" if check.reached else "unknown",
                       "The check could not verify the HTTPS certificate.", check.tools)
    except (http.client.HTTPException, OSError, ValueError):
        status = "unknown" if check.connected else "unreachable"
        return _result("reachable" if check.reached else status, _TRANSPORT_ERROR, check.tools)
    return _result("reachable", note, check.tools, complete=True)
