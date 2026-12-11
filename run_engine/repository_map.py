"""Small static map over already approved committed files; never widen source scope."""
from collections import defaultdict
from pathlib import PurePosixPath
from tool_catalog.checks import digest

VERSION = 2
MAX_EDGES = 256
BUILD_NAMES = {"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "package.json",
               "go.mod", "cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "makefile", "cmakelists.txt"}


def module(path):
    p = PurePosixPath(path)
    parts = p.with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def build(files, revision):
    inventory = []
    modules = defaultdict(list)
    for entry in files:
        path = PurePosixPath(entry["path"])
        kind = "build" if path.name.lower() in BUILD_NAMES else "test" if (
            "tests" in path.parts or "test" in path.parts or path.name.startswith("test_") or
            path.stem.endswith("_test")) else "source"
        inventory.append(dict(path=entry["path"], blob=entry["blob"], kind=kind,
                              folder=path.parent.as_posix(), coverage=entry["symbols"]["coverage"]))
        if path.suffix == ".py":
            name = module(entry["path"])
            if name:
                modules[name].append(entry["path"])
    edges = []
    omitted = 0
    for entry in files:
        for item in entry["symbols"]["items"]:
            if item["kind"] != "import":
                continue
            name = item["name"]
            if name.startswith("."):
                level = len(name) - len(name.lstrip("."))
                package = module(entry["path"]).split(".")
                if not entry["path"].endswith("/__init__.py") and entry["path"] != "__init__.py":
                    package = package[:-1]
                if level <= len(package):
                    name = ".".join([*package[:len(package)-level+1], *([name[level:]] if name[level:] else [])])
                else:
                    name = ""
            candidates = modules.get(name, [])
            edge = dict(source=entry["path"], line=item["line"], import_name=item["name"],
                        kind="inferred-scoped-module-name" if len(candidates) == 1 else "unresolved-static-import",
                        target=candidates[0] if len(candidates) == 1 else None)
            if len(edges) < MAX_EDGES:
                edges.append(edge)
            else:
                omitted += 1
    # Keep import inference separate from unresolved static call evidence.
    # Scope digest also includes analyzer version and the exact approved blobs.
    calls, omitted_calls = [], 0
    incomplete_calls = []
    for entry in files:
        parsed = entry["symbols"]
        if parsed.get("call_coverage") != "static-only":
            incomplete_calls.append(entry["path"])
        for call in parsed.get("calls", []):
            if len(calls) < MAX_EDGES:
                calls.append(dict(source=entry["path"], **call))
            else:
                omitted_calls += 1
        omitted_calls += parsed.get("omitted_calls") or 0
    return dict(version=VERSION, source_revision=revision, scope_sha256=digest(inventory), files=inventory,
                analyzer_key=digest(dict(version=VERSION, revision=revision, inventory=inventory)),
                calls=calls, omitted_calls=omitted_calls, incomplete_call_files=incomplete_calls,
                edges=edges, omitted_edges=omitted, coverage="bounded-static-approved-scope",
                runtime_resolution="unknown")
