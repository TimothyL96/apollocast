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


def source_families(ballots):
    """Group overlapping declared citations, including transitive overlaps."""
    if not isinstance(ballots, list) or len(ballots) > MAX_BALLOTS:
        raise ValueError("Choose up to 32 ballots")
    families = []
    for ballot in ballots:
        if not isinstance(ballot, dict) or not {"source", "voter"} <= ballot.keys():
            raise ValueError("Each ballot requires a voter and source")
        source = ballot["source"]
        validate(HASH, source, "cited source digest")
        origins = ids(ballot.get("origins", []), "upstream source", maximum=8, schema=HASH)
        if source in origins:
            raise ValueError("A ballot cannot cite itself as an upstream source")
        members = {source, *origins}
        for other in list(families):
            if members.intersection(other):
                members.update(other)
                families.remove(other)
        families.append(members)
    return {member: min(group) for group in families for member in group}


def safeguards(value):
    defaults = dict(minimum_lead=1, require_stability=False, require_consensus=False)
    if not isinstance(value, dict) or value.keys() - defaults.keys() - {"minimum_first_choices"}:
        raise ValueError("Unknown decision safeguard")
    options = dict(defaults, **value)
    floor = options.get("minimum_first_choices", 1)
    if type(floor) is not int or not 1 <= floor <= MAX_BALLOTS:
        raise ValueError("First-choice support must fit the ballot limit")
    if (type(options["minimum_lead"]) is not int or not 1 <= options["minimum_lead"] <= 256 or
            any(type(options[key]) is not bool for key in ("require_stability", "require_consensus"))):
        raise ValueError("Use a lead of 1 to 256 points and boolean decision safeguards")
    return options


def hold(outcome, reason):
    outcome["audit"]["holds"].append(reason)
    if outcome["selected_tree"] is not None:
        outcome.update(selected_tree=None, selected_runs=[], reason=reason)


def tally(comparison, requested):
    # Keep the original serialized result exact for policies without new fields.
    if not isinstance(requested, dict):
        raise ValueError("Unsupported collective decision fields")
    raw = requested.get("ballots", [])
    inherited = isinstance(raw, list) and any(isinstance(item, dict) and "origins" in item for item in raw)
    if not inherited and "safeguards" not in requested:
        return _count(comparison, requested)
    if requested.get("method") not in ("majority", "preference", "ranked"):
        raise ValueError("Decision safeguards require a voting method")
    options = safeguards(requested.get("safeguards", {}))
    families = source_families(raw)
    grouped = []
    for ballot in raw:
        mapped = {key: value for key, value in ballot.items() if key != "origins"}
        grouped.append(dict(mapped, source=families[ballot["source"]]))
    effective = {key: value for key, value in requested.items() if key != "safeguards"}
    audit_requested = effective.pop("diagnostics", False)
    if type(audit_requested) is not bool:
        raise ValueError("Decision diagnostics must be true or false")
    outcome = _count(comparison, dict(effective, ballots=grouped))
    request = outcome["request"]
    if audit_requested:
        request["diagnostics"] = True
    diagnostics = None
    if options["require_stability"] or audit_requested:
        # Apply the same lead and consensus rules to each counterfactual.
        # A trial cannot recursively require another leave-one-out trial.
        trial = dict(request, safeguards=dict(options, require_stability=False))
        diagnostics = decision_diagnostics(comparison, trial, outcome)
        outcome["diagnostics"] = diagnostics
    if diagnostics and inherited:
        diagnostics["source_reuse"] = "overlapping-declared-origins-independence-unknown"
    request.update(ballots=raw, safeguards=options)
    provisional = outcome["selected_tree"]
    groups, dissent, supporters = {}, [], set()
    trees = {item["run"]: item["candidate"]["target"] for item in comparison["candidates"] if item["candidate"]}
    eligible = set(comparison["eligible_runs"])
    available = set(outcome["scores"])
    for ballot, original in zip(outcome["ballots"], raw):
        voter = ballot["voter"]
        family = ballot["source"]
        groups.setdefault(family, []).append(voter)
        ballot.update(source=original["source"], family=family)
        first = next((trees[run] for run in ballot["ranking"] if run in eligible and trees[run] in available), None)
        if provisional is not None and first == provisional and ballot["counted_source"]:
            supporters.add(family)
        if first is None or first != provisional:
            dissent.append(dict(voter=voter, tree=first, kind="abstained" if first is None else "alternative"))
        for tree in sorted({trees[run] for run in ballot["veto"] if run in trees}):
            dissent.append(dict(voter=voter, tree=tree, kind="veto" if voter in request["veto_voters"] else "objection"))
    scores = sorted(outcome["scores"].values(), reverse=True) + [0, 0]
    margin = scores[0] - scores[1]
    outcome["audit"] = dict(holds=[], margin=margin, dissent=dissent, provisional_tree=provisional,
                            source_groups=[dict(source=key, voters=groups[key]) for key in sorted(groups)],
                            protected_eligible_trees=len({trees[key] for key in eligible}),
                            selected_success="unknown", order_checks=[])
    if "minimum_first_choices" in options:
        outcome["audit"]["first_choice_sources"] = len(supporters)
        if provisional is not None and len(supporters) < options["minimum_first_choices"]:
            hold(outcome, "abstain-too-few-first-choices")
    if provisional is None:
        hold(outcome, outcome["reason"])
    else:
        if margin < options["minimum_lead"]:
            hold(outcome, "abstain-insufficient-lead")
        if options["require_consensus"] and any(item["kind"] in ("abstained", "alternative") or
                                                item["tree"] == provisional for item in dissent):
            hold(outcome, "abstain-no-consensus")
        if options["require_stability"] and any(trial["changes_selection"] for trial in diagnostics["leave_one_source_out"]):
            hold(outcome, "abstain-source-sensitive")
    return outcome


def _count(comparison, requested):
    if not isinstance(requested, dict) or set(requested) - {"method", "ballots", "required_voters", "veto_voters", "minimum_sources", "excluded", "diagnostics"}:
        raise ValueError("Unsupported collective decision fields")
    diagnostics = requested.get("diagnostics", False)
    if type(diagnostics) is not bool:
        raise ValueError("Decision diagnostics must be true or false")
    method = requested.get("method", "evidence-only")
    if method not in ("evidence-only", "preference", "majority", "ranked"):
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
            if method in ("preference", "majority"):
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
        if method == "majority" and (len(best) != 1 or scores[best[0]] * 2 <= contributing):
            reason = "abstain-no-strict-majority"
        elif len(best) == 1:
            selected, = best
            reason = "preference-recommendation"
        else:
            reason = "abstain-tied-or-no-preference"
    normalized = dict(method=method, ballots=[{k: item[k] for k in ("voter", "source", "ranking", "veto")} for item in ballots],
                      required_voters=required, veto_voters=veto_voters, minimum_sources=minimum, excluded=excluded)
    outcome = dict(request=normalized, ballots=ballots, scores=scores, missing_voters=missing,
                   conflicting_sources=sorted(conflicts), vetoed_trees=sorted(vetoed),
                   distinct_contributing_sources=contributing, selected_tree=selected,
                   selected_runs=sorted(run for run in eligible_runs if trees[run] == selected), reason=reason,
                   authority="operator-declared-preferences-not-independent-verification; human-review-required")
    if diagnostics:
        normalized["diagnostics"] = True
        outcome["diagnostics"] = decision_diagnostics(comparison, normalized, outcome)
    return outcome


def decision_diagnostics(comparison, normalized, outcome):
    """Describe observable source reuse and leave-one-source-out sensitivity.

    The same digest means the tally treats submissions as one source. It does
    not establish copying, exposure, independence or correctness. No new
    judgement, hidden evaluation or change to eligibility occurs here.
    """
    request = {k: v for k, v in normalized.items() if k != "diagnostics"}
    ballots = request["ballots"]
    groups = {}
    for item in ballots:
        groups.setdefault(item["source"], []).append(item["voter"])
    sensitivity = []
    for source in sorted(groups):
        without = dict(request, ballots=[item for item in ballots if item["source"] != source])
        trial = tally(comparison, without)
        sensitivity.append(dict(source=source, voters=groups[source], selected_tree=trial["selected_tree"],
                                reason=trial["reason"], changes_selection=trial["selected_tree"] != outcome["selected_tree"]))
    # A reversed ballot list checks tally order alone. The other decision
    # safeguards are evaluated against the provisional result outside this check.
    ordering = {key: value for key, value in request.items() if key != "safeguards"}
    reversed_outcome = tally(comparison, dict(ordering, ballots=list(reversed(ballots))))
    return dict(source_groups=[dict(source=source, voters=groups[source], submissions=len(groups[source]))
                               for source in sorted(groups)],
                source_reuse="same-digest-only-copying-and-independence-unknown",
                leave_one_source_out=sensitivity,
                reversed_ballot_order_changes_selection=reversed_outcome["selected_tree"] != outcome["selected_tree"],
                blinded_assessment="not-performed", candidate_identity="visible-to-ballot-author",
                scope="deterministic-sensitivity-of-recorded-preferences-not-judge-validity")


def fact_requirements(raw):
    """A fact names an exact protected check, never a claim or confidence score."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 32:
        raise ValueError("Choose one to 32 required facts")
    facts, names = {}, set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"id", "check", "minimum_runs"}:
            raise ValueError("Each required fact needs an ID, check digest and minimum fresh runs")
        validate(KEY, item["id"], "fact ID")
        validate(HASH, item["check"], "fact check digest")
        if (item["id"] in names or item["check"] in facts or type(item["minimum_runs"]) is not int
                or not 1 <= item["minimum_runs"] <= 4):
            raise ValueError("Use distinct facts and checks with one to four fresh runs per tree")
        facts[item["check"]] = item
        names.add(item["id"])
    return facts


def fact_evidence(requirement, receipts):
    # Fresh protected observations come from the reconstructed check pool.
    # A repeated receipt or a second check job in one run adds no reproduction.
    origins = {}
    for item in receipts:
        origins.setdefault(item["receipt"], item["run"])
    runs = sorted(set(origins.values()))
    return dict(**requirement, runs=runs, receipts=sorted(origins),
                covered=len(runs) >= requirement["minimum_runs"],
                scope="fresh-protected-executions; statistical-independence-unknown")


def adjudicate(project, runs, comparison, requested, *, prior=None):
    """Compare separately executed distinguishing checks on exact eligible trees.

    This uses the existing protected-check evidence path. It does not let a
    supplemental test make an ineligible tree eligible, nor turn preference
    into verification. Results are scoped to the operator-selected check pool.
    """
    policy = dict(requested)
    facts = fact_requirements(policy.pop("required_facts")) if "required_facts" in policy else {}
    if prior is not None:
        if policy.pop("assess_parent", None) is not True:
            raise ValueError("Choose whether to assess the prior decision")
        escalation = policy.pop("escalation", "require-agreement")
        if escalation not in ("require-agreement", "use-checks"):
            raise ValueError("Choose agreement or separate protected adjudication")
    if set(policy) - {"method", "investigations", "excluded"}:
        raise ValueError("Distinguishing checks do not accept preferences or arbitrary scores")
    investigation_runs = ids(requested.get("investigations"), "investigation run", maximum=8, schema=HASH)
    if len(investigation_runs) < 2 or set(runs).intersection(investigation_runs):
        raise ValueError("Choose at least two distinct investigation runs outside the original candidate pool")
    # Preserve the base decision's exclusion/eligibility semantics. A
    # supplemental check cannot bypass a disputed original protected receipt.
    base = tally(comparison, dict(method="evidence-only", excluded=requested.get("excluded", [])))
    if base["request"]["excluded"]:
        raise ValueError("Distinguishing checks require all originally eligible trees; exclusion could hide a counterexample")
    eligible = {item["run"]: item["candidate"] for item in comparison["candidates"]
                if item["run"] in comparison["eligible_runs"]}
    trees = {item["target"] for item in eligible.values()}
    baselines = {item["base"] for item in eligible.values()}
    if len(trees) < 2 or len(baselines) != 1:
        raise ValueError("Distinguishing checks require at least two distinct eligible candidate trees with one baseline")
    if any(item["minimum_runs"] * len(trees) > 8 for item in facts.values()):
        raise ValueError("Required fact coverage exceeds the eight investigation runs allowed for this pool")
    base_checks = collective.compare(project, runs, include_checks=True)
    # The ordinary comparison must not change while we acquire its check set.
    if {k: v for k, v in base_checks.items() if k not in ("required_checks", "verified_checks", "evaluation_contract")} != comparison:
        raise ValueError("Original candidate comparison changed during adjudication")
    evidence = collective.compare(project, investigation_runs, include_checks=True)
    if (evidence["evaluator"] == comparison["evaluator"] or
            not set(evidence["required_checks"]) - set(base_checks["required_checks"])):
        raise ValueError("Investigations need at least one new pinned distinguishing check")
    original, additional = base_checks["evaluation_contract"], evidence["evaluation_contract"]
    if (original["base"] != additional["base"] or original["goal"] != additional["goal"] or
            any(criterion not in additional["criteria"] for criterion in original["criteria"])):
        raise ValueError("Investigations must retain the original goal and protected evaluation criteria")
    for item in evidence["candidates"]:
        if item["candidate"] and (item["candidate"]["base"] not in baselines or item["candidate"]["target"] not in trees):
            raise ValueError("Investigation candidate is outside the exact original tree pool")
    # An absent named check remains visible as missing evidence, even when
    # every check in the supplied investigation happened to pass.
    checks = set(evidence["required_checks"]) | facts.keys()
    by_slot = {(item["tree"], item["check"]): item["observations"] for item in evidence["verified_checks"]}
    conflicts = {(item["tree"], item["check"]): item["observations"] for item in evidence.get("protected_conflicts", [])}
    original_receipts = {(item["tree"], item["check"]): item["observations"] for item in base_checks["verified_checks"]}
    witnesses = {item["run"]: item["candidate"]["target"] for item in evidence["candidates"]
                 if item["run"] in evidence["eligible_runs"] and item["candidate"] is not None}
    matrix, passing, incomplete, disputed = [], [], [], []
    for tree in sorted(trees):
        states, missing_fact = [], False
        # A successful tree needs one complete eligible recheck. Never splice
        # partial passes from different failed or superseded runs into a pass.
        complete = {run for run, target in witnesses.items() if target == tree}
        for check in sorted(checks):
            receipts = by_slot.get((tree, check), [])
            dispositions = {item["disposition"] for item in receipts}
            state = ("conflict" if len(dispositions) > 1 else next(iter(dispositions)) if dispositions else "missing")
            complete.intersection_update(item["run"] for item in receipts if item["disposition"] == "pass")
            conflict = conflicts.get((tree, check))
            original_observations = original_receipts.get((tree, check), [])
            if "fail" in dispositions and check in base_checks["required_checks"]:
                # An original eligibility check passed on this exact tree.
                # A fresh contradiction blocks adjudication across both pools.
                conflict = [*original_observations, *(conflict or receipts)]
            if conflict:
                state = "conflict"
            fact = fact_evidence(facts[check], receipts) if check in facts else None
            if fact and not fact["covered"] and state != "conflict":
                # Preserve the observed disposition, including a minority
                # counterexample, when more independent runs are required.
                missing_fact = True
            states.append(state)
            matrix.append(dict(tree=tree, check=check, state=state, observations=receipts,
                               **({"fact": fact} if fact else {}),
                               **({"conflicting_observations": conflict} if conflict else {})))
        if "missing" in states or missing_fact:
            incomplete.append(tree)
        if "conflict" in states:
            disputed.append(tree)
        if states and not missing_fact and all(state == "pass" for state in states):
            if complete:
                passing.append(tree)
            else:
                incomplete.append(tree)
    selected = None
    if disputed:
        reason = "conflicting-distinguishing-checks"
    elif incomplete:
        reason = "missing-distinguishing-evidence"
    elif len(passing) == 1:
        selected = passing[0]
        reason = "one-tree-passes-all-distinguishing-checks"
    elif passing:
        reason = "abstain-multiple-trees-pass-distinguishing-checks"
    else:
        reason = "no-tree-passes-all-distinguishing-checks"
    outcome = dict(base, request=dict(method="distinguishing-checks", investigations=investigation_runs, excluded=[]),
                   investigation=evidence, distinguishing_matrix=matrix, missing_trees=incomplete, disputed_trees=disputed,
                   selected_tree=selected, selected_runs=sorted(run for run, item in eligible.items() if item["target"] == selected),
                   reason=reason, authority="verified-distinguishing-checks-in-selected-pool; advice-only-human-review-required")
    if facts:
        outcome["request"]["required_facts"] = list(facts.values())
        outcome["evidence_requests"] = [
            dict(tree=slot["tree"], fact=slot["fact"]["id"], check=slot["check"],
                 additional_runs=slot["fact"]["minimum_runs"] - len(slot["fact"]["runs"]),
                 authority="separate-approval-required")
            for slot in matrix if "fact" in slot and not slot["fact"]["covered"] and slot["state"] != "conflict"]
    if prior is not None:
        assess_preference(outcome, prior, trees, passing, escalation)
    return outcome


def assess_preference(outcome, prior, trees, passing, escalation):
    """Evaluate a frozen choice on supplemental checks. Never infer blindness or general validity."""
    choice = prior["selected_tree"]
    checked = outcome["selected_tree"]
    unknown = set(outcome["missing_trees"]) | set(outcome["disputed_trees"])
    outcome["request"].update(assess_parent=True, escalation=escalation)
    outcome.update(missing_voters=prior["missing_voters"], vetoed_trees=prior["vetoed_trees"])
    outcome["parent_assessment"] = dict(
        selected_tree=choice, selected_success=None if unknown or choice is None else choice in passing,
        oracle_success=None if unknown else bool(passing), evaluated_trees=sorted(trees - unknown),
        passing_trees=sorted(passing), coverage="unknown" if unknown else "complete",
        checked_tree=checked, preference_reason=prior["reason"], scope="supplemental-checks-only-blinding-unknown")
    if checked is None:
        return
    if prior["missing_voters"]:
        reason = "missing-required-voters"
    elif any(item["state"] != "matched" for item in prior.get("audit", {}).get("specialists", [])):
        reason = "abstain-unconfirmed-specialist"
    elif checked in prior["vetoed_trees"]:
        reason = "abstain-mandatory-veto"
    elif escalation == "require-agreement" and checked != choice:
        reason = "abstain-unconfirmed-preference"
    else:
        return
    outcome.update(selected_tree=None, selected_runs=[], reason=reason)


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
    if isinstance(requested, dict) and requested.get("method") == "distinguishing-checks":
        prior = None
        if "assess_parent" in requested:
            if parent is None or requested["assess_parent"] is not True:
                raise ValueError("Assessment requires a saved parent preference and assess_parent=true")
            # Only one level of assessment. Revalidate reports, repeat ballots,
            # safeguards and the ordered pool before trusting the saved choice.
            ballot = earlier["outcome"]["request"]
            if (ballot.get("method") not in ("preference", "majority", "ranked") or ballot.get("excluded") or
                    earlier["comparison"] != comparison or not load(project, runs[0], parent)["current"]):
                raise ValueError("Assessment needs a current preference over the full candidate pool")
            prior = earlier["outcome"]
        outcome = adjudicate(project, runs, comparison, requested, prior=prior)
    elif isinstance(requested, dict) and "report_ballots" in requested:
        from . import ballots
        if "ballots" in requested or requested.get("method") not in ("preference", "majority", "ranked"):
            raise ValueError("Use report ballots instead of operator declarations, with a preference, majority or ranked policy")
        references = requested["report_ballots"]
        paired = "reverse_ballots" in requested
        specialists = "specialists" in requested
        derived, proofs = ballots.acquire(project, comparison, references, paired=paired or specialists,
                                          specialists=specialists)
        effective = {key: value for key, value in requested.items()
                     if key not in ("report_ballots", "reverse_ballots", "specialists")}
        if paired or specialists:
            effective.setdefault("safeguards", {})
        outcome = tally(comparison, dict(effective, ballots=derived))
        outcome["request"].pop("ballots")
        outcome["request"]["report_ballots"] = references
        outcome["report_sources"] = proofs
        if specialists:
            requirements = requested["specialists"]
            if not isinstance(requirements, dict) or not 1 <= len(requirements) <= MAX_BALLOTS:
                raise ValueError("Specify one to 32 required specialist voters and role labels")
            by_voter = {proof["voter"]: proof for proof in proofs}
            checks = []
            for voter, role in sorted(requirements.items()):
                validate(KEY, voter, "specialist voter")
                if not isinstance(role, str) or not role.strip() or len(role) > 120:
                    raise ValueError("Specify the expected specialist role label")
                proof = by_voter.get(voter)
                state = ("missing" if not proof else "role-mismatch" if proof["role"] != role else "matched")
                checks.append(dict(voter=voter, role=role, state=state))
            outcome["request"]["specialists"] = requirements
            outcome["audit"]["specialists"] = checks
            if any(item["state"] != "matched" for item in checks):
                hold(outcome, "abstain-unconfirmed-specialist")
        if paired:
            reverse = requested["reverse_ballots"]
            reverse_proofs = [] if reverse == [] else ballots.acquire(
                project, comparison, reverse, paired=True, reverse=True, specialists=specialists)[1]
            checks = ballots.order_checks(proofs, reverse_proofs)
            outcome["request"]["reverse_ballots"] = reverse
            outcome["reverse_sources"] = reverse_proofs
            outcome["audit"]["order_checks"] = checks
            if any(item["state"] != "matched" for item in checks):
                hold(outcome, "abstain-unconfirmed-order-repeat")
        if "diagnostics" in outcome:
            outcome["diagnostics"]["source_reuse"] = "same-effective-preference-fingerprint-copying-and-independence-unknown"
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
