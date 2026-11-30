"""Editable, ordinary execution specifications for the eight graph starters.

The existing planner validates routes, scope, checks, readiness and resource
contracts. The generator never selects a model, grants a tool, saves or runs.
"""
from team_builder.model import GRAPH_PRESETS, string
from team_builder.store import database, get_ticket, Conflict
from tool_catalog.checks import REF, validate
from . import graph, planner, retrieval

NAMES = tuple(GRAPH_PRESETS)


def generate(project, assignment, revision, options):
    planner.known_fields(options, ("preset", "goal"), ("paths", "query", "write_paths", "new_paths", "check", "retry"), "workflow starter")
    name = options["preset"]
    if name not in NAMES:
        raise ValueError("Choose an existing graph workflow starter")
    goal = string(options["goal"], "workflow goal", required=True, limit=3000)
    paths = options.get("paths", [])
    if not isinstance(paths, list):
        raise ValueError("Choose explicit committed source paths")
    with database(project, read_only=True) as db:
        ticket = get_ticket(db, assignment)
    if type(revision) is not int or revision != ticket["revision"]:
        raise Conflict("Assignment changed; reload before generating a workflow")
    team = ticket["team"]
    expected = GRAPH_PRESETS[name]
    if "architecture" not in team or {node["id"] for node in team["nodes"]} != {node["id"] for node in expected["nodes"]}:
        raise ValueError("Select the matching saved graph preset or compatible customized seats first")
    # Keep user-specified roles, models, instructions and authority. Existing
    # planner checks every actual edge and behavior rather than overwriting them.
    seats = {item["id"]: item for item in team["nodes"]}
    if any(seat["needs"] for seat in seats.values()):
        raise ValueError("Workflow starter requires no inherited seat prerequisites; configure them in the editable job plan")
    required_edges = graph.channels(expected)
    actual = graph.channels(team)
    if any(key not in actual or actual[key]["pass_on"] != value["pass_on"] for key, value in required_edges.items()):
        raise ValueError("Saved graph channels do not match the requested starter; edit the plan manually")
    jobs = []
    def report(key, seat, intent, *, links=(), targeted=False):
        job = dict(id=key, seat=seat, kind="harness", paths=list(paths), instruction=intent + "\nGoal: " + goal)
        if links:
            job.update(needs=[link[0] for link in links], disclose=[link[0] for link in links],
                       routes={link[0]: dict(kind=link[1], **({"request": link[2]} if len(link) == 3 else {})) for link in links})
        if targeted:
            job["retrieval_query"] = retrieval.validate_query(options.get("query", ""))
        jobs.append(job)
    if name == "Graph / Focused solo":
        report("solve", "specialist", "Investigate and report the result with evidence and uncertainty.")
    elif name == "Graph / Fresh refinement":
        report("initial", "first", "Produce the initial findings.")
        report("refinement", "refine", "Reassess the selected findings in a fresh activation.", links=[("initial", "share")], targeted=True)
    elif name in ("Graph / Independent challenge", "Graph / Competing populations"):
        report("initial", "first", "Investigate independently; do not assume another population's answer.")
        report("challenge", "second", "Find counterexamples and alternative explanations independently.")
        report("compare", "compare", "Compare both results, retaining disagreements and evidence.", links=[("initial", "share"), ("challenge", "share")])
    elif name == "Graph / Discovery":
        report("question", "compare", "Formulate specific evidence questions.")
        report("investigate", "first", "Answer the specific question with evidence.", links=[("question", "request")])
        report("challenge", "second", "Seek disconfirming evidence for the question.", links=[("question", "request")])
        report("consolidate", "compare", "Reconcile only the selected replies and identify missing information.",
               links=[("investigate", "reply", "question"), ("challenge", "reply", "question")], targeted=True)
    elif name in ("Graph / Hierarchical handoff", "Graph / Bounded hybrid"):
        hybrid = name == "Graph / Bounded hybrid"
        report("request", "lead", "Prepare a concrete investigation request.")
        report("specialist", "worker", "Respond to the approved request with evidence.", links=[("request", "request")])
        links = [("specialist", "reply", "request")]
        if hybrid:
            report("independent", "second", "Investigate independently and report competing evidence.")
            links.append(("independent", "share"))
        report("consolidate", "lead", "Integrate selected responses, with uncertainty and disagreements.", links=links, targeted=hybrid)
    else:
        check = options.get("check")
        validate(REF, check, "registered protected project check reference")
        if check not in seats["checker"]["tools"]:
            raise ValueError("Explicitly register and grant the protected project check to the checker first")
        jobs.extend([dict(id="make", seat="maker", kind="edit", instruction=goal, paths=paths,
                          write_paths=options.get("write_paths", []), new_paths=options.get("new_paths", [])),
                     dict(id="check", seat="checker", kind="tool", instruction="Run the registered independent protected check on the exact candidate.",
                          tool=check, input={}, candidate=True, needs=["make"])])
    maker = name == "Graph / Maker-checker"
    if not maker and any(key in options for key in ("write_paths", "new_paths", "check")):
        raise ValueError("Write scopes and protected check only apply to maker-checker")
    retry = options.get("retry", False)
    if type(retry) is not bool or (retry and name != "Graph / Bounded hybrid"):
        raise ValueError("Optional bounded retry is available only for the hybrid starter")
    authors = ["make"] if maker else [job["id"] for job in jobs if seats[job["seat"]]["role"] != "reviewer"]
    evidence = ["check"] if maker else [job["id"] for job in jobs]
    spec = dict(jobs=jobs, review=dict(authors=authors, criteria=[dict(id="outcome", requested=ticket["criteria"], evidence=evidence)],
                **({"reviewer": "checker"} if maker else {})), work_contract=dict(max_activations=len(jobs) + int(retry), max_attempts_per_job=2 if retry else 1))
    if retry:
        spec["retry_policy"] = dict(mode="propose", jobs=["consolidate"], max_retries=1, repeat_failure_limit=1)
    # Full normal preview, but never save, approve or dispatch. Unqualified
    # account/readiness stays explicit. Maker-checker needs a real pinned check.
    plan = planner.make_plan(project, assignment, spec, allow_unready=True)
    if plan["assignment"]["revision"] != revision:
        raise Conflict("Assignment changed during workflow generation")
    if maker and not plan["jobs"][-1].get("check"):
        raise ValueError("Maker-checker needs a registered protected project check, not an unregistered tool")
    return dict(preset=name, spec=spec, assignment_revision=revision, coverage="editable-static-workflow-no-new-authority",
                approved=False, started=False)
