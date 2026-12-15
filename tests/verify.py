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


def parse_shard(value):
    try:
        index, total = map(int, value.split("/"))
        if 1 <= index <= total:
            return index, total
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use INDEX/TOTAL with 1 <= INDEX <= TOTAL")


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


# Rounded relative costs from Windows CI. Keep expensive integration modules
# apart even when adding a test file changes the alphabetical order. These
# hints affect placement only. Discovery remains the sole source of tests.
MODULE_COST = {
    "delivery": 365, "collective_completion": 155, "collective_integrated": 140,
    "collective_g08": 95, "collective_runs": 85, "run_review": 75, "run_engine": 100,
    "quorum": 60, "research": 55, "source_edits": 40, "team_builder": 30,
    "run_api": 50, "optimization": 30, "memory_lifecycle": 25, "delegation_mcp": 25,
    "foundation": 25, "collective_followup": 20, "project_checks": 15,
    "job_readiness": 15, "delegation_actor": 15, "exchange": 35,
    "controller_series": 35, "adaptive_workflows": 10, "managed_collective": 10,
    "decision_guards": 10, "preservation": 10,
}


def shard_suite(suite, index, total):
    """Distribute whole modules, retaining discovery order within each shard."""
    tests = list(cases(suite))
    modules = {type(test).__module__ for test in tests}
    costs = {name: MODULE_COST.get(name.split("tests.test_", 1)[-1], 5) for name in modules}
    # A very large requested total must not allocate more bins than modules.
    loads = [0] * min(total, len(modules))
    selected = set()
    for name in sorted(modules, key=lambda item: (-costs[item], item)):
        target = min(range(len(loads)), key=loads.__getitem__)
        loads[target] += costs[name]
        if target == index - 1:
            selected.add(name)
    return unittest.TestSuite(test for test in tests if type(test).__module__ in selected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pattern", default="test_*.py", help="unittest discovery filename pattern")
    parser.add_argument("--shard", type=parse_shard, metavar="INDEX/TOTAL",
                        help="Run one 1-based partition of the discovered test modules")
    args = parser.parse_args(argv)
    print("Compile Apollo sources", flush=True)
    if not compile_sources():
        return 1
    # -I intentionally omits the script directory. Use one explicit checkout
    # root and package-qualified test names, including imports between fixtures.
    sys.path.insert(0, str(ROOT))
    try:
        loader = unittest.TestLoader()
        suite = loader.discover(str(ROOT / "tests"), pattern=args.pattern, top_level_dir=str(ROOT))
        if args.shard:
            if loader.errors:
                for error in loader.errors:
                    print(error, file=sys.stderr)
                return 1
            index, total = args.shard
            print("Shard {}/{} of {} discovered tests".format(index, total, suite.countTestCases()), flush=True)
            suite = shard_suite(suite, index, total)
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
