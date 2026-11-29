"""Render a small, shareable projection of an exact approved review."""

from collections import Counter

from tool_catalog.checks import CSV_ROWS, SCOPE


MAX_EXPORT = 96 * 1024
DISPLAYED_REFERENCES = 2


def outcomes(observation, read_receipt):
    if not observation:
        return "No executed observation"
    if "patch" in observation:
        patch = observation["patch"]
        return f"Patch SHA-256 `{patch['sha256']}` ({patch['bytes']} bytes), receipt `{patch['id']}`"
    report_note = ""
    if "report" in observation:
        report = observation["report"]
        report_note = f"Report SHA-256 `{report['sha256']}` ({report['bytes']} bytes)"
        if "receipt" not in observation:
            return report_note
    receipt = observation["receipt"]
    note = f"Tool `{receipt['tool']}` {receipt['disposition']}, receipt `{receipt['id']}`"
    fields = {CSV_ROWS: ("expected", "observed", "missing", "unexpected", "duplicates"),
              SCOPE: ("changed", "outside")}.get(receipt["tool"])
    if fields:
        if observation.get("details_omitted"):
            receipt = read_receipt(receipt["id"])
        counts = [f"{len(receipt['outputs'][field])} {field}" for field in fields]
        note += " (" + ", ".join(counts) + ")"
    if "mcp" in observation:
        count = len(observation["mcp"]["denials"])
        return f"{report_note}. {note}. Recorded {count} refused native calls"
    return note


def render(report, read_receipt):
    reviewed = report["handoff"]
    assignment = reviewed["assignment"]
    states = Counter(job["state"] for job in reviewed["jobs"].values())
    summary = ", ".join(f"{count} {state}" for state, count in sorted(states.items()))
    joins = reviewed["join"]
    fresh = len(joins["received"])
    carried = sum(len(join["received"]) for join in joins.get("carried", {}).values())
    receipt_summary = f"{fresh} current run receipts" if carried else f"{fresh} verified scheduled tool receipts"
    if carried:
        receipt_summary += f" and {carried} carried receipts"
    lines = ["# Approved run handoff", "",
             f"- Local assignment `{assignment['id']}`, revision {assignment['revision']}",
             f"- Approved run plan SHA-256 `{reviewed['run']}`",
             f"- Independently approved handoff SHA-256 `{report['handoff_id']}`",
             f"- Committed revision `{reviewed['commit']}`",
             f"- Evidence generation `{reviewed['evidence_revision']}`",
             f"- Run outcome **{reviewed['state']}** ({summary})",
             f"- Receipt join **{joins['disposition']}** ({receipt_summary})",
             "- Human decision **approved**, recorded as a local operator declaration",
             "- Monetary model cost **unknown**", "", "## Verified criteria", "",
             "| Criterion | Result | Evidence jobs |", "| --- | --- | --- |"]

    for item in reviewed["criteria"]:
        jobs = item["evidence"]
        references = ", ".join(f"`{key}`" for key in jobs[:DISPLAYED_REFERENCES])
        if len(jobs) > DISPLAYED_REFERENCES:
            references += f" and {len(jobs) - DISPLAYED_REFERENCES} more"
        lines.append(f"| `{item['id']}` | **{item['state']}** | {references} |")

    lines.extend(["", "## Observed job outcomes", ""])
    for key, job in reviewed["jobs"].items():
        detail = outcomes(job["observation"], read_receipt)
        if "origin" in job:
            origin = job["origin"]
            detail += f". Carried from run `{origin['run']}`, attempt `{origin['attempt']}`"
        lines.append(f"- `{key}` **{job['state']}**. {detail}.")

    if "amendment" in reviewed:
        amendment = reviewed["amendment"]
        decisions = set(amendment.get("dispositions", {})) | report["verdict"].get("dispositions", {}).keys()
        automatically_resolved = amendment["resolutions"].keys() - decisions
        lines.extend(["", "## Amendment", "",
                      f"- Predecessor run `{amendment['parent']}`",
                      f"- Prior handoff `{amendment['historical_handoff']}`",
                      f"- Review dispositions recorded for {len(decisions)} carried findings",
                      f"- Fresh evidence resolved {len(automatically_resolved)} carried findings"])

    candidates = reviewed["candidates"]
    combined = reviewed.get("delivery")
    if combined:
        lines.extend(["", "## Combined patch", "",
                      f"- Base commit `{combined['base']}`",
                      f"- Target tree `{combined['target']}`",
                      f"- Candidate SHA-256 `{combined['id']}`",
                      f"- Patch SHA-256 `{combined['sha256']}` ({combined['bytes']} bytes)"])
    if candidates:
        lines.extend(["", "## Committed candidates", ""])
        for candidate in candidates:
            lines.append(f"- SHA-256 `{candidate['sha256']}` ({candidate['bytes']} bytes)")

    lines.extend(["", "## Scope", "",
                  "The decision covers the exact commit, criteria and evidence identified above. "
                  "A passed criterion has passing tool evidence. A reported criterion has a verified "
                  "report artifact and a human decision. Consult the local review for criterion wording, "
                  "complete evidence links and the contents of receipts and reports.", ""])
    content = "\n".join(lines).encode("utf-8")
    if len(content) > MAX_EXPORT:
        raise ValueError("The handoff summary exceeds 96 KiB")
    return content
