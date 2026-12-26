import unittest

from run_engine import journal, planner, research, review, scheduler, task_continuity, task_inbox, task_routing, tasks
from tests import test_run_engine


class ResearchProcedureTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_run_engine.RunEngineTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.project = self.fixture.project
        self.registry = self.fixture.workspace
        self.scope = research.project_set(self.registry, (self.project,))
        self.project_id = research.project_id(self.project)
        self.assignment = self.fixture.assignment()
        job = self.fixture.scope_job()
        certified = planner.make_plan(self.project, self.assignment["id"], dict(
            jobs=[job], work_contract=dict(max_activations=1)))
        run = self.fixture.approve(certified)
        benchmark = self.call("put", dict(kind="task", definition=dict(title="Compatibility",
            reference=dict(project=self.project_id, run=run, evaluator="scope"), split="development",
            domain="engineering", difficulty="simple", horizon="short", coupling="low", risk="low", tools="built-in")))
        self.task = tasks.create(self.project, title="Keep CLI compatibility", agent="local-check",
                                 role_version=tasks.role_pin(None))
        self.benchmark = benchmark["id"]

    def call(self, action, args, scope=None):
        return research.perform(self.registry, scope or self.scope, action, args)

    def decision(self, summary, version=None, decision=None):
        status = tasks.get_task(self.project, self.task["id"])
        result = task_continuity.save_decision(self.project, self.task["id"], revision=status["revision"],
                                              summary=summary, rationale="Keep the compatibility contract",
                                              visibility="current-owner", decision=decision, version=version)
        current = tasks.get_task(self.project, self.task["id"])
        return dict(project=self.project_id, task=self.task["id"], event=current["revision"]), result

    def spec(self, source, **options):
        return dict(task=self.benchmark, project=self.project_id, lesson="Check the retained flag on the approved revision.",
                    conditions="For the compatibility fixture only",
                    roles=[dict(role="local-check", version=self.task["role_version"])], sources=[source],
                    counterexamples=[dict(condition="The requested change intentionally removes the flag.",
                                          reason="This compatibility procedure does not apply.")], **options)

    def register(self, spec):
        preview = self.call("procedure-preview", spec)
        return self.call("procedure-register", dict(spec=spec, approval=preview["id"]))

    def decide(self, candidate, decision, *, reason="Reviewed the scope and retained the counterexample."):
        args = dict(id=candidate, decision=decision, reason=reason)
        preview = self.call("procedure-review", args)
        return self.call("procedure-review", dict(args, approval=preview["id"]))

    def package(self, candidate, **changes):
        args = dict(id=candidate, project=self.project_id, role="local-check", role_version=self.task["role_version"])
        return self.call("procedure-package", dict(args, **changes))

    def test_edited_lesson_adoption_and_rollback_never_change_project_or_profile(self):
        before = self.fixture.git(self.project, "rev-parse", "HEAD")
        source, _ = self.decision("Retain the existing CLI flag")
        spec = self.spec(source)
        first = self.register(spec)["id"]
        with self.assertRaisesRegex(ValueError, "manual adoption"):
            self.package(first)
        initial = self.decide(first, "adopt-for-manual-use")
        self.assertEqual(self.package(first)["review"], initial["id"])
        after = self.register(dict(spec, prior=first, lesson="Check the flag and the legacy alias."))["id"]
        self.decide(after, "adopt-for-manual-use")
        rollback = self.decide(after, "rollback")
        self.assertEqual(rollback["definition"]["replacement"], first)
        with self.assertRaisesRegex(ValueError, "manual adoption"):
            self.package(after)
        self.assertEqual(self.package(first)["instructions"], spec["lesson"])
        with self.assertRaisesRegex(ValueError, "outside the reviewed"):
            self.package(first, role_version="0" * 64)
        self.assertEqual(before, self.fixture.git(self.project, "rev-parse", "HEAD"))
        self.assertIsNone(tasks.get_task(self.project, self.task["id"])["active_run"])

    def test_changed_decision_and_withdrawn_citation_remain_inspectable_but_ineligible(self):
        ref, decision = self.decision("First defensible decision")
        doc = dict(title="Fixture source", citation="Synthetic source", date="2026-01-01", status="checked",
                   method="Check the scoped fixture", sample="One fixture", comparator="None", route_settings="Local only",
                   resources="Unknown", findings="Author recorded compatibility", limitations="Fixture only",
                   applicability="Same source revision")
        original = self.call("put", dict(kind="source", definition=doc))["id"]
        spec = dict(self.spec(ref), sources=[ref, {"source":original}])
        first = self.register(spec)["id"]
        self.decide(first, "adopt-for-manual-use")
        self.decision("A choice for this fixture only", decision=decision["id"], version=1)
        self.call("put", dict(kind="source", definition=dict(doc, supersedes=original, status="withdrawn")))
        state = self.call("procedure-inspect", {"id":first})
        self.assertFalse(state["manual_use_eligible"])
        self.assertEqual(len(state["reviews"]), 1)
        self.assertFalse(any(item["eligible"] for item in state["sources"]))
        with self.assertRaisesRegex(ValueError, "manual adoption"):
            self.package(first)
        self.decide(first, "retire")

    def test_verified_work_source_requires_actual_independent_check_and_exposed_project(self):
        identifier = self.task["id"]
        text = "Keep the current checked behavior."
        message = task_inbox.send(self.project, identifier, conversation=self.task["conversation"], client_request="check",
                                  mode="steer", text=text, clauses=[dict(start=0, end=len(text), kind="work")])
        requirement = task_routing.route_saved(self.project, identifier, message["id"])["requirements"][0]
        job = self.fixture.scope_job()
        spec = dict(jobs=[job], review=dict(authors=[job["id"]], criteria=[
            dict(id="compatibility", requested="Check the compatibility paths", evidence=[job["id"]])]))
        plan = planner.make_plan(self.project, self.assignment["id"], spec, task=identifier)
        run = self.fixture.approve(plan)
        self.assertEqual(scheduler.execute(self.project, run)["state"], "completed")
        from run_engine import attention
        def current_action():
            return next((item["action"] for item in attention.page(self.project)["items"] if item["run"] == run), None)
        self.assertEqual(current_action(), "review")
        inspected = review.inspect(self.project, run)
        handoff = inspected["handoff_id"]
        current = tasks.get_task(self.project, identifier)
        verification = dict(requirement=requirement["id"], version=requirement["version"], run=run, handoff=handoff,
                            criterion="compatibility", revision=current["revision"], steering_revision=1)
        with self.assertRaisesRegex(ValueError, "independent approval"):
            task_routing.verify_work(self.project, identifier, **verification)
        review.decide(self.project, run, handoff=handoff, verdict="approved", by="fixture-reviewer", note="Checked exact receipt")
        self.assertEqual(current_action(), "inbox")
        event = task_routing.verify_work(self.project, identifier, **verification)
        self.assertIsNone(current_action())
        outcome = task_routing.requirements(self.project, identifier)["requirements"][0]["outcome"]
        self.assertEqual((outcome["run"], outcome["handoff"], outcome["checks"]), (run, handoff, ["scope"]))
        lesson = self.spec(dict(project=self.project_id, task=identifier, event=event["id"]))
        registered = self.register(lesson)
        no_project = research.project_set(self.registry)
        for call, args in (("procedure-inspect", {"id":registered["id"]}),
                           ("procedure-preview", lesson)):
            with self.assertRaisesRegex(ValueError, "explicitly exposed"):
                self.call(call, args, no_project)
        self.assertEqual(registered["definition"]["evidence"][0]["evidence"]["handoff"], handoff)
        self.assertEqual(journal.status(self.project, run)["jobs"]["scope"]["attempts"][0]["state"], "passed")

    def test_scoped_decided_correction_cannot_be_reused_after_a_later_replacement(self):
        identifier = self.task["id"]
        conversation = self.task["conversation"]
        earlier = "Keep the original flag."
        saved = task_inbox.send(self.project, identifier, conversation=conversation, client_request="original",
                                mode="steer", text=earlier, clauses=[dict(start=0, end=len(earlier), kind="constraint")])
        prior = task_routing.route_saved(self.project, identifier, saved["id"])["requirements"][0]

        def correct(request, text, source):
            return task_inbox.send(self.project, identifier, conversation=conversation, client_request=request,
                                   mode="steer", text=text, clauses=[dict(start=0, end=len(text), kind="constraint",
                                   replaces={key:source[key] for key in ("id", "version")})])

        corrected = correct("correction", "Keep the original flag as an alias.", prior)
        event = next(item for item in reversed(tasks.get_task(self.project, identifier)["events"])
                     if item["kind"] == "message-routed")
        clause = task_routing.route_saved(self.project, identifier, corrected["id"])["requirements"][0]
        candidate = self.register(self.spec(dict(project=self.project_id, task=identifier, event=event["id"])))
        scoped = candidate["definition"]["evidence"][0]
        self.assertEqual(scoped["evidence"]["corrections"][0]["replaces"]["id"], prior["id"])
        self.decide(candidate["id"], "adopt-for-manual-use")
        correct("later", "Preserve the other alias for older consumers.", clause)
        latest = self.call("procedure-inspect", {"id":candidate["id"]})
        self.assertEqual(latest["state"], "adopt-for-manual-use")
        self.assertFalse(latest["manual_use_eligible"])
