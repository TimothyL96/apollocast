"""Compile-first, isolated-import regression entry point (Python 3.8+)."""

import argparse
import compileall
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_sources():
    """Compile shipped sources, including root modules; keep caches for tests."""
    files = sorted(ROOT.glob("*.py"))
    dirs = [ROOT / name for name in ("issue_intake", "run_engine", "team_builder",
                                    "tool_catalog", "examples", "tests")]
    results = [compileall.compile_file(str(file), quiet=1) for file in files]
    results.extend(compileall.compile_dir(str(directory), quiet=1) for directory in dirs)
    return all(results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pattern", default="test_*.py", help="unittest discovery filename pattern")
    args = parser.parse_args(argv)
    print("Compile Apollo sources", flush=True)
    if not compile_sources():
        return 1
    # -I intentionally omits the script directory. Use one explicit checkout
    # root and package-qualified test names, including imports between fixtures.
    sys.path.insert(0, str(ROOT))
    try:
        suite = unittest.TestLoader().discover(str(ROOT / "tests"), pattern=args.pattern,
                                              top_level_dir=str(ROOT))
        count = suite.countTestCases()
        print("Discovered {} tests (pattern: {})".format(count, args.pattern), flush=True)
        if not count:
            print("No tests matched; this is not a passing regression", file=sys.stderr)
            return 1
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    finally:
        sys.path.remove(str(ROOT))


if __name__ == "__main__":
    sys.exit(main())
