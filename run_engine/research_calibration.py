"""Preregister and evaluate separate full/subset controlled runs."""

from collections import defaultdict
from math import isfinite

from team_builder import configurations
from team_builder.store import database
from tool_catalog.checks import HASH, digest, validate
from . import research_metrics


KIND = "subset-calibration"
ACTIONS = {"calibration-preview", "calibration-register", "calibration-evaluate"}


def freeze(db, projects, spec):
    from . import research

    research.fields(spec, ("full", "subset", "tolerance", "minimum_task_clusters"), label="subset calibration")
    tolerance = spec["tolerance"]
    if type(tolerance) not in (int, float) or not isfinite(tolerance) or not 0 < tolerance < 1:
        raise ValueError("Calibration tolerance must be between zero and one")
    research.integer(spec["minimum_task_clusters"], "minimum calibration task clusters", 2, research.MAX_CELLS)
    full = research.body(db, spec["full"], "experiment")
    subset = research.body(db, spec["subset"], "experiment")
    if (full["tier"] not in ("full", "held-out") or subset.get("suite_parent") != full["suite"] or
            full["split"] != subset["split"] or full["design"] != subset["design"] or
            full.get("comparison_basis") != subset.get("comparison_basis") or
            any(item["execution_mode"] != "approved-local-check" or "screening" in item for item in (full, subset))):
        raise ValueError("Calibrate a pinned strict subset and its full suite using the same unscreened controlled design")
    full_cells = {(item["task"], item["repeat"], item["variant"]): item for item in full["cells"]}
    subset_cells = {(item["task"], item["repeat"], item["variant"]): item for item in subset["cells"]}
    if not set(subset_cells) < set(full_cells):
        raise ValueError("Calibration must use a strict subset of the full task blocks")
    for key, item in subset_cells.items():
        original = full_cells[key]
        for field in ("revision", "evaluator_pin", "work_contract", "runtime", "job_spec_sha256"):
            if item[field] != original[field]:
                raise ValueError("Subset and full cells must freeze the same task, policy and evaluator")
    if len({item["task"] for item in subset["cells"]}) < spec["minimum_task_clusters"]:
        raise ValueError("The subset cannot reach the predeclared task-cluster minimum")
    combined = [*full["cells"], *subset["cells"]]
    projects_used = {item["project"] for item in combined}
    if (len(projects_used) != len(combined) or len({tuple(item["project_identity"]) for item in combined}) != len(combined)
            or len({item["run"] for item in combined}) != len(combined)):
        raise ValueError("Calibration requires separate executions and non-overlapping fixture projects")
    roots = [research.project_for(projects, key) for key in sorted(projects_used)]
    if any(root in other.parents or other in root.parents for index, root in enumerate(roots) for other in roots[index + 1:]):
        raise ValueError("Calibration fixture projects cannot be nested across experiment arms")
    return dict(spec, projects=sorted(projects_used), split=full["split"], full_suite=full["suite"],
                subset_suite=subset["suite"], endpoint="joint-task-and-mechanism-pass",
                inference_unit="paired differences across shared task clusters with separate executions")


def register(root, projects, spec, approval=None):
    from . import research

    with database(root, read_only=approval is None) as db:
        db.execute("BEGIN" if approval is None else "BEGIN IMMEDIATE")
        definition = freeze(db, projects, spec)
        if configurations.exists(db, research.STARTS) and db.execute(
                f"SELECT 1 FROM {research.STARTS} WHERE id IN (?,?)", (spec["full"], spec["subset"])).fetchone():
            raise ValueError("Register calibration thresholds before either controlled experiment starts")
        key = digest(dict(version=research.VERSION, kind=KIND, definition=definition))
        if approval is None:
            return dict(id=key, definition=definition, registered=False)
        validate(HASH, approval, "exact calibration digest")
        if approval != key:
            raise ValueError("Calibration changed. Review its exact current definition.")
        return dict(research.store(db, KIND, definition), registered=True)


def paired_blocks(rows):
    blocks = defaultdict(dict)
    for item in rows:
        block = (item["task"], item["repeat"])
        blocks[block][item["variant"]] = research_metrics.binary(item)
    return blocks


def compare(definition, full, subset):
    variants = [item["id"] for item in full["manifest"]["design"]["variants"]]
    baseline, *treatments = variants
    full_blocks = paired_blocks(full["rows"])
    subset_blocks = paired_blocks(subset["rows"])
    seed = full["manifest"]["design"]["seed"]
    tolerance = definition["tolerance"]
    comparisons = []
    all_complete = all(value is not None for blocks in (full_blocks, subset_blocks)
                       for block in blocks.values() for value in block.values())
    eligible_sources = all(not item["superseded"] and item["status"] in ("checked", "reproduced")
                           for result in (full, subset) for item in result.get("source_status", ()))
    for variant in treatments:
        changes = defaultdict(list)
        for key in sorted(subset_blocks):
            large, small = full_blocks[key], subset_blocks[key]
            if all(frame[name] is not None for frame in (large, small) for name in (baseline, variant)):
                changes[key[0]].append((small[variant] - small[baseline]) - (large[variant] - large[baseline]))
        estimate = research_metrics.clustered(changes, seed)
        comparable = estimate["tasks"] >= definition["minimum_task_clusters"]
        interval = estimate["interval95"]
        outcome = "insufficient-data"
        if not eligible_sources:
            outcome = "source-ineligible"
        elif all_complete and comparable and interval:
            outcome = "within-tolerance" if -tolerance <= interval[0] <= interval[1] <= tolerance else (
                "outside-tolerance" if interval[1] < -tolerance or interval[0] > tolerance else "inconclusive")
        comparisons.append(dict(baseline=baseline, treatment=variant, separate_execution_difference=estimate,
                                full_contrast=next(item for item in full["analysis"]["contrasts"] if item["treatment"] == variant),
                                subset_contrast=next(item for item in subset["analysis"]["contrasts"] if item["treatment"] == variant),
                                missing_blocks=len(subset_blocks) - estimate["repeat_blocks"], outcome=outcome))
    return dict(comparisons=comparisons, tolerance=tolerance, complete=all_complete, eligible_sources=eligible_sources,
                coverage=dict(full_cells=len(full["rows"]), subset_cells=len(subset["rows"])),
                interpretation="Calibration uses different executions on shared benchmark tasks. It is not a new held-out task sample.")


def evaluate(root, projects, key):
    from . import research

    with database(root, read_only=True) as db:
        definition = research.body(db, key, KIND)
        reconstructed = freeze(db, projects, {item: definition[item] for item in
                               ("full", "subset", "tolerance", "minimum_task_clusters")})
        if definition != reconstructed:
            raise ValueError("The calibration definition or its scope changed")
    full, subset = (research.inspect(root, projects, definition[item]) for item in ("full", "subset"))
    result = compare(definition, full, subset)
    return dict(result, id=key, definition=definition, full_observation=full["record_sha256"],
                subset_observation=subset["record_sha256"])


def perform(root, projects, action, args):
    from . import research

    if action == "calibration-evaluate":
        research.fields(args, ("id",))
        return evaluate(root, projects, args["id"])
    if action == "calibration-preview":
        research.fields(args, ("spec",))
        return register(root, projects, args["spec"])
    research.fields(args, ("spec", "approval"))
    return register(root, projects, args["spec"], args["approval"])
