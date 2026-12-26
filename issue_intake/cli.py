"""Preview and apply an upstream snapshot in the existing assignment database."""

import json
import uuid
from pathlib import Path

from team_builder.model import display_names, string, ticket_fields
from team_builder.store import Conflict, Missing, database, get_ticket, starting_team
from tool_catalog.checks import HASH, digest, validate

from . import sources


def configure(parser, _command):
    parser.add_argument("--source", choices=sources.PARSERS, help="upstream issue provider for an import")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--file", type=Path, help="local single-issue JSON export")
    inputs.add_argument("--repository", metavar="OWNER/REPO", help="public GitHub repository")
    inputs.add_argument("--assignment", metavar="ID", help="show the saved source for a local assignment")
    parser.add_argument("--issue", metavar="NUMBER", help="issue number for --repository")
    parser.add_argument("--profile", help="named profile for a new assignment; otherwise use the project starting team")
    parser.add_argument("--apply", metavar="PREVIEW_DIGEST", help="apply this exact preview to local assignments")


def has_sources(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='assignment_sources'").fetchone()


def source_record(db, identity):
    if has_sources(db):
        return db.execute("SELECT assignment, document, obtained_via, approval FROM assignment_sources "
                          "WHERE provider=? AND authority=? AND issue_id=?", identity).fetchone()
    return None


def assignment_preview(ticket, *, include_team=False):
    result = dict(id=ticket.get("id"), revision=ticket.get("revision"), title=ticket["title"],
                  has_acceptance_criteria=bool(ticket["criteria"]))
    if include_team:
        result["seats"] = len(ticket["team"]["nodes"])
    return result


def saved_source(project, assignment):
    assignment = string(assignment, "assignment ID", required=True, limit=64)
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        row = None
        if has_sources(db):
            row = db.execute("SELECT document, obtained_via FROM assignment_sources WHERE assignment=?",
                             (assignment,)).fetchone()
        if row is None:
            raise Missing("No imported issue is linked to this assignment")
        source = json.loads(row[0])
        current = get_ticket(db, assignment)
        return dict(assignment=assignment_preview(current), source=source, obtained_via=row[1],
                    source_sha256=digest(source))


def plan(db, project, source, mode, row, profile_name=None):
    current, previous, draft = None, None, None
    same = False
    if row:
        current = get_ticket(db, row[0])
        saved = json.loads(row[1])
        previous = dict(sha256=digest(saved), title=saved["title"], updated_at=saved["updated_at"],
                        obtained_via=row[2])
        same = source == saved
        if not same and source["updated_at"] <= previous["updated_at"]:
            raise Conflict("The source export is older than, or disagrees with, the saved source at its update time")
        action = "unchanged" if same else "refresh-source"
    else:
        title = " ".join(source["title"].split())[:180].rstrip()
        draft = ticket_fields(dict(title=title, criteria="", team=starting_team(db, profile_name)))
        action = "create"
    preview = dict(action=action, source=source, obtained_via=mode, previous_source=previous,
                   assignment=assignment_preview(current if row else draft, include_team=True))
    preview["preview_digest"] = digest(dict(schema=1, project=str(project), proposal=preview,
                                           initial_draft=draft))
    return preview, draft


def create_assignment(db, draft):
    key = "t-" + uuid.uuid4().hex[:12]
    display_names(draft["team"], key)
    db.execute("INSERT INTO tickets (id, revision, draft) VALUES (?, 1, ?)", (key, json.dumps(draft)))
    return get_ticket(db, key)


def check_approval(preview, row, approve):
    replay = (preview["action"] == "unchanged" and row[3] == approve and
              row[2] == preview["obtained_via"])
    if not replay and approve != preview["preview_digest"]:
        raise Conflict("The issue or local assignment changed since the preview. Preview it again before applying.")


def intake(project, source, mode, *, approve=None, profile_name=None):
    identity = (source["provider"], source["authority"], source["id"])
    if approve is not None:
        validate(HASH, approve, "preview digest")
    # A stale preview or an exact replay should not initialize or change the database.
    with database(project, read_only=True) as db:
        db.execute("BEGIN")
        row = source_record(db, identity)
        preview, _ = plan(db, project, source, mode, row, profile_name)
        if approve is None:
            return dict(preview, mode="preview")
        check_approval(preview, row, approve)
        if preview["action"] == "unchanged":
            return dict(preview, mode="apply", preview_digest=approve)
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        row = source_record(db, identity)
        preview, draft = plan(db, project, source, mode, row, profile_name)
        check_approval(preview, row, approve)
        action = preview["action"]
        if action == "create":
            db.execute("CREATE TABLE IF NOT EXISTS assignment_sources (provider TEXT NOT NULL, "
                       "authority TEXT NOT NULL, issue_id TEXT NOT NULL, assignment TEXT UNIQUE NOT NULL "
                       "REFERENCES tickets(id), document TEXT NOT NULL, obtained_via TEXT NOT NULL, "
                       "approval TEXT NOT NULL, PRIMARY KEY (provider, authority, issue_id))")
            current = create_assignment(db, draft)
            db.execute("INSERT INTO assignment_sources VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (*identity, current["id"], json.dumps(source), mode, approve))
            preview["assignment"] = assignment_preview(current, include_team=True)
        elif action == "refresh-source":
            db.execute("UPDATE assignment_sources SET document=?, obtained_via=?, approval=? "
                       "WHERE provider=? AND authority=? AND issue_id=?",
                       (json.dumps(source), mode, approve, *identity))
        return dict(preview, mode="apply", preview_digest=approve)


def execute(args, project):
    if args.assignment is not None:
        if any(value is not None for value in (args.source, args.issue, args.apply, args.profile)):
            raise ValueError("Use --assignment on its own to read saved issue metadata")
        print(json.dumps(saved_source(project, args.assignment), indent=2))
        return
    if args.source is None:
        raise ValueError("Select --source github, jira or linear when previewing or importing an issue")
    if args.apply is not None:
        validate(HASH, args.apply, "preview digest")
    if args.file is not None:
        if args.issue is not None:
            raise ValueError("Use --issue only with --repository")
        source = sources.PARSERS[args.source](sources.read_file(args.file))
        mode = "export-file"
    else:
        if args.source != "github" or args.issue is None:
            raise ValueError("Public issue reads require --source github, --repository OWNER/REPO and --issue NUMBER")
        source = sources.public_github(args.repository, args.issue)
        mode = "github-public-api"
    print(json.dumps(intake(project, source, mode, approve=args.apply, profile_name=args.profile), indent=2))
