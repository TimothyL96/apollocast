"""Fresh operator actions have separate authority, capacity and origin proof."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, mock, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import adapters, fresh_actions, journal, planner, process, review, scheduler, trace
from team_builder import runs
from team_builder.model import new_seat
from team_builder.store import perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import script_help


class FreshActionsTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve

    @skipUnless(os.name == 'posix' and process.available(), 'trusted POSIX lifecycle')
    def test_separate_fresh_actions_and_origin_scope(self):
        ticket = self.assignment()
        seats = [new_seat('worker', name, None) for name in ('origin', 'target')]
        for seat in seats:
            seat['settings'] = dict(harness='codex', provider='chatgpt')
            seat['context'] = dict(version=1, mode='standard', inputs=['role_instructions', 'source'])
        ticket['team'].update(nodes=seats, next_id=3, architecture=dict(version=1,groups=[],edges=[]))
        ticket = perform(self.project, 'update', ticket)
        exe = self.workspace / 'codex'
        exe.write_text(script_help(f'#!{sys.executable}\n' + '''import sys,json
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login','status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read(); supplied=json.loads(text.split('\\n\\n')[-1])
 if 'fresh_action' in supplied:
  assert 'PRIVATE_ORIGIN' not in text and 'dependencies' not in supplied, supplied
  assert supplied['fresh_action']['coverage']=='metadata-only-no-origin-report', supplied
 elif 'FAIL-FIXTURE' in text:
  sys.exit(9)
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text('fresh result' if 'fresh_action' in supplied else 'PRIVATE_ORIGIN',encoding='utf-8')
'''), encoding='utf-8')
        exe.chmod(0o700)
        home = self.workspace/'home'; home.mkdir()
        def origin(instruction):
            spec=dict(jobs=[dict(id='origin-job',seat='origin',kind='harness',paths=['source.txt'],instruction=instruction)],
                      review=dict(authors=['origin-job'],criteria=[dict(id='outcome',requested='Verify output',evidence=['origin-job'])]),
                      work_contract=dict(max_activations=1,max_attempts_per_job=1))
            run=self.approve(planner.make_plan(self.project,ticket['id'],spec))
            return run,scheduler.execute(self.project,run)
        with patched_environment(dict(APOLLO_CODEX_EXECUTABLE=str(exe),CODEX_HOME=str(home))),mock.patch.object(adapters,'PROBE_TIMEOUT',30):
            run,status=origin('ORIGIN-FIXTURE')
            self.assertEqual(status['state'],'completed',status)
            options=dict(kind='replicate',job='origin-job',target='target')
            preview=runs.perform(self.project,'fresh-action',dict(id=run,options=options))
            proposal = runs.perform(self.project, "action-proposal",
                                    dict(id=run, kind="replicate", options=dict(job="origin-job", target="target")))
            self.assertEqual(proposal["preview"], preview)
            self.assertTrue(proposal["requires_new_plan"])
            for kind, args in (("stop", {}), ("continue", {}), ("unknown", {}), ("retrieve", {}),
                               ("delegate", {"approval": run}), ("prune", {"approval": run})):
                with self.assertRaises(ValueError):
                    runs.perform(self.project, "action-proposal", dict(id=run, kind=kind, options=args))
            self.assertFalse(preview['approved']);self.assertFalse(preview['started'])
            self.assertEqual(preview['spec']['jobs'][0]['paths'],['source.txt'])
            with self.assertRaises(ValueError):
                fresh_actions.propose(self.project,run,dict(options,target='origin'))
            with self.assertRaises(ValueError):
                fresh_actions.propose(self.project,run,dict(options,paths=['fixture.json']))
            with self.assertRaises(ValueError):
                fresh_actions.propose(self.project,run,dict(options,kind='reassign-settled',instruction='Try again'))
            for kind in ('investigate','escalate-fresh'):
                probe=fresh_actions.propose(self.project,run,dict(options,kind=kind,instruction='New explicit task',paths=[]))
                self.assertEqual(probe['origin']['request']['kind'],kind)
            original=planner.make_plan(self.project,ticket['id'],preview['spec'])
            handoff=review.inspect(self.project,run)
            review.decide(self.project,run,handoff=handoff['handoff_id'],verdict='approved',by='Operator',note='Reviewed origin')
            with self.assertRaises(ValueError):
                self.approve(original)
            preview=fresh_actions.propose(self.project,run,options)
            replica=self.approve(planner.make_plan(self.project,ticket['id'],preview['spec']))
            completed=scheduler.execute(self.project,replica)
            self.assertEqual(completed['state'],'completed',completed)
            self.assertFalse(review.inspect(self.project,replica)['handoff']['issues'])
            events=[event['fresh_action'] for event in trace.read(self.project,replica,limit=100)['events'] if 'fresh_action' in event]
            self.assertEqual(len(events),1)
            self.assertEqual(events[0]['run'],run)
            self.assertEqual(journal.status(self.project,run)['jobs']['origin-job']['attempts'],status['jobs']['origin-job']['attempts'])
            failed,state=origin('FAIL-FIXTURE')
            self.assertEqual(state['state'],'failed',state)
            reassign=fresh_actions.propose(self.project,failed,dict(options,kind='reassign-settled',instruction='Try independently',paths=[]))
            reassigned=self.approve(planner.make_plan(self.project,ticket['id'],reassign['spec']))
            self.assertEqual(scheduler.execute(self.project,reassigned)['state'],'completed')
            self.assertEqual(journal.status(self.project,failed)['state'],'failed')
