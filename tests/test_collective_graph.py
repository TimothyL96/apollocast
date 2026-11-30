"""G08-A graph/profile contracts, including unchanged legacy semantics."""
import copy
import sqlite3
from contextlib import closing
from unittest import TestCase

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import graph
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
