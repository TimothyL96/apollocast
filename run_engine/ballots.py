"""Acquire preferences from actual reviewed, separately admitted report jobs.

The ballot sees a pinned candidate *metadata* manifest, not the candidate code,
private reports, hidden tests or other ballots. It is advice, not an evaluator.
Different activations are observable; statistical independence is not assumed.
"""
from team_builder.store import database
from tool_catalog.checks import HASH, KEY, digest, validate
from . import collective, journal, structured_reports


def input_for(comparison, *, reverse=False):
    if type(reverse) is not bool:
        raise ValueError("Ballot display order requires a boolean reverse option")
    pool = digest(comparison)
    summaries = [dict(run=item["run"], tree=item["candidate"]["target"] if item["candidate"] else None,
                      eligible=item["eligible"], criteria_passed=sum(v == "passed" for v in item["criteria"].values()),
                      criteria_total=len(item["criteria"])) for item in comparison["candidates"]]
    if reverse:
        summaries.reverse()
    manifest = dict(version=1, pool=pool, evaluator=comparison["evaluator"], candidates=summaries)
    instruction = ("Return only one JSON object with exactly version (1), kind (candidate-ballot), pool (the exact digest below), "
                   "ranking (ordered candidate run IDs, best first, or [] to abstain), and veto (candidate run IDs, or []). "
                   "Use only this approved candidate metadata and your configured evaluation rubric. "
                   "Do not invent tests, inspect other ballots, treat matching preferences as independent verification, or approve a candidate. "
                   "Abstain when the metadata is insufficient. Protected checks and human review remain decisive.\n" + journal.encoded(manifest))
    if len(instruction) > 4000:
        raise ValueError("Ballot metadata exceeds the job instruction limit")
    return dict(pool=pool, manifest=manifest, instruction=instruction, coverage="candidate-metadata-only",
                required_context="isolated ordinary report; role instructions only; no source, dependencies or native tools",
                authority="advice-only")


def prepare(project, runs, *, reverse=False):
    return input_for(collective.compare(project, runs), reverse=reverse)


def acquire(project, comparison, references, *, reverse=False, paired=False, specialists=False):
    from . import selection
    if not isinstance(references, list) or not 1 <= len(references) <= selection.MAX_BALLOTS:
        raise ValueError("Select one to 32 reviewed report ballots")
    expected = input_for(comparison, reverse=reverse)
    candidates = {item["run"] for item in comparison["candidates"]}
    trees = {item["run"]: item["candidate"]["target"] for item in comparison["candidates"] if item["eligible"]}
    workspace = journal.location(project)
    seen, voters, ballots, proofs = set(), set(), [], []
    # A single read snapshot across all ballot sources. The caller will recheck
    # the entire comparison and report collection when saving/reopening advice.
    with journal.connection(workspace) as db, database(project, read_only=True) as project_db:
        db.execute("BEGIN")
        project_db.execute("BEGIN")
        for ref in references:
            if not isinstance(ref, dict) or set(ref) != {"run", "job"}:
                raise ValueError("A report ballot requires an exact source run and job")
            # Validate types before constructing keys from untrusted JSON.
            validate(HASH, ref["run"], "ballot run")
            validate(KEY, ref["job"], "ballot job")
            key = (ref["run"], ref["job"])
            if key in seen or ref["run"] in candidates:
                raise ValueError("Duplicate ballot source or candidate author run")
            seen.add(key)
            plan, job, value, proof = structured_reports.read(project, *key, workspace=workspace, db=db, project_db=project_db)
            seat = next(s for s in plan["assignment"]["team"]["nodes"] if s["id"] == job["seat"])
            contract = plan.get("work_contract", {})
            if (job["instruction"] != expected["instruction"] or job["seat"] in voters or job["needs"] or job.get("files") or
                    job.get("paths") or job.get("disclose") or any(field in job for field in ("guidance", "retrieval_query", "restart_context")) or
                    seat.get("effective", {}).get("harness") != "codex" or
                    set(seat["effective_context"]["inputs"]) - {"role_instructions"} or
                    contract.get("participation") != "exact" or contract.get("max_attempts_per_job") != 1 or
                    contract.get("max_activations") != len(plan["jobs"])):
                raise ValueError("Report ballot needs a distinct isolated voter, exact pool instruction and single-attempt work contract")
            voters.add(job["seat"])
            if (set(value) != {"version", "kind", "pool", "ranking", "veto"} or type(value["version"]) is not int or
                    value["version"] != 1 or value["kind"] != "candidate-ballot" or value["pool"] != expected["pool"]):
                raise ValueError("Report ballot does not match the exact candidate pool")
            ranking = selection.ids(value["ranking"], "ranked candidate", candidates, maximum=8, schema=HASH)
            veto = selection.ids(value["veto"], "vetoed candidate", candidates, maximum=8, schema=HASH)
            # Deduplicate identical effective preferences conservatively, even
            # from distinct activations or different copies of the same tree.
            origin = digest(dict(pool=expected["pool"],
                                 ranking=list(dict.fromkeys(trees[run] for run in ranking if run in trees)),
                                 veto=sorted({trees[run] for run in veto if run in trees})))
            ballots.append(dict(voter=job["seat"], source=origin, ranking=ranking, veto=veto))
            proofs.append(dict(proof, voter=job["seat"], preference_sha256=origin,
                               coverage="distinct-recorded-activation; independence-not-attested"))
            if paired:
                # Bind the controlled inputs without copying role text into advice.
                rubric = dict(goal={key: plan["assignment"][key] for key in ("title", "criteria")},
                              role=seat["role"], instructions=job.get("seat_instructions", ""),
                              runtime=seat["effective"], context=job.get("context"), baseline=plan["commit"],
                              timeout=job.get("timeout_seconds"))
                if specialists:
                    rubric["custom_role"] = seat.get("custom_role")
                    proofs[-1]["role"] = (seat.get("custom_role") or {}).get("label", seat["role"])
                proofs[-1].update(rubric_sha256=digest(rubric), presentation="reversed" if reverse else "original")
    return ballots, proofs


def order_checks(primary, reverse):
    """Compare the same voter on the same pool. Never add a second vote."""
    normal = {item["voter"]: item for item in primary}
    repeated = {item["voter"]: item for item in reverse}
    if ({item["run"] for item in primary} & {item["run"] for item in reverse} or
            {item["attempt"] for item in primary} & {item["attempt"] for item in reverse}):
        raise ValueError("Reverse presentations require separate runs and attempts")
    if not repeated.keys() <= normal.keys():
        raise ValueError("Reverse presentation includes an unknown voter")
    result = []
    for voter, first in sorted(normal.items()):
        second = repeated.get(voter)
        if second is None:
            state = "missing"
        elif first["rubric_sha256"] != second["rubric_sha256"]:
            state = "rubric-changed"
        elif first["preference_sha256"] != second["preference_sha256"]:
            state = "preference-changed"
        else:
            state = "matched"
        result.append(dict(voter=voter, state=state, primary_run=first["run"],
                           reverse_run=second["run"] if second else None, rubric_sha256=first["rubric_sha256"]))
    return result
