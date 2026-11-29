"""Private detached worker entry point for the local Team Builder server."""

import sys
from pathlib import Path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from team_builder.run_launch import work

    project, run, expected = sys.argv[1:]
    sys.exit(work(Path(project), run, expected))
