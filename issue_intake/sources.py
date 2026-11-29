"""Normalize a bounded projection of a single upstream issue."""

import hashlib
import json
import re
import stat
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from . import github


MAX_DESCRIPTION = 16_000
WINDOWS_LOCAL_DRIVE_TYPES = {2, 3, 5, 6}  # Removable, fixed, optical, RAM disk.
ISSUE_KEY = r"[A-Z][A-Z0-9_]{0,39}-[1-9][0-9]{0,15}"
HOST = r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
DATE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
                  r"(?:\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])")
PARAGRAPHS = {"blockquote", "codeBlock", "heading", "hardBreak", "listItem", "paragraph", "tableRow"}


def object_at(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"Expected {label} to be a JSON object")
    return value


def unique_fields(fields):
    result = {}
    for key, item in fields:
        if key in result:
            raise ValueError("Issue JSON contains duplicate fields")
        result[key] = item
    return result


def invalid_constant(_value):
    raise ValueError("Issue JSON contains a nonstandard numeric value")


def document(raw):
    if len(raw) > github.MAX_DOCUMENT:
        raise ValueError("Issue JSON exceeds 512 KiB")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields,
                           parse_constant=invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Expected one bounded UTF-8 issue JSON document") from error
    return object_at(value, "the issue document")


def windows_drive_type(anchor):
    from ctypes import c_uint, c_wchar_p, windll

    drive_type = windll.kernel32.GetDriveTypeW
    drive_type.argtypes = (c_wchar_p,)
    drive_type.restype = c_uint
    return drive_type(anchor)


def require_local_filename(filename):
    if str(filename).replace("\\", "/").startswith("//"):
        raise ValueError("Use a local export path without UNC or Windows device syntax")
    if sys.platform == "win32":
        # absolute() expands the drive and current directory without resolving path components.
        anchor = filename.absolute().anchor
        if anchor.startswith("\\\\") or windows_drive_type(anchor) not in WINDOWS_LOCAL_DRIVE_TYPES:
            raise ValueError("The issue export must be on an available local drive")


def read_file(filename):
    require_local_filename(filename)
    if not stat.S_ISREG(filename.stat().st_mode):
        raise ValueError("Choose a regular issue export file")
    with filename.open("rb") as stream:
        return document(stream.read(github.MAX_DOCUMENT + 1))


def simple_text(value, label, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {label}")
    return value


def integer_id(value, label):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError(f"Invalid {label}")
    return str(value)


def text(value, label, limit, *, required=False):
    if value is None and not required:
        return ""
    if (not isinstance(value, str) or len(value) > limit or (required and not value.strip()) or
            any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r" for c in value)):
        raise ValueError(f"Invalid {label}")
    return value.strip()


def updated_at(raw):
    match = DATE.fullmatch(raw) if isinstance(raw, str) else None
    if not match:
        raise ValueError("Invalid source update time")
    clock, fraction, offset = match.groups()
    if offset == "Z":
        offset = "+00:00"
    elif len(offset) == 5:
        offset = offset[:3] + ":" + offset[3:]
    value = clock + "." + (fraction or "").ljust(6, "0") + offset
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as error:
        raise ValueError("Invalid source update time") from error


def https_url(value, label):
    # Keep claims about origin strict even when parsing file exports. These URLs are never fetched.
    if not isinstance(value, str) or not re.fullmatch(r"https://[^\x00-\x20\x7f\\?#]{1,512}", value):
        raise ValueError(f"Invalid {label}")
    try:
        url = urlsplit(value)
    except ValueError as error:
        raise ValueError(f"Invalid {label}") from error
    if not re.fullmatch(HOST, url.netloc):
        raise ValueError(f"Invalid {label}")
    return url


def issue(provider, authority, identifier, key, url, *, title, description, state, updated):
    title = text(title, "source title", 1024, required=True)
    description = text(description, "source description", github.MAX_DOCUMENT)
    return dict(provider=provider, authority=authority, id=identifier, key=key, url=url, title=title,
                state=text(state, "source state", 128), updated_at=updated_at(updated),
                description=description[:MAX_DESCRIPTION], description_truncated=len(description) > MAX_DESCRIPTION,
                description_sha256=hashlib.sha256(description.encode("utf-8")).hexdigest())


def github_issue(payload):
    if "pull_request" in payload:
        raise ValueError("The GitHub payload is a pull request")
    identifier = integer_id(payload.get("id"), "GitHub immutable issue ID")
    number = integer_id(payload.get("number"), "GitHub issue number")
    url = https_url(payload.get("html_url"), "GitHub issue URL")
    parts = url.path.split("/")
    if (url.hostname != "github.com" or len(parts) != 5 or parts[3:] != ["issues", number]):
        raise ValueError("GitHub issue URL must match the reported issue number")
    repository = (parts[1] + "/" + parts[2]).lower()
    github.issue_request(repository, number)
    return issue("github", "github.com", identifier, repository + "#" + number,
                 f"https://github.com/{repository}/issues/{number}", title=payload.get("title"),
                 description=payload.get("body"), state=simple_text(payload.get("state"), "GitHub issue state", "open|closed"),
                 updated=payload.get("updated_at"))


def adf_text(value):
    """Keep readable text, omitting rich attributes such as links, media and mentions."""
    if value is None or isinstance(value, str):
        return value
    top = object_at(value, "Jira description")
    if top.get("type") != "doc" or type(top.get("version")) is not int or top["version"] != 1:
        raise ValueError("Expected a Jira Atlassian Document Format version 1 description")

    def pieces(node, depth):
        if depth > 32:
            raise ValueError("Jira description is nested too deeply")
        node = object_at(node, "Jira description node")
        kind = simple_text(node.get("type"), "Jira description node type", r"[A-Za-z][A-Za-z0-9]{0,39}")
        if kind == "text":
            value = node.get("text")
            if not isinstance(value, str):
                raise ValueError("Expected text in a Jira description text node")
            yield value
        children = node.get("content", [])
        if not isinstance(children, list):
            raise ValueError("Invalid Jira description content")
        for child in children:
            yield from pieces(child, depth + 1)
        if kind in PARAGRAPHS:
            yield "\n"

    return "".join(pieces(top, 0))


def state_name(value, label):
    return None if value is None else object_at(value, label).get("name")


def jira_issue(payload):
    identifier = simple_text(payload.get("id"), "Jira immutable issue ID", r"[1-9][0-9]{0,18}")
    key = simple_text(payload.get("key"), "Jira issue key", ISSUE_KEY)
    url = https_url(payload.get("self"), "Jira issue self URL")
    fields = object_at(payload.get("fields"), "Jira issue fields")
    if url.path not in {f"/rest/api/{version}/issue/{ref}" for version in (2, 3) for ref in (key, identifier)}:
        raise ValueError("Expected a Jira site issue URL matching its key or ID")
    return issue("jira", url.hostname, identifier, key, f"https://{url.hostname}/browse/{key}",
                 title=fields.get("summary"), description=adf_text(fields.get("description")),
                 state=state_name(fields.get("status"), "Jira issue status"), updated=fields.get("updated"))


def linear_issue(payload):
    if payload.get("errors"):
        raise ValueError("Linear reported a GraphQL error")
    if "data" in payload:
        data = object_at(payload["data"], "Linear GraphQL data")
        payload = object_at(data.get("issue"), "Linear GraphQL issue")
    identifier = simple_text(payload.get("id"), "Linear immutable issue UUID",
                             r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
    key = simple_text(payload.get("identifier"), "Linear issue key", ISSUE_KEY)
    url = https_url(payload.get("url"), "Linear issue URL")
    if url.hostname != "linear.app" or not re.fullmatch(
            r"/[A-Za-z0-9_-]+/issue/" + re.escape(key) + r"(?:/[A-Za-z0-9_.~%+-]+)?", url.path):
        raise ValueError("Linear issue URL must match the reported issue key")
    return issue("linear", "linear.app", str(UUID(identifier)), key, f"https://linear.app{url.path}",
                 title=payload.get("title"), description=payload.get("description"),
                 state=state_name(payload.get("state"), "Linear issue state"), updated=payload.get("updatedAt"))


PARSERS = {"github": github_issue, "jira": jira_issue, "linear": linear_issue}


def public_github(repository, number):
    github.issue_request(repository, number)
    command = [sys.executable, "-I", "-B", str(Path(github.__file__).resolve()), repository, number]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=github.TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Public GitHub issue read timed out") from error
    if result.returncode:
        message = result.stderr.decode("ascii", errors="ignore").strip()
        if re.fullmatch(r"GitHub returned HTTP [1-5][0-9]{2} for the public issue", message):
            raise ValueError(message)
        if message in ("GitHub issue response exceeds 512 KiB", "GitHub returned an incomplete issue response"):
            raise ValueError(message)
        raise ValueError("Could not read the public GitHub issue over HTTPS")
    source = github_issue(document(result.stdout))
    if source["key"] != repository.lower() + "#" + number:
        raise ValueError("GitHub returned an issue outside the requested repository and number")
    return source
