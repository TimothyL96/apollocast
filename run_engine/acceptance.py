"""Versioned fixed guidance for source-blind acceptance jobs."""

LEGACY_PROTOCOL = "codex-tool-free-turn@1"
DEFAULT_PROTOCOL = LEGACY_PROTOCOL
# Published protocols keep their exact prompt text so historical evidence remains verifiable.
INSTRUCTIONS = {
    LEGACY_PROTOCOL: "Evaluate the approved intent using only the supplied observed outputs. "
                     "Report what they support and any evidence you lack. A human records the verdict.",
}


def instructions(job):
    protocol = job.get("acceptance_protocol")
    known = INSTRUCTIONS.get(protocol) if isinstance(protocol, str) else None
    if known is None:
        raise ValueError("Approve a supported source-blind acceptance protocol")
    if protocol == LEGACY_PROTOCOL and "acceptance_instructions" not in job:
        return known  # Earlier approved jobs carried the protocol without its fixed text.
    pinned = job.get("acceptance_instructions")
    if pinned != known:
        raise ValueError("The fixed source-blind instructions differ from the approved protocol")
    return pinned
