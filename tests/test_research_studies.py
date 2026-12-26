import json
from pathlib import Path
from unittest import TestCase

from run_engine import planner, research
from team_builder.model import new_seat
from team_builder.store import perform
from tests import test_run_engine
from tool_catalog.checks import SCOPE


class ResearchStudyTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    scope_job = test_run_engine.RunEngineTests.scope_job
    approve = test_run_engine.RunEngineTests.approve

    def fixtures(self, count):
        paths = [self.project, *(self.new_project(f"study-{i}") for i in range(1, count))]
        for path in paths[1:]:
            self.git(path, "fetch", "--quiet", "--no-tags", str(self.project), "HEAD")
            self.git(path, "reset", "--hard", "FETCH_HEAD")
        return research.project_set(self.workspace, tuple(paths)), paths

    def cell(self, path, ordinal, variant, *, mode=None):
        criteria = f"Preserve approved behavior for fixture {ordinal}"
        ticket = perform(path, "create", dict(title=f"Fixture {ordinal}", profile="Custom", criteria=criteria))
        lead = ticket["team"]["nodes"][0]
        lead["tools"] = [SCOPE]
        seats = [lead["id"]]
        if mode is not None and mode != "single-agent":
            helper = new_seat("worker", "fixture-helper", lead["id"])
            helper["tools"] = [SCOPE]
            ticket["team"]["nodes"].append(helper)
            seats.append(helper["id"])
        ticket = perform(path, "update", ticket)
        jobs = [self.scope_job(path, "worker-0", lead["id"])]
        if len(seats) > 1:
            jobs.append(self.scope_job(path, "worker-1", seats[1]))
        if mode == "selective-delegation":
            jobs[0]["needs"] = ["worker-1"]
        evaluator = self.scope_job(path, "check", lead["id"], needs=[item["id"] for item in jobs])
        if variant == "candidate":
            jobs[0]["instruction"] = "Review the same committed source with the alternative procedure."
        plan = planner.make_plan(path, ticket["id"], dict(jobs=[*jobs, evaluator],
                                 work_contract=dict(max_activations=len(jobs) + 1)))
        return dict(project=research.project_id(path), run=self.approve(plan, path), evaluator="check")

    def task(self, scope, ref, ordinal, **kw):
        return research.put(self.workspace, scope, "task", dict(
            title=f"Task {ordinal}", reference=ref, split="development", domain="test",
            difficulty="moderate", horizon="short", coupling="low", risk="low", tools="checks", **kw))

    def suite(self, scope, name, tier, tasks, **kw):
        return research.put(self.workspace, scope, "suite", dict(title=name, tier=tier, tasks=tasks, **kw))["id"]

    def experiment(self, scope, suite, cells, variants, *, measured=False):
        spec = dict(version=1, title="Scoped comparison", question="Does the fixture comparison preserve the result?",
                    suite=suite, max_activations=4 * len(cells), measure_mechanisms=measured,
                    design=dict(kind="multi-arm" if len(variants) == 4 else "paired", variants=variants,
                                seed=3, repeats=1, smallest_effect=.1, order="balanced"), cells=cells)
        preview = research.preview(self.workspace, scope, spec)
        return research.register(self.workspace, scope, spec, preview["id"])["id"]

    def test_distinct_full_and_subset_runs_are_preregistered_and_calibrated(self):
        scope, paths = self.fixtures(10)
        variants = [dict(id="solo", label="Solo"), dict(id="candidate", label="Alternative")]
        cells, tasks = [], []
        for ordinal in range(3):
            references = [self.cell(paths[2 * ordinal + i], ordinal, arm["id"]) for i, arm in enumerate(variants)]
            key = self.task(scope, references[0], ordinal)["id"]
            tasks.append(key)
            cells.extend(dict(task=key, repeat=1, variant=arm["id"], reference=reference)
                         for arm, reference in zip(variants, references))
        full_suite = self.suite(scope, "Full", "full", tasks)
        subset_suite = self.suite(scope, "Focused", "focused", tasks[:2], parent=full_suite)
        focused = [dict(cell, reference=self.cell(paths[6 + i], i // 2, cell["variant"]))
                   for i, cell in enumerate(cells[:4])]
        full = self.experiment(scope, full_suite, cells, variants)
        subset = self.experiment(scope, subset_suite, focused, variants)
        spec = dict(full=full, subset=subset, tolerance=.2, minimum_task_clusters=2)
        preview = research.perform(self.workspace, scope, "calibration-preview", {"spec":spec})
        with self.assertRaisesRegex(ValueError, "Calibration changed"):
            research.perform(self.workspace, scope, "calibration-register",
                             {"spec":dict(spec, tolerance=.3), "approval":preview["id"]})
        registration = research.perform(self.workspace, scope, "calibration-register",
                                        {"spec":spec, "approval":preview["id"]})
        early = research.perform(self.workspace, scope, "calibration-evaluate", {"id":registration["id"]})
        self.assertFalse(early["complete"])
        self.assertEqual(early["comparisons"][0]["outcome"], "insufficient-data")
        for experiment in (full, subset):
            research.execute_experiment(self.workspace, scope, experiment, experiment)
        result = research.perform(self.workspace, scope, "calibration-evaluate", {"id":registration["id"]})
        self.assertTrue(result["complete"])
        self.assertEqual(result["comparisons"][0]["outcome"], "within-tolerance")
        self.assertEqual(result["coverage"], {"full_cells":6, "subset_cells":4})
        with self.assertRaisesRegex(ValueError, "before either"):
            research.perform(self.workspace, scope, "calibration-preview", {"spec":spec})

    def test_declared_modes_keep_fixture_structure_separate_from_unobserved_selection(self):
        from run_engine.research_modes import MODES

        scope, paths = self.fixtures(4)
        variants = [dict(id=f"mode-{i}", label=mode, mode=mode) for i, mode in enumerate(MODES)]
        refs = [self.cell(path, 0, arm["id"], mode=arm["mode"]) for path, arm in zip(paths, variants)]
        task = self.task(scope, refs[0], 0)["id"]
        suite = self.suite(scope, "Mode controls", "smoke", [task])
        cells = [dict(task=task, repeat=1, variant=arm["id"], reference=reference)
                 for arm, reference in zip(variants, refs)]
        identifier = self.experiment(scope, suite, cells, variants, measured=True)
        result = research.execute_experiment(self.workspace, scope, identifier, identifier)
        rows = {item["variant"]: item for item in result["rows"]}
        self.assertEqual(rows["mode-0"]["mechanism_observation"]["assessment"], "single-owner-participation-recorded")
        self.assertEqual(rows["mode-3"]["mechanism_observation"]["assessment"], "unknown")
        self.assertIsNone(rows["mode-3"]["mechanism_observation"]["monetary_cost"])
        self.assertTrue(all(item["mode_evidence"]["control"] == "deterministic-structure-fixture"
                            for item in result["manifest"]["cells"]))
        self.assertIn("mechanism_differences", result["analysis"]["contrasts"][0])

    def test_declared_task_family_cannot_cross_split_and_withdrawn_source_cannot_authorize(self):
        scope, paths = self.fixtures(2)
        first = self.cell(paths[0], 1, "solo")
        second = self.cell(paths[1], 2, "solo")
        task = self.task(scope, first, 1, task_family="shared-example")
        with self.assertRaisesRegex(ValueError, "another split"):
            research.put(self.workspace, scope, "task", dict(
                {key:value for key,value in task["definition"].items() if key not in ("signature","route","analysis_task","data")},
                split="held-out", reference=second))
        root = Path(__file__).resolve().parents[1]
        source = json.loads((root / "examples" / "research-source-withdrawn.json").read_text(encoding="utf-8"))
        recorded = research.perform(self.workspace, scope, "put", source)
        with self.assertRaisesRegex(ValueError, "ineligible source"):
            self.task(scope, second, 2, source_version=recorded["id"], data_rights="Metadata only")
