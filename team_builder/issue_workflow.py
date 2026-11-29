"""Authenticated browser access to the same normalized issue intake as the CLI."""

from issue_intake import cli, github, sources
from run_engine.planner import known_fields
from tool_catalog.checks import HASH, validate


ACTIONS = {"preview", "apply", "saved"}
MAX_REQUEST = 6 * github.MAX_DOCUMENT + 4096  # The JSON string can escape source bytes.


def perform(project, action, args):
    if action == "saved":
        known_fields(args, ("assignment",), (), "saved issue request")
        return cli.saved_source(project, args["assignment"])

    required = ("digest",) if action == "apply" else ()
    known_fields(args, required, ("provider", "document", "repository", "issue"), "issue intake request")
    approval = args.get("digest")
    if action == "apply":
        validate(HASH, approval, "preview digest")

    inputs = args.keys() - set(required)
    if inputs == {"provider", "document"}:
        provider, document = args["provider"], args["document"]
        if not isinstance(provider, str) or provider not in sources.PARSERS:
            raise ValueError("Choose GitHub, Jira or Linear for the issue export")
        if not isinstance(document, str):
            raise ValueError("Supply one issue export as JSON text")
        source = sources.PARSERS[provider](sources.document(document.encode("utf-8")))
        mode = "export-file"
    elif inputs == {"repository", "issue"}:
        repository, number = args["repository"], args["issue"]
        if not isinstance(repository, str) or not isinstance(number, str):
            raise ValueError("Use a GitHub repository in OWNER/REPO form and a positive issue number")
        source = sources.public_github(repository, number)
        mode = "github-public-api"
    else:
        raise ValueError("Choose one issue export or a public GitHub repository and issue number")
    return cli.intake(project, source, mode, approve=approval)
