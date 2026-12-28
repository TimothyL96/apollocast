import copy
from unittest import TestCase, mock

from run_engine import advice


class PlanAdviceTests(TestCase):
    def setUp(self):
        self.owner = dict(
            kind="edit",
            id="main",
            seat="owner",
            needs=[],
            files=[dict(path="source", bytes=100)],
            write_paths=["main.py"],
            direct=dict(limits=dict(max_calls=4), requested=dict(provider="sample")),
        )
        self.helper = dict(
            kind="edit",
            id="part",
            seat="worker",
            needs=[],
            files=[dict(path="source", bytes=100)],
            write_paths=["part.py"],
        )
        self.check = dict(kind="tool", id="check", seat="owner", needs=["main", "part"])
        self.jobs = [self.owner, self.helper, self.check]
        team = dict(
            nodes=[
                dict(id="owner", effective=dict(harness="direct", model="v1")),
                dict(id="worker", effective=dict(harness="sample")),
            ]
        )
        self.plan = dict(
            jobs=self.jobs, assignment=dict(team=team), run_slots=2, project_slots=2, workspace_slots=3
        )
        self.readiness = {j["id"]: dict(ready=True) for j in self.jobs}
        self.limits = dict(
            project="p",
            policy=dict(rules=[dict(routes=["direct/sample"], parallel=3)]),
            holds={},
            windows=[dict(remaining=4, ordinary=3, alert=True, resets_at=100, active=0)],
        )

    def preview(self):
        original = copy.deepcopy(self.plan)
        with mock.patch.object(advice.usage_limits, "status", return_value=self.limits):
            result = advice.describe(None, self.plan, self.readiness)
        self.assertEqual(self.plan, original)
        return result

    def test_concurrency_quota_and_scope_conflicts(self):
        result = self.preview()
        self.assertEqual(
            (result["mode"], result["dependency_depth"], result["parallel_opportunity"]), ("parallel", 2, 2)
        )
        self.assertEqual(result["checks"], ["check"])
        self.assertTrue(result["windows"][0]["risk"])
        self.assertEqual(result["shared_read_paths"], 1)
        self.assertEqual(result["first_attempt_direct_call_cap"], 4)
        self.assertIsNone(result["spend"])
        self.helper.update(write_paths=["MAIN.py"])
        self.assertEqual(self.preview()["overlapping_writes"], [["main", "part"]])
        self.assertEqual(self.preview()["mode"], "selective")
        self.helper.update(write_paths=["part.py"], needs=["main"])
        self.assertEqual(self.preview()["parallel_opportunity"], 1)
        self.assertEqual(self.preview()["mode"], "selective")
        self.helper.update(needs=["missing"], unresolved_dependencies=dict(jobs=["missing"]))
        self.assertEqual(self.preview()["mode"], "incomplete")

    def test_author_owns_a_mixed_plan_unless_an_owner_was_chosen(self):
        self.helper.update(kind="harness")
        self.helper.pop("write_paths")
        self.jobs.reverse()
        self.assertEqual(self.preview()["owner"], "owner")
        self.assertEqual(self.preview()["helpers"][0]["job"], "part")
        self.plan["task"] = dict(agent="worker")
        self.assertEqual(self.preview()["owner"], "worker")
        self.assertEqual(self.preview()["helpers"][0]["job"], "main")

    def test_token_rules_and_first_call_history(self):
        rule, = self.limits["policy"]["rules"]
        rule["output_tokens"] = 500
        self.owner["direct"]["limits"]["max_output_tokens"] = 100
        window, = self.limits["windows"]
        window.update(ordinary=4, output_tokens=100)
        self.assertFalse(self.preview()["windows"][0]["risk"])
        window["output_tokens"] = 101
        result = self.preview()
        self.assertTrue(result["windows"][0]["risk"])
        self.assertIn("output token", " ".join(result["warnings"]))
        rule["input_tokens"] = 1000
        self.assertIn("Input tokens", " ".join(self.preview()["warnings"]))
        role = self.plan["assignment"]["team"]["nodes"][0]
        signature = advice.resource_history.feature
        self.assertNotEqual(signature(role, self.owner, "primary"),
                            signature(role, self.owner, "primary", continuation=True))

    def test_single_owner_does_not_drop_verification(self):
        self.helper.update(seat="owner")
        self.assertEqual(self.preview()["mode"], "single")
        self.assertEqual(self.preview()["checks"], ["check"])
        self.jobs[:] = [dict(self.check, needs=[])]
        self.assertEqual(self.preview()["mode"], "checks-only")
        self.assertEqual(self.preview()["first_attempt_native_launches"], 0)

    def test_unconfigured_direct_route_and_pending_checks(self):
        self.owner["direct"]["requested"]["provider"] = None
        self.plan["task"] = dict(agent="worker")
        self.readiness["main"] = dict(ready=False, status="blocked", approval_blocked=True)
        blocked = self.preview()
        self.assertEqual(blocked["helpers"][0]["route"], "Direct API · provider required")
        self.assertEqual(blocked["windows"], [])
        self.assertEqual(blocked["blocked"], ["main"])
        self.assertIn("Resolve job readiness before approving this plan.", blocked["warnings"])

        self.owner["direct"]["requested"]["provider"] = "sample"
        self.limits["windows"][0]["ordinary"] = 4
        self.readiness["main"] = dict(ready=False, status="checks-required", approval_blocked=False)
        pending = self.preview()
        self.assertEqual(pending["first_attempt_direct_call_cap"], 4)
        self.assertEqual(pending["blocked"], [])
        self.assertEqual(pending["warnings"], ["Task readiness lists the checks due at approval or Start."])
