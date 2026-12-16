"""Revision-bound candidate checkpoints and portable reviewed Git forks.

Canonical evidence remains in the original run. Checkpoint pruning only changes
availability in this catalogue. Forks are explicit, portable Git bundles, not
native session clones, permission grants, or new scheduled work. A combined
merge preview is not a checked or approved candidate.
"""
import hashlib
import json
from contextlib import contextmanager

from team_builder.store import database, Conflict
from tool_catalog.checks import HASH, digest, validate
from . import collective, delivery, edits, journal, process, review, source

VERSION = 1
TABLE = "candidate_checkpoints"
MAX_VERSIONS = 64
MAX_BUNDLE = 16 * 1024 * 1024
FORK_REF = "refs/heads/apollo-candidate"


@contextmanager
def read_scope(project, run):
    workspace = journal.location(project)
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        yield db, project_db, row, workspace


def fork_checks(project_db, run, plan, report):
    """A fork must reproduce fresh passing observations for every protected check."""
    required = {key for item in plan["review"]["criteria"] for key in item["evidence"]}
    pinned = {job["id"]: collective.check_identity(job) for job in plan["jobs"]
              if job["id"] in required and job.get("candidate") and job.get("check") and job.get("tool_sha256")}
    checks = {}
    for (tree, identity), item in collective.protected_observations(project_db, run, plan, report, fresh_only=True):
        key = item["job"]
        if (identity != pinned.get(key) or key in checks or item["disposition"] != "pass"
                or tree != report["handoff"]["delivery"]["target"]):
            raise ValueError("Candidate fork check evidence conflicts with its protected tree")
        checks[key] = dict(check=identity, **item)
    if not pinned or checks.keys() != pinned.keys():
        raise ValueError("Candidate fork requires fresh protected checks for this run and tree")
    return [checks[key] for key in sorted(checks)]


def execution_receipt(db, run, plan, handoff):
    """Bind all attempts, including failed retries, without exporting native identifiers."""
    from . import diagnostics
    attempts = [dict(attempt=key, job=job, state=state) for key, job, state in db.execute(
        "SELECT id,job,state FROM attempts WHERE run=? ORDER BY rowid", (run,))]
    openings = []
    for event in journal.matching_events(db, run, kind="attempt-progress"):
        progress = diagnostics.safe_progress(event["details"])
        if progress and progress["stage"] == "session-opened":
            openings.append((event["job"], event["attempt"], event["id"], progress.get("session_ref")))
    evidence = sorted({key for criterion in handoff["criteria"] for key in criterion["evidence"]})
    checks = {key: digest(handoff["jobs"][key]) for key in evidence}
    return dict(attempts_sha256=digest(attempts), openings_sha256=digest(openings),
                reported_openings=len(openings), checks=checks, contract_sha256=digest(plan.get("work_contract")),
                charged_attempts=len(attempts) + sum(plan.get("amendment", {}).get("prior_claims", {}).values()),
                authority="no-session-resume-or-budget-refund")


def snapshot(project, db, project_db, run, row, *, approved=False, checks=None, original=None):
    plan = json.loads(row["plan"])
    evaluator = collective.evaluator(plan)
    report = review.build_handoff(project, db, project_db, run, row)
    handoff, verdict = report["handoff"], report["verdict"]
    candidate = handoff.get("delivery")
    if (not candidate or report.get("superseded_by") or handoff["issues"] or
            handoff["state"] not in ("completed", "satisfied") or
            any(item["state"] != "passed" for item in handoff["criteria"]) or
            (verdict and verdict["verdict"] != "approved")):
        raise ValueError("Candidate checkpoint requires current verified passing protected evidence")
    if approved and (not verdict or verdict["verdict"] != "approved" or verdict["handoff"] != report["handoff_id"]):
        raise ValueError("Fork export requires the exact current human-approved handoff")
    if checks is not None:
        checks.extend(fork_checks(project_db, run, plan, report))
    # Old approved plans retain their exact snapshot format on replay.
    receipt = {} if original is not None and "execution" not in original else {
        "execution": execution_receipt(db, run, plan, handoff)}
    return dict(**receipt, run=run, handoff=report["handoff_id"], evidence_revision=handoff["evidence_revision"],
                evaluator=evaluator, candidate={key: candidate[key] for key in ("id", "base", "target", "commit", "sha256", "bytes")})


def records(db, run):
    if not journal.exists_table(db, TABLE):
        return []
    result = []
    for key, seq, raw in db.execute(f"SELECT id,sequence,document FROM {TABLE} WHERE run=? ORDER BY sequence", (run,)):
        doc = json.loads(raw)
        prior = result[-1] if result else None
        expected = "capture" if not prior else "prune" if prior["state"] == "active" else "restore"
        if (not isinstance(doc, dict) or set(doc) != {"version", "run", "sequence", "action", "parent", "state", "snapshot"} or
                type(doc["version"]) is not int or type(doc["sequence"]) is not int or
                digest(doc) != key or doc["version"] != VERSION or doc["sequence"] != seq or
                seq != len(result) + 1 or doc.get("run") != run or doc.get("action") != expected or
                doc.get("parent") != (prior["id"] if prior else None) or
                doc.get("state") != ("pruned" if expected == "prune" else "active") or
                (prior is not None and doc.get("snapshot") != prior["snapshot"])):
            raise ValueError("Candidate checkpoint history changed")
        result.append(dict(id=key, **doc))
        if len(result) > MAX_VERSIONS:
            raise ValueError("Candidate checkpoint history exceeds its bound")
    return result


def history(project, run):
    with read_scope(project, run) as (db, project_db, row, _):
        saved = records(project_db, run)
        current = saved[-1] if saved else None
        valid = False
        if current:
            try:
                valid = current["snapshot"] == snapshot(project, db, project_db, run, row, original=current["snapshot"])
            except (OSError, ValueError):
                pass
        result = dict(run=run, checkpoints=saved, head=current["id"] if current else None,
                      available=bool(current and current["state"] == "active" and valid), current=valid,
                      retention="all-original-run-artifacts-retained")
        failed = row["state"] in ("failed", "blocked") and json.loads(row["plan"]).get("delivery")
    if failed:
        # Select a recovery head for inspection only. No grant to mutate a run,
        # spend another claim or replace evidence in the failed catalogue.
        try:
            preview = rollback_preview(project, run)
            recovery = preview["recovery"]
            result["fallback"] = dict(state="held" if preview["edit"].get("blocked") else "selected",
                                      reason=preview["edit"].get("blocked") or "verified-regression",
                                      checkpoint=recovery["selected"], target=preview["target"],
                                      counterexamples=recovery["counterexamples"], preview=preview["id"],
                                      authority=recovery["authority"])
        except ValueError as error:
            result["fallback"] = dict(state="held", reason=str(error))
    return result


def preview(project, run, action, *, parent=None):
    if action not in ("capture", "prune", "restore"):
        raise ValueError("Unknown candidate checkpoint action")
    if parent is not None:
        validate(HASH, parent, "checkpoint parent")
    with read_scope(project, run) as (db, project_db, row, _):
        saved = records(project_db, run)
        prior = saved[-1] if saved else None
        if parent != (prior["id"] if prior else None) or len(saved) >= MAX_VERSIONS:
            raise Conflict("Candidate checkpoint revision changed or history limit reached")
        expected = "capture" if prior is None else "prune" if prior["state"] == "active" else "restore"
        if action != expected:
            raise ValueError("Invalid candidate checkpoint transition")
        if action == "prune":
            # Removal from the catalogue is permitted even for stale evidence.
            selected = prior["snapshot"]
        else:
            selected = snapshot(project, db, project_db, run, row, original=prior and prior["snapshot"])
            if prior and selected != prior["snapshot"]:
                raise ValueError("Cannot restore stale or changed candidate evidence")
        doc = dict(version=VERSION, run=run, sequence=len(saved) + 1, action=action, parent=parent,
                   state="pruned" if action == "prune" else "active", snapshot=selected)
    return dict(id=digest(doc), **doc)


def save(project, run, action, *, parent=None, approval):
    validate(HASH, approval, "candidate checkpoint preview")
    result = preview(project, run, action, parent=parent)
    if result["id"] != approval:
        raise Conflict("Candidate checkpoint preview changed")
    doc = {key: value for key, value in result.items() if key != "id"}
    workspace = journal.location(project)
    with journal.connection(workspace, write=True) as evidence, database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        row = journal.get_run(evidence, project, workspace, run)
        previous = records(db, run)
        if action != "prune" and snapshot(project, evidence, db, run, row, original=previous[-1]["snapshot"] if previous else None) != doc["snapshot"]:
            raise Conflict("Candidate evidence changed before saving the checkpoint")
        db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, run TEXT NOT NULL, "
                   "sequence INTEGER NOT NULL, document TEXT NOT NULL, UNIQUE(run,sequence))")
        if (previous[-1]["id"] if previous else None) != parent or len(previous) + 1 != doc["sequence"]:
            raise Conflict("Candidate checkpoint revision changed")
        db.execute(f"INSERT INTO {TABLE} VALUES (?,?,?,?)", (approval, run, doc["sequence"], journal.encoded(doc)))
    # As with other derived records, every use revalidates the original artifacts.
    # A concurrent source change cannot turn this record into permission to export.
    return dict(result, saved=True, retention="all-original-run-artifacts-retained")


def active(project, db, project_db, run, row, key, *, approved=False, checks=None):
    validate(HASH, key, "checkpoint ID")
    saved = records(project_db, run)
    if not saved or saved[-1]["id"] != key or saved[-1]["state"] != "active":
        raise ValueError("Select the current active candidate checkpoint")
    current = snapshot(project, db, project_db, run, row, approved=approved, checks=checks,
                       original=saved[-1]["snapshot"])
    if current != saved[-1]["snapshot"]:
        raise ValueError("Candidate checkpoint evidence is stale")
    return current


def fork_preview(project, run, checkpoint):
    with read_scope(project, run) as (db, project_db, row, _):
        checks = []
        selected = active(project, db, project_db, run, row, checkpoint, approved=True, checks=checks)
        doc = dict(version=VERSION, kind="reviewed-git-bundle", run=run, checkpoint=checkpoint,
                   snapshot=selected, checks=checks, ref=FORK_REF, prerequisite=selected["candidate"]["base"],
                   authority="operator-export-only-no-run-or-budget-transfer")
    return dict(id=digest(doc), **doc)


def verify_fork(project, raw, candidate):
    """Reopen the exact returned bytes without access to the producing repository."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BUNDLE:
        raise ValueError("Invalid reviewed Git bundle size")
    base, commit = candidate["base"], candidate["commit"]
    with delivery.repository(project, base) as root:
        artifact = root / "reviewed.bundle"
        artifact.write_bytes(raw)
        source.git(root, "bundle", "verify", str(artifact))
        refs = source.git(root, "bundle", "unbundle", str(artifact))
        if refs != (commit + " " + FORK_REF + "\n").encode("ascii"):
            raise ValueError("Reopened candidate fork ref changed")
        if (source.git(root, "rev-list", "--parents", "-1", commit).decode("ascii").split() != [commit, base]
                or source.git(root, "rev-parse", commit + "^{tree}").decode("ascii").strip() != candidate["target"]):
            raise ValueError("Reopened candidate fork parent or tree changed")
        # Walk only the objects introduced beyond the approved base.
        source.git(root, "rev-list", "--objects", "--no-object-names", commit, "^" + base)


def fork(project, run, checkpoint, *, approval):
    validate(HASH, approval, "candidate fork preview")
    proposed = fork_preview(project, run, checkpoint)
    if proposed["id"] != approval:
        raise Conflict("Candidate fork preview changed")
    with read_scope(project, run) as (db, project_db, row, _):
        checks = []
        selected = active(project, db, project_db, run, row, checkpoint, approved=True, checks=checks)
        if selected != proposed["snapshot"] or checks != proposed["checks"]:
            raise Conflict("Candidate fork inputs changed")
        plan = json.loads(row["plan"])
        with delivery.resolve(project, db, run, plan) as (candidate, _, root):
            delivery.verify_seal(db, run, candidate)
            if any(candidate[key] != value for key, value in selected["candidate"].items()):
                raise ValueError("Candidate fork tree changed")
            # Only a temporary repository is changed. The bundle contains one
            # reviewed candidate ref and requires the original base commit.
            source.git(root, "update-ref", FORK_REF, candidate["commit"])
            artifact = root / "candidate.bundle"
            source.git(root, "bundle", "create", str(artifact), FORK_REF, "^" + candidate["base"])
            if artifact.stat().st_size > MAX_BUNDLE:
                raise ValueError("Reviewed Git bundle exceeds 16 MiB")
            with artifact.open("rb") as stream:
                raw = stream.read(MAX_BUNDLE + 1)
    verify_fork(project, raw, selected["candidate"])
    if fork_preview(project, run, checkpoint) != proposed:
        raise Conflict("Candidate fork approval changed during export")
    return raw


def _merge(project, runs, *, recheck=False):
    """Build a disposable exact tree and a bounded ordinary text edit proposal."""
    if type(recheck) is not bool or not isinstance(runs, list) or (len(runs) != 1 if recheck else not 2 <= len(runs) <= 8):
        raise ValueError("Choose one active checkpoint for exact recheck or two to eight for merge")
    for item in runs:
        if not isinstance(item, dict) or set(item) != {"run", "checkpoint"}:
            raise ValueError("Choose exact run and checkpoint IDs")
        validate(HASH, item["run"], "candidate run")
        validate(HASH, item["checkpoint"], "candidate checkpoint")
    if len({item["run"] for item in runs}) != len(runs):
        raise ValueError("Merge candidates must be distinct runs")
    workspace = journal.location(project)
    snapshots, chunks, changes, prefixes = [], [], {}, {}
    remaining = delivery.MAX_PATCH
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        base, evaluator, original_contract = None, None, None
        for item in runs:
            run = item["run"]
            row = journal.get_run(db, project, workspace, run)
            selected = active(project, db, project_db, run, row, item["checkpoint"])
            if base is None:
                base, evaluator = selected["candidate"]["base"], selected["evaluator"]
            elif base != selected["candidate"]["base"] or evaluator != selected["evaluator"]:
                raise ValueError("Merge candidates need the same base and protected evaluator")
            plan = json.loads(row["plan"])
            if recheck:
                original_contract = collective.evaluator_contract(plan)
            with delivery.resolve(project, db, run, plan) as (candidate, patch, _):
                delivery.verify_seal(db, run, candidate)
                if any(candidate[key] != value for key, value in selected["candidate"].items()):
                    raise ValueError("Merge candidate evidence changed")
                remaining -= len(patch)
                if remaining < 0:
                    raise ValueError("The merged patch exceeds 8 MiB")
                parts = []
                for job, attempt, raw, receipt, _, origin, _ in delivery.current_edits(project, db, run, plan):
                    delivery.merge_paths(dict(job, id=run[:12] + ":" + job["id"]), receipt, changes, prefixes)
                    parts.append(raw)
                if b"".join(parts) != patch:
                    raise ValueError("Merge source patch changed")
                chunks.append(patch)
            snapshots.append(dict(item, snapshot=selected))
        patch = b"".join(chunks)
        with delivery.repository(project, base) as root:
            target = delivery.apply(root, base, patch)
            delivery.paths_match(root, base, target, [item[1] for item in changes.values()])
            commit = delivery.commit_tree(root, base, target)
            # Materialize a normal edit proposal, not an unchecked patch import.
            # Larger candidates can still be compared, but this executable route
            # intentionally retains the existing per-job source/write bounds.
            replacements = sorted(path for path, (_, change) in changes.items() if change["before"] is not None)
            additions = sorted(set(changes) - set(replacements))
            proposal = None
            reason = None
            try:
                if len(changes) > edits.MAX_WRITES:
                    raise ValueError("Merged text edit exceeds the existing write-count limit")
                entries = source.tree(project, base, include_directories=bool(additions))
                files = source.manifest(project, entries, replacements) if replacements else []
                approved = edits.write_scope(entries, files, replacements, additions, base)
                parts, remaining_text = [], source.MAX_CONTEXT
                for path, (_, change) in sorted(changes.items()):
                    size = int(source.git(root, "cat-file", "-s", change["after"]))
                    remaining_text -= size
                    if remaining_text < 0:
                        raise ValueError("Merged text edit exceeds the existing content limit")
                    content = source.git(root, "cat-file", "blob", change["after"])
                    if len(content) != size:
                        raise ValueError("Merged blob size changed")
                    parts.append(dict(path=path, content=content.decode("utf-8")))
                raw = journal.encoded(dict(changes=parts)).encode("ascii")
                if len(raw) > process.OUTPUT_LIMIT:
                    raise ValueError("Merged text edit proposal exceeds the existing output limit")
                rebuilt, actual = edits.build(project, approved, raw)
                if actual != [change for _, change in sorted(changes.values(), key=lambda item: item[1]["path"])] or delivery.apply(root, base, rebuilt) != target:
                    raise ValueError("Merged text edit does not reconstruct the exact tree")
                proposal = raw
            except (ValueError, UnicodeError, OSError) as error:
                reason = str(error)
        if source.head(project) != base:
            raise ValueError("Merge base changed")
    if recheck and target != snapshots[0]["snapshot"]["candidate"]["target"]:
        raise ValueError("Recheck must reconstruct the exact parent tree")
    doc = dict(version=VERSION, kind="unverified-exact-recheck-preview" if recheck else "unverified-compatible-merge-preview", parents=snapshots, base=base,
               **({"source_evaluator": original_contract} if recheck else {}),
               evaluator=evaluator, target=target, commit=commit, paths=sorted(changes),
               patch_sha256=hashlib.sha256(patch).hexdigest(), bytes=len(patch),
               state="fresh-protected-checks-and-human-review-required", exportable=False,
               edit=dict(write_paths=replacements, new_paths=additions,
                         proposal_sha256=hashlib.sha256(proposal).hexdigest() if proposal is not None else None,
                         proposal_bytes=len(proposal) if proposal is not None else None,
                         blocked=reason))
    return dict(id=digest(doc), **doc), proposal


def _recovery_inputs(project, current, refs, decision=None):
    """Only a verified failed protected check can justify this recovery route."""
    validate(HASH, current, "failed candidate run")
    if not isinstance(refs, list) or not 1 <= len(refs) <= 7:
        raise ValueError("Choose one to seven retained alternative checkpoints")
    selected = []
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"run", "checkpoint"}:
            raise ValueError("Choose exact retained checkpoint references")
        validate(HASH, ref["run"], "retained candidate run")
        if ref["run"] == current or ref["run"] in selected:
            raise ValueError("Recovery alternatives must be distinct from the failed candidate")
        selected.append(ref["run"])
        with read_scope(project, ref["run"]) as (db, project_db, row, _):
            active(project, db, project_db, ref["run"], row, ref["checkpoint"])
    comparison = collective.compare(project, [current, *selected], include_checks=True)
    failed = comparison["candidates"][0]
    if not failed["candidate"] or failed["eligible"] or failed["superseded"]:
        raise ValueError("Recovery requires an unsuccessful current candidate")
    tree = failed["candidate"]["target"]
    counterexamples = [item for slot in comparison["verified_checks"] if slot["tree"] == tree
                       for item in slot["observations"] if item["run"] == current and item["disposition"] == "fail"]
    if not counterexamples or any(item["tree"] == tree for item in comparison.get("protected_conflicts", [])):
        raise ValueError("Recovery requires a fresh, undisputed failed protected check")
    eligible = comparison["eligible_runs"]
    if decision is not None:
        from . import selection
        saved = selection.load(project, current, decision)
        if (not saved["current"] or saved["runs"] != [current, *selected] or
                saved["comparison"]["evaluator"] != comparison["evaluator"] or
                saved["comparison"]["candidates"] != comparison["candidates"]):
            raise ValueError("Recovery requires a current decision on this ordered candidate pool")
        recommended = saved["outcome"]["selected_tree"]
        eligible = [item["run"] for item in comparison["candidates"] if item["run"] in eligible
                    and item["run"] in saved["outcome"]["selected_runs"] and item["candidate"]["target"] == recommended]
        if not recommended or not eligible:
            raise ValueError("Recovery decision abstained or has no eligible retained tree")
    elif comparison["recommendation"] != "one-eligible-tree":
        raise ValueError("Recovery abstains without a unique eligible retained tree")
    chosen = next(ref for ref in refs if ref["run"] in eligible)
    target = next(item["candidate"]["target"] for item in comparison["candidates"] if item["run"] == chosen["run"])
    if target == tree:
        raise ValueError("Recovery cannot select the unsuccessful tree")
    return dict(current=current, checkpoints=refs, comparison=digest(comparison),
                failed_handoff=failed["handoff"], failed_tree=tree, counterexamples=counterexamples,
                **({"decision": decision} if decision is not None else {}),
                selected=chosen, authority="new-plan-and-fresh-protected-checks-required")


def _requested_merge(project, runs, *, recheck=False, rollback_from=None, recovery_decision=None):
    if rollback_from is None:
        if recovery_decision is not None:
            raise ValueError("A recovery decision requires a failed candidate")
        return _merge(project, runs, recheck=recheck)
    if recheck is not True:
        raise ValueError("Retained candidate recovery requires exact recheck")
    recovery = _recovery_inputs(project, rollback_from, runs, recovery_decision)
    preview, proposal = _merge(project, [recovery["selected"]], recheck=True)
    if _recovery_inputs(project, rollback_from, runs, recovery_decision) != recovery:
        raise ValueError("Retained recovery evidence changed during reconstruction")
    doc = {key: value for key, value in preview.items() if key != "id"}
    doc["recovery"] = recovery
    return dict(id=digest(doc), **doc), proposal


def rollback_preview(project, run):
    """Select the complete active pool for the same goal, base and protected evaluator."""
    refs = []
    with read_scope(project, run) as (db, project_db, row, workspace):
        plan = json.loads(row["plan"])
        identity = collective.evaluator(plan)
        if not journal.exists_table(project_db, TABLE):
            raise ValueError("No retained candidates")
        candidates = project_db.execute(f"SELECT DISTINCT run FROM {TABLE} WHERE run<>? ORDER BY run LIMIT 257",
                                        (run,)).fetchall()
        if len(candidates) > 256:
            raise ValueError("Choose an explicit recovery pool for large catalogues")
        for (origin,) in candidates:
            latest = records(project_db, origin)[-1]
            if latest["state"] != "active" or latest["snapshot"]["evaluator"] != identity:
                continue
            original = json.loads(journal.get_run(db, project, workspace, origin)["plan"])
            if collective.evaluator(original) != identity:
                raise ValueError("Retained evaluator changed")
            refs.append(dict(run=origin, checkpoint=latest["id"]))
    # Never silently drop stale or conflicting candidates. Freeze the exact pool
    # for the normal fresh-plan admission and replay path.
    return merge_preview(project, refs, recheck=True, rollback_from=run)


def merge_preview(project, runs, *, recheck=False, rollback_from=None, recovery_decision=None):
    return _requested_merge(project, runs, recheck=recheck, rollback_from=rollback_from,
                            recovery_decision=recovery_decision)[0]


def freeze(project, requested):
    if not isinstance(requested, dict) or not {"checkpoints", "approval"} <= set(requested) or set(requested) - {"checkpoints", "approval", "recheck", "rollback_from", "recovery_decision"}:
        raise ValueError("A merge edit requires exact checkpoint references and the merge preview digest")
    validate(HASH, requested["approval"], "merge preview digest")
    preview = merge_preview(project, requested["checkpoints"], recheck=requested.get("recheck", False),
                            rollback_from=requested.get("rollback_from"),
                            recovery_decision=requested.get("recovery_decision"))
    if preview["id"] != requested["approval"] or preview["edit"]["blocked"] is not None:
        raise ValueError("Merge preview changed or cannot fit the approved text edit limits")
    return preview


def reconstruct(project, frozen):
    refs = [{k: item[k] for k in ("run", "checkpoint")} for item in frozen["parents"]]
    recovery = frozen.get("recovery")
    return _requested_merge(project, recovery["checkpoints"] if recovery else refs,
                            recheck=frozen["kind"] == "unverified-exact-recheck-preview",
                            rollback_from=recovery["current"] if recovery else None,
                            recovery_decision=recovery.get("decision") if recovery else None)


def require_plan(plan):
    merged = [job for job in plan["jobs"] if "merge" in job]
    if not merged:
        return
    if (len(merged) != 1 or plan.get("amendment") or plan.get("delegation") or plan["satisfaction"] or
            any(job["kind"] != "tool" or not job.get("candidate") for job in plan["jobs"] if job is not merged[0])):
        raise ValueError("A merge delivery needs only one deterministic edit and fresh protected candidate checks")
    job = merged[0]
    preview = job["merge"]
    if (not isinstance(preview, dict) or digest({k: v for k, v in preview.items() if k != "id"}) != preview.get("id") or
            preview.get("version") != VERSION or preview.get("kind") not in ("unverified-compatible-merge-preview", "unverified-exact-recheck-preview") or
            preview.get("exportable") is not False or preview.get("base") != plan["commit"] or
            job["kind"] != "edit" or job["needs"] or
            job.get("guidance") or job.get("native_profile") or job.get("mcp") or
            preview["edit"]["blocked"] is not None or job["write_paths"] != preview["edit"]["write_paths"] or
            job.get("new_paths", []) != preview["edit"]["new_paths"] or job["paths"] != job["write_paths"]):
        raise ValueError("Merge delivery must retain its exact edit scope and protected evaluator")
    current = collective.evaluator_contract(plan)
    if preview["kind"] == "unverified-exact-recheck-preview":
        original = preview.get("source_evaluator")
        if (not isinstance(original, dict) or digest(original) != preview["evaluator"] or
                len(preview["parents"]) != 1 or preview["target"] != preview["parents"][0]["snapshot"]["candidate"]["target"] or
                current["base"] != original["base"] or current["goal"] != original["goal"] or
                any(criterion not in current["criteria"] for criterion in original["criteria"])):
            raise ValueError("Exact recheck must retain all original protected criteria and may add fresh distinguishing checks")
    elif preview.get("evaluator") != digest(current):
        raise ValueError("Merge delivery must retain its original protected evaluator")
    if "recovery" in preview:
        recovery = preview["recovery"]
        if (preview["kind"] != "unverified-exact-recheck-preview" or not isinstance(recovery, dict) or
                recovery.get("selected") != {k: preview["parents"][0][k] for k in ("run", "checkpoint")} or
                not isinstance(recovery.get("checkpoints"), list) or recovery["selected"] not in recovery["checkpoints"] or
                recovery.get("current") in [item.get("run") for item in recovery["checkpoints"] if isinstance(item, dict)] or
                recovery.get("failed_tree") == preview["target"] or not recovery.get("counterexamples")):
            raise ValueError("Retained recovery must retain its exact counterexample and selected checkpoint")
        if "decision" in recovery:
            validate(HASH, recovery["decision"], "retained candidate decision")
        validate(HASH, recovery.get("current"), "failed candidate run")
        validate(HASH, recovery.get("comparison"), "retained comparison digest")
    validate(HASH, preview["edit"]["proposal_sha256"], "merge proposal digest")
    if not 0 < preview["edit"]["proposal_bytes"] <= process.OUTPUT_LIMIT:
        raise ValueError("Merge proposal exceeded its bound")


def require_current(project, plan):
    require_plan(plan)
    for job in plan["jobs"]:
        if "merge" in job:
            if reconstruct(project, job["merge"])[0] != job["merge"]:
                raise ValueError("Merge parent evidence or exact preview changed")


def materialize(project, plan, job, run, attempt, root):
    require_plan(plan)
    frozen = job["merge"]
    preview, proposal = reconstruct(project, frozen)
    if preview != frozen or proposal is None:
        raise ValueError("Merge parent evidence or exact preview changed")
    approved = edits.scope(project, plan["commit"], job)
    with (root / edits.PROPOSAL).open("xb") as stream:
        stream.write(proposal)
    receipt = edits.materialize(project, root, plan, run, job, attempt, approved)
    with delivery.repository(project, plan["commit"]) as candidate:
        patch = edits._read(root / edits.PATCH)
        scope = delivery.edit_scope(candidate, plan, run, job, attempt, patch, receipt)
        if delivery.apply(candidate, plan["commit"], patch) != frozen["target"]:
            raise ValueError("Merge candidate tree changed")
    return dict(patch=receipt, scope=scope, merge=proof(plan, job, receipt))


def proof(plan, job, receipt):
    require_plan(plan)
    preview = job["merge"]
    if (receipt["proposal_sha256"] != preview["edit"]["proposal_sha256"] or
            receipt["proposal_bytes"] != preview["edit"]["proposal_bytes"]):
        raise ValueError("Deterministic merge proposal changed")
    return dict(preview=preview["id"], target=preview["target"], patch=receipt["id"],
                parents=[item["checkpoint"] for item in preview["parents"]], authority="local-reconstruction-no-native-dispatch")
