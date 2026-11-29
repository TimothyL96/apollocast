def render(entries):
    lines = ["# Release notes"]
    for entry in entries:
        lines.append(f"- {entry['date']} {entry['slug']}: {entry['title']}")
    return "\n".join(lines) + "\n"
