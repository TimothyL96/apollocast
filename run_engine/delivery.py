"""Build and verify a reviewed Git tree from current scoped edit attempts."""

import hashlib
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from tool_catalog.checks import BUILTINS, HASH, OID, SCOPE, check_scope, digest, git_changes, validate
from . import acceptance, edits, journal, source


MAX_PATCH = 8 * 1024 * 1024
SCOPE_PIN = digest(BUILTINS[SCOPE])
SEAL = "delivery-integrated"


class DeliveryError(ValueError):
    """An exact candidate could not be built or verified."""


@contextmanager
def repository(project, base):
    source.require_commit(project, base)
    objects = source.git(project, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    if objects.endswith(b"\n"):
        objects = objects[:-1]
    if not objects or b"\n" in objects or b"\r" in objects:
        raise DeliveryError("Git object storage needs a single portable path")
    with tempfile.TemporaryDirectory(prefix="apollo-candidate-") as temporary:
        root = Path(temporary).resolve()
        source.git(root, "init", "--quiet", "--template=", "--object-format=" + (
            "sha1" if len(base) == 40 else "sha256"))
        (root / ".git" / "objects" / "info" / "alternates").write_bytes(objects + b"\n")
        source.require_commit(root, base)
        yield root


def apply(root, base, patch):
    source.git(root, "read-tree", "--reset", base)
    try:
        source.git(root, "apply", "--cached", "--whitespace=nowarn", "-", data=patch)
    except ValueError as error:
        raise DeliveryError("The patch does not apply cleanly to the exact approved Git base") from error
    return source.git(root, "write-tree").decode("ascii").strip()


def commit_tree(root, base, target):
    # Write a deterministic commit object without consulting author or Git config.
    identity = "Apollo Cast <candidate@apollo.invalid> 0 +0000"
    content = f"tree {target}\nparent {base}\nauthor {identity}\ncommitter {identity}\n\nApollo Cast candidate\n"
    return source.git(root, "hash-object", "-t", "commit", "-w", "--stdin",
                      data=content.encode("ascii")).decode("ascii").strip()


def scope_receipt(root, plan, run, seat, attempt, commit, allowed):
    if plan["delivery"]["scope_sha256"] != SCOPE_PIN:
        raise DeliveryError("The approved change-scope contract changed")
    inputs = dict(base=plan["commit"], head=commit, allowed=sorted(allowed))
    validate(BUILTINS[SCOPE]["inputs"], inputs)
    outcome = check_scope(inputs, git_changes(root, inputs["base"], inputs["head"]))
    if outcome["disposition"] != "pass":
        raise DeliveryError("Change-scope rejected paths outside their approved write grants")
    receipt = dict(assignment=plan["assignment"]["id"], plan_revision=run, seat=seat, attempt=attempt,
                   revision=commit, tool=SCOPE, input_sha256=digest(inputs), **outcome,
                   base=inputs["base"], head=commit)
    return dict(id=digest(receipt), **receipt)


def paths_match(root, base, target, changes):
    """Check each exact blob and mode as well as Git's interpretation of the patch."""
    previous = source.tree(root, base, include_directories=True)
    expected = {path: item for path, item in previous.items() if item[0] != "040000"}
    current = source.tree(root, target, include_directories=True)
    for item in changes:
        path = item["path"]
        original = expected.get(path, (None, None))
        if original != ((item["mode"], item["before"]) if item["before"] else (None, None)):
            raise DeliveryError("A change no longer matches its approved base blob or mode")
        expected[path] = (item["mode"], item["after"])
    if expected != {path: item for path, item in current.items() if item[0] != "040000"}:
        raise DeliveryError("The applied tree differs from the exact approved edit blobs")
    populated = {prefix for path in previous for prefix in list(edits._prefixes(path))[:-1]}
    if any(mode == "040000" and path not in populated and path not in current
           for path, (mode, _) in previous.items()):
        raise DeliveryError("Applying the patch would remove an existing empty tree")


def edit_scope(root, plan, run, job, attempt, patch, receipt):
    target = apply(root, plan["commit"], patch)
    paths_match(root, plan["commit"], target, receipt["changes"])
    commit = commit_tree(root, plan["commit"], target)
    allowed = job["write_paths"] + job.get("new_paths", [])
    return scope_receipt(root, plan, run, job["seat"], attempt, commit, allowed)


def current_edits(project, db, run, plan):
    from .scheduler import attempt_path

    jobs = {job["id"]: job for job in plan["jobs"]}
    lifecycle = {}
    for key in plan["delivery"]["edits"]:
        job = jobs[key]
        state = db.execute("SELECT state FROM jobs WHERE run=? AND id=?", (run, key)).fetchone()
        try:
            attempt, origin_plan, provenance = journal.job_attempt(db, run, plan, job)
            if not state or state["state"] != "passed" or not attempt or attempt["state"] != "passed":
                raise DeliveryError(f"Integration requires a current successful edit for {key}")
            origin = attempt["run"]
            if origin not in lifecycle:
                lifecycle[origin] = {}
                for row in db.execute("SELECT document FROM events WHERE run=?", (origin,)):
                    event = json.loads(row["document"])
                    if event["kind"] in ("attempt-started", "attempt-passed"):
                        lifecycle[origin].setdefault((event["attempt"], event["kind"]), []).append(event)
            output = json.loads(attempt["result"])
            journal.verify_carried(output, provenance)
            receipt, scope = output["patch"], output["scope"]
            started, = lifecycle[origin][(attempt["id"], "attempt-started")]
            passed, = lifecycle[origin][(attempt["id"], "attempt-passed")]
            if (started["job"] != key or started["details"]["seat"] != job["seat"] or passed["job"] != key
                    or passed["details"]["patch"] != receipt["id"] or passed["details"]["scope"] != scope["id"]):
                raise ValueError("Attempt ownership changed")
            patch = edits.verify(project, attempt_path(project, origin, attempt["id"]), origin_plan, origin, job,
                                 attempt["id"], receipt)
        except DeliveryError:
            raise
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise DeliveryError(f"Missing, duplicate or invalid edit evidence for {key}") from error
        yield job, attempt["id"], patch, receipt, scope, origin, origin_plan


def merge_paths(job, receipt, changes, prefixes):
    for change in receipt["changes"]:
        path = change["path"]
        owner = changes.get(path)
        if owner:
            raise DeliveryError(f"Edit conflict on {path}: {owner[0]} and {job['id']}")
        for prefix in edits._prefixes(path):
            identity = edits._fold(prefix, hfs_aliases=True)
            original, is_file = prefixes.get(identity, (prefix, None))
            if original != prefix or (is_file is not None and (is_file or prefix == path)):
                raise DeliveryError(f"Edit paths conflict on {path} and {original}")
            prefixes[identity] = (prefix, prefix == path)
        changes[path] = (job["id"], change)


@contextmanager
def resolve(project, db, run, plan):
    """Verify current source artifacts and yield a disposable exact candidate."""
    base = plan["commit"]
    if not plan.get("delivery"):
        raise DeliveryError("The approved run has no combined source delivery")
    refs, chunks, changes, prefixes, allowed = [], [], {}, {}, set()
    budget = MAX_PATCH
    with repository(project, base) as root:
        for job, attempt, patch, receipt, recording, origin, origin_plan in current_edits(project, db, run, plan):
            checked = edit_scope(root, origin_plan, origin, job, attempt, patch, receipt)
            if checked != recording:
                raise DeliveryError(f"Missing or stale change-scope receipt for {job['id']}")
            merge_paths(job, receipt, changes, prefixes)
            reference = dict(job=job["id"], attempt=attempt, owner=job["seat"], patch=receipt["id"], scope=checked["id"])
            if origin != run:
                reference["origin_run"] = origin
            refs.append(reference)
            allowed.update(job["write_paths"] + job.get("new_paths", []))
            budget -= len(patch)
            if budget < 0:
                raise DeliveryError("The combined patch exceeds 8 MiB")
            chunks.append(patch)
        patch = b"".join(chunks)
        target = apply(root, base, patch)
        paths_match(root, base, target, [item[1] for item in changes.values()])
        commit = commit_tree(root, base, target)
        synthetic_attempt = "combined-" + digest(refs)[:32]
        scope = scope_receipt(root, plan, run, "apollo-delivery", synthetic_attempt, commit, allowed)
        content = dict(run=run, base=base, target=target, commit=commit, edits=refs, scope=scope,
                       sha256=hashlib.sha256(patch).hexdigest(), bytes=len(patch))
        yield dict(id=digest(content), **content), patch, root


def seal(db, run, candidate):
    journal.event(db, run, SEAL, candidate=candidate)


def verify_seal(db, run, candidate):
    matches = []
    for row in db.execute("SELECT document FROM events WHERE run=? ORDER BY cursor DESC", (run,)):
        event = json.loads(row["document"])
        if event["kind"] == "run-started":
            break
        if event["kind"] == SEAL:
            matches.append(event["details"].get("candidate"))
    if matches != [candidate]:
        raise DeliveryError("Missing, stale or duplicate combined candidate seal")


def observations(receipt, fields):
    """Project only explicitly approved observations out of a successful pinned check."""
    try:
        parsed = json.loads(receipt["outputs"]["stdout"], object_pairs_hook=edits._unique_fields)
        selected = {field: parsed[field] for field in fields}
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise DeliveryError("The candidate check did not provide the approved observation fields") from error
    if any(type(value) not in (bool, int) or abs(value) >= 2**53 for value in selected.values()):
        raise DeliveryError("Acceptance evidence fields must be bounded integers or booleans")
    return selected


def acceptance_proof(run, job, attempt, candidate, report_sha256):
    guidance = acceptance.instructions(job)
    content = dict(protocol=job["acceptance_protocol"], run=run, job=job["id"], seat=job["seat"],
                   attempt=attempt, candidate=candidate["id"], report_sha256=report_sha256)
    if "acceptance_instructions" in job:
        content["instructions_sha256"] = hashlib.sha256(guidance.encode("utf-8")).hexdigest()
    return dict(id=digest(content), **content)


_PATCH_PREFIX = b"Apollo Cast reviewed patch v1\n"
_PATCH_FIELDS = ("base", "target", "commit", "sha256")


def export(candidate, patch, handoff):
    metadata = {key: candidate[key] for key in _PATCH_FIELDS}
    metadata.update(candidate=candidate["id"], handoff=handoff)
    return _PATCH_PREFIX + journal.encoded(metadata).encode("ascii") + b"\n\n" + patch


def reproduce(project, artifact):
    """Reapply an export through Git independently using this checkout's exact base."""
    if len(artifact) > MAX_PATCH + 1024 or not artifact.startswith(_PATCH_PREFIX):
        raise DeliveryError("Choose a bounded Apollo Cast reviewed patch")
    encoded, separator, patch = artifact[len(_PATCH_PREFIX):].partition(b"\n\n")
    if not separator or len(encoded) > 1024 or not patch:
        raise DeliveryError("The reviewed patch is incomplete")
    metadata = json.loads(encoded.decode("ascii"), object_pairs_hook=edits._unique_fields)
    if not isinstance(metadata, dict) or set(metadata) != {*_PATCH_FIELDS, "candidate", "handoff"}:
        raise DeliveryError("The reviewed patch metadata is invalid")
    for field in ("base", "target", "commit"):
        validate(OID, metadata[field], field)
    for field in ("sha256", "candidate", "handoff"):
        validate(HASH, metadata[field], field)
    if metadata["sha256"] != hashlib.sha256(patch).hexdigest():
        raise DeliveryError("The reviewed patch bytes changed")
    if source.head(project) != metadata["base"]:
        raise DeliveryError("Check out the exact reviewed base before verifying this patch")
    with repository(project, metadata["base"]) as root:
        target = apply(root, metadata["base"], patch)
        commit = commit_tree(root, metadata["base"], target)
    if (target, commit) != (metadata["target"], metadata["commit"]):
        raise DeliveryError("The reapplied patch did not reproduce the exact reviewed tree")
    return metadata


def configure(parser, _command):
    parser.add_argument("patch", help="reviewed patch file or - for stdin")


def execute(args, project):
    if args.patch == "-":
        artifact = sys.stdin.buffer.read(MAX_PATCH + 1025)
    else:
        with Path(args.patch).open("rb") as stream:
            artifact = stream.read(MAX_PATCH + 1025)
    print(json.dumps(reproduce(project, artifact), indent=2))
