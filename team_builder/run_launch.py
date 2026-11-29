"""Start a local worker for a revision-checked run intent."""

import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

from run_engine import journal, scheduler


WORKER = Path(__file__).with_name("_run_worker.py").resolve()
PROCESSES = {}
LOCK = threading.Lock()
START_FAILURE = "The local scheduler could not start this run. Check the project and workspace setup."
INPUT_FAILURES = {
    "The project HEAD changed. Preview and approve a new plan.",
    "The assignment changed. Preview and approve a new plan.",
    "The interrupted run requires reconciliation before dispatch",
}


def record_failure(project, run, expected, reason):
    workspace = journal.location(project)
    with journal.connection(workspace, write=True) as db:
        row = journal.get_run(db, project, workspace, run)
        if (row["owner"] is None and not journal.superseded_by(db, run) and journal.revision(db, run) == expected
                and journal.dispatch_intent(db, run, row["state"], expected)):
            journal.fail_dispatch(db, run, expected, reason)


def note_failure(project, run, expected, reason):
    try:
        record_failure(project, run, expected, reason)
    except (OSError, ValueError, sqlite3.Error):
        # The journal may be unavailable. A pending intent can be retried once it is readable.
        pass


def wait(key, child):
    if child.wait():
        note_failure(*key, START_FAILURE)
    with LOCK:
        if PROCESSES.get(key) is child:
            PROCESSES.pop(key)


def launch(project, run, expected):
    key = (project, run, expected)
    with LOCK:
        child = PROCESSES.get(key)
        if child is not None and child.poll() is None:
            return
        options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
                   if os.name == "nt" else {"start_new_session": True})
        try:
            child = subprocess.Popen([sys.executable, "-I", "-B", str(WORKER), str(project), run, expected],
                                     cwd=project, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, **options)
        except OSError:
            child = None
        if child is not None:
            PROCESSES[key] = child
    if child is None:
        note_failure(project, run, expected, START_FAILURE)
    else:
        threading.Thread(target=wait, args=(key, child), daemon=True).start()


def work(project, run, expected):
    try:
        scheduler.execute(project, run, expected=expected)
    except Exception as error:
        # The scheduler owns failures after admission. Only annotate a still-current prelaunch intent.
        message = str(error)
        reason = message if message in INPUT_FAILURES else START_FAILURE
        note_failure(project, run, expected, reason)
        return 1
    return 0
