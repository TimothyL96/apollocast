"""Verify the table and CSV export on the candidate files supplied by Apollo Cast."""

import csv
import io
import json
import sys


def row(identity, group):
    return {"id": identity, "group": group}


def csv_rows(text):
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames != ["id", "group"]:
        raise ValueError("CSV header must contain id and group")
    return list(reader)


def observe(table):
    paid = [row(f"paid-{index:02d}", "paid") for index in range(1, 34)]
    others = [row("queued-01", "queued"), row("queued-02", "queued")]
    all_rows = paid[:12] + others + paid[12:]
    visible = table.view(all_rows, "paid")
    downloaded = csv_rows(table.export(all_rows, "paid"))
    mixed = [row("paid-whitespace", " paid "), row("queued", "queued"), row("paid-uppercase", "PAID")]
    filtered = downloaded == paid
    adjacent = (table.view(mixed, " PaId ") == [mixed[0], mixed[2]] and
                csv_rows(table.export(mixed, " PaId ")) == [mixed[0], mixed[2]] and
                table.view(all_rows, "unknown") == [] and csv_rows(table.export(all_rows, "unknown")) == [])
    problems = []
    if visible != paid[:25]:
        problems.append("The table did not show the first 25 filtered rows")
    if not filtered:
        problems.append("The CSV did not contain the 33 filtered rows in input order")
    if not adjacent:
        problems.append("The table or CSV mishandled normalized or unmatched groups")
    return dict(view_count=len(visible), export_count=len(downloaded), filtered=filtered,
                adjacent=adjacent, problems=problems)


def main():
    sys.path.insert(0, sys.argv[1])
    import table

    result = observe(table)
    print(json.dumps(result, separators=(",", ":")))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
