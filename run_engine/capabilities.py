"""Versioned read-only capability evidence; never an admission or grant input.

A native advertisement, an Apollo route contract and an observation have
separate meanings. Unknown is deliberately not false (or ready).
"""

from datetime import datetime, timezone


SCHEMA_VERSION = 1
DIMENSIONS = ('configured', 'enabled', 'connected', 'model_visible', 'authorized', 'observed')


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
    return advertisement(values, ('load_session', 'mcp_http', 'mcp_sse', 'auth_methods_advertised'),
                         'acp-initialize')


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
        peers = [item['identity']['source'] for item in items]
        for item in items:
            item['possible_conflicts'] = [peer for peer in peers if peer != item['identity']['source']]
    return dict(schema_version=SCHEMA_VERSION, coverage=coverage, registrations=records,
                completeness='partial')
