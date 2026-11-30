"""Operator-configured candidate preferences over independently verified trees.

Ballots are attributed operator submissions, not proof of independent model
reasoning. Protected checks determine eligibility before any preference tally.
Saved decisions are disposable, immutable advice; they never change a run,
export a patch, delete evidence or authorize a candidate.
"""
import json

from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import collective, journal

VERSION = 1
TABLE = "collective_decisions"
MAX_BALLOTS = 32


def ids(raw, label, allowed=None, *, maximum=MAX_BALLOTS, schema=KEY):
    if not isinstance(raw, list) or len(raw) > maximum:
        raise ValueError("Invalid " + label)
    for value in raw:
        validate(schema, value, label)
    if len(set(raw)) != len(raw) or (allowed is not None and not set(raw) <= allowed):
        raise ValueError("Duplicate or unknown " + label)
    return list(raw)


def tally(comparison, requested):
    if not isinstance(requested, dict) or set(requested) - {"method", "ballots", "required_voters", "veto_voters", "minimum_sources", "excluded"}:
        raise ValueError("Unsupported collective decision fields")
    method = requested.get("method", "evidence-only")
    if method not in ("evidence-only", "preference", "ranked"):
        raise ValueError("Unknown collective decision method")
    candidates = {item["run"]: item for item in comparison["candidates"]}
    excluded = ids(requested.get("excluded", []), "excluded candidate", set(candidates), maximum=8, schema=HASH)
    required = ids(requested.get("required_voters", []), "required voter")
    veto_voters = ids(requested.get("veto_voters", []), "veto voter", set(required))
    minimum = requested.get("minimum_sources", 0 if method == "evidence-only" else 1)
    if type(minimum) is not int or not 0 <= minimum <= MAX_BALLOTS or (method != "evidence-only" and minimum == 0):
        raise ValueError("Invalid minimum distinct cited sources")
    raw = requested.get("ballots", [])
    if not isinstance(raw, list) or len(raw) > MAX_BALLOTS:
        raise ValueError("Choose up to 32 ballots")
    if method == "evidence-only" and (raw or required or veto_voters or minimum):
        raise ValueError("Evidence-only selection does not use ballots")
    verified_runs = set(comparison["eligible_runs"])
    eligible_runs = verified_runs - set(excluded)
    trees = {run: item["candidate"]["target"] for run, item in candidates.items() if item["candidate"] is not None}
    eligible_trees = {trees[run] for run in eligible_runs}
    ballots, seen, sources, conflicts, vetoed = [], set(), {}, set(), set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"voter", "source", "ranking", "veto"}:
            raise ValueError("A ballot requires voter, cited source digest, ranking and veto")
        voter, origin = item["voter"], item["source"]
        validate(KEY, voter, "ballot voter")
        validate(HASH, origin, "cited source digest")
        if voter in seen:
            raise ValueError("Duplicate voter")
        seen.add(voter)
        ranking = ids(item["ranking"], "ranked candidate", set(candidates), maximum=8, schema=HASH)
        veto = ids(item["veto"], "vetoed candidate", set(candidates), maximum=8, schema=HASH)
        # Multiple copies of the same tree cannot receive extra preference weight.
        ranked_trees = list(dict.fromkeys(trees[run] for run in ranking if run in verified_runs and trees[run] in eligible_trees))
        veto_trees = {trees[run] for run in veto if run in verified_runs and trees[run] in eligible_trees}
        if set(ranked_trees) & veto_trees:
            raise ValueError("A ballot cannot both rank and veto the same eligible tree")
        if voter in veto_voters:
            vetoed.update(veto_trees)
        signature = (tuple(ranked_trees), tuple(sorted(veto_trees)))
        if origin in sources and sources[origin] != signature:
            conflicts.add(origin)
        sources.setdefault(origin, signature)
        ballots.append(dict(voter=voter, source=origin, ranking=ranking, veto=veto,
                            counted_source=not any(previous["source"] == origin for previous in ballots)))
    missing = sorted(set(required) - seen)
    available = eligible_trees - vetoed
    scores = {tree: 0 for tree in sorted(available)}
    contributing = 0
    contributing_origins = set()
    for origin, (ranking, _) in sources.items():
        if origin in conflicts:
            continue
        choices = [tree for tree in ranking if tree in available]
        if choices:
            contributing += 1
            contributing_origins.add(origin)
            if method == "preference":
                scores[choices[0]] += 1
            elif method == "ranked":
                for i, tree in enumerate(choices):
                    scores[tree] += len(available) - i
    for item in ballots:
        item["counted_source"] = item["counted_source"] and item["source"] in contributing_origins
    selected, reason = None, "none-eligible"
    if missing:
        reason = "missing-required-voters"
    elif conflicts:
        reason = "conflicting-reused-source"
    elif not available:
        reason = ("all-eligible-trees-vetoed-or-excluded" if eligible_trees else
                  "conflicting-protected-receipts" if comparison.get("protected_conflicts") else "none-eligible")
    elif method == "evidence-only":
        if len(available) == 1:
            selected, = available
            reason = "one-eligible-tree"
        else:
            reason = "abstain-multiple-eligible-trees"
    elif contributing < minimum:
        reason = "insufficient-distinct-cited-preferences"
    else:
        best = [tree for tree, score in scores.items() if score == max(scores.values()) and score > 0]
        if len(best) == 1:
            selected, = best
            reason = "preference-recommendation"
        else:
            reason = "abstain-tied-or-no-preference"
    normalized = dict(method=method, ballots=[{k: item[k] for k in ("voter", "source", "ranking", "veto")} for item in ballots],
                      required_voters=required, veto_voters=veto_voters, minimum_sources=minimum, excluded=excluded)
    return dict(request=normalized, ballots=ballots, scores=scores, missing_voters=missing,
                conflicting_sources=sorted(conflicts), vetoed_trees=sorted(vetoed),
                distinct_contributing_sources=contributing, selected_tree=selected,
                selected_runs=sorted(run for run in eligible_runs if trees[run] == selected), reason=reason,
                authority="operator-declared-preferences-not-independent-verification; human-review-required")


def stored(db, anchor, key):
    validate(HASH, key, "decision ID")
    if not journal.exists_table(db, TABLE):
        raise ValueError("Unknown candidate decision")
    row = db.execute(f"SELECT document FROM {TABLE} WHERE id=? AND anchor=?", (key, anchor)).fetchone()
    if row is None:
        raise ValueError("Unknown candidate decision for this run")
    doc = json.loads(row[0])
    if digest(doc) != key or doc["version"] != VERSION or doc["runs"][0] != anchor:
        raise ValueError("Candidate decision changed")
    return doc


def preview(project, runs, requested, *, parent=None):
    comparison = collective.compare(project, runs)
    if parent is not None:
        with database(project, read_only=True) as db:
            earlier = stored(db, runs[0], parent)
        if earlier["runs"] != runs or earlier["comparison"]["evaluator"] != comparison["evaluator"]:
            raise ValueError("Decision parent must use the same ordered candidate pool and evaluator")
    if isinstance(requested, dict) and "report_ballots" in requested:
        from . import ballots
        if "ballots" in requested or requested.get("method") not in ("preference", "ranked"):
            raise ValueError("Use report ballots instead of operator declarations, with a preference or ranked policy")
        references = requested["report_ballots"]
        derived, proofs = ballots.acquire(project, comparison, references)
        effective = {key: value for key, value in requested.items() if key != "report_ballots"}
        outcome = tally(comparison, dict(effective, ballots=derived))
        outcome["request"].pop("ballots")
        outcome["request"]["report_ballots"] = references
        outcome["report_sources"] = proofs
        outcome["authority"] = "reviewed-report-preferences; distinct-activations-not-independent-verification; human-review-required"
    else:
        outcome = tally(comparison, requested)
    doc = dict(version=VERSION, runs=runs, comparison=comparison, parent=parent,
               outcome=outcome, retention="all-canonical-evidence-retained")
    return dict(id=digest(doc), **doc)


def save(project, runs, requested, *, approval, parent=None):
    validate(HASH, approval, "decision preview digest")
    result = preview(project, runs, requested, parent=parent)
    if result["id"] != approval:
        raise ValueError("Candidate decision preview changed")
    doc = {key: value for key, value in result.items() if key != "id"}
    with database(project) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (id TEXT PRIMARY KEY, anchor TEXT NOT NULL, document TEXT NOT NULL)")
        db.execute(f"INSERT OR IGNORE INTO {TABLE} VALUES (?,?,?)", (approval, runs[0], journal.encoded(doc)))
        if stored(db, runs[0], approval) != doc:
            raise ValueError("Candidate decision identity changed")
    # Like derived memory, a record may become stale after saving; the caller
    # must revalidate before treating it as current. It never grants authority.
    return dict(result, saved=True)


def load(project, anchor, key):
    with database(project, read_only=True) as db:
        doc = stored(db, anchor, key)
    try:
        current = preview(project, doc["runs"], doc["outcome"]["request"], parent=doc["parent"])
        valid = current["id"] == key
    except (ValueError, OSError):
        valid = False
    return dict(id=key, **doc, current=valid, authority="historical-advice-only" if not valid else "current-advice-only")
