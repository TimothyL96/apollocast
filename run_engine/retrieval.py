"""Deterministic bounded lexical context assembly for opted-in reports."""
import json
import re

from team_builder.run_evidence import preview
from . import source

VERSION = 1
MAX_MATCHES = 24
MAX_PER_ARTIFACT = 4
MAX_LINE_BYTES = 512
MAX_DEPENDENCY_BYTES = 32 * 1024


def validate_query(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 128 or len(value) > 128
            or any(ord(c) < 32 for c in value)):
        raise ValueError("Choose a nonempty lexical retrieval query of at most 128 characters")
    return value


def select(text, query, remaining, *, incomplete=False):
    safe = preview(text, limit=None)["text"]
    hits = []
    available = min(MAX_PER_ARTIFACT, remaining)
    matched = 0
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    for line, value in enumerate(safe.splitlines(), 1):
        match = pattern.search(value)
        if match:
            matched += 1
            if len(hits) < available:
                # Limit even a single long source line; declare a partial excerpt.
                # Window around the actual match, not the start of a long line.
                match_bytes = len(match.group().encode("utf-8"))
                prefix = value[max(0, match.start() - 80):match.start()]
                prefix = prefix.encode("utf-8")[-max(0, MAX_LINE_BYTES - match_bytes):].decode("utf-8", errors="ignore") if match_bytes < MAX_LINE_BYTES else ""
                start = match.start() - len(prefix)
                tail = value[start:].encode("utf-8")
                excerpt = tail[:MAX_LINE_BYTES].decode("utf-8", errors="ignore")
                hits.append(dict(redacted_view_line=line, redacted_view_column=start + 1, text=excerpt,
                                 truncated=start > 0 or len(tail) > MAX_LINE_BYTES))
    status = ("selected" if hits else "selection-budget-exhausted" if matched else
              "unknown-incomplete-source" if incomplete else "no-lexical-match")
    return dict(version=VERSION, status=status, matches=hits, omitted_matches=matched-len(hits),
                source_incomplete=incomplete, method="redacted-lexical-selection")


def dependencies(job, inputs):
    query = job["retrieval_query"]
    remaining = MAX_MATCHES
    result = []
    budget = MAX_DEPENDENCY_BYTES
    for item in inputs:
        if "observations" in item or "mcp" in item or "patch" in item:
            raise ValueError("Targeted retrieval is unsupported for this handoff route")
        selection = select(item["content"], query, remaining, incomplete=item["excerpt"])
        content = json.dumps(selection, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        size = len(content.encode("utf-8"))
        if size > budget:
            content = ""
            status = "dependency-byte-budget-exhausted"
        else:
            budget -= size
            remaining -= len(selection["matches"])
            status = selection["status"]
        result.append(dict(item, content=content, excerpt=True, selection="redacted-lexical", selection_status=status))
    return result, remaining


def committed(project, job, remaining):
    result = []
    for entry in job["files"]:
        selected = select(source.contents(project, entry).decode("utf-8"), job["retrieval_query"], remaining)
        remaining -= len(selected["matches"])
        result.append(dict(file=entry, **selected))
    return result
