"""Isolated stdio entry point for the scheduler's exact native MCP grant."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tool_catalog.mcp import AttemptSession, serve_stdio


def main():
    # The local process has no use for inherited credentials or vendor settings.
    os.environ.clear()
    path = Path(sys.argv[1])
    with (path / "mcp-grant.json").open(encoding="ascii") as stream:
        grant = json.load(stream)
    raw = (path / "mcp-source.csv").read_bytes()
    # Exclusive creation also prevents a second client using the same attempt.
    with (path / "mcp-audit.jsonl").open("x", encoding="ascii", newline="\n") as audit:
        serve_stdio(AttemptSession(grant, raw, audit))


if __name__ == "__main__":
    main()
