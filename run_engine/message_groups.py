"""Propose linked follow-ups without silently changing their timing or source text."""

from collections import defaultdict
import re

from team_builder.store import Conflict
from tool_catalog.checks import digest
from . import tasks, task_inbox as inbox


WORDS = re.compile(r"[\w.-]+")
MAX_GROUP_MESSAGES = 16
REPEAT = re.compile(r"\b(?:again|repeat|rerun|twice|another time|one more time)\b", re.I)


NEGATED = re.compile(r"\b(?:no|not|never|without|cannot|don['’]?t|won['’]?t|shouldn['’]?t|mustn['’]?t)\b", re.I)
OPPOSITES = (({"add", "include", "keep", "preserve"}, {"remove", "delete", "exclude", "drop"}),
             ({"enable", "allow"}, {"disable", "forbid", "block"}))


def possible_reversal(first, current):
    """A warning for nearly identical directives. No automatic supersession."""
    left, right = (set(re.findall(r"\w+", text.casefold())) for text in (first, current))
    signs = {word for pair in OPPOSITES for side in pair for word in side}
    common = {w for w in left & right if w not in signs and len(w) > 2}
    if len(common) < 2:
        return False
    if bool(NEGATED.search(first)) != bool(NEGATED.search(current)):
        return True
    return any((left & a and right & b) or (left & b and right & a) for a, b in OPPOSITES)


def suggestions(items, owner, revisions):
    """Bounded inverted index within one queue. Never bridge groups transitively by similar wording."""
    groups, terms, roots = {}, defaultdict(set), {}
    collection, parent = None, None
    for m in items:
        if not m.get("collect") or m["version"] != 1:
            collection = None
        if (
            m["mode"] != "queue"
            or m["state"] != "waiting"
            or m["routing"] != "routed"
            or m["targets"] != [owner["id"]]
            or m["conversation"] != owner["conversation"]
            or m["generation"] != owner["generation"]
        ):
            collection = None
            continue
        identifier = m["id"]
        if m.get("collect"):
            if m["version"] != 1:
                continue
            if m["collect"] != collection:
                parent, collection = identifier, m["collect"]
                groups[parent] = dict(members=[], reasons=[])
            else:
                groups[parent]["reasons"].append("collected together")
            groups[parent]["members"].append(dict(message=identifier, version=1, position=m["position"]))
            continue
        references = (
            {("ref", r["kind"], r["value"]) for r in m.get("references", []) if r["kind"] != "attachment"}
            if m["version"] == 1 else set()
        )
        words = (w.strip(".-").casefold() for w in WORDS.findall(m["text"]))
        tokens = {("token", w) for w in words if len(w) > 3}
        tokens = set(sorted(tokens)[:64])
        if REPEAT.search(m["text"]):
            continue
        root = roots.get(m.get("reply_to"))
        why = "reply"
        if root is None and not m.get("reply_to"):
            candidates = set()
            for key in references | tokens:
                candidates.update(terms[key])
            hits = []
            for candidate in candidates:
                first = groups[candidate]
                shared = len(first["refs"] & references)
                similarity = len(tokens & first["tokens"]) / max(1, len(tokens | first["tokens"]))
                if shared or (similarity >= 0.6 and len(tokens & first["tokens"]) >= 2):
                    hits.append((shared, similarity, candidate))
            hits.sort(reverse=True)
            if hits and (len(hits) == 1 or hits[0][:2] != hits[1][:2]):
                root = hits[0][2]
                why = "shared reference" if hits[0][0] else "similar wording"
        if not root:
            root = identifier
            groups[root] = dict(refs=references, tokens=tokens, members=[], reasons=[], text=m["text"])
            for key in references | tokens:
                terms[key].add(root)
        else:
            if possible_reversal(groups[root]["text"], m["text"]):
                groups[root]["review_change"] = True
            groups[root]["reasons"].append(why)
        roots[identifier] = root
        groups[root]["members"].append(dict(message=identifier, version=m["version"], position=m["position"]))
    proposals = []
    for group in groups.values():
        if 1 < len(group["members"]) <= MAX_GROUP_MESSAGES:
            proposal = dict(owner=owner, **revisions, members=group["members"], reasons=group["reasons"])
            if group.get("review_change"):
                proposals.append(dict(proposal, review_change=True, approval=None))
            else:
                proposals.append(dict(proposal, approval=digest(proposal)))
    return proposals


def use_together(project, task, *, approval):
    with inbox.write(project, task) as (db, row, admissions):
        if row["state"] != "active":
            raise Conflict("Choose an active task before promoting follow-ups")
        entries = db.execute(
            inbox.INBOX_VIEW + "WHERE i.project=? AND i.task=? AND i.lane='queue' "
            "AND i.state='waiting' ORDER BY i.position,i.message",
            (row["project"], task),
        )
        candidates = suggestions(
            [inbox.visible(item) for item in entries], tasks.ownership(row), inbox.revisions(db, row)
        )
        chosen = next((item for item in candidates if item["approval"] and item["approval"] == approval), None)
        if not chosen:
            raise Conflict("The proposed group changed. Review the current queue.")
        position = inbox.tail(db, row, "steer")
        for index, item in enumerate(chosen["members"]):
            if (
                db.execute(
                    "UPDATE inbox_items SET lane='steer',position=? WHERE project=? AND task=? "
                    "AND message=? AND version=? AND lane='queue' AND state='waiting'",
                    (position + index, row["project"], task, item["message"], item["version"]),
                ).rowcount
                != 1
            ):
                raise Conflict("The delivery state changed. Refresh the group.")
        inbox.advance(db, row, "steer")
        inbox.advance(db, row, "queue")
        inbox.frozen_inputs(db, row)
        inbox.fence_run(db, row, admissions)
        tasks.event(db, row, "follow-ups-promoted", proposal=chosen)
        return dict(task=task, members=chosen["members"], **inbox.revisions(db, row))
