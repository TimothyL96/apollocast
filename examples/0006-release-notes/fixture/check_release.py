"""Independently exercise the release-notes CLI against supplied candidate files."""

import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path


ENTRIES = [
    dict(date="2026-11-22", slug="zebra", title="Zebra fix", status="published"),
    dict(date="2026-11-23", slug="draft", title="Draft title", status="draft"),
    dict(date="2026-11-22", slug="alpha", title="Alpha fix", status="published"),
    dict(date="2026-11-26", slug="cafe", title="Café fix", status="published"),
    dict(date="2026-11-25", slug="staged", title="Staged title", status="scheduled"),
]
EXPECTED = [
    "# Release notes",
    "- 2026-11-26 cafe: Café fix",
    "- 2026-11-22 alpha: Alpha fix",
    "- 2026-11-22 zebra: Zebra fix",
]


def main():
    sys.path.insert(0, sys.argv[1])
    from release_notes import main as release_main

    def output(entries):
        path = Path("entries.json")
        path.write_text(json.dumps(entries), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as stream:
            release_main(["--input", str(path)])
        return stream.getvalue()

    first = output(ENTRIES)
    second = output(list(reversed(ENTRIES)))
    lines = first.splitlines()
    facts = dict(
        count=len(lines) - 1,
        published_only="Draft title" not in first and "Staged title" not in first,
        newest_first=lines[1:2] == EXPECTED[1:2],
        stable_ties=first == second and lines == EXPECTED,
        empty=output([ENTRIES[1], ENTRIES[4]]) == "# Release notes\n",
    )
    print(json.dumps(facts, ensure_ascii=True))
    return 0 if facts["count"] == 3 and all(value for key, value in facts.items() if key != "count") else 1


if __name__ == "__main__":
    sys.exit(main())
