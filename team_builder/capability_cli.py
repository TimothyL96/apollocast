"""Headless bindings for the same consent-scoped metadata and guidance actions."""
import json

from . import mcp_inventory, native_catalog, runs, shared_guidance
from .app import read_document

# Endpoint checks are intentionally not included: this command never starts
# a native process, opens a network connection or applies native settings.
ACTIONS = {**native_catalog.REQUESTS, **shared_guidance.REQUESTS,
           **{key: fields for key, fields in mcp_inventory.REQUESTS.items() if key != 'mcp-check'}}


def configure(parser, command):
    parser.add_argument('action', choices=sorted(ACTIONS))
    parser.add_argument('--file', metavar='JSON', help='exact request JSON or - for stdin; include explicit approved:true where required')


def execute(args, project):
    fields = ACTIONS[args.action]
    if fields and args.file is None:
        raise ValueError('Provide the exact request JSON with --file')
    # Match web request bounds (including authoring); use the same validators.
    limit = 192 * 1024 if args.action.startswith('shared-guidance') else 4096
    payload = read_document(args.file, limit=limit) if args.file is not None else {}
    if not isinstance(payload, dict) or set(payload) != set(fields):
        raise ValueError('Unexpected capability request fields')
    result = runs.perform(project, args.action, payload)
    print(json.dumps(result, ensure_ascii=True))
