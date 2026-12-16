"""Small static map over already approved committed files; never widen source scope."""
from collections import OrderedDict, defaultdict
import ast
import hashlib
import json
from threading import Lock
from pathlib import PurePosixPath
from tool_catalog.checks import digest

VERSION = 5
MAX_CACHED_FILES = 64
MAX_ENTRY_BYTES = 64 * 1024
_cache = OrderedDict()
_generation = 0
_lock = Lock()
MAX_EDGES = 256
BUILD_NAMES = {"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "package.json",
               "go.mod", "cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "makefile", "cmakelists.txt"}


def invalidate(run, job):
    global _generation
    with _lock:
        _generation += 1
        for key in list(_cache):
            if key[:2] == (run, job):
                del _cache[key]


def analyze(scope, entry, text, parser):
    """Cache only static metadata, after current grants and Git reads pass.

    Never serve a stale result if a file disappears or changes. Serialized
    entries keep caller changes to a response out of subsequent inspections.
    """
    key = (scope["run"], scope["job"], digest(scope), VERSION, entry["path"], entry["blob"],
           hashlib.sha256(text.encode("utf-8")).hexdigest())
    with _lock:
        generation = _generation
        saved = _cache.get(key)
        if saved is not None:
            _cache.move_to_end(key)
    if saved is not None:
        return json.loads(saved)
    result = parser(entry["path"], text)
    if result.get("coverage") == "static-only" and entry["path"].endswith(".py"):
        mark_ambiguous_bindings(text, result)
    raw = json.dumps(result, separators=(",", ":"))
    if len(raw) <= MAX_ENTRY_BYTES:
        with _lock:
            if generation != _generation:
                return result
            _cache[key] = raw
            _cache.move_to_end(key)
            if len(_cache) > MAX_CACHED_FILES:
                _cache.popitem(last=False)
    return result


def mark_ambiguous_bindings(text, result):
    """Suppress hints if an apparent module binding has competing syntax.

    Conservatively count nested parameters and assignments too. Never return
    unrelated names from the source or infer a runtime resolution.
    """
    tree = ast.parse(text)
    top = set(tree.body)
    ambiguous = set()
    wildcard = False
    candidates = defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name == "*":
                    wildcard = True
                name = alias.asname or alias.name.split(".")[0]
                if node in top:
                    candidates[name].append(node.lineno)
                else:
                    ambiguous.add(name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node in top:
                candidates[node.name].append(node.lineno)
            else:
                ambiguous.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            ambiguous.add(node.id)
        elif isinstance(node, ast.arg):
            ambiguous.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            ambiguous.add(node.name)
        elif type(node).__name__ in ("MatchAs", "MatchStar", "MatchMapping"):
            ambiguous.add(getattr(node, "name", None) or getattr(node, "rest", None))
    for item in result["items"]:
        if item["kind"] == "import":
            names = [binding["local"] for binding in item.get("bindings", [])]
            if "module_binding" in item:
                names.append(item["module_binding"].split(".")[0])
        elif item["kind"] in ("function", "class"):
            names = [item["name"]]
        else:
            continue
        if wildcard or any(name in ambiguous or candidates[name] != [item["line"]] for name in names):
            item["ambiguous_binding"] = True


def module(path):
    p = PurePosixPath(path)
    parts = p.with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def call_hints(files, edges, calls):
    """Match explicit Python imports to top-level definitions in the approved scope."""
    targets = {(edge["source"], edge["line"], edge["import_name"]): edge["target"]
               for edge in edges if edge["target"]}
    definitions, bindings = defaultdict(list), defaultdict(list)
    for entry in files:
        path = entry["path"]
        if entry["symbols"]["coverage"] != "static-only":
            continue
        for item in entry["symbols"]["items"]:
            if item.get("ambiguous_binding"):
                continue
            if item["kind"] in ("function", "class") and item.get("qualified_name") == item["name"]:
                definitions[path, item["name"]].append(item["line"])
            if item["kind"] != "import":
                continue
            target = targets.get((path, item["line"], item["name"]))
            if "module_binding" in item:
                bindings[path, item["module_binding"]].append((target, None))
            for name in item.get("bindings", ()):
                bindings[path, name["local"]].append((target, name["name"]))
    for call in calls:
        local, _, attr = (call["callee"] or "").rpartition(".")
        matches = bindings.get((call["source"], local or attr), [])
        if len(matches) != 1:
            continue
        target, symbol = matches[0]
        if not target or bool(local) == bool(symbol):
            continue
        lines = definitions.get((target, symbol or attr), [])
        if len(lines) == 1:
            call["inferred_definition"] = dict(path=target, line=lines[0], basis="static-import-name")


def build(files, revision, *, scope=None, query=None):
    inventory = []
    modules = defaultdict(list)
    for entry in files:
        path = PurePosixPath(entry["path"])
        kind = "build" if path.name.lower() in BUILD_NAMES else "test" if (
            "tests" in path.parts or "test" in path.parts or path.name.startswith("test_") or
            path.stem.endswith("_test")) else "source"
        inventory.append(dict(path=entry["path"], blob=entry["blob"], kind=kind,
                              folder=path.parent.as_posix(),
                              module=(module(entry["path"]) or None) if path.suffix == ".py" else None,
                              coverage=entry["symbols"]["coverage"]))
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
    call_hints(files, edges, calls)
    result = dict(version=VERSION, source_revision=revision, scope_sha256=digest(inventory), files=inventory,
                analyzer_key=digest(dict(version=VERSION, revision=revision, scope=scope, inventory=inventory)),
                calls=calls, omitted_calls=omitted_calls, incomplete_call_files=incomplete_calls,
                edges=edges, omitted_edges=omitted, coverage="bounded-static-approved-scope",
                runtime_resolution="unknown")
    if query is not None:
        selected = lookup(files, edges, calls, query)
        selected["incomplete"] = bool(omitted or omitted_calls or incomplete_calls or any(selected["omitted"].values()))
        selected["status"] = ("selected" if selected["files"] else "unknown-incomplete-index"
                              if selected["incomplete"] else "no-match-in-index")
        result["lookup"] = selected
    return result


def lookup(files, edges, calls, query):
    """Find static evidence in approved files and their immediate import edges."""
    from .retrieval import validate_query
    term = validate_query(query).casefold()
    hits, related = [], set()
    for entry in files:
        path = entry["path"]
        if term in path.casefold() or (path.endswith(".py") and term in module(path).casefold()):
            related.add(path)
        for item in entry["symbols"]["items"]:
            name = item.get("qualified_name") or item.get("name")
            if name and term in name.casefold():
                hits.append(dict(source=path, **item))
                related.add(path)
    definitions = {(hit["source"], hit["line"]) for hit in hits if hit["kind"] in ("class", "function")}
    matching_calls = []
    for call in calls:
        inferred = call.get("inferred_definition", {})
        if (term in (call["callee"] or "").casefold() or
                (inferred.get("path"), inferred.get("line")) in definitions):
            matching_calls.append(call)
    related.update(item["source"] for item in matching_calls)
    related.update(call["inferred_definition"]["path"] for call in matching_calls if "inferred_definition" in call)
    links = [e for e in edges if e["source"] in related or e["target"] in related]
    limit = 32
    return dict(files=sorted(related), symbols=hits[:limit], calls=matching_calls[:limit],
                imports=links[:limit], omitted={k: max(0, len(v)-limit) for k, v in (
                    ("symbols", hits), ("calls", matching_calls), ("imports", links))},
                coverage="indexed-static-evidence-only", runtime_resolution="unknown")


def reviewed_candidate(project, run, job_id, checkpoint, *, query=None):
    """Operator-only lookup within one reviewed edit's explicit write set."""
    from . import candidate_lifecycle, delivery, foundation, preparation, retrieval, source
    if query is not None:
        retrieval.validate_query(query)
    with candidate_lifecycle.read_scope(project, run) as (db, project_db, row, _):
        plan = json.loads(row["plan"])
        job = next((item for item in plan["jobs"] if item["id"] == job_id), None)
        if not job or job["kind"] != "edit":
            raise ValueError("Select an edit job from the candidate run")
        preparation.require_current(project_db, plan)
        preparation.require_head(project, plan)
        selected = candidate_lifecycle.active(project, db, project_db, run, row, checkpoint, approved=True)
        with delivery.resolve(project, db, run, plan) as (candidate, _, root):
            delivery.verify_seal(db, run, candidate)
            if any(candidate[key] != value for key, value in selected["candidate"].items()):
                raise ValueError("Candidate map evidence changed")
            paths = job["write_paths"] + job.get("new_paths", [])
            for path in paths:
                source.safe_path(path)
            entries = source.manifest(root, source.tree(root, candidate["target"]), paths)
            scope = dict(project=plan["project"], run=run, job=job_id, input_sha256=digest(job),
                         source_revision=plan["commit"], candidate=candidate["target"], checkpoint=checkpoint)
            files = []
            remaining = foundation.MAX_MATCHES
            for entry in entries:
                text = source.contents(root, entry).decode("utf-8")
                selection = foundation.lexical(text, query, remaining)
                # Repeating the lookup on an active checkpoint gives the same
                # citation across queries. Partial excerpts cannot support a claim.
                for match in selection["matches"]:
                    if match["truncated"] or "redacted]" in match["text"]:
                        continue
                    citation = dict(version=1, run=run, job=job_id, checkpoint=checkpoint,
                                    source_revision=plan["commit"], candidate=candidate["target"],
                                    path=entry["path"], blob=entry["blob"],
                                    redacted_view_line=match["redacted_view_line"], text_sha256=digest(match["text"]))
                    match["citation"] = dict(id=digest(citation), **citation)
                remaining -= len(selection["matches"])
                files.append(dict(**entry, symbols=analyze(scope, entry, text, foundation.symbols), **selection))
            preparation.require_head(project, plan)
            return dict(run=run, job=job_id, checkpoint=checkpoint, base=plan["commit"],
                        candidate=candidate["target"], source=files,
                        repository=build(files, candidate["commit"], scope=scope, query=query),
                        matches_returned=foundation.MAX_MATCHES - remaining,
                        authority="operator-reviewed-edit-paths-only")
