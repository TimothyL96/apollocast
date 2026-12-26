"""Credential management for the explicitly selected project and billing route."""

import json
import os

from run_engine import claude, provider_keys


class InvalidRequest(ValueError):
    pass


def decode_request(data):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise InvalidRequest("Each provider settings field must appear once.")
        return obj

    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def status(project, *, expected_identity):
    saved = provider_keys.status(project, expected_identity=expected_identity)
    # Presence is a metadata signal. Reading the environment value is reserved for dispatch.
    env_present = any(name == claude.CREDENTIAL for name in os.environ)
    credential = "present" if env_present else "not detected"
    if saved["stored"]:
        credential = "stored"
    return dict(providers=[
        dict(id="chatgpt", name="ChatGPT", route="Codex", credential="managed by harness",
             manageable=False, stored=False, revision=None,
             help="Use the existing ChatGPT sign-in in Codex. Checking provider settings makes no model request."),
        dict(id="anthropic", name="Anthropic Console", route="Claude Code", credential=credential,
             manageable=saved["supported"], stored=saved["stored"], revision=saved["revision"],
             endpoint=claude.ENDPOINT,
             selection="Saved project key" if saved["stored"] else "Runtime environment" if env_present else "Unavailable",
             environment_present=env_present,
             help=(f"The plan binds this project’s saved key revision when one is present. "
                   f"Select a new preview after changing the key or switching to {claude.CREDENTIAL}."
                   if saved["supported"] else
                   f"Apollo does not store API keys on this host. The existing restricted route uses "
                   f"{claude.CREDENTIAL} from the runtime environment once execution is qualified.")),
        dict(id="copilot", name="GitHub Copilot", route="GitHub Copilot CLI", credential="unknown",
             manageable=False, stored=False, revision=None,
             help="Manage sign-in through Copilot CLI. Apollo Cast currently supports executable discovery."),
    ])


def perform(project, action, args, *, expected_identity):
    if not isinstance(args, dict):
        raise InvalidRequest("Expected a provider settings request.")
    if action == "status" and not args:
        return status(project, expected_identity=expected_identity)
    fields = {"provider", "expected_revision", "approved"}
    if action == "save":
        fields.add("key")
    if action not in ("save", "forget") or args.keys() != fields:
        raise InvalidRequest("Unexpected provider settings fields.")
    if args["provider"] != "anthropic" or args["approved"] is not True:
        raise InvalidRequest("Choose the Anthropic provider and approve this change.")
    revision = args["expected_revision"]
    if revision is not None and not (isinstance(revision, str) and len(revision) == 32 and
                                     all(char in "0123456789abcdef" for char in revision)):
        raise InvalidRequest("Refresh Provider access before changing the saved key.")
    if action == "save":
        provider_keys.save(project, args.pop("key"), revision, expected_identity=expected_identity)
    else:
        if revision is None:
            raise InvalidRequest("Select the saved project key before removing it.")
        provider_keys.forget(project, revision, expected_identity=expected_identity)
    return status(project, expected_identity=expected_identity)
