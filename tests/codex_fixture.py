"""Local CLI help and metadata fixtures for a restricted Codex installation."""

import os
import json
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from run_engine import adapters, integration


EXEC_HELP = """Run Codex non-interactively

Usage: codex exec [OPTIONS] [PROMPT] [COMMAND]

Options:
      --json                         Print JSONL events
  -o, --output-last-message <FILE>   Write the last message to a file
      --ephemeral                    Skip session persistence
      --skip-git-repo-check          Permit a non-Git directory
      --ignore-user-config           Ignore the user configuration
      --ignore-rules                 Ignore configured execution rules
      --strict-config                Validate the configuration
"""


def help_result():
    return subprocess.CompletedProcess([], 0, EXEC_HELP, "")


def _variant(tag, **properties):
    return dict(properties={"type": {"enum": [tag]}, **properties})


def schemas():
    return {
        "ThreadStartResponse": dict(definitions={
            "AskForApproval": {"oneOf": [{"enum": ["never"]}]},
            "SandboxPolicy": {"oneOf": [_variant("readOnly", networkAccess={"type": "boolean", "default": False})]},
        }),
        "ConfigReadResponse": dict(properties={
            "origins": {"type": "object"}, "layers": {"items": {"$ref": "#/definitions/ConfigLayer"}},
        }),
        "ItemCompletedNotification": dict(definitions={"ThreadItem": {"oneOf": [
            _variant("agentMessage", text={"type": "string"}), _variant("commandExecution"), _variant("fileChange"),
            _variant("mcpToolCall", server={"type": "string"}, tool={"type": "string"},
                     arguments={}, result={}, status={}),
        ]}}),
        "TurnCompletedNotification": dict(definitions={"TurnStatus": {
            "enum": ["completed", "interrupted", "failed", "inProgress"],
        }}),
    }


def schema_result(argv, documents=None):
    root = Path(argv[-1]) / "v2"
    root.mkdir(parents=True)
    for title, document in (schemas() if documents is None else documents).items():
        (root / f"{title}.json").write_text(json.dumps(dict(title=title, **document)), encoding="utf-8")
    return subprocess.CompletedProcess(argv, 0, "", "")


def script_help(script):
    """Insert a metadata branch before a fixture's actual job code."""
    before, after = script.split("if sys.argv[1:] == ['--version']:", maxsplit=1)
    return (before + "if sys.argv[-1:] == ['--help']:\n print(" + repr(EXEC_HELP) + ")\n"
            + "elif 'generate-json-schema' in sys.argv:\n import json\n from pathlib import Path\n"
            + " folder = Path(sys.argv[-1]) / 'v2'\n folder.mkdir(parents=True)\n"
            + " for name, value in " + repr(schemas()) + ".items():\n"
            + "  (folder / (name + '.json')).write_text(json.dumps(dict(title=name, **value)))\n"
            + "elif sys.argv[1:] == ['--version']:" + after)


def observed_profile(executable):
    """Synthetic observation for tests covering unrelated scheduler behavior."""
    revision = integration.executable_stamp(str(executable))
    return dict(version=adapters.CODEX_VERSION, executable_revision=revision,
                operations={name: dict(status="compatible", **adapters.codex_expected_profile(name, revision))
                            for name in adapters.CODEX_OPERATIONS})


def fixture_overrides(executable):
    baseline_override = os.environ.get("APOLLO_CODEX_EXECUTABLE")
    discover, probe = adapters._executable, adapters._probe

    def locate(kind):
        if kind == "codex" and os.environ.get("APOLLO_CODEX_EXECUTABLE") == baseline_override:
            return str(executable)
        return discover(kind)

    def metadata(argv, *args, **kwargs):
        if argv[0] != str(executable):
            return probe(argv, *args, **kwargs)
        if argv[1:] == ["--version"]:
            return subprocess.CompletedProcess(argv, 0, f"codex-cli {adapters.CODEX_VERSION}", "")
        if argv[-1] == "--help":
            return help_result()
        if "generate-json-schema" in argv:
            return schema_result(argv)
        if argv[1:] == ["login", "status"]:
            return subprocess.CompletedProcess(argv, 0, "Logged in using ChatGPT", "")
        raise AssertionError("Only fixed metadata checks may reach the Codex fixture")

    stack = ExitStack()
    stack.enter_context(mock.patch.object(adapters, "_executable", side_effect=locate))
    stack.enter_context(mock.patch.object(adapters, "_probe", side_effect=metadata))
    return stack


def mock_cli(test, directory):
    """Give scheduler-only fixtures an explicitly inert installation and probes."""
    executable = directory / "codex-metadata-fixture.exe"
    executable.touch()
    test.addCleanup(fixture_overrides(executable).close)
    return executable


def mock_invocation(callback):
    """Pin the operation on a scheduler test's in-memory invocation."""
    def prepare(seat, *, job_kind=None, **options):
        invocation = callback(seat, **options)
        operation = "acceptance" if options.get("source_blind") else "edit" if job_kind == "edit" else "report"
        invocation.compatibility = adapters.codex_expected_profile(operation, adapters.codex_executable_revision())
        return invocation

    return prepare
