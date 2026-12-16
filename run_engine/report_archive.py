"""Operator retirement of exact, settled ordinary reports in the attempt store."""

import json
import stat

from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate

from . import journal, memory, repository_map

TABLE = "retired_report_artifacts"


def exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def retired(db, run):
    if not exists(db, TABLE):
        return set()
    return {row[0] for row in db.execute(f"SELECT attempt FROM {TABLE} WHERE run=?", (run,))}


def require_retained(project, run, attempt):
    with database(project, read_only=True) as db:
        if attempt in retired(db, run):
            raise ValueError("This report was retired by the operator")


def affected(db, run):
    # Bind the impact of retirement, including views saved between preview and confirmation.
    result = {}
    for label, table in (("derived_views", memory.TABLE), ("checkpoint_records", memory.PRESERVATION)):
        ids = []
        if exists(db, table):
            ids = [row[0] for row in db.execute(f"SELECT id FROM {table} WHERE run=? ORDER BY id", (run,))]
        result[label] = dict(count=len(ids), sha256=digest(ids))
    return result


def invalidate(db, run):
    if exists(db, memory.TABLE):
        db.execute(f"DELETE FROM {memory.TABLE} WHERE run=?", (run,))
    if exists(db, memory.PRESERVATION):
        records = db.execute(f"SELECT job,attempt,id FROM {memory.PRESERVATION} WHERE run=?", (run,)).fetchall()
        for job, attempt, key in records:
            marker = memory._retired(run, job, attempt, key)
            db.execute(f"UPDATE {memory.PRESERVATION} SET document=? WHERE run=? AND job=? AND attempt=?",
                       (json.dumps(marker), run, job, attempt))


def retire(project, run, job, *, approval=None):
    """Commit refusal before unlinking. Retrying the same approval can finish cleanup."""
    from . import foundation, review, scheduler

    validate(KEY, job, "report job")
    if approval is not None:
        validate(HASH, approval, "report retirement approval")
    workspace = journal.location(project)
    with journal.connection(workspace, write=approval is not None) as db:
        if approval is None:
            db.execute("BEGIN")
        row = journal.get_run(db, project, workspace, run)
        plan = json.loads(row["plan"])
        owner = next((item for item in plan["jobs"] if item["id"] == job), None)
        if (not owner or owner["kind"] != "harness" or "acceptance" in owner or "mcp" in owner or
                "delegation" in plan or any(item["kind"] == "edit" for item in plan["jobs"])):
            raise ValueError("Choose an ordinary report outside delivery and delegation")
        if (not review.closed_for_review(db, run, row) or journal.superseded_by(db, run)
                or review.recorded_verdict(db, run)):
            raise ValueError("Retirement requires a settled run without a successor or review decision")
        attempt, _, provenance = journal.job_attempt(db, run, plan, owner)
        if not attempt or provenance or attempt["run"] != run or attempt["state"] != "passed":
            raise ValueError("Choose a locally produced passing report")
        key = attempt["id"]
        output = json.loads(attempt["result"])
        event = foundation.verify_origin(db, run, owner, dict(output, attempt=key))
        report = output["candidate"]
        proposal = dict(version=1, run=run, job=job, attempt=key, event=event, revision=journal.revision(db, run),
                        sha256=report["sha256"], bytes=report["bytes"],
                        impact="delete-report-invalidate-run-views-and-checkpoints-review-may-fail")
        with database(project, read_only=approval is None) as store:
            store.execute("BEGIN" if approval is None else "BEGIN IMMEDIATE")
            marked = key in retired(store, run)
            if marked:
                saved = store.execute(f"SELECT approval,document FROM {TABLE} WHERE run=? AND attempt=?", (run, key)).fetchone()
                original = json.loads(saved[1])
                if (digest(original) != saved[0] or not isinstance(original, dict) or
                        original != dict(proposal, affected=original.get("affected"))):
                    raise ValueError("Retired report identity changed")
                proposal = original
            else:
                review.candidate_report_bytes(project, run, key, report)
                proposal["affected"] = affected(store, run)
            identity = digest(proposal)
            if approval is not None and approval != identity:
                raise ValueError("Report retirement preview changed")
            if approval is None:
                return dict(id=identity, **proposal, retired=marked)
            if not marked:
                store.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (run TEXT, attempt TEXT, approval TEXT NOT NULL, "
                              "document TEXT NOT NULL, PRIMARY KEY(run,attempt))")
                store.execute(f"INSERT INTO {TABLE} VALUES (?,?,?,?)", (run, key, identity, journal.encoded(proposal)))
                invalidate(store, run)
        for item in plan["jobs"]:
            repository_map.invalidate(run, item["id"])
        # Move into a private directory before checking the exact bytes again.
        # The journal writer serializes cleanup retries after a lock or crash.
        path = scheduler.attempt_path(project, run, key) / "candidate.txt"
        staging = path.parent / ("retiring-" + identity)
        try:
            staging.mkdir(mode=0o700)
        except FileExistsError:
            info = staging.lstat()
            if (not stat.S_ISDIR(info.st_mode) or
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Unexpected retirement directory")
        isolated = staging / "candidate.txt"
        try:
            isolated.lstat()
        except FileNotFoundError:
            try:
                path.lstat()
            except FileNotFoundError:
                staging.rmdir()
                return dict(id=identity, **proposal, retired=True, removed=True)
            review._verified_report_bytes(project, run, key, report)
            path.rename(isolated)
        review._read_exact_report(isolated, report["bytes"], report["sha256"])
        isolated.unlink()
        staging.rmdir()
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            raise ValueError("A replacement appeared during retirement")
        return dict(id=identity, **proposal, retired=True, removed=True)
