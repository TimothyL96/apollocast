"""Exact reviewed interactive operations over an owned native ACP session."""

import json
import sqlite3
import stat
import tempfile
from pathlib import Path

from tool_catalog.checks import HASH, KEY, digest, validate

from . import acp, context, integration, journal
from .structured_reports import strict_object


# A release is entered only after its resume, steering and permissions have
# been exercised on the managed route. Advertisement is not qualification.
REVIEWED = {}
PRIVATE = "owned-native-session.json"
SUPPORTED = ("start", "prompt", "events", "interrupt", "steer", "resume")


def operations(harness, version):
    return REVIEWED.get((harness, version), ())


def freeze(job, selection, harness, profile):
    if (not isinstance(selection, dict) or set(selection) - {"steer", "resume"} or job["kind"] != "harness" or job["needs"] or
            any(field in job for field in ("mcp", "acceptance", "native_skill", "navigation", "managed_reply", "direct"))):
        raise ValueError("Interactive ACP requires an ordinary restricted report and exact session controls")
    allowed = operations(harness, profile.get("version") if profile else None)
    needed = {"start", "prompt", "events", "interrupt"} | set(selection)
    if not profile or not needed <= set(allowed):
        raise ValueError("The installed agent has no reviewed profile for the requested interactive operations")
    result = dict(profile=digest(profile), operations=sorted(needed))
    if "steer" in selection:
        text = selection["steer"]
        if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > 8192:
            raise ValueError("Approve a nonempty native steering message of at most 8 KiB")
        result["steer"] = dict(id="steer-" + digest(text)[:32], text=text)
    if "resume" in selection:
        origin = selection["resume"]
        if not isinstance(origin, dict) or set(origin) != {"run", "attempt", "receipt"}:
            raise ValueError("Native resume requires the exact prior run, attempt, and session receipt")
        for field, pattern in (("run", HASH), ("attempt", KEY), ("receipt", HASH)):
            validate(pattern, origin[field], "native session " + field)
        result["resume"] = origin
    return result


def require_current(job, seat):
    pin = job.get("native_session")
    if pin is None:
        return
    harness = seat["effective"].get("harness")
    profile = integration.native_profile(harness)
    if (not profile or pin["profile"] != digest(profile) or
            not set(pin["operations"]) <= set(operations(harness, profile.get("version")))):
        raise ValueError("The native session operation or installed agent changed. Preview and approve again.")


def _scope(plan, job, seat):
    from . import task_context, task_continuity, task_inbox

    return digest([plan["project"], plan["assignment"]["id"], plan["assignment"]["revision"], plan.get("task"),
                   seat["id"], seat["effective"], plan["commit"], job["files"], job.get("context"), job.get("guidance"),
                   job.get("needs"), job["native_session"]["profile"], task_context.recipient(plan, job),
                   task_inbox.owner_input(plan, job), task_continuity.render(plan, job)])


def _directory_pin(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or path != path.resolve(strict=True) or path.name != "harness":
        raise ValueError("The native session directory changed")
    return digest([str(path), info.st_dev, info.st_ino])


def _retained(project, workspace, plan, job, seat):
    from . import scheduler

    origin = job["native_session"]["resume"]
    with journal.connection(workspace) as db:
        if (journal.exists_table(db, "native_resume_use") and
                db.execute("SELECT 1 FROM native_resume_use WHERE receipt=?", (origin["receipt"],)).fetchone()):
            raise ValueError("This native session receipt has already authorized a resume")
        row = journal.get_run(db, project, workspace, origin["run"])
        previous = db.execute("SELECT job,state,result FROM attempts WHERE id=? AND run=?",
                              (origin["attempt"], origin["run"])).fetchone()
        if previous is None or previous["state"] != "passed" or row["state"] != "completed":
            raise ValueError("Only a verified completed native session can be resumed")
        result = json.loads(previous["result"])
        if result.get("native_session") != origin["receipt"]:
            raise ValueError("The retained native session receipt changed")
    path = scheduler.attempt_path(project, origin["run"], origin["attempt"]) / PRIVATE
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096:
        raise ValueError("The native session identity is unavailable")
    with path.open("rb") as handle:
        record = strict_object(handle.read(4097), max_bytes=4096)
    cwd = Path(record.get("cwd", ""))
    if (digest(record) != origin["receipt"] or record.get("scope") != _scope(plan, job, seat) or
            not isinstance(record.get("session"), str) or not cwd.is_absolute() or
            not cwd.parent.name.startswith("apollo-owned-session-") or cwd.parent.parent != context.scratch_parent(project) or
            record.get("directory") != _directory_pin(cwd) or any(cwd.iterdir())):
        raise ValueError("The native session scope, identity or working directory changed")
    return cwd, record["session"]


def working_directory(project, workspace, plan, job, seat):
    require_current(job, seat)
    if "resume" in job["native_session"]:
        return _retained(project, workspace, plan, job, seat)
    parent = context.scratch_parent(project)
    outer = Path(tempfile.mkdtemp(prefix="apollo-owned-session-", dir=parent)).resolve()
    cwd = outer / "harness"
    cwd.mkdir(mode=0o700)
    return cwd, None


def require_resume(project, workspace, plan, job, seat):
    if job.get("native_session", {}).get("resume"):
        _retained(project, workspace, plan, job, seat)


class Interaction:
    def __init__(self, project, workspace, run, plan, job, attempt, seat, cwd, session, root, guard):
        self.project, self.workspace, self.run, self.plan = project, workspace, run, plan
        self.job, self.attempt, self.seat, self.cwd, self.session = job, attempt, seat, cwd, session
        self.root, self.guard = root, guard
        self.pin = job["native_session"]
        self.operations = self.pin["operations"]
        self.sent = False
        self.delivered = False
        self.receipt = None

    def require(self, action):
        try:
            require_current(self.job, self.seat)
        except ValueError as error:
            raise acp.ProtocolError(str(error)) from None
        if self.guard():
            raise acp.ProtocolError("The native session approval or task owner changed")
        if action == "resume":
            reference = self.pin["resume"]["receipt"]
            with journal.transaction(self.workspace) as db:
                schema = journal.execution_schema(db)
                db.execute(f"CREATE TABLE IF NOT EXISTS {schema}.native_resume_use (receipt TEXT PRIMARY KEY, attempt TEXT NOT NULL)")
                try:
                    db.execute("INSERT INTO native_resume_use VALUES (?,?)", (reference, self.attempt))
                except sqlite3.IntegrityError:
                    raise acp.ProtocolError("This native session receipt has already authorized a resume") from None
                if self.guard(db):
                    raise acp.ProtocolError("The native session approval or task owner changed")
                journal.event(db, self.run, "native-resume-requested", job=self.job["id"], attempt=self.attempt,
                              receipt=reference)
        elif action == "steer":
            with journal.transaction(self.workspace) as db:
                if self.guard(db):
                    raise acp.ProtocolError("The native session approval or task owner changed")
                journal.event(db, self.run, "native-steer-requested", job=self.job["id"], attempt=self.attempt,
                              input=self.pin["steer"]["id"], proof=digest(self.pin["steer"]["text"]))

    def next_steer(self):
        if self.sent or "steer" not in self.pin:
            return None
        self.sent = True
        return self.pin["steer"]

    def acknowledge(self, message, outcome):
        self.require("acknowledgement")
        if self.pin.get("steer", {}).get("id") != message or outcome != "injected":
            raise acp.ProtocolError("Native steering was not delivered. The input remains pending for a fresh approval")
        with journal.transaction(self.workspace) as db:
            if self.guard(db):
                raise acp.ProtocolError("The native steering acknowledgement arrived after its task or approval changed")
            journal.event(db, self.run, "native-steer-acknowledged", job=self.job["id"], attempt=self.attempt,
                          input=message, proof=digest(self.pin["steer"]["text"]))
        self.delivered = True

    def complete(self, session):
        self.require("completion")
        if "steer" in self.pin and not self.delivered:
            raise acp.ProtocolError("The approved steering message has no native delivery acknowledgement")
        if not session or any(self.cwd.iterdir()):
            raise acp.ProtocolError("The native session no longer meets its restricted directory contract")
        record = dict(session=session, cwd=str(self.cwd), directory=_directory_pin(self.cwd),
                      scope=_scope(self.plan, self.job, self.seat))
        with (self.root / PRIVATE).open("x", encoding="utf-8") as handle:
            handle.write(journal.encoded(record))
        self.receipt = digest(record)
