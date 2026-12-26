"""Shared integration inventory. Discovery never starts a vendor process.

Route contracts describe implemented code, not the installed account's readiness.
Version observation is an explicit, bounded native executable action.
"""

from dataclasses import dataclass
from pathlib import Path
import os
import re
import stat
import tempfile

from harness_discovery import discover, search_directories


@dataclass(frozen=True)
class Route:
    harness: str
    active_protocol: object
    candidate_protocols: tuple
    job_types: tuple
    native_mcp: str
    authentication: str

    def describe(self):
        return dict(harness=self.harness, protocol=self.active_protocol,
                    candidate_protocols=list(self.candidate_protocols), job_types=list(self.job_types),
                    native_mcp=self.native_mcp, authentication=self.authentication,
                    qualification=('operator-opt-in-unqualified' if self.active_protocol == 'acp-v1' else
                                   'restricted-route' if self.active_protocol else 'not-qualified'))


# These are implemented route contracts, not claims about an installed CLI or
# host. New structured adapters must be qualified before becoming active here.
ROUTES = {
    'codex': Route('codex', 'restricted-cli', ('codex-app-server', 'acp-v1'),
                   ('harness', 'edit'), 'exact-csv-grant', 'chatgpt'),
    'claude': Route('claude', 'restricted-cli', ('agent-sdk', 'acp-v1'),
                    ('harness',), 'blocked', 'anthropic-api-key'),
    'copilot': Route('copilot', None, ('acp-v1', 'copilot-sdk'), (), 'blocked', 'native'),
    'cline': Route('cline', None, ('acp-v1',), (), 'blocked', 'native'),
    'opencode': Route('opencode', None, ('acp-v1', 'opencode-local-api'), (), 'blocked', 'native'),
}

# Fixed documentation destinations, never executable commands supplied by a
# browser, configuration file, or agent. No automatic installation or login.
GUIDES = {
    'codex': ('Codex', 'CX', 'https://developers.openai.com/codex/cli/',
              'Use your existing ChatGPT sign-in. The current restricted route excludes global instructions and most extensions.'),
    'claude': ('Claude Code', 'CC', 'https://code.claude.com/docs/en/setup',
               'Configure Claude natively. The current restricted Apollo route requires an Anthropic API key.'),
    'copilot': ('GitHub Copilot', 'GH', 'https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli',
                'Configure your GitHub account or supported custom provider in Copilot CLI.'),
    'cline': ('Cline', 'CL', 'https://github.com/cline/cline',
              'Configure Cline in its native CLI. IDE installation alone is not CLI detection.'),
    'opencode': ('OpenCode', 'OC', 'https://opencode.ai/docs/',
                 'Configure providers in OpenCode. OpenChamber compatibility will use its underlying OpenCode instance.'),
}

# Candidate launch arguments are documentation-backed, not a permission to
# launch a vendor. A qualified driver must establish the effective native
# settings and a safe managed process boundary before enabling a session.
ACP_CANDIDATES = {'copilot': ('--acp', '--stdio'), 'cline': ('--acp',), 'opencode': ('acp',)}
VERSION_TOKEN = r'\d{1,5}\.\d{1,5}\.\d{1,5}(?:[-+][A-Za-z0-9.-]{1,64})?'
VERSION = re.compile(r'(?<![\w.])v?(' + VERSION_TOKEN + r')(?![\w.])')
COPILOT_ACP_PROFILE = 'trusted-native-acp-report-v1'
# Copilot keeps the previous approval identity. Separate profiles prevent a
# frozen approval for one native CLI from being reused for another.
ACP_PROFILES = {
    'copilot': COPILOT_ACP_PROFILE,
    'cline': 'trusted-cline-acp-report-v1',
    'opencode': 'trusted-opencode-v2-acp-report-v1',
}
COPILOT_ACP_VERSION_ENV = 'APOLLO_COPILOT_ACP_VERSION'


def native_acp(harness):
    return harness in ACP_PROFILES


def native_pin(harness):
    if not native_acp(harness):
        return None
    value = os.environ.get('APOLLO_' + harness.upper() + '_ACP_VERSION', '')
    if not re.fullmatch(VERSION_TOKEN, value):
        return None
    # The OpenCode profile depends on V2 permission/policy vocabulary, in
    # particular websearch.use (2.2.6+). Do not apply it to V1 or previews.
    if harness == 'opencode':
        if not re.fullmatch(r'2\.\d{1,5}\.\d{1,5}', value):
            return None
        if tuple(map(int, value.split('.'))) < (2, 2, 6):
            return None
    return value


def copilot_pin():
    return native_pin('copilot')


def needs_native_profile(harness, job=None):
    return native_acp(harness) or (harness == 'claude' and
           (os.name == 'posix' or bool(job and 'native_profile' in job)))


def acp_scope(harness, env=None):
    """Bind the selected native launch settings without reading any key value or config file."""
    from tool_catalog.checks import digest

    if harness not in ACP_PROFILES:
        raise ValueError('Choose a supported ACP route.')
    env = os.environ if env is None else env
    paths = ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
             'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_STATE_HOME')
    options = ()
    if harness == 'copilot':
        paths += ('COPILOT_HOME', 'COPILOT_PROVIDERS_CONFIG')
        options = ('COPILOT_MODEL', 'COPILOT_PROVIDER_TYPE', 'COPILOT_PROVIDER_BASE_URL',
                   'COPILOT_GH_HOST', 'GH_HOST')
    elif harness == 'cline':
        options = ('CLINE_MODEL', 'CLINE_PROVIDER')
    selected = {key: env[key] for key in paths + options if key in env}
    invalid = [key for key in paths if selected.get(key) and not Path(selected[key]).is_absolute()]
    return dict(sha256=digest([harness, selected]), path_overrides=[key for key in paths if selected.get(key)],
                routing_overrides=[key for key in options if selected.get(key)], invalid_paths=invalid)


def invocation_profile(invocation):
    """Reconstruct the frozen profile from actual launch inputs, independently of discovery."""
    native = native_acp(invocation.kind)
    result = dict(profile=invocation.permission_profile, version=invocation.version,
                  executable_revision=invocation.executable_revision,
                  provider='native-defaults' if native else 'anthropic')
    if native:
        result['configuration_scope_sha256'] = acp_scope(invocation.kind, invocation.env)['sha256']
    return result


def native_profile(harness):
    """Metadata-only approval binding, not a native permission attestation."""
    if harness == 'claude':
        from . import claude

        if os.name != 'posix' or not claude_posix_opt_in():
            return None
        version, profile, provider = claude.VERSION, claude.PROFILE, 'anthropic'
    else:
        version, profile, provider = native_pin(harness), ACP_PROFILES.get(harness), 'native-defaults'
    if not version:
        return None
    executable = discover(harness)['executable']
    stamp = executable_stamp(executable) if executable else None
    if not stamp:
        return None
    result = dict(profile=profile, version=version, executable_revision=stamp, provider=provider)
    if native_acp(harness):
        scope = acp_scope(harness)
        if scope['invalid_paths']:
            return None
        result['configuration_scope_sha256'] = scope['sha256']
    return result


def copilot_profile():
    return native_profile('copilot')


def route_for(harness):
    route = ROUTES.get(harness)
    if native_pin(harness):
        return Route(harness, 'acp-v1', tuple(p for p in route.candidate_protocols if p != 'acp-v1'),
                     ('harness',), 'blocked', 'native')
    return route


def claude_posix_opt_in():
    from . import claude

    return os.environ.get("APOLLO_CLAUDE_POSIX_VERSION") == claude.VERSION


def describe(harness):
    route = route_for(harness)
    return route.describe() if route else None


def inventory(*, host=None, installations=None):
    """Metadata only, from the same resolver used by restricted dispatch.

    No process launch, model call, home-config parsing, credential retrieval or
    shared-service discovery. A missing OpenCode CLI says nothing about an
    independently running OpenChamber server.
    """
    from . import process

    host = process.capabilities() if host is None else host
    installations = {name: discover(name) for name in ROUTES} if installations is None else installations
    result = []
    for name in ROUTES:
        route = route_for(name)
        info = installations[name]
        label, mark, guide, setup = GUIDES[name]
        if info['status'] == 'invalid-override':
            state, reason = 'invalid-location', 'Check the explicit executable location. No fallback was used.'
        elif info['status'] == 'launcher-only':
            state, reason = 'launcher-only', 'Found a shell launcher, but no qualified native executable.'
        elif not info['executable']:
            state, reason = 'missing', 'Install the native CLI, then refresh. Desktop and IDE installations are not inferred.'
        elif route.active_protocol is None:
            state, reason = 'discovery-only', ('Found the CLI. Opt-in native ACP report route is disabled; see platform support.' if native_acp(name) else 'Found the CLI. Managed execution is not implemented for this harness yet.')
        elif not host['available']:
            state, reason = 'host-blocked', 'Found the CLI. Managed process lifecycle is unavailable on this host.'
        elif native_acp(name) and host['backend'] not in ('posix-process-group', 'windows-job'):
            state, reason = 'host-blocked', 'The opt-in ACP report route needs a supported local lifecycle.'
        elif native_acp(name):
            state, reason = 'check-required', ('Opt-in trusted native ACP report route. Native account, provider, settings and startup extensions remain operator-owned; no edit or MCP grant. Native qualification pending.')
        elif name == 'claude' and host['backend'] == 'posix-process-group' and not claude_posix_opt_in():
            state, reason = 'host-blocked', 'Found the CLI. This restricted Claude Code route still needs native policy qualification on this host.'
        elif name == 'claude' and host['backend'] == 'posix-process-group':
            state, reason = 'check-required', 'Opt-in restricted Claude report; API credential, managed-policy review and native qualification required.'
        else:
            state, reason = 'check-required', 'Restricted execution route exists. Verify the version, account and job permissions in the approved plan.'
        scope = acp_scope(name) if route.active_protocol == 'acp-v1' else None
        if scope and scope['invalid_paths'] and state == 'check-required':
            state = 'invalid-location'
            reason = 'Use absolute native paths for ' + ', '.join(scope['invalid_paths']) + ' and refresh.'
        result.append(dict(route.describe(), label=label, mark=mark, guide=guide, setup=setup,
                           configuration_scope=scope, executable_override='APOLLO_' + name.upper() + '_EXECUTABLE',
                           installation=info, state=state, reason=reason, version=None,
                           version_status='not-checked', account_status='not-checked', inference_status='not-checked',
                           activation=('APOLLO_' + name.upper() + '_ACP_VERSION' if native_acp(name) else
                                       'APOLLO_CLAUDE_POSIX_VERSION' if name == 'claude' and host['backend'] == 'posix-process-group' else None),
                           version_check_available=bool(info['executable'] and host['probe_available']),
                           extension_inventory='configured-sources' if name in ('codex', 'claude', 'copilot') else
                               'guidance-only' if name == 'cline' else 'settings-and-guidance',
                           provider_settings='existing-restricted' if name in ('codex', 'claude', 'copilot') else 'native-only'))
    return dict(host=host, harnesses=result,
                openchamber=dict(state='not-checked', via='opencode',
                                 reason='OpenCode CLI can be used directly through its opt-in ACP route. A separate OpenChamber UI or running server is not paired.'))


def executable_stamp(path):
    """Bind explicit probe consent to an observed file revision, not a command."""
    import hashlib
    import json
    try:
        target = Path(path)
        info = target.stat()
        if (not target.is_absolute() or not stat.S_ISREG(info.st_mode) or
                target.resolve(strict=True) != target):
            return None
        identity = [str(target), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    except (OSError, RuntimeError, ValueError):
        return None
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode('ascii')).hexdigest()


def expected_version(harness):
    # The actual restricted adapter owns its version pin. Discovery must not
    # introduce a second list that can drift or imply native qualification.
    from . import adapters, claude

    return {'codex': adapters.CODEX_VERSION, 'claude': claude.VERSION}.get(harness) or native_pin(harness)


def overview():
    """Public inventory with a revision-bound opt-in version-check token."""
    from .capabilities import route_manifest
    from . import adapters

    result = inventory()
    result['direct_routes'] = [direct_route()]
    for row in result['harnesses']:
        path = row['installation']['executable']
        stamp = executable_stamp(path) if path and row['version_check_available'] else None
        row['version_check_available'] = bool(stamp)
        row['version_stamp'] = stamp
        row['expected_version'] = expected_version(row['harness'])
        row['version_compatibility'] = 'not-checked'
        row['capability_check_available'] = bool(stamp and row['harness'] in ACP_CANDIDATES)
        row['runtime_contract'] = adapters.runtime_contract(row['harness'])
        row['capability_manifest'] = route_manifest(row)
        row['readiness'] = readiness_metadata(row)
        row['preflight_stamp'] = preflight_stamp(row)
        row['next_step'] = next_step(row)
        if row['harness'] == 'claude' and stamp:
            from . import native_inventory
            try:
                row['inventory_stamp'] = native_inventory.binding(stamp)
                row['inventory_source'] = native_inventory.location()[1]
            except ValueError:
                row['inventory_stamp'] = None
    return result


def direct_route():
    from . import adapters, direct

    revision = direct.account_revision()
    reason = ("The direct API runs a bounded local tool loop against the approved account route." if revision else
              "Set the direct account revision in the launching environment before previewing an approval.")
    return dict(harness="direct", label="Direct API", protocol=direct.PROFILE,
                expected_version=None, version_stamp=None, job_types=["harness", "edit"],
                state="check-required" if revision else "missing", reason=reason,
                runtime_contract=adapters.runtime_contract("direct"))


def next_step(row):
    """One local action. Never infer an account, entitlement or model response."""
    return {"missing": "install-guide", "invalid-location": "check-location",
            "launcher-only": "select-executable", "host-blocked": "check-platform",
            "discovery-only": "review-opt-in"}.get(row["state"],
                "check-runtime" if row.get("preflight_stamp") else "refresh")


def preflight_stamp(row):
    from tool_catalog.checks import digest
    if row["state"] != "check-required" or not row.get("version_stamp"):
        return None
    return digest({key: row.get(key) for key in ("harness", "protocol", "expected_version",
                   "version_stamp", "configuration_scope", "authentication", "job_types")})


def codex_observation(db, stamp):
    """Read fixed local evidence only for the currently selected installation."""
    import json

    if not stamp or not db.execute("SELECT 1 FROM sqlite_master WHERE name='codex_compatibility' "
                                   "AND type='table'").fetchone():
        return None
    row = db.execute("SELECT observation FROM codex_compatibility WHERE id=1 AND executable_revision=?", (stamp,)).fetchone()
    if row:
        try:
            value = json.loads(row[0])
            operations = value.get("operations") if isinstance(value, dict) else None
            states = {"compatible", "unqualified", "incompatible", "unavailable", "changed", "unknown"}
            if (isinstance(operations, dict) and (value.get("version") is None or isinstance(value.get("version"), str)) and
                    all(isinstance(item, dict) and isinstance(item.get("status"), str) and item["status"] in states and
                        (item.get("reason") is None or isinstance(item["reason"], str)) for item in operations.values())):
                return value
        except (ValueError, TypeError):
            pass
    return None


def remember_codex_observation(project, stamp, report):
    """Persist consented diagnostic metadata in a prepared project."""
    import json
    from team_builder.store import database
    from . import adapters

    operations = report.get("operations")
    if project is None or not isinstance(operations, dict) or adapters.codex_executable_revision() != stamp:
        return
    # A standalone preflight can run outside any prepared project.
    with database(project, read_only=True) as db:
        prepared = db.execute("SELECT 1 FROM sqlite_master WHERE name='tickets' AND type='table'").fetchone()
    if not prepared:
        return
    value = dict(version=report["version"], operations={name: dict(status=row["status"], reason=row["reason"])
                                                      for name, row in operations.items()})
    with database(project) as db:
        db.execute("CREATE TABLE IF NOT EXISTS codex_compatibility (id INTEGER PRIMARY KEY CHECK(id=1), "
                   "executable_revision TEXT NOT NULL, observation TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO codex_compatibility VALUES (1, ?, ?)", (stamp, json.dumps(value)))


def preflight(project, harness, stamp, approved, *, expected_identity=None):
    """Share the dispatch probe. Never prepare a job, decrypt a saved key or send a turn."""
    from . import adapters
    if approved is not True or not isinstance(harness, str) or harness not in ROUTES or not stamp:
        raise ValueError("Select a managed route and approve its local preflight.")

    def current():
        row = next(item for item in overview()["harnesses"] if item["harness"] == harness)
        if row["preflight_stamp"] != stamp:
            raise ValueError("Installation or route changed. Refresh Integrations.")
        return row

    row = current()
    report = adapters.probe_adapter(harness, cwd=project, expected_stamp=row["version_stamp"],
                                    expected_identity=expected_identity)
    current()
    version = report.get("version")
    matches = version == row["expected_version"]
    if harness == "codex" and "operations" in report:
        matches = any(adapters.codex_profile(report, operation) for operation in adapters.CODEX_OPERATIONS)
        try:
            remember_codex_observation(project, row["version_stamp"], report)
        except ValueError:
            pass  # A standalone diagnostic does not prepare a project.
    ready = report["ready"] and matches
    account = ("local-sign-in" if ready and harness == "codex" and report.get("login") == "chatgpt"
               else "native-unverified" if native_acp(harness) else "not-verified")
    return dict(harness=harness, preflight_stamp=stamp, protocol=row["protocol"],
                version=version, version_stamp=row["version_stamp"], expected_version=row["expected_version"],
                version_status="observed" if version else "unknown",
                version_compatibility="unknown" if not version else
                    "matches-pin" if matches else "mismatch",
                account=account, credential=report.get("credential", "not-checked"),
                state="local-checks-passed" if ready else "blocked",
                inference="not-verified", permissions="per-job-approval-required",
                **({"operations": report.get("operations", {})} if harness == "codex" else {}),
                note=report.get("reason") or ("Local checks passed. Review job access and costs before approval."
                     if ready else "Check the selected installation and version."))


def readiness_metadata(row):
    """Metadata-only dimensions; a configured route never means ready to run."""
    return dict(installation=row['state'], protocol=row['protocol'],
                version='not-checked', account='not-checked', credential='not-checked',
                inference='not-verified', permissions='per-job-approval-required',
                managed='checks-required' if row['state'] == 'check-required' else 'blocked')


def runtime_preview(settings, job_kind='harness'):
    """Check an explicit hypothetical seat request against the active route.

    No native launch, config file parsing, credential retrieval, persistence or
    approval. Return separate requested-setting and installation dispositions.
    """
    from . import adapters

    fields = ('harness', 'provider', 'model', 'reasoning')
    if (not isinstance(settings, dict) or set(settings).difference(fields) or
            any(not isinstance(value, str) or len(value) > 160 or not value.strip() or
                any(ord(c) < 32 or ord(c) == 127 for c in value) for value in settings.values())):
        raise ValueError('Choose valid runtime settings.')
    if job_kind not in ('harness', 'edit'):
        raise ValueError('Choose report or scoped edit for a native runtime check.')
    requested = {key: settings[key].strip() if key in settings else None for key in fields}
    kind = requested['harness']
    problem = adapters.runtime_problem(requested, job_kind=job_kind)
    row = direct_route() if kind == "direct" else next((item for item in overview()['harnesses'] if item['harness'] == kind), None)
    route_problem = None
    if row:
        if row['state'] != 'check-required':
            route_problem = row['reason']
        elif job_kind not in row['job_types']:
            route_problem = 'The current Apollo route does not implement this job type.'
    else:
        route_problem = 'No supported local route selected.'
    return dict(schema_version=1, harness=kind if row else None, job_kind=job_kind,
                settings_state='blocked' if problem else 'compatible-request', settings_reason=problem,
                route_state=row['state'] if row else 'unsupported', route_reason=route_problem,
                protocol=row['protocol'] if row else None, expected_version=row['expected_version'] if row else None,
                executable_revision=row['version_stamp'] if row else None,
                status='blocked' if problem or route_problem else 'checks-required',
                readiness=row.get('readiness') if row else None,
                observed=dict(provider=None, model=None, reasoning=None, account=None),
                note=('Request and approved account reference metadata only. The direct API key is checked at Start.'
                      if kind == 'direct' else 'Request and installation metadata only. No account, model access, native permissions or inference verified; approve and check the actual job separately.'))


def credential_check(project, harness, approved, *, expected_identity=None):
    """An explicit metadata-only check of the existing restricted API route.

    Other native accounts are not inferred from environment variables. Never
    select ciphertext, decrypt a key, query native accounts or launch a CLI.
    """
    from . import claude, provider_keys

    if harness != 'claude' or approved is not True:
        raise ValueError('Approve a metadata check of the restricted Claude API credential route.')
    try:
        source, _ = claude.credential_selection(project, expected_identity=expected_identity)
    except provider_keys.ProviderKeyUnavailable:
        state, source = 'unavailable', None
    else:
        state = 'present' if source else 'missing'
    return dict(harness=harness, credential_state=state, source=source,
                account='not-checked', inference='not-verified',
                note='Credential metadata only. Presence does not verify key validity, account, entitlement or billing.')


def diagnostic_environment(root):
    """Disposable configuration for explicitly approved diagnostic processes.

    This is deliberately not the environment for an authenticated managed run.
    Native processes still have their OS account's filesystem/network access.
    Keep only platform startup essentials, safe absolute search paths and
    disposable home/config/cache locations; never copy native credentials.
    """
    root = Path(root).resolve(strict=True)
    home = root / 'home'
    home.mkdir(mode=0o700)
    directories = {name: home / subdir for name, subdir in (
        ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
        ('XDG_DATA_HOME', 'data'), ('XDG_STATE_HOME', 'state'),
        ('XDG_RUNTIME_DIR', 'runtime'), ('CODEX_HOME', 'codex'),
        ('CLAUDE_CONFIG_DIR', 'claude'))}
    if os.name == 'nt':
        directories.update(APPDATA=home / 'roaming', LOCALAPPDATA=home / 'local')
    for directory in directories.values():
        directory.mkdir(mode=0o700)
    keys = {'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM'}
    if os.name == 'nt':
        keys.update(('SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'PATHEXT', 'PROGRAMDATA'))
    env = {key: os.environ[key] for key in os.environ if key.upper() in keys}
    env.update({key: str(value) for key, value in directories.items()})
    env["COPILOT_AUTO_UPDATE"] = "false"
    env.update(HOME=str(home), TMPDIR=str(root), TMP=str(root), TEMP=str(root),
               PATH=os.pathsep.join(map(str, search_directories())))
    if os.name == 'nt':
        env.update(USERPROFILE=str(home), HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):])
    return env


def observed_version(harness, check):
    """One conservative parser for observations and the restricted route pin.

    Existing active routes require their exact vendor-specific version line.
    Candidate-only harnesses have no qualified pin; their observation is not
    identity, authorization or compatibility evidence.
    """
    if check is None or check.returncode != 0:
        return None
    stdout, stderr = check.stdout.strip(), check.stderr.strip()
    if harness in ('codex', 'claude'):
        if stderr:
            return None
        token = '(' + VERSION_TOKEN + ')'
        pattern = (r'codex-cli ' + token if harness == 'codex' else
                   token + r' \(Claude Code\)')
        match = re.fullmatch(pattern, stdout)
        return match.group(1) if match else None
    lines = [line.strip() for line in (stdout + '\n' + stderr).splitlines() if line.strip()]
    if len(lines) != 1 or len(lines[0]) > 200 or not re.fullmatch(r'[A-Za-z0-9 .()+_-]+', lines[0]):
        return None
    matches = VERSION.findall(lines[0])
    return matches[0] if len(matches) == 1 else None


def version_check(harness, stamp, approved):
    """Only a selected installed CLI's fixed --version command. No raw output.

    The stamp detects ordinary replacement/configuration drift, not malicious
    same-user modification during launch. POSIX supervision is explicitly for
    trusted probes, never managed execution or a sandbox.
    """
    from . import adapters, process

    if not isinstance(harness, str) or harness not in ROUTES or approved is not True or not isinstance(stamp, str):
        raise ValueError('Choose a detected harness and approve its local version check.')
    info = discover(harness)
    executable = info['executable']
    if not executable or executable_stamp(executable) != stamp or not process.capabilities()['probe_available']:
        raise ValueError('The installation or host capability changed. Refresh Integrations before checking.')
    expected = expected_version(harness)
    protocol = route_for(harness).active_protocol
    # No native home/config or inherited provider environment for an explicit
    # version-only diagnostic. This does not sandbox a trusted executable.
    drift = False
    try:
        with tempfile.TemporaryDirectory(prefix='apollo-version-') as directory:
            root = Path(directory).resolve(strict=True)
            work = root / 'work'
            work.mkdir(mode=0o700)
            env = diagnostic_environment(root)
            if discover(harness)['executable'] != executable or executable_stamp(executable) != stamp:
                drift = True
                raise ValueError('The installation changed before the check. Refresh Integrations.')
            check = adapters._probe([executable, '--version'], work, env=env, trusted_posix=True)
    except (OSError, ValueError):
        check = None
    if drift or executable_stamp(executable) != stamp or discover(harness)['executable'] != executable:
        raise ValueError('The installation changed during the check. Refresh Integrations.')
    version = observed_version(harness, check)
    if expected_version(harness) != expected or route_for(harness).active_protocol != protocol:
        raise ValueError('The route changed during the check. Refresh Integrations.')
    matches = adapters.codex_reviewed_version(version) if harness == 'codex' else version == expected
    compatibility = ('unknown' if not version else 'unqualified' if not expected else
                     'matches-pin' if matches else 'mismatch')
    return dict(harness=harness, version_stamp=stamp, version=version,
                expected_version=expected, protocol=protocol,
                version_status='observed' if version else 'unknown', version_compatibility=compatibility,
                note='CLI version only; authentication, model access and managed readiness remain unverified.')


def capability_check(harness, stamp, approved):
    """Explicit, revision-bound ACP startup diagnostic, not account inspection."""
    from . import acp_stdio, capabilities, process

    if (not isinstance(harness, str) or harness not in ACP_CANDIDATES or approved is not True
            or not isinstance(stamp, str)):
        raise ValueError('Choose an ACP candidate and approve its local startup check.')
    executable = discover(harness)['executable']
    if (not executable or executable_stamp(executable) != stamp
            or not process.capabilities()['probe_available']):
        raise ValueError('The installation or host capability changed. Refresh Integrations before checking.')
    observation = acp_stdio.native_handshake(harness, approved=True, expected_stamp=stamp)
    if discover(harness)['executable'] != executable or executable_stamp(executable) != stamp:
        raise ValueError('The installation changed during the check. Refresh Integrations.')
    values = observation.capabilities if observation.state == 'initialized' else None
    return dict(schema_version=capabilities.SCHEMA_VERSION, harness=harness, version_stamp=stamp,
                protocol='acp-v1', observed_version=None, checked_at=capabilities.timestamp(),
                probe_state=observation.state,
                state='observed' if isinstance(values, dict) else 'unknown',
                advertisements=capabilities.acp_advertisement(values if isinstance(values, dict) else {}),
                completeness='initialize-only',
                note='Disposable startup check only. Native account, model, extensions and managed readiness remain unverified.')
