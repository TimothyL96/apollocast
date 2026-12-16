"""G08-A graph/profile contracts, including unchanged legacy semantics."""
import copy
import sqlite3
from contextlib import closing
from unittest import TestCase

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import collective, graph
from team_builder import configurations, model, store


def team():
    nodes = [model.new_seat("worker", key, None) for key in ("alpha", "beta", "watch")]
    nodes[0]["custom_role"] = dict(label="Investigator", behaviors=["report", "check"])
    nodes[1]["custom_role"] = dict(label="Independent challenger", behaviors=["report"])
    nodes[2]["custom_role"] = dict(label="Local observer", behaviors=["observe"])
    nodes[1]["needs"] = ["alpha"]
    return dict(nodes=nodes, slots=2, next_id=4, defaults={}, role_defaults={},
                architecture=dict(version=1, groups=[dict(id="population", label="Private population", parent=None, members=[]),
                    dict(id="branch", label="Branch", parent="population", members=["alpha"])], edges=[
                    dict(id="request", kind="request", source="alpha", target="beta", pass_on="full-authorized"),
                    dict(id="return", kind="reply", source="beta", target="alpha", pass_on="targeted"),
                    dict(id="watch-edge", kind="observe", source="population", target="watch", pass_on="none")]))


class GraphContracts(TestCase):
    def test_directional_filters_are_bound_and_exclude_private_fields(self):
        from run_engine import context, scheduler
        raw = team()
        raw["architecture"]["edges"] = [dict(id="data", kind="share", source="alpha",
            target="beta", pass_on="custom", report_fields=["answer"])]
        jobs = [dict(id="start", kind="harness", seat="alpha", needs=[], disclose=[]),
                dict(id="end", kind="harness", seat="beta", needs=["start"], disclose=["start"])]
        saved = model.validate_team(raw)
        route = graph.routes(saved, jobs, {})["end"]["start"]
        self.assertEqual(scheduler.project_report('{"answer":"ok","private":"hidden"}', route), '{"answer":"ok"}')
        for bad in ('{}', '{"answer":{}}', '{"answer":"a","answer":"b"}'):
            with self.assertRaises(ValueError):
                scheduler.project_report(bad, route)
        self.assertEqual(scheduler.project_report("private", dict(pass_on="minimal")), '{"state":"passed"}')
        job = dict(jobs[1], graph_routes={"start": dict(pass_on="assignment-only")})
        self.assertEqual(context.content_dependencies(job), [])
        raw["architecture"]["edges"][0]["kind"] = "request"
        with self.assertRaises(ValueError):
            model.validate_team(raw)

    def test_rootless_forest_group_resolution_and_round_trip(self):
        raw = team()
        normalized = model.validate_team(raw)
        self.assertEqual(normalized, raw)
        self.assertEqual(graph.channels(normalized)[("observe", "alpha", "watch")]["id"], "watch-edge")
        self.assertEqual(graph.projection(normalized)["organization"], [])
        self.assertEqual(graph.projection(normalized)["dependencies"], [dict(source="alpha", target="beta")])
        self.assertEqual(store.profile_version(normalized), 5)
        with closing(sqlite3.connect(":memory:")) as db:
            pinned = configurations.pin(db, raw)
            restored, _ = configurations.restore(db, pinned["id"])
            self.assertEqual(configurations.signature(restored), configurations.signature(raw))
            self.assertEqual(restored["nodes"][1]["needs"], ["alpha"])
            self.assertEqual(configurations.lineage(db, pinned["id"], restored)["profile"], pinned["id"])
            restored["architecture"]["edges"].pop()
            with self.assertRaisesRegex(ValueError, "no longer matches"):
                configurations.lineage(db, pinned["id"], restored)
        raw["nodes"][2]["parent"] = "beta"
        self.assertEqual(graph.projection(model.validate_team(raw))["organization"], [dict(source="beta", target="watch")])

    def test_nested_session_policy_requires_eligible_route_and_original_contract(self):
        raw = team()
        raw["architecture"]["groups"][0]["require_session_ref"] = True
        saved = model.validate_team(raw)
        with closing(sqlite3.connect(":memory:")) as db:
            pinned = configurations.pin(db, saved)
            restored, _ = configurations.restore(db, pinned["id"])
            self.assertTrue(restored["architecture"]["groups"][0]["require_session_ref"])
        saved["nodes"][0]["effective"] = dict(harness="codex")
        plan = dict(assignment=dict(team=saved), jobs=[dict(id="report", seat="alpha", kind="harness")])
        self.assertEqual(graph.session_jobs(plan), {"report"})
        graph.require_role_limits(plan, 1)
        with self.assertRaisesRegex(ValueError, "contract"):
            graph.require_role_limits(plan, None)
        with self.assertRaisesRegex(ValueError, "contract"):
            graph.require_role_limits(dict(plan, amendment={"parent": "older"}), 1)
        saved["nodes"][0]["effective"] = dict(harness="other")
        with self.assertRaisesRegex(ValueError, "Codex"):
            graph.require_role_limits(plan, 1)
        raw["architecture"]["groups"][0]["require_session_ref"] = 1
        with self.assertRaises(ValueError):
            model.validate_team(raw)

    def test_nested_limits_and_bindings_round_trip_without_grants(self):
        raw = team()
        raw["nodes"][0]["custom_role"]["binding"] = "investigate"
        raw["nodes"][2]["custom_role"]["binding"] = "observe"
        parent = raw["architecture"]["groups"][0]
        parent.update(max_members=1, max_jobs=1)
        with closing(sqlite3.connect(":memory:")) as db:
            pinned = configurations.pin(db, raw)
            restored, _ = configurations.restore(db, pinned["id"])
            self.assertEqual(restored["architecture"], raw["architecture"])
            self.assertEqual(restored["nodes"][0]["custom_role"], raw["nodes"][0]["custom_role"])
        authorized = dict(id="one", kind="harness", seat="alpha", needs=[], disclose=[])
        graph.routes(raw, [authorized], {})
        with self.assertRaisesRegex(ValueError, "nested job limit"):
            graph.routes(raw, [authorized, dict(authorized, id="two")], {})
        parent.update(members=["beta"])
        with self.assertRaisesRegex(ValueError, "nested member limit"):
            model.validate_team(raw)
        for value in (True, -1, 0, 501, 2.5):
            parent.update(members=[], max_jobs=value)
            with self.assertRaisesRegex(ValueError, "Group limit"):
                model.validate_team(raw)

    def test_check_role_restricts_tool_and_plan_bounds_without_granting_it(self):
        role = graph.role(dict(label="Check paths", behaviors=["check"], binding="verify",
                               check_tool="scope-check@1.0.0", max_jobs=1, max_attempts_per_job=2))
        seat = dict(id="checker", custom_role=role)
        job = dict(kind="tool", seat="checker", tool=role["check_tool"])
        plan = dict(assignment=dict(team=dict(nodes=[seat])), jobs=[job])
        graph.require_role_limits(plan, 2)
        self.assertNotIn("tools", seat)
        for cap in (None, 3):
            with self.assertRaisesRegex(ValueError, "role attempt"):
                graph.require_role_limits(plan, cap)
        with self.assertRaisesRegex(ValueError, "role check tool"):
            graph.require_role_limits(dict(plan, jobs=[dict(job, tool="different@1.0.0")]), 2)
        for fields in (dict(max_jobs=True), dict(behaviors=["report"]), dict(check_tool="latest"),
                       dict(required_input="source"), dict(max_attempts_per_job=0)):
            with self.assertRaises(ValueError):
                graph.role(dict(role, **fields))

    def test_binding_narrows_the_declared_behavior(self):
        harness = dict(kind="harness")
        for binding, valid, invalid in (
            ("investigate", harness, dict(harness, disclose=["prior"])),
            ("investigate", harness, dict(harness, restart_context="structured")),
            ("implement", dict(kind="edit"), harness),
            ("verify", dict(kind="tool"), harness),
            ("observe", dict(harness, observe_jobs=["subject"]), harness),
            ("consolidate", dict(harness, disclose=["x", "y"]), dict(harness, disclose=["x"])),
            ("adjudicate", dict(harness, acceptance={"check": ["ok"]}), harness),
            ("delegate", dict(harness, max_requests=1), harness),
            ("seek-information", dict(harness, max_requests=1), dict(harness, max_requests=1, disclose=["x"])),
            ("answer-request", dict(harness, request_gate="q", request_payload="addressed", disclose=["q"]),
             dict(harness, request_gate="q", request_payload="addressed", disclose=["q", "other"])),
            ("preserve-context", dict(harness, disclose=["x"]), dict(harness, disclose=["x"], max_requests=1)),
        ):
            with self.subTest(binding=binding):
                seat = dict(custom_role=graph.role(dict(label="Same title", behaviors=list(graph.BEHAVIORS), binding=binding)))
                graph.require_behavior(seat, valid)
                with self.assertRaisesRegex(ValueError, "role binding"):
                    graph.require_behavior(seat, invalid)
        seat = dict(custom_role=dict(label="Combine", behaviors=["report"], binding="consolidate"))
        job = dict(harness, disclose=["first", "second"], quorum=dict(members=["first", "second", "third"], minimum=2))
        with self.assertRaisesRegex(ValueError, "consolidate"):
            graph.require_behavior(seat, job)
        job["disclose"].append("third")
        graph.require_behavior(seat, job)
        for binding in ("verify", "spawn", None):
            with self.assertRaises(ValueError):
                graph.role(dict(label="Review", behaviors=["report"], binding=binding))

    def test_bounded_views_do_not_publish_paths_or_grant_order_only_disclosure(self):
        path = "private/review.txt"
        jobs = [dict(id="draft", seat="alpha", kind="edit", needs=[], write_paths=[path], files=[dict(path=path)]),
                dict(id="check", seat="beta", kind="tool", needs=["draft"], candidate=True),
                dict(id="observe", seat="watch", kind="harness", needs=["draft"], observe_jobs=["draft"],
                     context=dict(effective=["observer_metadata"], order_only_dependencies=["draft"]))]
        plan = dict(assignment=dict(team=team()), commit="1" * 40, jobs=jobs,
                    review=dict(criteria=[dict(id="pass", evidence=["check"])]))
        views = collective.planned_views(plan)
        self.assertNotIn(path, repr(views))
        self.assertEqual(views["repository"]["edges"][0]["source"], views["repository"]["edges"][1]["target"])
        self.assertEqual(views["membership"]["total"], 2)
        self.assertEqual(views["organization"]["total"], 0)
        self.assertEqual(views["channels"]["total"], 3)
        self.assertEqual(views["channels"]["edges"][-1]["source"], "group:population")
        self.assertEqual(views["dependency"]["total"], 2)
        self.assertEqual(views["observation"]["total"], 1)
        self.assertEqual(views["communication"]["total"], 0)
        self.assertEqual(views["candidate"]["total"], 2)
        self.assertEqual(views["evidence"]["edges"][0]["target"], "criterion:pass")
        limited = collective.planned_views(plan, limit=1)
        self.assertEqual(limited["assignment"]["coverage"], "partial")
        self.assertEqual(len(limited["assignment"]["edges"]), 1)
        self.assertEqual(limited["observation"]["coverage"], "complete")

    def test_cycles_and_permissions(self):
        for mutator in (
            lambda t: t["nodes"][0].update(parent="beta") or t["nodes"][1].update(parent="alpha"),
            lambda t: t["nodes"][0].update(needs=["beta"]),
            lambda t: t["architecture"]["groups"][0].update(parent="branch"),
            lambda t: t["architecture"]["groups"][0].update(members=["alpha"]),
            lambda t: t["architecture"]["edges"][0].update(source="missing"),
            lambda t: t["architecture"]["edges"].pop(0),
            lambda t: t["architecture"]["edges"][2].update(pass_on="full-authorized"),
            lambda t: t["architecture"]["edges"][2].update(target="beta"),
            lambda t: t["architecture"]["edges"].append(dict(id="duplicate",kind="observe",source="alpha",target="watch",pass_on="none")),
            lambda t: t["nodes"][0]["custom_role"].update(behaviors=["approve"]),
        ):
            raw = team()
            mutator(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                model.validate_team(raw)
        graph.require_behavior(team()["nodes"][0], {"kind":"harness"})
        with self.assertRaises(ValueError):
            graph.require_behavior(team()["nodes"][0], {"kind":"edit"})

    def test_legacy_requires_root_and_does_not_gain_graph_fields(self):
        legacy = copy.deepcopy(model.PRESETS["Delivery"])
        self.assertEqual(model.validate_team(legacy), legacy)
        self.assertEqual(store.profile_version(legacy), 1)
        self.assertNotIn("architecture", configurations.signature(legacy))
        legacy["nodes"][1]["parent"] = None
        with self.assertRaises(ValueError):
            model.validate_team(legacy)


class ChannelContracts(TestCase):
    def jobs(self):
        return [dict(id="ask", seat="alpha", kind="harness", needs=[], disclose=[]),
                dict(id="respond", seat="beta", kind="harness", needs=["ask"], disclose=["ask"]),
                dict(id="read", seat="alpha", kind="harness", needs=["respond"], disclose=["respond"], retrieval_query="answer")]

    def choices(self):
        return {"respond": {"ask": {"kind":"request"}}, "read": {"respond": {"kind":"reply", "request":"ask"}}}

    def test_correlated_static_request_and_reply(self):
        raw = team()
        jobs = self.jobs()
        expected = graph.routes(raw, jobs, self.choices())
        self.assertEqual(expected["respond"]["ask"]["correlation"], expected["read"]["respond"]["correlation"])
        self.assertEqual(expected["read"]["respond"]["pass_on"], "targeted")
        plan = dict(assignment=dict(team=raw), jobs=[dict(job, graph_routes=expected[job["id"]]) for job in jobs])
        graph.require_plan(plan)
        plan["jobs"][2]["graph_routes"]["respond"]["correlation"] = "forged"
        with self.assertRaisesRegex(ValueError, "routing changed"):
            graph.require_plan(plan)

    def test_existing_job_id_grammar_in_correlated_exchange(self):
        jobs = self.jobs()
        jobs[0]["id"] = "Ask.v1"
        jobs[1].update(id="Respond_v1", needs=["Ask.v1"], disclose=["Ask.v1"])
        jobs[2].update(needs=["Respond_v1"], disclose=["Respond_v1"])
        choices = {"Respond_v1": {"Ask.v1": {"kind":"request"}},
                   "read": {"Respond_v1": {"kind":"reply", "request":"Ask.v1"}}}
        routes = graph.routes(team(), jobs, choices)
        self.assertEqual(routes["Respond_v1"]["Ask.v1"]["correlation"], routes["read"]["Respond_v1"]["correlation"])

    def test_reverse_initiation_wrong_reply_target_and_duplicate(self):
        for change in ("reverse", "wrong-request", "duplicate", "not-targeted", "invalid-choice", "observer-edit"):
            jobs, choices = self.jobs(), self.choices()
            if change == "reverse":
                choices["read"] = {"respond": {"kind":"request"}}
            elif change == "wrong-request":
                choices["read"]["respond"]["request"] = "missing"
            elif change == "duplicate":
                jobs.append(dict(jobs[2], id="another"))
                choices["another"] = choices["read"]
            elif change == "not-targeted":
                jobs[2].pop("retrieval_query")
            elif change == "invalid-choice":
                choices["respond"]["ask"] = None
            else:
                jobs.append(dict(id="invalid", seat="watch", kind="edit", needs=[]))
            with self.subTest(change=change), self.assertRaises(ValueError):
                graph.routes(team(), jobs, choices)

    def test_disconnected_and_order_only(self):
        jobs = self.jobs()[:2]
        jobs[1].pop("disclose")
        self.assertEqual(graph.routes(team(), jobs, {})["respond"], {})
        jobs[1]["disclose"] = ["ask"]
        with self.assertRaisesRegex(ValueError, "directional content"):
            graph.routes(team(), jobs, {})
