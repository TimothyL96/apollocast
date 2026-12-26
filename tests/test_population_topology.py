"""Executed independent populations with bounded, private interventions."""
import json
from types import SimpleNamespace
from unittest import TestCase, mock

from run_engine import adapters, collective, foundation, planner, process, review, scheduler, trace
from tests.codex_fixture import mock_invocation
from team_builder import configurations
from team_builder.store import database, perform
from tests import test_adaptive_workflows


class PopulationTopologyTests(TestCase):
    for name in ('setUp', 'prepare', 'git', 'new_project', 'assignment', 'approve',
                 'child', 'run_cli', 'plan', 'setup_policy'):
        locals()[name] = getattr(test_adaptive_workflows.AdaptiveWorkflowTests, name)
    del name

    def test_subscriptions_cannot_add_subjects_or_hide_origin_from_required_observer(self):
        ticket, spec = self.setup_policy()
        arch = ticket["team"]["architecture"]
        policy = next(item for item in arch["observers"] if item["seat"] == "watch-a")
        for keys in ([], ["fast-watch-b"], ["unknown"], ["fast-watch-a", "fast-watch-a"]):
            policy["edge_ids"] = keys
            with self.assertRaises(ValueError):
                perform(self.project, "update", ticket)
        policy["edge_ids"] = ["fast-watch-a"]
        policy["decisions"] = True
        with self.assertRaisesRegex(ValueError, "Decision metadata"):
            perform(self.project, "update", ticket)
        del policy["decisions"]
        ticket = perform(self.project, "update", ticket)
        with self.assertRaisesRegex(ValueError, "subject scope"):
            self.plan(ticket, spec)

    def test_composed_populations_isolate_observers_and_bound_dissent(self):
        ticket, spec = self.setup_policy()
        arch = ticket["team"]["architecture"]
        arch["groups"].append(dict(id="investigators", label="Investigators", members=["fast", "late"],
                                   parent=None, require_session_ref=True))
        arch["edges"].append(dict(id="extra-observe", kind="observe", source="late",
                                  target="supervisor", pass_on="none"))
        supervisor = next(item for item in arch["observers"] if item["seat"] == "supervisor")
        supervisor.update(decisions=True, edge_ids=["watch-a-supervisor"])
        for observer in arch["observers"]:
            observer["controls"] = dict(audience="isolated-observer", max_activations=1, max_interventions=0,
                                        actions=["vote"] if observer["mode"] == "advisory" else [])
        supervisor["events"].append("attempt-started")
        late = next(seat for seat in ticket['team']['nodes'] if seat['id'] == 'late')
        late['context']['inputs'].append('dependency_outputs')
        ticket['team']['architecture']['edges'].append(dict(id='direct-evidence', kind='share',
            source='fast', target='late', pass_on='full-authorized'))
        ticket = perform(self.project, 'update', ticket)
        spec['jobs'][1].update(needs=['fast'], disclose=['fast'])
        with database(self.project) as db:
            base = configurations.pin(db, ticket['team'])
            workflow = configurations.put(db, 'workflow', dict(participation='adaptive', max_attempts_per_job=1, spec=spec))
            version = configurations.put(db, 'profile', dict(team=base['definition']['team'], workflow=workflow['id']))['id']
            preview = configurations.compose(db, [version, version], slots=3, include_workflows=True)
            composed = configurations.compose(db, [version, version], slots=3, include_workflows=True, approval=preview['id'])
            team, _ = configurations.restore(db, composed['profile'])
        ticket['team'] = team
        ticket = perform(self.project, 'update', ticket)
        plan = configurations.workflow_preview(self.project, ticket['id'], ticket['revision'], composed['profile'])['plan']
        populations = preview['components']
        jobs = {job['id']: job for job in plan['jobs']}
        seats = {job['seat']: job['id'] for job in plan['jobs']}
        variants = {}
        for index, component in enumerate(populations):
            for original, key in component['jobs'].items():
                variants[key] = (index, original)
        prompts = {}
        def adapter(seat, *, prompt, cwd, output_path, **kwargs):
            return SimpleNamespace(kind='codex', version='fixture', requested={}, confirmed={},
                                   permission_profile='fixture', capture_stdout=False,
                                   supplied=json.loads(prompt.split('\n\n')[-1]), seat=seat['id'])
        def execute(invocation, *, output, stdout, started, **kwargs):
            self.assertTrue(started())
            key = seats[invocation.seat]
            index, original = variants[key]
            prompts[key] = invocation.supplied
            stdout(json.dumps(dict(type="thread.started", thread_id="session-" + key)).encode() + b"\n")
            if original in ('watch-a', 'watch-b'):
                target = collective.advice_target(plan, jobs[key])
                choice = 'oppose' if index == 1 and original == 'watch-b' else 'support'
                value = json.dumps(dict(version=1, kind='adaptive-advice', action=target['action'],
                                        proposal=target['proposal'], recommendation=choice))
            else:
                value = f'PRIVATE-POPULATION-{index}-{original}'
            output.write_text(value, encoding='utf-8')
            return 'passed', None
        ready = {key: {'ready': True} for key in jobs}
        run = self.approve(plan)
        with mock.patch.object(planner, 'readiness', return_value=ready), \
             mock.patch('run_engine.preparation.readiness', return_value=ready), \
             mock.patch.object(adapters, 'prepare_adapter', side_effect=mock_invocation(adapter)), \
             mock.patch.object(process, 'execute', side_effect=execute):
            result = scheduler.execute(self.project, run)
        self.assertEqual(result['state'], 'completed', result)
        first, second = [component['jobs'] for component in populations]
        self.assertEqual(result['jobs'][first['action']]['state'], 'passed')
        self.assertEqual(result['jobs'][first['second']]['state'], 'passed')
        self.assertEqual(result['jobs'][second['action']]['state'], 'skipped')
        self.assertEqual(result['jobs'][second['second']]['state'], 'skipped')
        self.assertEqual(result['jobs'][second['action']]['attempts'], [])
        for index, component in enumerate(populations):
            dependency, = prompts[component['jobs']['late']]['dependencies']
            self.assertEqual(dependency['job'], component['jobs']['fast'])
            self.assertEqual(dependency['content'], f'PRIVATE-POPULATION-{index}-fast')
        for key, prompt in prompts.items():
            index, _ = variants[key]
            self.assertNotIn(f'PRIVATE-POPULATION-{1-index}-', json.dumps(prompt))
        handoff = review.inspect(self.project, run)['handoff']
        self.assertFalse(handoff['issues'], handoff['issues'])
        self.assertTrue(handoff['jobs'][first['action']]['adaptive_gate']['selected'])
        denied = handoff['jobs'][second['action']]['adaptive_gate']
        self.assertFalse(denied['selected'])
        self.assertEqual(denied['council']['reason'], 'opposing-advice')
        self.assertEqual(foundation.read(self.project, run)['reservation']['claimed'], 12)
        graph = collective.inspect(self.project, run)["execution"]
        self.assertEqual(graph["sessions"]["run"], dict(dispatches=12, distinct=12, unknown=0, repeated_in_run=0))
        for component in populations:
            metrics = graph["sessions"]["groups"][component["population"]]
            self.assertEqual(metrics["distinct"], sum(key in prompts for key in component["jobs"].values()))
        self.assertNotIn("session-" + first["fast"], json.dumps(graph))
        nodes = {node["job"]: node for node in graph["nodes"]}
        applied = nodes[first["action"]]["intervention"]
        recorded = graph["recorded_views"]
        self.assertIn(applied["dispatch"], [edge["event"] for edge in recorded["dispatch"]["edges"]])
        self.assertIn(applied["terminal"], [edge["event"] for edge in recorded["settlement"]["edges"]])
        self.assertTrue(recorded["observation"]["edges"])
        self.assertEqual(recorded["disclosure"]["total"], 2)
        self.assertTrue(any(edge["relation"] == "held" for edge in recorded["decision"]["edges"]))
        self.assertEqual(applied["state"], "passed")
        self.assertTrue(applied["dispatch"] and applied["terminal"])
        self.assertEqual(applied["coverage"], "complete")
        held = nodes[second["action"]]["intervention"]
        self.assertEqual(held["council"]["reason"], "opposing-advice")
        self.assertIsNone(held["dispatch"])
        self.assertIsNone(held["attempt"])
        self.assertNotIn("PRIVATE-POPULATION", json.dumps(graph))
        events = trace.read(self.project, run, limit=100)['events']
        self.assertTrue(any(e['job'] == first['action'] and e['kind'] == 'attempt-started' for e in events))
        self.assertFalse(any(e['job'] == second['action'] and e['kind'] == 'attempt-started' for e in events))

        for index, population in enumerate(populations):
            advisor = population["seats"]["watch-b"]
            after, votes, exposures = 0, [], []
            while after is not None:
                inspection = collective.inspect(self.project, run, observer=advisor, after=after)
                self.assertEqual(inspection["placement"]["actions"], ["vote"])
                self.assertEqual(inspection["placement"]["runtime"]["harness"], "codex")
                self.assertNotIn("PRIVATE-POPULATION", json.dumps(inspection))
                votes.extend(inspection["votes"])
                exposures.extend(item["exposure"] for item in inspection["activations"] if item["exposure"])
                after = inspection["next_after"]
            self.assertEqual([vote["recommendation"] for vote in votes], ["oppose" if index == 1 else "support"])
            self.assertEqual(votes[0]["selected"], index == 0)
            self.assertEqual(len(exposures), 1)
            watcher = population["seats"]["supervisor"]
            after, decisions = 0, []
            while after is not None:
                result = collective.inspect(self.project, run, observer=watcher, after=after)
                self.assertEqual(result["observer"]["subjects"], [population["seats"]["watch-a"]])
                decisions.extend(item["decision"] for item in result["observations"] if "decision" in item)
                after = result["next_after"]
            self.assertEqual(decisions, [dict(kind="observer_trigger", selected=True)])

        from run_engine import journal
        watch = first["watch-a"]
        observed = nodes[watch]["exposure"]
        self.assertGreater(observed["events"], 0)
        with journal.connection(journal.location(self.project), write=True) as db:
            event = next(item for item in journal.matching_events(db, run) if item["id"] == observed["event"])
            event["details"]["observer_metadata"]["sha256"] = "0" * 64
            db.execute("UPDATE events SET document=? WHERE id=?", (journal.encoded(event), event["id"]))
        updated = collective.inspect(self.project, run)["execution"]
        self.assertNotIn("exposure", next(node for node in updated["nodes"] if node["job"] == watch))
        self.assertEqual(foundation.read(self.project, run)["coverage"], "partial")
