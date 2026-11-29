import argparse
import json
from pathlib import Path

from publication import published
from rendering import render


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print Markdown release notes")
    parser.add_argument("--input", required=True, type=Path, help="Release entries in JSON")
    args = parser.parse_args(argv)
    entries = json.loads(args.input.read_text(encoding="utf-8"))
    print(render(published(entries)), end="")


if __name__ == "__main__":
    main()
