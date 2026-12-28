"""Restricted Responses API transport for the direct coding route."""

import http.client
import re
import socket
import threading
import time
from contextlib import closing

from .structured_reports import strict_object


HOST = "api.openai.com"
PATH = "/v1/responses"
ENDPOINT = "https://" + HOST + PATH
MAX_FRAME_BYTES = 512 * 1024
MAX_STREAM_BYTES = 4 * 1024 * 1024
MAX_IDLE_SECONDS = 15
CORRELATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,191}")
TRANSPORT_EVENT = "apollo.transport"


class ResponseStopped(ValueError):
    def __init__(self, reason, *, uncertain=True, hold=None, retry_after=None, blocked=False):
        super().__init__(reason)
        self.uncertain = uncertain
        self.hold = hold
        self.retry_after = retry_after
        self.blocked = blocked


def _http_problem(response):
    status = response.status
    retry = response.getheader("Retry-After", "")
    retry_after = int(retry) if re.fullmatch(r"[0-9]{1,8}", retry) else None
    if status in (401, 403):
        return ResponseStopped("The direct provider refused authentication.", uncertain=False, hold="authentication")
    if status == 402:
        return ResponseStopped("The direct provider reported a billing restriction.", uncertain=False, hold="billing")
    if status == 429:
        return ResponseStopped("The direct provider rate-limited the request.", uncertain=False, hold="rate-limit",
                               retry_after=retry_after)
    if status in (502, 503, 504):
        return ResponseStopped("The direct provider is temporarily unavailable.", hold="overload", retry_after=retry_after)
    if status == 400:
        try:
            data = strict_object(response.read(8193), max_bytes=8192)
            error = data.get("error")
            if isinstance(error, dict) and error.get("code") == "context_length_exceeded":
                return ResponseStopped("The direct provider rejected the context size.", uncertain=False)
        except ValueError:
            pass
    return ResponseStopped("The direct provider refused or could not complete the request.", uncertain=status >= 500)


def _seconds(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ResponseStopped("The direct attempt reached its approved time limit.")
    return min(MAX_IDLE_SECONDS, remaining)


def _frames(response, transport, deadline, cancelled):
    length = 0
    data = []
    pending = 0
    while True:
        if cancelled():
            raise ResponseStopped("The direct response was interrupted.")
        transport.settimeout(_seconds(deadline))
        line = response.readline(MAX_FRAME_BYTES + 1)
        _seconds(deadline)
        if not line:
            break
        length += len(line)
        if length > MAX_STREAM_BYTES or len(line) > MAX_FRAME_BYTES:
            raise ResponseStopped("The direct provider stream exceeded its byte limit.")
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            content = line[6:] if line.startswith(b"data: ") else line[5:]
            pending += len(content) + 1
            if pending > MAX_FRAME_BYTES:
                raise ResponseStopped("A direct provider frame exceeded its byte limit.")
            data.append(content)
        elif not line and data:
            frame = b"\n".join(data)
            data.clear()
            pending = 0
            if frame == b"[DONE]":
                break
            try:
                event = strict_object(frame, max_bytes=MAX_FRAME_BYTES)
            except ValueError:
                raise ResponseStopped("The direct provider returned a malformed event.") from None
            if event.get("type") == TRANSPORT_EVENT:
                raise ResponseStopped("The direct provider used a reserved transport event type.")
            yield event
    if data:
        raise ResponseStopped("The direct provider stream ended inside an event.")


def _abort(transport):
    try:
        transport.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def request(body, credential, *, request_id, deadline, cancelled, before_send=None):
    """Send one authorized request. Callers reconcile interrupted sends without replay."""
    released = False
    try:
        with closing(http.client.HTTPSConnection(HOST, timeout=_seconds(deadline))) as connection:
            if cancelled():
                raise ResponseStopped("The direct request was cancelled before release.", uncertain=False)
            connection.connect()
            if cancelled() or deadline <= time.monotonic():
                raise ResponseStopped("The direct request stopped before release.", uncertain=False)
            transport = connection.sock
            alarm = threading.Timer(max(0, deadline - time.monotonic()), _abort, args=(transport,))
            alarm.daemon = True
            alarm.start()
            try:
                problem = before_send() if before_send is not None else None
                if problem:
                    raise ResponseStopped(problem, uncertain=False, blocked=True)
                transport.settimeout(_seconds(deadline))
                released = True
                connection.request("POST", PATH, body=body, headers={
                    "Authorization": "Bearer " + credential, "Content-Type": "application/json",
                    "Accept": "text/event-stream", "X-Client-Request-Id": request_id,
                })
                with closing(connection.getresponse()) as response:
                    _seconds(deadline)
                    if response.status != 200:
                        raise _http_problem(response)
                    if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "text/event-stream":
                        raise ResponseStopped("The direct provider did not return a Responses event stream.")
                    correlation = response.getheader("x-request-id", "")
                    yield {"type": TRANSPORT_EVENT, "request_id": correlation if CORRELATION.fullmatch(correlation) else None}
                    yield from _frames(response, transport, deadline, cancelled)
            finally:
                alarm.cancel()
    except ResponseStopped as error:
        if not released:
            error.uncertain = False
        raise
    except TimeoutError:
        raise ResponseStopped("The direct provider timed out.", uncertain=released) from None
    except (OSError, http.client.HTTPException):
        raise ResponseStopped("The direct provider connection ended before a confirmed result.", uncertain=released) from None
