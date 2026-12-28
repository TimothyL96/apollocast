"""Versioned read-only capability evidence; never an admission or grant input.

A native advertisement, an Apollo route contract and an observation have
separate meanings. Unknown is deliberately not false (or ready).
"""

from datetime import datetime, timezone

from tool_catalog.checks import HASH, digest, validate


SCHEMA_VERSION = 1
DIMENSIONS = ('configured', 'enabled', 'connected', 'model_visible', 'authorized', 'observed')
ACP_CATEGORIES = ('model', 'mode', 'thought_level', 'model_config', 'speed')
ACP_STARTUP_FLAGS = ('load_session', 'mcp_http', 'mcp_sse', 'auth_methods_advertised',
                     'resume_session', 'close_session', 'additional_directories',
                     'system_prompt_append', 'system_prompt_override', 'steer')
MAX_OPTION_ENTRIES = 128


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def fact(state, source, **details):
    return dict(state=state, source=source, **details)


def route_manifest(row):
    """Implemented Apollo surface only; native standalone behavior is unknown."""
    source = 'apollo-route-contract'
    protocol = row['protocol']
    contract = {'report': 'harness' in row['job_types'], 'scoped_edit': 'edit' in row['job_types'],
                'native_csv_grant': row['native_mcp'] == 'exact-csv-grant',
                'cold_session': bool(protocol), 'cancel': bool(protocol),
                'resume': False, 'fork': False, 'compact': False, 'steer': False,
                'external_mcp_grant': False, 'native_skill_grant': False,
                'arbitrary_command': False, 'native_child_control': False}
    controls = {}
    for name, implemented in contract.items():
        state = ('unsupported' if not implemented else
                 'eligible' if row['state'] == 'check-required' else 'blocked')
        controls[name] = fact(state, source)
    if row['harness'] == 'claude' and contract['report']:
        from . import native_skill
        controls['native_skill_grant'] = (controls['report'].copy() if native_skill.enabled()
                                          else fact('blocked', 'native-skill-opt-in-required'))
    if protocol == 'acp-v1':
        from . import native_sessions
        reviewed = native_sessions.operations(row['harness'], row.get('expected_version'))
        for operation in ('steer', 'resume'):
            if operation in reviewed:
                controls[operation] = fact('eligible' if row['state'] == 'check-required' else 'blocked',
                                           'reviewed-native-operation')
    # Neither a configured pin nor protocol support qualifies observation of a
    # model, account, session, context/cache/usage or native extension list.
    resources = {name: fact('unknown', 'not-inspected') for name in
                 ('plugins', 'skills', 'connectors', 'models', 'instructions', 'native_tools',
                  'provider_connections', 'session_metadata', 'usage', 'context', 'cache', 'child_sessions')}
    resources['mcp_servers'] = fact('uninspected' if row['extension_inventory'] == 'configured-sources'
                                    else 'unknown', 'consented-file-fallback' if
                                    row['extension_inventory'] == 'configured-sources' else 'not-inspected')
    availability = {name: fact('unknown', 'not-inspected') for name in DIMENSIONS}
    availability['configured'] = fact('unknown', 'native-settings-not-inspected')
    availability['enabled'] = fact('eligible' if row['state'] == 'check-required' else 'blocked', source)
    availability['authorized'] = fact('not-granted', 'per-job-approval-required')
    return dict(schema_version=SCHEMA_VERSION,
                identity=dict(harness=row['harness'], surface='cli', protocol=protocol,
                              executable_revision=row.get('version_stamp'), expected_version=row.get('expected_version'),
                              observed_version=row.get('version'), qualification=row['qualification']),
                availability=availability, resources=resources, controls=controls,
                provider=dict(connection=row['harness'] + ':cli', relationship='unknown',
                              billing='unknown', requested_billing_route=('metered API' if row['harness'] == 'claude' else
                              'native sign-in' if row['harness'] == 'codex' else None),
                              source='native-account-not-inspected'),
                completeness='partial')


def advertisement(values, names, source):
    return {name: fact('advertised' if values.get(name) is True else
                       'not-advertised' if values.get(name) is False else 'unknown', source)
            for name in names}


def acp_advertisement(values):
    """Fixed typed projection of the initialize response, not raw vendor data."""
    return advertisement(values, ACP_STARTUP_FLAGS, 'acp-initialize')


def acp_lifecycle(advertised):
    """Only documented v1 optional capabilities; no lifecycle operation is enabled."""
    session = advertised.get('sessionCapabilities', {})
    if not isinstance(session, dict):
        return {name: None for name in ACP_STARTUP_FLAGS[4:]}

    def present(document, key):
        if key not in document:
            return False
        return True if isinstance(document[key], dict) else None

    prompt = session.get('systemPrompt', {})
    append = present(session, 'systemPrompt')
    modes = prompt.get('mode', {}) if isinstance(prompt, dict) else None
    return dict(resume_session=present(session, 'resume'), close_session=present(session, 'close'),
                additional_directories=present(session, 'additionalDirectories'),
                system_prompt_append=append,
                system_prompt_override=present(modes, 'override') if isinstance(modes, dict) and append is not None else None)


def acp_option_counts(options):
    """Bounded shape/count projection, never retain option IDs, labels or values.

    Count only one well-formed select control per known category. Groups must
    not be mixed with flat choices. Missing, malformed or ambiguous is unknown.
    This is a session advertisement, not proof of account/model entitlement.
    """
    result = {name: None for name in ACP_CATEGORIES}
    if not isinstance(options, list) or len(options) > MAX_OPTION_ENTRIES:
        return result
    for category in ACP_CATEGORIES:
        matches = [item for item in options if isinstance(item, dict) and item.get('category') == category]
        if len(matches) != 1 or matches[0].get('type') != 'select':
            continue
        choices = matches[0].get('options')
        if not isinstance(choices, list) or len(choices) > MAX_OPTION_ENTRIES or not all(isinstance(choice, dict) for choice in choices):
            continue
        groups = ['options' in choice for choice in choices]
        if any(groups):
            if not all(groups) or any(not isinstance(choice.get('options'), list) for choice in choices):
                continue
            if sum(len(choice['options']) for choice in choices) > MAX_OPTION_ENTRIES:
                continue
            choices = [entry for choice in choices for entry in choice['options']]
        if len(choices) > MAX_OPTION_ENTRIES or not all(isinstance(choice, dict) and isinstance(choice.get('value'), str)
                and bool(choice['value']) and isinstance(choice.get('name'), str) and 'options' not in choice for choice in choices):
            continue
        values = {choice['value'] for choice in choices}
        if len(values) == len(choices):
            result[category] = len(choices)
    return result


def acp_session_observation(invocation, values):
    """Attempt-local metadata from an already admitted, completed report."""
    return dict(schema_version=SCHEMA_VERSION, harness=invocation.kind, surface='cli',
                protocol=invocation.protocol, version=invocation.version,
                executable_revision=invocation.executable_revision, profile=invocation.permission_profile,
                observed_at=timestamp(), completeness='selected-advertisements-only',
                initialize=acp_advertisement(values),
                session=advertisement(values, ('config_options_advertised', 'model_option_advertised',
                    'mode_option_advertised', 'thought_level_option_advertised',
                    'legacy_models_advertised', 'legacy_modes_advertised'), 'acp-session-new'),
                option_counts={name: count if type(count) is int and 0 <= count <= MAX_OPTION_ENTRIES else None
                               for name in ACP_CATEGORIES for count in [values.get('option_counts', {}).get(name)
                                   if isinstance(values.get('option_counts'), dict) else None]},
                usage_update=fact('observed' if values.get('usage_update_observed') is True else 'unknown', 'acp-session-update'),
                requested_options={name: "matched" if values.get("requested_options", {}).get(name) == "matched"
                                   else "unknown" for name in ("model", "thought_level")},
                effective_model='unknown', effective_account='unknown', tool_visibility='unknown')


def mcp_manifest(sources):
    """Preserve one registration per source and never resolve native precedence.

    Endpoint evidence is a separate unauthenticated observation, not a native
    connection, model-visible tool list or execution grant.
    """
    records = []
    coverage = []
    by_name = {}
    for source in sources:
        inspection = source.get('inspection')
        freshness = source.get('freshness', 'uninspected')
        state = inspection['state'] if inspection else 'uninspected'
        coverage.append(dict(source=source['id'], harness=source['harness'], scope=source['scope'],
                             state=state, freshness=freshness))
        for server in inspection.get('servers', []) if inspection else ():
            name = server['name']
            identity = dict(harness=source['harness'], surface='cli', source=source['id'],
                            scope=source['scope'], name=name, kind='mcp-registration')
            current = freshness == 'current'
            enabled = server.get('enabled')
            observation = server.get('check')
            item = dict(identity=identity, provenance=dict(method='consented-file-fallback',
                        source=source['id'], revision=inspection.get('source_revision'),
                        inspected_at=inspection.get('inspected_at'), freshness=freshness),
                        availability=dict(configured=fact('yes' if current else 'unknown', source['id']),
                            enabled=fact(('yes' if enabled is True else 'disabled' if enabled is False else 'unknown')
                                         if current else 'unknown', source['id']),
                            connected=fact('unknown', 'native-session-not-inspected'),
                            model_visible=fact('unknown', 'native-session-not-inspected'),
                            authorized=fact('not-granted', 'external-inventory-not-attachable'),
                            observed=fact('unknown', 'no-managed-call-evidence')),
                        transport=server['transport'], declared_tools=server.get('declared_tools') if current else None,
                        tool_filters=server.get('tool_filters') if current else None,
                        endpoint_observation=observation if current else None,
                        precedence='unknown', completeness='partial')
            records.append(item)
            by_name.setdefault((source['harness'], name), []).append(item)
    for items in by_name.values():
        for item in items:
            peers = [peer for peer in items if peer['identity']['source'] != item['identity']['source']]
            item['possible_conflicts'] = [peer['identity']['source'] for peer in peers
                if item['provenance']['freshness'] == peer['provenance']['freshness'] == 'current']
            item['historical_overlaps'] = [peer['identity']['source'] for peer in peers
                if item['provenance']['freshness'] != 'current' or peer['provenance']['freshness'] != 'current']
    return dict(schema_version=SCHEMA_VERSION, coverage=coverage, registrations=records,
                completeness='partial')


def direct_tool_contract(job):
    from . import direct

    source = 'frozen-direct-adapter'
    pin = job['direct'].get('tools_sha256')
    try:
        validate(HASH, pin, 'Direct tool contract digest')
    except ValueError:
        return fact('unverified', source)
    schemas = direct.tool_schemas(job)
    if digest(schemas) != pin:
        return fact('changed', source, sha256=pin)
    return fact('pending-plan-approval' if schemas else 'not-granted', source,
                sha256=pin, names=[tool['name'] for tool in schemas])


def job_manifest(job, seat, report):
    """Explain the frozen selection and existing preflight; never grant access.

    Catalog identities are not native registration names. A prepared grant
    is not a dispatch, and a native report preflight is not observed use.
    """
    native = job['kind'] != 'tool' and 'merge' not in job
    direct = native and 'direct' in job
    route = ('direct' if direct else 'native' if native else 'catalog' if job['kind'] == 'tool' else 'reconstruction')
    selected = []
    for pin in report.get('tools', []):
        grant = pin.get('grant')
        state = ('saved-seat' if grant == 'saved-seat' else 'prepared-job' if grant == 'prepared-job' else
                 'exact-input-pending-plan-approval' if grant == 'exact attempt input' else
                 'not-granted' if grant in ('missing', 'native route unavailable') else 'unknown')
        selected.append(dict(identity=dict(kind='catalog-tool', ref=pin['ref'], sha256=pin.get('sha256')),
            implementation='native-scoped-mcp' if native and job.get('mcp', {}).get('tool') == pin['ref'] else
                           'local-catalog' if not native else 'native-unavailable',
            input_sha256=pin.get('input_sha256'),
            availability=dict(configured=fact('yes' if pin.get('status') == 'verified' else 'unknown', 'catalog-pin'),
                enabled=fact('eligible' if report.get('ready') and state not in ('not-granted', 'unknown') else 'blocked', 'job-preflight'),
                connected=fact('unknown' if native else 'not-applicable', 'no-native-session' if native else 'local-catalog'),
                model_visible=fact('unknown' if native else 'not-applicable', 'no-native-session' if native else 'local-catalog'),
                authorized=fact(state, 'job-grant-check'), observed=fact('unknown', 'no-attempt-in-preview'))))
    controls = dict(external_mcp=fact('not-granted', 'no-attachable-inventory-grant'),
                    native_skill=fact('not-granted', 'no-native-skill-grant'),
                    arbitrary_command=fact('not-granted', 'no-arbitrary-command-grant'),
                    git_push=fact('not-granted', 'no-push-grant'))
    if native and 'navigation' in job:
        nav = job['navigation']
        controls['navigation'] = fact(
            'exact-input-pending-plan-approval' if report.get('ready') else 'blocked',
            'frozen-navigation', delivery=nav['delivery'], sha256=nav['sha256'])
    if native and 'native_skill' in job:
        skill = job['native_skill']
        controls['native_skill'] = fact(
            'exact-input-pending-plan-approval' if report.get('ready') else 'blocked',
            'frozen-report-skill', sha256=skill['sha256'])
    if direct:
        controls['scoped_local_tools'] = direct_tool_contract(job)
    guidance = job.get('guidance') if native else None
    pending = report.get('status') == 'checks-required' and not report.get('approval_blocked')
    return dict(schema_version=SCHEMA_VERSION, route=route, job=job['id'], seat=job['seat'],
                harness=seat.get('effective', {}).get('harness') if native else None,
                readiness='eligible' if report.get('ready') else 'checks-required' if pending else 'held',
                plan_authority='approval-required; dispatch rechecks current inputs', tools=selected,
                controls=controls, ambient_native='unknown' if native and not direct else 'not-applicable',
                omitted_seat_tools=[ref for ref in seat.get('tools', [])
                    if ref not in {pin['identity']['ref'] for pin in selected}],
                guidance=dict(delivery=guidance['delivery'] if guidance else None,
                    resources=len(guidance['resources']) if guidance else 0,
                    native_activation='unverified' if guidance else 'not-selected',
                    role_text='selected' if native and ('role_instructions' in job.get('context', {}).get('effective', []) or
                        bool(job.get('seat_instructions'))) else 'not-established',
                    precedence='native-policy-not-resolved'),
                completeness='partial')
