"""Read-only vendor preflight and report-only harness invocations."""

import json
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from harness_discovery import discover, search_directories
from tool_catalog.checks import CSV_ROWS, digest
from tool_catalog.mcp import wire_name
from . import claude, integration, process, provider_keys


CODEX_VERSION = "0.166.0"
REPORT_PROFILE = "report-only"
ACCEPTANCE_PROFILE = "source-blind-acceptance"
CODEX_PROVIDER = "chatgpt"
CODEX_PROFILE = "apollo-report"
MCP_SERVER = "apollo_cast"
MCP_ENTRY = Path(__file__).resolve().parents[1] / "tool_catalog" / "_attempt_mcp.py"
REASONING = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
CLINE_REASONING = ("none", "low", "medium", "high", "xhigh")
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}")
PROBE_TIMEOUT = 5
PROBE_OUTPUT_LIMIT = 32 * 1024

_VENDOR_ENV = frozenset({
    "APPDATA", "CODEX_HOME", "COMSPEC", "HOME", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
    "PATH", "PATHEXT", "PROGRAMDATA", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
    "USERPROFILE", "WINDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
})
_DISABLED_FEATURES = (
    "apps", "artifact", "browser_use", "code_mode", "code_mode_host", "code_mode_only",
    "computer_use", "deferred_executor", "goals", "hooks", "image_generation", "memories", "multi_agent",
    "multi_agent_v2", "plugin_hooks", "plugins", "remote_control", "request_permissions_tool",
    "shell_snapshot", "shell_tool", "skill_mcp_dependency_install", "standalone_web_search",
    "tool_suggest", "view_image",
)
_CODEX_CONFIG = (
    'approval_policy="never"',
    f'default_permissions="{CODEX_PROFILE}"',
    f'permissions.{CODEX_PROFILE}.filesystem={{":minimal"="read"}}',
    f"permissions.{CODEX_PROFILE}.network.enabled=false",
    'forced_login_method="chatgpt"',
    'model_provider="openai"',
    'chatgpt_base_url="https://chatgpt.com/backend-api/"',
    'web_search="disabled"',
    "analytics.enabled=false",
    "check_for_update_on_startup=false",
    "project_doc_max_bytes=0",
    "mcp_servers={}",
    "tools.experimental_request_user_input.enabled=false",
    "tools.update_plan.enabled=false",
)
_CODEX_ISOLATION = ("--ignore-user-config", "--ignore-rules", "--strict-config",
                    "--ephemeral", "--skip-git-repo-check")
_CODEX_EXEC_HELP = (*_CODEX_ISOLATION, "--json", "--output-last-message")
_CODEX_ENTRY = ("--no-daemon", "exec")
_CODEX_OUTPUT = ("--json", "--color", "never", "--output-last-message")
_ISOLATED_FEATURES = ("unified_exec", "incremental_tools", "sleep_tool")
_MCP_FEATURES = ("features.code_mode={enabled=false,direct_only_tool_namespaces="
                 f'["mcp__{MCP_SERVER}"]}}', "--disable", "code_mode_only_strict_3p_tools")
CODEX_OPERATIONS = {
    "report": (REPORT_PROFILE, "bounded-text-report"),
    "edit": (REPORT_PROFILE, "scoped-edit-proposal"),
    "acceptance": (ACCEPTANCE_PROFILE, "tool-free-acceptance-jsonl"),
    "mcp": (REPORT_PROFILE, "scoped-csv-tool-receipt"),
    "navigation-mcp": (REPORT_PROFILE, "scoped-navigation-tool-receipt"),
}
# Each release must have a reviewed restricted route and exec-to-app-server
# translation. A successful schema export alone cannot approve a new release.
CODEX_FAMILIES = {"restricted-cli-jsonl-v1": {CODEX_VERSION: frozenset(CODEX_OPERATIONS)}}
_SCHEMA_COMMAND = ("app-server", "generate-json-schema", "--experimental", "--out")
_SCHEMA_MAX_BYTES = 512 * 1024


class AdapterUnavailable(ValueError):
    """An explicit route or required boundary could not be established."""


@dataclass(frozen=True)
class AdapterInvocation:
    kind: str
    argv: List[str]
    cwd: Path
    env: Dict[str, str] = field(repr=False)
    capture_stdout: bool
    stdin: str = field(repr=False)
    requested: dict
    confirmed: dict
    version: str
    permission_profile: str
    protocol: str = "restricted-cli"
    executable_revision: str = ""
    skill: object = field(default=None, repr=False)
    credential_source: object = field(default=None, repr=False)
    credential_revision: object = field(default=None, repr=False)
    compatibility: object = field(default=None, repr=False)
    approved_credential: object = field(default=None, repr=False)


def _vendor_env():
    return {key: os.environ[key] for key in os.environ if key.upper() in _VENDOR_ENV}


# Only documented native auth/provider inputs and ordinary platform settings.
# Do not inherit permission widening, project hooks, arbitrary extension flags,
# or loader injection. Configuration files and OS credential stores stay native.
COPILOT_SECRETS = frozenset({"COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN", "COPILOT_PROVIDER_API_KEY"})
_COPILOT_NATIVE_ENV = COPILOT_SECRETS | {"COPILOT_HOME", "COPILOT_PROVIDERS_CONFIG", "COPILOT_MODEL",
    "COPILOT_PROVIDER_BASE_URL", "COPILOT_PROVIDER_TYPE", "COPILOT_GH_HOST", "GH_HOST",
    "DBUS_SESSION_BUS_ADDRESS", "XDG_STATE_HOME", "LANG", "LC_ALL", "LC_CTYPE"}


# Native configuration and credentials remain owned by the installed CLI.
# Do not forward generic loader/permission overrides or arbitrary *_API_KEY.
_CLINE_SECRETS = frozenset({"CLINE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
    "OPENROUTER_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"})
_OPENCODE_SECRETS = frozenset({"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY", "OPENCODE_API_KEY"})
NATIVE_SECRETS = {"copilot": COPILOT_SECRETS, "cline": _CLINE_SECRETS, "opencode": _OPENCODE_SECRETS}
_NATIVE_COMMON = {"DBUS_SESSION_BUS_ADDRESS", "XDG_STATE_HOME", "LANG", "LC_ALL", "LC_CTYPE"}


def native_environment(kind, requested=None, *, include_credentials=True):
    requested = requested or {}
    env = _vendor_env()
    env.pop("CODEX_HOME", None)
    env["PATH"] = os.pathsep.join(map(str, search_directories()))
    allowed = NATIVE_SECRETS[kind] | _NATIVE_COMMON
    if kind == "copilot":
        allowed |= _COPILOT_NATIVE_ENV
    elif kind == "cline":
        allowed |= {"CLINE_PROVIDER", "CLINE_MODEL"}
    # Native OpenCode config/credentials are discovered by its ordinary home
    # and XDG paths. Do not inherit inline config, permission or server flags.
    if not include_credentials:
        allowed = allowed - NATIVE_SECRETS[kind]
    # Iterate names first: os.environ.items() would read unrelated secret values.
    env.update({key: os.environ[key] for key in os.environ if key in allowed})
    invalid = integration.acp_scope(kind, env)["invalid_paths"]
    if invalid:
        raise AdapterUnavailable(f"{invalid[0]} must be an absolute native configuration path.")
    if kind == "copilot":
        env["COPILOT_AUTO_UPDATE"] = "false"
    elif kind == "opencode":
        deny = dict(action="*", resource="*", effect="deny")
        config = dict(update="disable", default_agent="apollo-report", permissions=[deny],
                      agents={"apollo-report": dict(description="Apollo supplied-context report", mode="primary",
                              permissions=[deny])},
                      policies=[dict(action=action, resource="*", effect="deny") for action in
                                ("tool.use", "mcp.use", "skill.use", "plugin.use", "websearch.use")])
        if requested.get("model"):
            config["model"] = requested["model"]
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config, separators=(",", ":"))
    return env


def copilot_environment():
    return native_environment("copilot")


def native_command(kind, executable, requested):
    if kind == "copilot":
        argv = [executable, "--acp", "--stdio", "--available-tools=ask_user",
                "--deny-tool=read,write,shell,url,memory", "--disable-builtin-mcps",
                "--no-custom-instructions", "--sync-session=off"]
        if requested["model"]:
            argv.append("--model=" + requested["model"])
        return argv
    if kind == "cline":
        argv = [executable, "--acp", "--auto-approve", "false"]
        if requested["model"]:
            argv.extend(("--model", requested["model"]))
        if requested["reasoning"]:
            argv.extend(("--thinking", requested["reasoning"]))
        return argv
    if kind == "opencode":
        return [executable, "acp"]
    raise AdapterUnavailable("No native ACP command for this harness.")


def _executable(kind):
    return discover(kind)["executable"]


def _probe(argv, cwd, *, env=None, trusted_posix=False):
    return process.probe(argv, cwd=cwd, env=_vendor_env() if env is None else env, timeout=PROBE_TIMEOUT,
                         output_limit=PROBE_OUTPUT_LIMIT, trusted_posix=trusted_posix)


def _readiness(kind, executable=None, version=None, reason=None, *, local_login=None):
    return {"harness": kind, "kind": kind, "status": "blocked" if reason else "verified",
            "ready": reason is None, "reason": reason, "executable": executable, "version": version,
            "login": local_login, "live_inference": "unverified", "native_mcp": "blocked",
            "integration": integration.describe(kind),
            "permission_profile": REPORT_PROFILE if kind == "codex" else claude.PROFILE if kind == "claude" else
                                  integration.ACP_PROFILES.get(kind) if integration.native_pin(kind) else None}


def codex_operation(job):
    if "acceptance" in job:
        return "acceptance"
    if "mcp" in job:
        return "mcp"
    if job.get("navigation", {}).get("delivery") == "mcp":
        return "navigation-mcp"
    return "edit" if job["kind"] == "edit" else "report"


def _codex_family(version, operation):
    return next((family for family, versions in CODEX_FAMILIES.items()
                 if operation in versions.get(version, ())), None)


def codex_reviewed_version(version):
    return any(version in versions for versions in CODEX_FAMILIES.values())


def _codex_checks(operation):
    checks = ("strict-config-and-isolation-options", "read-only-no-network-policy", "config-layer-schema",
              "agent-message-schema")
    if operation in ("acceptance", "mcp", "navigation-mcp"):
        checks += ("turn-completion-schema",)
    if operation == "acceptance":
        checks += ("command-and-file-event-schema",)
    if operation in ("mcp", "navigation-mcp"):
        checks += ("mcp-result-schema",)
    return checks


def _codex_policy(operation, family):
    profile, evidence = CODEX_OPERATIONS[operation]
    checks = _codex_checks(operation)
    return dict(profile=profile, evidence=evidence, protocol=family, compatibility_checks=list(checks),
                sha256=digest([operation, profile, evidence, family, checks, _CODEX_ENTRY, _CODEX_ISOLATION,
                               _CODEX_EXEC_HELP, _CODEX_OUTPUT, _SCHEMA_COMMAND, _CODEX_CONFIG,
                               _DISABLED_FEATURES, _ISOLATED_FEATURES, _MCP_FEATURES]))


def codex_profile(report, operation):
    observed = report.get("operations", {}).get(operation, {})
    if observed.get("status") != "compatible":
        return None
    profile = codex_expected_profile(operation, report["executable_revision"], report["version"])
    if profile and all(observed.get(key) == profile[key] for key in ("protocol", "compatibility_checks", "sha256")):
        return profile
    return None


def codex_executable_revision():
    executable = _executable("codex")
    return integration.executable_stamp(executable) if executable else None


def codex_expected_profile(operation, revision, version=CODEX_VERSION):
    family = _codex_family(version, operation)
    if revision and family:
        return dict(version=version, executable_revision=revision, provider=CODEX_PROVIDER,
                    operation=operation, **_codex_policy(operation, family))
    return None


def codex_profile_problem(profile, operation):
    """Cheap last gate. No subprocess, credentials, or trust in a stored path."""
    if not isinstance(profile, dict):
        return f"Codex {operation} needs a selected executable. Check Integrations and preview again."
    if (not isinstance(profile.get("version"), str) or
            profile != codex_expected_profile(operation, codex_executable_revision(), profile["version"])):
        return f"Codex {operation} compatibility changed. Preview and approve again."
    return None


def _codex_schema(root, name):
    """Read one known generator result without following redirected paths."""
    from .structured_reports import strict_object

    try:
        path = root / "v2" / (name + ".json")
        info = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                info.st_size > _SCHEMA_MAX_BYTES):
            return {}
        with path.open("rb") as handle:
            data = handle.read(_SCHEMA_MAX_BYTES + 1)
        value = strict_object(data, max_bytes=_SCHEMA_MAX_BYTES)
        if value.get("title") == name:
            return value
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _schema_at(document, *path):
    for key in path:
        if not isinstance(document, dict):
            return None
        document = document.get(key)
    return document


def _schema_variants(document, definition):
    value = _schema_at(document, "definitions", definition, "oneOf")
    return value if isinstance(value, list) else []


def _schema_variant(document, definition, tag):
    for candidate in _schema_variants(document, definition):
        if _schema_at(candidate, "properties", "type", "enum") == [tag]:
            return candidate
    return {}


def _codex_schema_checks(root):
    start = _codex_schema(root, "ThreadStartResponse")
    config = _codex_schema(root, "ConfigReadResponse")
    item = _codex_schema(root, "ItemCompletedNotification")
    turn = _codex_schema(root, "TurnCompletedNotification")
    read_only = _schema_variant(start, "SandboxPolicy", "readOnly")
    no_prompt = any(isinstance(_schema_at(entry, "enum"), list) and "never" in entry["enum"]
                    for entry in _schema_variants(start, "AskForApproval"))
    message = _schema_variant(item, "ThreadItem", "agentMessage")
    command = _schema_variant(item, "ThreadItem", "commandExecution")
    changes = _schema_variant(item, "ThreadItem", "fileChange")
    mcp = _schema_variant(item, "ThreadItem", "mcpToolCall")
    return {
        "read-only-no-network-policy": no_prompt and
            _schema_at(read_only, "properties", "networkAccess", "type") == "boolean" and
            _schema_at(read_only, "properties", "networkAccess", "default") is False,
        "config-layer-schema": _schema_at(config, "properties", "origins", "type") == "object" and
            _schema_at(config, "properties", "layers", "items", "$ref") == "#/definitions/ConfigLayer",
        "agent-message-schema": _schema_at(message, "properties", "text", "type") == "string",
        "turn-completion-schema": _schema_at(turn, "definitions", "TurnStatus", "enum") ==
            ["completed", "interrupted", "failed", "inProgress"],
        "command-and-file-event-schema": bool(command and changes),
        "mcp-result-schema": (_schema_at(mcp, "properties", "server", "type") == "string" and
                              _schema_at(mcp, "properties", "tool", "type") == "string" and
                              isinstance(_schema_at(mcp, "properties", "arguments"), dict) and
                              isinstance(_schema_at(mcp, "properties", "result"), dict) and
                              isinstance(_schema_at(mcp, "properties", "status"), dict)),
    }


def probe_codex_compatibility(*, executable=None, expected_stamp=None):
    """Inspect fixed CLI metadata with no account, project, or approved input."""
    executable = executable or _executable("codex")
    stamp = integration.executable_stamp(executable) if executable else None
    version = None

    def observation(status, reason=None):
        state = {operation: dict(status=status, reason=reason) for operation in CODEX_OPERATIONS}
        return dict(executable=executable, executable_revision=stamp, version=version,
                    operations=state, reason=reason)

    if not executable or not stamp:
        return observation("unavailable", "Install or select the native Codex executable, then preview again.")
    if expected_stamp is not None and stamp != expected_stamp:
        return observation("changed", "The selected Codex executable changed. Refresh Integrations.")
    if not process.available():
        return observation("unavailable", "Codex needs a supported managed process lifecycle on this host.")

    def current():
        return _executable("codex") == executable and integration.executable_stamp(executable) == stamp

    try:
        with tempfile.TemporaryDirectory(prefix="apollo-codex-compatibility-") as directory:
            root = Path(directory).resolve(strict=True)
            env = integration.diagnostic_environment(root)
            work = root / "work"
            work.mkdir(mode=0o700)
            if not current():
                return observation("changed", "The native Codex executable changed during compatibility checks.")
            check = _probe([executable, "--version"], work, env=env, trusted_posix=True)
            version = integration.observed_version("codex", check)
            if not current():
                return observation("changed", "The native Codex executable changed during compatibility checks.")
            if not version:
                return observation("unknown", "Codex returned missing or malformed version metadata.")
            if not codex_reviewed_version(version):
                return observation("unqualified", f"Codex CLI {version} has no reviewed restricted operation profile. Select a supported installation in Integrations.")
            command = [executable, *_CODEX_ENTRY, *_CODEX_ISOLATION, "--help"]
            help_check = _probe(command, work, env=env, trusted_posix=True)
            if not current():
                return observation("changed", "The native Codex executable changed during compatibility checks.")
            if help_check is None or help_check.returncode != 0 or help_check.stderr.strip():
                return observation("unknown", "Codex did not return bounded restricted-exec help.")
            help_text = help_check.stdout
            if not re.search(r"(?m)^Usage:\s+codex exec(?:\s|$)", help_text) or "\x00" in help_text:
                return observation("unknown", "Codex returned malformed restricted-exec help.")
            flags = set(re.findall(r"(?m)^[ \t]+(?:-[A-Za-z0-9],?[ \t]+)?(--[a-z][a-z0-9-]+)(?=[ \t=\r\n]|$)", help_text))
            if not set(_CODEX_EXEC_HELP) <= flags:
                return observation("incompatible", "Codex restricted exec lacks required isolation, event or output options.")
            schema = root / "schemas"
            generated = _probe([executable, *_SCHEMA_COMMAND, str(schema)], work, env=env, trusted_posix=True)
            if generated is None or generated.returncode != 0 or generated.stderr.strip():
                return observation("unknown", "Codex could not export bounded local compatibility schemas.")
            checks = _codex_schema_checks(schema)
    except (OSError, ValueError):
        return observation("unknown", "Codex compatibility checks could not use a disposable directory.")
    if not current():
        return observation("changed", "The native Codex executable changed during compatibility checks.")
    checks["strict-config-and-isolation-options"] = True
    result = observation("unknown")
    for operation, row in result["operations"].items():
        family = _codex_family(version, operation)
        missing = [check for check in _codex_checks(operation) if not checks[check]]
        if not family:
            row.update(status="unqualified", reason=f"Codex CLI {version} has no reviewed {operation} profile.")
        elif missing:
            row.update(status="incompatible", reason=f"Codex {operation} could not verify {missing[0].replace('-', ' ')}.")
        else:
            row.update(_codex_policy(operation, family), status="compatible",
                       source="reviewed-exec-family-and-generated-protocol-schema")
    if not any(row["status"] == "compatible" for row in result["operations"].values()):
        result["reason"] = result["operations"]["report"]["reason"]
    return result


def _probe_claude(executable, project, *, expected_identity=None):
    problem = claude.managed_policy_problem()
    if problem:
        return _readiness("claude", executable, reason=problem)
    stamp = integration.executable_stamp(executable)
    if not stamp:
        return _readiness("claude", executable, reason="The native executable identity could not be verified.")
    try:
        root = claude.scratch_root(project)
    except ValueError as error:
        return _readiness("claude", executable, reason=str(error))
    try:
        with tempfile.TemporaryDirectory(dir=root.parent, prefix="apollo-claude-probe-") as location:
            neutral = Path(location).resolve(strict=True)
            check = process.probe([executable, "--version"], cwd=neutral, env=claude.environment(neutral),
                                  timeout=PROBE_TIMEOUT, output_limit=PROBE_OUTPUT_LIMIT, trusted_posix=True)
    except OSError:
        return _readiness("claude", executable, reason="Claude Code could not use its isolated probe directory.")
    if check is None or check.returncode != 0:
        return _readiness("claude", executable, reason="Claude Code could not report its CLI version.")
    if stamp != integration.executable_stamp(executable) or _executable("claude") != executable:
        return _readiness("claude", executable, reason="The native executable changed during preflight.")
    version = integration.observed_version("claude", check)
    if version != claude.VERSION:
        return _readiness("claude", executable, version,
                          f"This Claude Code report profile supports CLI {claude.VERSION} only.")
    try:
        source, revision = claude.credential_selection(project, expected_identity=expected_identity)
    except provider_keys.ProviderKeyUnavailable:
        report = _readiness("claude", executable, version, claude.SAVED_CREDENTIAL_UNAVAILABLE)
        report["credential"] = "unavailable"
        return report
    problem = None if source else ("Save an Anthropic Console API key for this project or supply ANTHROPIC_API_KEY."
                                   if os.name == "nt" else "Supply ANTHROPIC_API_KEY in the launching environment.")
    report = _readiness("claude", executable, version, problem)
    report["executable_revision"] = stamp
    report["credential"] = "present" if source else "missing"
    report["credential_source"] = source
    report["credential_revision"] = revision
    return report


def probe_adapter(kind, *, cwd=None, expected_stamp=None, expected_identity=None):
    """Run fixed, bounded local checks. A ready route still needs live inference evidence."""
    if kind not in integration.ROUTES:
        return _readiness(kind, reason="Choose an explicit supported harness for this seat.")
    executable = _executable(kind)
    if executable is None:
        return _readiness(kind, reason=f"No native {kind} executable found in supported install locations.")
    if expected_stamp is not None and integration.executable_stamp(executable) != expected_stamp:
        raise ValueError("The selected executable changed before preflight.")
    route = integration.route_for(kind)
    if route.active_protocol is None:
        return _readiness(kind, executable, reason="Managed execution is not implemented for this harness. See Integrations for diagnostics.")
    if not process.available():
        return _readiness(kind, executable, reason="Managed process lifecycle is unavailable on this host. See Integrations for optional version diagnostics.")
    if integration.native_acp(kind):
        if process.backend() not in ("posix-process-group", "windows-job"):
            return _readiness(kind, executable, reason="Native ACP report execution needs a supported local lifecycle.")
        try:
            native_environment(kind, include_credentials=False)
        except AdapterUnavailable as error:
            return _readiness(kind, executable, reason=str(error))
        stamp = integration.executable_stamp(executable)
        try:
            with tempfile.TemporaryDirectory(prefix="apollo-native-version-") as location:
                root = Path(location).resolve(strict=True)
                env = integration.diagnostic_environment(root)
                check = _probe([executable, "--version"], root, env=env, trusted_posix=True)
        except (OSError, ValueError):
            check = None
        version = integration.observed_version(kind, check)
        if not stamp or stamp != integration.executable_stamp(executable) or _executable(kind) != executable:
            return _readiness(kind, executable, reason="The native executable changed during preflight.")
        if not version or version != integration.native_pin(kind):
            return _readiness(kind, executable, version, "Native CLI version must match the explicit local ACP opt-in.")
        report = _readiness(kind, executable, version)
        report.update(executable_revision=stamp, native_auth="operator-configured-unverified",
                      status="local-preflight", note="Native configuration and billing are operator-owned; account/model are not independently verified.")
        return report
    if kind == "claude":
        return _probe_claude(executable, cwd, expected_identity=expected_identity)
    compatibility = probe_codex_compatibility(executable=executable, expected_stamp=expected_stamp)
    version = compatibility["version"]
    operations = compatibility["operations"]
    stamp = compatibility["executable_revision"]
    if compatibility["reason"]:
        return dict(_readiness(kind, executable, version, compatibility["reason"]), operations=operations)

    # Inspect sign-in separately from the isolated compatibility checks.
    probe_cwd = Path(tempfile.gettempdir())
    compatibility_fields = dict(operations=operations, executable_revision=stamp)
    problem = codex_instruction_problem()
    if problem:
        return dict(_readiness(kind, executable, version, problem), **compatibility_fields)
    login = _probe([executable, "login", "status"], probe_cwd, trusted_posix=True)
    login_status = None if login is None else login.stdout + "\n" + login.stderr
    if login is None or login.returncode != 0 or "Logged in using ChatGPT" not in login_status.splitlines():
        return dict(_readiness(kind, executable, version, "Existing ChatGPT sign-in could not be verified."),
                    **compatibility_fields)
    if stamp != integration.executable_stamp(executable) or _executable(kind) != executable:
        return _readiness(kind, executable, version, "The native executable changed during preflight.")
    problem = codex_instruction_problem()
    if problem:
        return _readiness(kind, executable, version, problem)
    return dict(_readiness(kind, executable, version, local_login=CODEX_PROVIDER), **compatibility_fields)


def codex_instruction_problem():
    """Refuse known or unreadable global instruction locations, not their text."""
    try:
        auth_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        if not auth_home.is_absolute():
            return "CODEX_HOME must use an absolute path."
        for filename in ("AGENTS.md", "AGENTS.override.md"):
            try:
                (auth_home / filename).lstat()
            except FileNotFoundError:
                continue
            return "Global Codex instructions could enter an isolated report session."
    except (OSError, RuntimeError, ValueError):
        return "Global Codex instruction sources could not be inspected."
    return None


def dispatch_problem(invocation, *, project=None):
    """Recheck selected local launch inputs just before releasing the bootstrap.

    Credentials and environment snapshots are in-memory only. This is not
    atomic OS identity binding, native auth attestation or active revocation.
    """
    try:
        revision = getattr(invocation, "executable_revision", "")
        # Production prepare_adapter always supplies the observed revision.
        if revision:
            if (_executable(invocation.kind) != invocation.argv[0] or
                    integration.executable_stamp(invocation.argv[0]) != revision):
                return "The native executable changed before dispatch."
            if invocation.kind == "codex":
                profile = getattr(invocation, "compatibility", None)
                if profile:
                    problem = codex_profile_problem(profile, profile["operation"])
                    if problem:
                        return problem
                return codex_instruction_problem() or (None if _vendor_env() == invocation.env else
                        "The native launch environment changed before dispatch.")
            if invocation.kind == "claude":
                if invocation.skill is not None:
                    from . import native_skill
                    if not native_skill.enabled() or not native_skill.intact(invocation.cwd, invocation.skill):
                        return "The approved native skill directory changed before dispatch."
                problem = claude.managed_policy_problem()
                if problem:
                    return problem
                selected = claude.credential_selection(project)
                if selected != (invocation.credential_source, invocation.credential_revision):
                    return claude.SAVED_CREDENTIAL_CHANGED
                if (getattr(invocation, "approved_credential", None) is not None and
                        claude.credential_route(project, selected=selected) != invocation.approved_credential):
                    return "The approved Anthropic credential route changed. Preview and approve again."
                credential = invocation.env.get(claude.CREDENTIAL)
                if (selected[0] == claude.ENVIRONMENT_CREDENTIAL and
                        os.environ.get(claude.CREDENTIAL) != credential):
                    return "The runtime API credential changed before dispatch."
                if claude.environment(invocation.cwd, credential=credential) != invocation.env:
                    return "The native launch environment changed before dispatch."
            elif integration.native_acp(invocation.kind):
                if native_environment(invocation.kind, invocation.requested) != invocation.env:
                    return "The native launch environment changed before dispatch."
    except provider_keys.ProviderKeyUnavailable:
        return claude.SAVED_CREDENTIAL_UNAVAILABLE
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return "The native launch inputs could not be revalidated."
    return None


def _requested_settings(seat):
    effective = seat.get("effective", {})
    return {key: effective.get(key) or None for key in ("harness", "provider", "model", "reasoning")}


def runtime_contract(kind):
    """Describe accepted requested values, never a native entitlement catalog.

    Keep this description beside the validators and command builders. A valid
    request is only a prerequisite; it cannot grant tools or start a job.
    """
    if kind == "direct":
        return dict(providers=["openai"], provider_required=True, reasoning=["minimal", "low", "medium", "high", "xhigh"],
                    model_format="exact-native-id", model_catalog="unverified")
    if kind == "codex":
        return dict(providers=[CODEX_PROVIDER], provider_required=False,
                    reasoning=list(REASONING), model_format="native-id", model_catalog="unverified")
    if kind == "claude":
        return dict(providers=[claude.PROVIDER], provider_required=True,
                    reasoning=[], model_format="exact-native-id", model_catalog="unverified")
    if integration.native_acp(kind):
        return dict(providers=["native"], provider_required=True,
                    reasoning=list(CLINE_REASONING) if kind == "cline" else [],
                    model_format="provider/model" if kind == "opencode" else "native-id",
                    model_catalog="unverified")
    return None


def runtime_problem(requested, *, job_kind=None, native_mcp=False, tools=()):
    """Shared pure request validation; does not check native accounts or launch.

    Existing preparation and dispatch still perform their exact plan, profile,
    credential, policy, tool and process checks independently.
    """
    kind = requested["harness"]
    if kind == "direct":
        from . import direct
        if native_mcp or tools:
            return "Direct execution uses only its approved scoped tool contract."
        return direct.setting_problem(requested)
    if kind not in integration.ROUTES:
        return "Choose an explicit supported harness for this seat."
    if integration.native_acp(kind) and (job_kind == "edit" or native_mcp):
        return "The opt-in native ACP route supports reports only, without native tool grants."
    if native_mcp and (kind != "codex" or CSV_ROWS not in tools):
        return "Native MCP requires a Codex seat that grants the pinned CSV check."
    if tools and not native_mcp:
        return "This seat requires an explicit per-attempt MCP grant."
    if integration.native_acp(kind):
        if requested["provider"] != "native":
            return "Choose provider native to use the configured account/provider."
        model = requested["model"]
        if model and (not MODEL_NAME.fullmatch(model) or
                (kind == "opencode" and ("/" not in model or not all(model.split("/"))))):
            return "Use a valid native model ID (provider/model for OpenCode)."
        if requested["reasoning"] and (kind != "cline" or requested["reasoning"] not in CLINE_REASONING):
            return "This ACP route requires native reasoning defaults (Cline supports explicit none/low/medium/high/xhigh)."
    elif kind == "claude":
        return claude.EDIT_UNSUPPORTED if job_kind == "edit" else claude.setting_problem(requested)
    elif kind == "codex":
        if requested["provider"] not in (None, CODEX_PROVIDER):
            return "The Codex route accepts only the chatgpt provider."
        if requested["model"] and not MODEL_NAME.fullmatch(requested["model"]):
            return "The Codex model identifier is invalid."
        if requested["reasoning"] not in (None, *REASONING):
            return "The requested Codex reasoning setting is invalid."
    return None


def probe_seat(seat, *, cwd=None, native_mcp=False, job_kind=None, route_reports=None, include_credential_revision=False):
    """Return local readiness and requested settings without sending a model prompt."""
    requested = _requested_settings(seat)
    kind = requested["harness"]
    permission_problem = runtime_problem(requested, job_kind=job_kind, native_mcp=native_mcp,
                                         tools=seat.get("tools", ()))
    if permission_problem:
        result = _readiness(kind, reason=permission_problem)
    elif route_reports is None:
        result = probe_adapter(kind, cwd=cwd)
    else:
        if kind not in route_reports:
            route_reports[kind] = probe_adapter(kind, cwd=cwd)
        result = dict(route_reports[kind])
    if not include_credential_revision:
        result.pop("credential_revision", None)
    result["requested"] = requested
    result["confirmed"] = {"harness": kind if result["ready"] else None,
                           "provider": result["login"], "model": None, "reasoning": None}
    return result


def prepare_adapter(seat, *, prompt, cwd, output_path, mcp_root=None, project=None, source_blind=False,
                    isolated_context=False, skill=None, navigation_digest=None, job_kind=None, approved_credential=None):
    """Build a fixed vendor command for an empty attempt directory and explicit stdin."""
    options = {"include_credential_revision": True}
    if navigation_digest is not None:
        if (not re.fullmatch(r"[a-f0-9]{64}", navigation_digest) or mcp_root is None or seat.get("tools")
                or seat["effective"].get("harness") != "codex" or source_blind or skill):
            raise AdapterUnavailable("Navigation requires a dedicated Codex report grant.")
    elif mcp_root is not None:
        options["native_mcp"] = True
    if project is not None:
        options["cwd"] = project
    if job_kind is not None:
        options["job_kind"] = job_kind
    report = probe_seat(seat, **options)
    if not report["ready"]:
        raise AdapterUnavailable(report["reason"])
    if not report.get("executable_revision"):
        raise AdapterUnavailable("The native executable identity could not be verified.")
    if source_blind and (report["harness"] != "codex" or mcp_root is not None or seat.get("tools")):
        raise AdapterUnavailable("Source-blind acceptance requires a Codex seat with no tool access.")
    if not isinstance(prompt, str) or not prompt.strip():
        raise AdapterUnavailable("A report seat needs a nonempty, approved prompt.")
    cwd, output_path = Path(cwd), Path(output_path)
    if cwd.is_symlink() or output_path.is_symlink():
        raise AdapterUnavailable("A report seat does not use linked attempt or output paths.")
    cwd = cwd.resolve(strict=True)
    output_path = output_path.resolve()
    if not cwd.is_dir() or any(cwd.iterdir()):
        raise AdapterUnavailable("A report seat requires an empty attempt directory.")
    if output_path == cwd or cwd in output_path.parents or output_path.exists():
        raise AdapterUnavailable("A report seat requires a new output file outside its attempt directory.")

    if skill is not None and (report["harness"] != "claude" or mcp_root or source_blind or not project or
                              skill["executable_revision"] != report["executable_revision"] or
                              skill["version"] != report["version"]):
        raise AdapterUnavailable("The native skill requires the exact approved Claude report route.")
    if integration.native_acp(report["harness"]):
        # Neutral directory, explicit opt-in, native permissions and approved
        # prompt. These controls do not constitute a native OS sandbox.
        if mcp_root is not None or any((parent / ".git").exists() for parent in (cwd, *cwd.parents)):
            raise AdapterUnavailable("Native ACP needs a neutral report workspace without MCP grants.")
        kind = report["harness"]
        requested = report["requested"]
        return AdapterInvocation(kind, native_command(kind, report["executable"], requested), cwd,
                                 native_environment(kind, requested), False, prompt, requested,
                                 report["confirmed"], report["version"], integration.ACP_PROFILES[kind],
                                 protocol="acp-v1", executable_revision=report["executable_revision"])
    if report["harness"] == "claude":
        selected = (report.get("credential_source"), report.get("credential_revision"))
        if approved_credential is not None and claude.credential_route(project, selected=selected) != approved_credential:
            raise AdapterUnavailable("The approved Anthropic credential route changed. Preview and approve again.")
        try:
            credential = claude.dispatch_credential(project, *selected)
        except ValueError as error:
            raise AdapterUnavailable(str(error)) from None
        requested = report["requested"]
        argv = claude.command(report["executable"], requested["model"])
        if skill is not None:
            from . import native_skill
            if not native_skill.enabled():
                raise AdapterUnavailable("Native skill activation is disabled.")
            if re.search(r"!\s*`", prompt):
                raise AdapterUnavailable("The report contains a dynamic skill command marker.")
            try:
                directory = native_skill.stage(cwd, skill)
            except ValueError as error:
                raise AdapterUnavailable(str(error)) from None
            argv.remove("--disable-slash-commands")
            argv.extend(["--add-dir", str(directory)])
            prompt = "/" + skill["name"] + " " + prompt
        return AdapterInvocation("claude", argv,
                                 cwd, claude.environment(cwd, credential=credential), True, prompt,
                                 requested, report["confirmed"], report["version"], claude.PROFILE,
                                 executable_revision=report["executable_revision"],
                                 skill=skill, credential_source=report.get("credential_source"),
                                 credential_revision=report.get("credential_revision"), approved_credential=approved_credential)
    if mcp_root is not None:
        mcp_root = Path(mcp_root)
        parent = output_path.parent if isolated_context else cwd.parent
        if mcp_root != parent / "mcp" or mcp_root.is_symlink() or not mcp_root.is_dir():
            raise AdapterUnavailable("Native MCP needs an isolated grant directory for this attempt.")

    operation = codex_operation(dict(kind=job_kind, **({"acceptance": True} if source_blind else {}),
                                      **({"navigation": {"delivery": "mcp"}} if navigation_digest else
                                         {"mcp": True} if mcp_root else {})))
    profile = codex_profile(report, operation)
    if profile is None:
        raise AdapterUnavailable(report.get("operations", {}).get(operation, {}).get("reason") or
                                 f"Codex {operation} compatibility could not be verified. Check Integrations and preview again.")
    argv = [report["executable"], *_CODEX_ENTRY, *_CODEX_ISOLATION, *_CODEX_OUTPUT, str(output_path)]
    # Pass the whole table because dots in a path are not dotted config keys.
    projects = 'projects={' + json.dumps(str(cwd), ensure_ascii=False) + '={trust_level="untrusted"}}'
    for option in (*_CODEX_CONFIG, projects):
        if mcp_root is not None and option == "mcp_servers={}":
            option = mcp_config(cwd, mcp_root, navigation_digest)
        argv.extend(("-c", option))
    for feature in _DISABLED_FEATURES:
        if mcp_root is not None and feature == "code_mode":
            continue
        argv.extend(("--disable", feature))
    if mcp_root is not None:
        argv.extend(("-c", *_MCP_FEATURES))
    if source_blind or isolated_context:
        for feature in _ISOLATED_FEATURES:
            argv.extend(("--disable", feature))
    requested = report["requested"]
    if requested["model"]:
        argv.extend(("--model", requested["model"]))
    if requested["reasoning"]:
        argv.extend(("-c", f'model_reasoning_effort="{requested["reasoning"]}"'))
    argv.append("-")
    return AdapterInvocation(report["harness"], argv, cwd, _vendor_env(), False, prompt,
                             requested, report["confirmed"], report["version"],
                             ACCEPTANCE_PROFILE if source_blind else REPORT_PROFILE,
                             executable_revision=report["executable_revision"], compatibility=profile)


def mcp_config(cwd, root, navigation_digest=None):
    command = json.dumps(sys.executable, ensure_ascii=False)
    entry = MCP_ENTRY.with_name("_navigation_mcp.py") if navigation_digest else MCP_ENTRY
    args = ["-I", "-B", str(entry), str(root)]
    if navigation_digest:
        args.append(navigation_digest)
    args = json.dumps(args, ensure_ascii=False)
    tool = json.dumps(wire_name("navigation@1.0.0" if navigation_digest else CSV_ROWS))
    directory = json.dumps(str(cwd), ensure_ascii=False)
    return (f"mcp_servers={{{MCP_SERVER}={{command={command},args={args},cwd={directory},"
            f"enabled_tools=[{tool}],env_vars=[],required=true,startup_timeout_sec=10,tool_timeout_sec=10}}}}")


def read_report(invocation, stream):
    if invocation.kind != "claude":
        raise AdapterUnavailable("This harness has no stdout report parser.")
    try:
        model_request = invocation.requested["model"]
        skill = getattr(invocation, "skill", None)
        if skill:
            from . import native_skill
            if not native_skill.intact(invocation.cwd, skill):
                raise ValueError("Native skill directory changed during execution.")
        report, usage, model = claude.read_report(stream, model_request, skill=skill)
        credential = invocation.env[claude.CREDENTIAL]
        if credential.encode("utf-8") in report or credential in model:
            raise ValueError("Claude Code returned credential material in the report.")
    except ValueError as error:
        raise AdapterUnavailable(str(error)) from None
    # A pinned model was already approved as a displayable identifier. An
    # unpinned vendor identifier has no equivalent approved value to compare.
    return report, usage, {**invocation.confirmed, **({"skill": skill["name"]} if skill else {}), "provider": claude.PROVIDER, "model": model_request}
