"""Bound and redact text presented by the authenticated run inspector."""

import re


PREVIEW_BYTES = 12 * 1024
DISPLAY_BYTES = 1024
PRIVATE_BLOCK = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----.*?(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)"
    r"|<(?:analysis|thinking|reasoning|scratchpad)\b[^>]*>.*?"
    r"(?:</(?:analysis|thinking|reasoning|scratchpad)>|\Z)", re.IGNORECASE | re.DOTALL)
PRIVATE_LINE = re.compile(
    r"(?:\b(?:authorization\s*[:=]|bearer\s+|set-cookie\s*[:=]|cookie\s*[:=])"
    r"|\b(?:[\w-]*(?:password|passwd|credential|api[-_ ]?key|access[-_ ]?token|refresh[-_ ]?token|secret|"
    r"private[-_ ]?key)[\w-]*|token)\s*[\"']?\s*[:=]"
    r"|^\s*(?:[#>*-]+\s*)?(?:private reasoning|analysis|reasoning|scratchpad|chain of thought)\s*:)",
    re.IGNORECASE)
TOKEN = re.compile(r"\b(?:sk-(?:proj-)?[\w-]{12,}|(?:gh[pousr]_|github_pat_|xox[baprs]-|AKIA|ASIA)"
                   r"[\w-]{12,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)\b")
HOST_PATH = re.compile(r"(?<![\w:/])(?:[a-z]:[\\/]|\\\\|/(?:Users|home|Volumes|mnt|tmp|var|private|etc|"
                       r"root|opt|workspace|workspaces|proc|run|usr|srv|data)/|/(?!/)[\w.~+-]+/)"
                       r"[^\"'<>|\r\n]*", re.IGNORECASE)
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def preview(value, limit=PREVIEW_BYTES):
    """Return plain text. This removes recognized patterns from the specific evidence supplied."""
    if value is None:
        return dict(text=None, truncated=False, redacted=False)
    normal = value.replace("\r\n", "\n").replace("\r", "\n")
    clean = PRIVATE_BLOCK.sub("[redacted]", normal)
    clean = "\n".join("[redacted]" if PRIVATE_LINE.search(line) else line for line in clean.split("\n"))
    clean = HOST_PATH.sub("[local path redacted]", TOKEN.sub("[credential redacted]", clean))
    clean = CONTROLS.sub("", clean)
    if limit is None:
        return dict(text=clean, truncated=False, redacted=clean != normal)
    data = clean.encode("utf-8", errors="replace")
    return dict(text=data[:limit].decode("utf-8", errors="ignore"), truncated=len(data) > limit,
                redacted=clean != normal)


def display(value):
    return preview(value, DISPLAY_BYTES)["text"] if isinstance(value, str) else None
