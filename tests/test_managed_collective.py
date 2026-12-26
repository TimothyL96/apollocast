"""Managed report handoffs and independently acquired decision inputs."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, mock, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_engine import (adapters, delegation, delegation_mcp, journal, managed_requests,
                        planner, process, review, scheduler, structured_reports)
from team_builder import plan_drafts
from team_builder.model import new_seat
from team_builder.store import Conflict, database, perform
from tests import patched_environment, test_run_engine
from tests.codex_fixture import mock_invocation, script_help
from tool_catalog.checks import digest


class ManagedRequestsTests(TestCase):
    setUp = test_run_engine.RunEngineTests.setUp
    prepare = test_run_engine.RunEngineTests.prepare
    git = test_run_engine.RunEngineTests.git
    new_project = test_run_engine.RunEngineTests.new_project
    assignment = test_run_engine.RunEngineTests.assignment
    approve = test_run_engine.RunEngineTests.approve
    child = test_run_engine.RunEngineTests.child

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_managed_report_to_reviewed_reply_without_live_wait(self):
        ticket = self.assignment()
        origin, target = [new_seat("worker", key, None) for key in ("origin", "target")]
        for seat in (origin, target):
            seat["settings"] = dict(harness="codex", provider="chatgpt")
        origin["context"] = dict(version=1, mode="standard", inputs=["role_instructions"])
        ticket["team"].update(nodes=[origin, target], next_id=3, architecture=dict(version=1, groups=[], edges=[
            dict(id="request", kind="request", source="origin", target="target", pass_on="none"),
            dict(id="reply", kind="reply", source="target", target="origin", pass_on="full-authorized")]))
        ticket = perform(self.project, "update", ticket)
        request = dict(version=1, kind="task", correlation="ask-1", assignment=ticket["id"], target="target", recipient="origin", job="respond")
        exe = self.workspace / "codex"
        exe.write_text(script_help(f"#!{sys.executable}\n" + '''import sys
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 text=sys.stdin.read()
 if 'CONTINUE-FIXTURE' in text:
  import json
  supplied=json.loads(text.split('\\n\\n')[-1])
  assert 'Reviewed response' in supplied['managed_reply']['selection']['matches'][0]['text'], supplied
  assert 'PRIVATE_CHILD' not in text and 'source' not in supplied and 'dependencies' not in supplied, supplied
 content= ''' + repr(json.dumps(request)) + ''' if 'REQUEST-FIXTURE' in text else ('Continuation complete' if 'CONTINUE-FIXTURE' in text else 'Reviewed response\\nPRIVATE_CHILD')
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(content, encoding='utf-8')
'''), encoding="utf-8")
        exe.chmod(0o700)
        home = self.workspace / "codex-home"
        home.mkdir()

        def spec(key, seat, instruction):
            return dict(jobs=[dict(id=key, seat=seat, kind="harness", instruction=instruction, paths=[], timeout_seconds=90)],
                        review=dict(authors=[key], criteria=[dict(id="result", requested="Verify report", evidence=[key])]))

        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(exe), "CODEX_HOME": str(home)}), mock.patch.object(adapters, "PROBE_TIMEOUT", 30):
            run = self.approve(planner.make_plan(self.project, ticket["id"], spec("request", "origin", "REQUEST-FIXTURE")))
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 0, spec("respond", "target", "Respond"))
            params = dict(requester="origin", target="target", recipient="origin", ttl=900,
                          managed_source=dict(run=run, job="request"), evidence_queries=True, request_kind="request")
            with self.assertRaises(ValueError):
                delegation.issue(self.project, ticket["id"], **dict(params, managed_source=dict(run=run, job="missing")))
            pin = delegation.issue(self.project, ticket["id"], **params)
            issued = delegation.issue(self.project, ticket["id"], **params, approval=pin["digest"])
            grant = issued["grant"]["id"]
            connection = delegation.Connection(self.project, issued["credentials"]["origin"])
            self.addCleanup(connection.close)
            self.assertNotIn("apollo_propose_task", delegation_mcp.Session(connection).tools(connection.inspect()))
            with self.assertRaisesRegex(ValueError, "operator collection"):
                connection.propose("ask-1", "task")
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant)
            result = scheduler.execute(self.project, run)
            self.assertEqual(result["state"], "completed", result)
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant)
            h = review.inspect(self.project, run)
            review.decide(self.project, run, handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review typed request")
            proposed = managed_requests.collect(self.project, grant)
            self.assertFalse(proposed["collected"])
            self.assertIsNone(delegation.list_proposals(self.project)[0]["proposal"])
            with self.assertRaises(ValueError):
                managed_requests.collect(self.project, grant, approval="0" * 64)
            selected = managed_requests.collect(self.project, grant, approval=proposed["id"])
            self.assertEqual(selected, managed_requests.collect(self.project, grant, approval=proposed["id"]))
            proposal = selected["proposal"]
            self.assertEqual(proposal["origin"]["run"], run)
            self.assertEqual(connection.status(proposal["id"])["state"], "awaiting-human-approval")
            pending = delegation.preview(self.project, proposal["id"])
            attempt = result["jobs"]["request"]["attempts"][0]["id"]
            report_path = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
            original = report_path.read_bytes()
            report_path.write_bytes(original + b" ")
            with self.assertRaises(ValueError):
                delegation.preview(self.project, proposal["id"], approval=pending["id"])
            report_path.write_bytes(original)
            delegation.preview(self.project, proposal["id"], approval=pending["id"])
            report_path.write_bytes(original + b" ")
            with self.assertRaises(ValueError):
                scheduler.execute(self.project, pending["id"])
            self.assertEqual(journal.status(self.project, pending["id"])["state"], "approved")
            report_path.write_bytes(original)
            child = scheduler.execute(self.project, pending["id"])
            self.assertEqual(child["state"], "completed", child)
            self.assertEqual(connection.result(proposal["id"])["state"], "not-reviewed")
            h = review.inspect(self.project, pending["id"])
            review.decide(self.project, pending["id"], handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review response")
            self.assertEqual(connection.result(proposal["id"])["state"], "reviewed")
            from run_engine import evidence_exchange, trace
            query = evidence_exchange.request(connection, proposal["id"], "query-1", "Reviewed")
            continuation = spec("continue", "origin", "CONTINUE-FIXTURE")
            continuation["jobs"][0]["managed_reply"] = dict(proposal=proposal["id"], query=query["id"])
            continuation["work_contract"] = dict(max_activations=1, max_attempts_per_job=1)
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], continuation)
            release = evidence_exchange.preview(self.project, query["id"])
            # Mutate the report after preview selection, before approval's locked
            # revalidation. No stale release must be persisted.
            child_attempt = child["jobs"]["respond"]["attempts"][0]["id"]
            child_report = scheduler.attempt_path(self.project, pending["id"], child_attempt) / "candidate.txt"
            original_child = child_report.read_bytes()
            real_selection = evidence_exchange.selection
            def change_after_selection(*args, **kwargs):
                selected = real_selection(*args, **kwargs)
                if kwargs.get("db") is None:
                    child_report.write_bytes(original_child + b" changed")
                return selected
            try:
                with mock.patch.object(evidence_exchange, "selection", side_effect=change_after_selection):
                    with self.assertRaises(ValueError):
                        evidence_exchange.preview(self.project, query["id"], approval=release["id"])
                self.assertEqual(evidence_exchange.list_requests(self.project, proposal["id"])[0]["state"], "awaiting-operator-release")
            finally:
                child_report.write_bytes(original_child)
            evidence_exchange.preview(self.project, query["id"], approval=release["id"])
            # All result paths require the retained collection reservation, not
            # merely a matching proposal and child handoff.
            with database(self.project) as db:
                db.execute(f"DELETE FROM {managed_requests.TABLE} WHERE proposal=?", (proposal["id"],))
            try:
                self.assertIn("Reviewed managed request origin could not be verified", review.inspect(self.project, pending["id"])["handoff"]["issues"])
                with self.assertRaises(ValueError):
                    connection.result(proposal["id"])
                with self.assertRaises(ValueError):
                    evidence_exchange.fetch(connection, query["id"])
                with self.assertRaises(ValueError):
                    planner.make_plan(self.project, ticket["id"], continuation)
            finally:
                with database(self.project) as db:
                    db.execute(f"INSERT INTO {managed_requests.TABLE} VALUES (?,?,?)", (run,"request",proposal["id"]))
            fresh = planner.make_plan(self.project, ticket["id"], continuation)
            self.assertNotIn("PRIVATE_CHILD", json.dumps(fresh))
            # The result is not a general lookup; only the designated original recipient may consume it.
            wrong = json.loads(json.dumps(continuation))
            wrong["jobs"][0]["seat"] = "target"
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], wrong)
            from team_builder import runs
            self.assertEqual(runs.perform(self.project, "managed-inbox", {"id":run})["entries"][0]["admitted"]["id"], pending["id"])
            with self.assertRaises(ValueError):
                runs.perform(self.project, "managed-collect", {"id":pending["id"], "grant":grant})
            connection.close()
            resumed = delegation.Connection(self.project, issued["credentials"]["origin"])
            self.addCleanup(resumed.close)
            self.assertEqual(resumed.result(proposal["id"])["correlation"], proposal["correlation"])
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 1, continuation)
            args = dict(assignment=ticket["id"], revision=ticket["revision"], draft_revision=2)
            displayed = runs.perform(self.project, "plan", args)
            self.assertEqual(displayed["id"], digest(fresh))
            self.assertIn("selection", displayed["plan"]["jobs"][0]["managed_reply"])
            self.assertNotIn("selection", runs.plan_view(fresh)["jobs"][0]["managed_reply"])
            with self.assertRaises(ValueError):
                resumed.result(proposal["id"])
            runs.perform(self.project, "approve", dict(args, digest=displayed["id"]))
            continued = displayed["id"]
            status = scheduler.execute(self.project, continued)
            self.assertEqual(status["state"], "completed", status)
            self.assertFalse(review.inspect(self.project, continued)["handoff"]["issues"])
            observed = [e["managed_reply"] for e in trace.read(self.project, continued, limit=100)["events"] if "managed_reply" in e]
            self.assertEqual(len(observed), 1)
            self.assertEqual(observed[0]["correlation"], proposal["correlation"])
            self.assertNotIn("Reviewed response", json.dumps(observed))
            self.assertEqual(journal.status(self.project, run)["state"], "completed")
            delegation.revoke(self.project, grant)
            with self.assertRaises(ValueError):
                resumed.result(proposal["id"])
            with self.assertRaises(ValueError):
                planner.make_plan(self.project, ticket["id"], continuation)
            plan_drafts.save(self.project, ticket["id"], ticket["revision"], 2, spec("respond", "target", "Respond"))
            pin = delegation.issue(self.project, ticket["id"], **params)
            again = delegation.issue(self.project, ticket["id"], **params, approval=pin["digest"])
            other = managed_requests.collect(self.project, again["grant"]["id"])
            with self.assertRaisesRegex(ValueError, "already collected"):
                managed_requests.collect(self.project, again["grant"]["id"], approval=other["id"])

    def test_shared_managed_descendant_allowance_and_depth(self):
        self.exercise_descendants()

    def test_atomic_descendant_cancel_replay_and_recovery(self):
        self.exercise_descendants(cancel=True)

    def exercise_descendants(self, *, cancel=False):
        from types import SimpleNamespace
        from threading import Event
        from concurrent.futures import ThreadPoolExecutor
        from run_engine import contracts, foundation, trace
        from team_builder import runs
        ticket = self.assignment()
        names = ('origin','first','second','third','extra')
        seats = [new_seat('worker', key, None) for key in names]
        for seat in seats:
            seat['settings'] = dict(harness='codex',provider='chatgpt')
            seat['context'] = dict(version=1,mode='standard',inputs=['role_instructions'])
        pairs = [('origin','first'),('first','second'),('second','third'),('origin','extra')]
        edges = [dict(id=f'{kind}-{a}-{b}',kind=kind,source=a if kind=='request' else b,
                      target=b if kind=='request' else a,pass_on='none' if kind=='request' else 'full-authorized')
                 for a,b in pairs for kind in ('request','reply')]
        ticket['team'].update(nodes=seats,next_id=6,architecture=dict(version=1,groups=[],edges=edges))
        ticket = perform(self.project,'update',ticket)
        def request(target, recipient, job):
            return json.dumps(dict(version=1,kind='task',correlation='ask-'+job,assignment=ticket['id'],
                                   target=target,recipient=recipient,job=job))
        outputs = {'request-first':request('first','origin','first-report'),
                   'request-extra':request('extra','origin','extra-report'),
                   'request-over':request('extra','origin','over-report'),
                   'extra-report':'independent report',
                   'first-report':request('second','first','second-report'),
                   'second-report':request('third','second','third-report')}
        def job(key, seat):
            return dict(id=key,seat=seat,kind='harness',instruction='FIXTURE-'+key,paths=[])
        def spec(*jobs):
            keys = [j['id'] for j in jobs]
            return dict(jobs=list(jobs), review=dict(authors=keys,criteria=[dict(id='result',requested='Verify typed report',evidence=keys)]))
        def adapter(seat,*,prompt,**kwargs):
            return SimpleNamespace(kind='codex',version='fixture',requested={},confirmed={},permission_profile='fixture',
                                   capture_stdout=False,supplied=json.loads(prompt.split('\n\n')[-1]))
        dispatched, release, capacity_wait = Event(), Event(), Event()
        def execute(invocation,*,output,started,**kwargs):
            self.assertTrue(started())
            key=invocation.supplied['job'].split('FIXTURE-',1)[1]
            if key == 'first-report':
                dispatched.set()
                self.assertTrue(release.wait(15), 'Timed out waiting for sibling capacity refusal')
            output.write_text(outputs[key],encoding='utf-8')
            return 'passed',None
        def ready(project, plan, **kwargs):
            return {j['id']:dict(ready=True) for j in plan['jobs']}
        def complete(run):
            result=scheduler.execute(self.project,run)
            self.assertEqual(result['state'],'completed',result)
            h=review.inspect(self.project,run)
            self.assertFalse(h['handoff']['issues'],h['handoff']['issues'])
            review.decide(self.project,run,handoff=h['handoff_id'],verdict='approved',by='Operator',note='Typed report')
        revision=0
        def proposal(source, source_job, requester, target, child_job, *, combined=False):
            nonlocal revision
            saved=plan_drafts.save(self.project,ticket['id'],ticket['revision'],revision,spec(job(child_job,target)))
            revision=saved['revision']
            params=dict(requester=requester,target=target,recipient=requester,ttl=900,
                        managed_source=dict(run=source,job=source_job),request_kind='request',admit_on_collect=combined)
            pin=delegation.issue(self.project,ticket['id'],**params)
            issued=delegation.issue(self.project,ticket['id'],**params,approval=pin['digest'])
            grant=issued['grant']['id']
            collected=managed_requests.collect(self.project,grant)
            if combined:
                self.assertFalse(collected['child']['approved'])
                self.assertNotEqual(collected['id'],collected['proposal']['id'])
                with self.assertRaises(Conflict):
                    managed_requests.collect(self.project,grant,approval=collected['proposal']['id'])
                self.assertEqual(foundation.read(self.project,source)['managed_children']['reserved'],0)
                result=runs.perform(self.project,'managed-collect',dict(id=source,grant=grant,approval=collected['id']))
                self.assertTrue(result['child']['approved'])
                self.assertFalse(result['execution_started'])
                self.assertEqual(result['child']['id'],collected['child']['id'])
                repeated=managed_requests.collect(self.project,grant,approval=collected['id'])
                self.assertEqual(result['child']['id'],repeated['child']['id'])
                return result['proposal']['id']
            return managed_requests.collect(self.project,grant,approval=collected['id'])['id']
        with mock.patch.object(planner,'readiness',side_effect=lambda plan,project:ready(project,plan)), \
                mock.patch('run_engine.preparation.readiness',side_effect=ready), \
                mock.patch.object(adapters,'prepare_adapter',side_effect=mock_invocation(adapter)), \
                mock.patch.object(process,'execute',side_effect=execute):
            root_spec=spec(job('request-first','origin'),job('request-extra','origin'),job('request-over','origin'))
            root_spec['work_contract']=dict(max_activations=6,max_attempts_per_job=1,managed_child_limit=3,managed_child_max_depth=2,managed_child_max_parallel=1)
            root_plan=planner.make_plan(self.project,ticket['id'],root_spec,allow_unready=True)
            root=self.approve(root_plan)
            complete(root)
            original_handoff=review.inspect(self.project,root)['handoff_id']
            self.assertEqual(foundation.read(self.project,root)['managed_children']['remaining'],3)
            first_prop=proposal(root,'request-first','origin','first','first-report',combined=True)
            first_preview=delegation.preview(self.project,first_prop)
            first=first_preview['id']
            delegation.preview(self.project,first_prop,approval=first)
            delegation.preview(self.project,first_prop,approval=first)  # idempotent reservation
            self.assertEqual(foundation.read(self.project,root)['managed_children']['reserved'],1)
            self.assertEqual(foundation.read(self.project,root)['managed_children']['claimed'],0)
            extra_prop=proposal(root,'request-extra','origin','extra','extra-report')
            extra=delegation.preview(self.project,extra_prop)['id']
            extra_plan=delegation.preview(self.project,extra_prop,approval=extra)['plan']
            if cancel:
                from run_engine import recovery
                workspace = journal.location(self.project)
                release.set()
                complete(first)
                stale = recovery.managed_cancel(self.project, root)
                second_prop = proposal(first, 'first-report', 'first', 'second', 'second-report')
                second = delegation.preview(self.project, second_prop)['id']
                delegation.preview(self.project, second_prop, approval=second)
                with self.assertRaisesRegex(ValueError, 'preview changed'):
                    recovery.managed_cancel(self.project, root, approval=stale['id'])
                self.assertEqual(journal.status(self.project, extra)['state'], 'approved')
                plan, admission = scheduler.start_run(self.project, workspace, second)
                attempt = scheduler.claim(workspace, second, plan, plan['jobs'][0], admission, project=self.project)
                self.assertIsNotNone(attempt)
                preview = runs.perform(self.project, "managed-cancel", dict(id=root))
                self.assertEqual({i['run']: i['depth'] for i in preview['targets']}, {extra: 1, second: 2})
                self.assertEqual([i['run'] for i in preview['retained']], [first])
                # The second refusal must roll back even the first control.
                original_apply = recovery.apply
                def reject_last(db, project, run, *args, **kwargs):
                    if run == preview['targets'][-1]['run']:
                        return 'unknown', 'fixture', {}
                    return original_apply(db, project, run, *args, **kwargs)
                with mock.patch.object(recovery, 'apply', side_effect=reject_last):
                    with self.assertRaisesRegex(ValueError, 'every descendant'):
                        recovery.managed_cancel(self.project, root, approval=preview['id'])
                self.assertEqual(recovery.managed_cancel(self.project, root), preview)
                result = runs.perform(self.project, "managed-cancel", dict(id=root, approval=preview["id"]))
                self.assertEqual({c['run']: c['state'] for c in result['controls']},
                                 {extra: 'cancelled', second: 'cancelling'})
                self.assertEqual(journal.status(self.project, extra)['state'], 'cancelled')
                scheduler.finish(workspace, second, 'second-report', attempt, 'lease-unconfirmed', {}, None, admission)
                scheduler.close_run(workspace, second, 'interrupted', admission)
                usage = foundation.read(self.project, root)['managed_children']
                self.assertEqual((usage['active'], usage['claimed'], usage['reserved']), (1, 2, 3))
                with mock.patch.object(process, 'owner_state', return_value='stopped'):
                    settled = recovery.control(self.project, second, 'recover',
                                               revision=journal.status(self.project, second)['revision'], dispatch=False)
                self.assertEqual(settled['state'], 'cancelled')
                self.assertEqual(recovery.managed_cancel(self.project, root, approval=preview['id']), result)
                self.assertEqual(recovery.managed_cancel(self.project, root)['targets'], [])
                self.assertEqual(review.inspect(self.project, root)['handoff_id'], original_handoff)
                usage = foundation.read(self.project, root)['managed_children']
                self.assertEqual((usage['active'], usage['claimed'], usage['remaining']), (0, 2, 0))
                with journal.connection(workspace, write=True) as db:
                    db.execute("DELETE FROM controls WHERE run=? AND action='cancel'", (extra,))
                with self.assertRaisesRegex(ValueError, "receipt changed"):
                    recovery.managed_cancel(self.project, root, approval=preview["id"])
                return
            original_claim=scheduler.claim
            def observed_claim(workspace, run, plan, job, admission, **kwargs):
                result=original_claim(workspace, run, plan, job, admission, **kwargs)
                if run == extra and result is None:
                    with journal.connection(workspace) as db:
                        capacity=contracts.child_capacity(db,plan,run)
                        if capacity['active'] > capacity['max_parallel']:
                            capacity_wait.set()
                return result
            with mock.patch.object(scheduler,'claim',side_effect=observed_claim), ThreadPoolExecutor(max_workers=2) as pool:
                first_task=pool.submit(complete,first)
                try:
                    self.assertTrue(dispatched.wait(15), 'First descendant did not dispatch')
                    extra_task=pool.submit(complete,extra)
                    self.assertTrue(capacity_wait.wait(15), 'Sibling did not wait on root capacity')
                    usage=foundation.read(self.project,root)['managed_children']
                    self.assertEqual((usage['max_parallel'],usage['active'],usage['claimed']),(1,1,1))
                    with journal.connection(journal.location(self.project)) as db:
                        self.assertFalse(contracts.counts(db,extra))
                        self.assertEqual(contracts.child_capacity(db,extra_plan,extra)['active'],2)
                finally:
                    release.set()
                first_task.result(timeout=15)
                extra_task.result(timeout=15)
            second_prop=proposal(first,'first-report','first','second','second-report')
            second=delegation.preview(self.project,second_prop)['id']
            delegation.preview(self.project,second_prop,approval=second)
            usage=foundation.read(self.project,root)['managed_children']
            self.assertEqual((usage['reserved'],usage['remaining'],usage['claimed']),(3,0,2))
            self.assertEqual({item['run']:(item['parent'],item['depth']) for item in usage['children']},
                             {first:(root,1),extra:(root,1),second:(first,2)})
            self.assertEqual(review.inspect(self.project,root)['handoff_id'],original_handoff)
            complete(second)
            with self.assertRaisesRegex(ValueError,'remaining depth'):
                proposal(second,'second-report','second','third','third-report')
            over=proposal(root,'request-over','origin','extra','over-report')
            with self.assertRaisesRegex(ValueError,'allowance exhausted'):
                delegation.preview(self.project,over)
            envelope=foundation.read(self.project,root)
            usage=envelope['managed_children']
            subtree=envelope['subtree_resources']
            self.assertEqual(subtree['claimed'],envelope['claimed']+3)
            self.assertEqual(subtree['outstanding'],0)
            self.assertEqual(subtree['protected_unclaimed_child_claims'],0)
            self.assertEqual(subtree['reserved_child_approvals'],3)
            self.assertEqual(len(subtree['runs']),4)
            self.assertEqual(len({record['run'] for record in subtree['runs']}),4)
            self.assertEqual(subtree['coverage'],'complete')
            self.assertEqual(subtree['checkpoint'],foundation.read(self.project,root)['subtree_resources']['checkpoint'])
            self.assertEqual((usage['reserved'],usage['claimed']),(3,3))
            self.assertEqual(usage['active'],0)
            claims=[event['managed_capacity'] for event in trace.read(self.project,extra,limit=100)['events'] if 'managed_capacity' in event]
            self.assertEqual(claims,[dict(root=root,max_parallel=1,active=1)])
            self.assertEqual(runs.perform(self.project,'foundation',dict(id=root))['managed_children'],usage)
            self.assertEqual(contracts.reservation(root_plan,{'request-first':1,'request-extra':1,'request-over':1})['discretionary'],0)
            with journal.connection(journal.location(self.project),write=True) as db:
                event=next(journal.matching_events(db,extra,kind='attempt-started'))
                original=journal.encoded(event)
                event['details']['managed_capacity']['active']=2
                db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
            with self.assertRaisesRegex(ValueError,'parallel limit'):
                foundation.read(self.project,root)
            with journal.connection(journal.location(self.project),write=True) as db:
                db.execute('UPDATE events SET document=? WHERE id=?',(original,event['id']))
                db.execute('DELETE FROM delegation_admissions WHERE run=?',(second,))
            with self.assertRaises(ValueError):
                foundation.read(self.project,root)
            self.assertTrue(any('managed child allowance' in issue for issue in review.inspect(self.project,root)['handoff']['issues']))

    def test_strict_json_rejects_duplicate_and_nonfinite_fields(self):
        for raw in (b'{"kind":1,"kind":2}', b'{"kind":NaN}', b'{"kind":1e999}', b'[]', b'x', b' ' * 8193):
            with self.subTest(raw=raw[:32]), self.assertRaises(ValueError):
                structured_reports.strict_object(raw)
        self.assertEqual(structured_reports.strict_object(b'{"version":1}'), {"version":1})


class ReportBallotTests(TestCase):
    from tests.test_collective_completion import CandidateLifecycleTests as Fixture
    setUp = Fixture.setUp
    git = Fixture.git
    candidate = Fixture.candidate

    @skipUnless(os.name == "posix" and process.available(), "trusted POSIX lifecycle")
    def test_acquire_reviewed_ballots_deduplicate_and_revalidate(self):
        from run_engine import ballots, selection
        from team_builder import runs
        from tool_catalog.checks import digest
        (self.project / "merge-check.py").write_text(
            "from pathlib import Path\n"
            "assert Path('table.txt').read_text() in ('page=25\\nexport=25\\n', 'page=25\\nexport=33\\n')\n"
            "assert Path('query.txt').read_text() in ('normalize=false\\n', 'normalize=true\\n')\n"
            "print('valid')\n", encoding="utf-8")
        self.git("add", "merge-check.py")
        self.git("commit", "-qm", "Pin comparison check")
        self.base = self.git("rev-parse", "HEAD").strip().decode()
        first, _ = self.candidate("table.txt", "page=25\nexport=33\n")
        second, _ = self.candidate("query.txt", "normalize=true\n")
        pool = [first, second]
        prompt = runs.perform(self.project, "candidate-ballot-input", dict(id=first, alternatives=[second]))
        self.assertEqual(prompt, ballots.prepare(self.project, pool))
        self.assertEqual(prompt["coverage"], "candidate-metadata-only")
        ticket = perform(self.project, "create", dict(title="Compare checked candidates", criteria="Return a bounded preference or abstain", profile="Checks only"))
        voters = [new_seat("worker", key, None) for key in ("judge-a", "judge-b", "judge-c")]
        for seat in voters:
            seat.update(settings=dict(harness="codex", provider="chatgpt"), context=dict(version=1, mode="standard", inputs=["role_instructions"]))
        ticket["team"].update(nodes=voters, next_id=4, architecture=dict(version=1, groups=[], edges=[]))
        ticket = perform(self.project, "update", ticket)
        jobs = [dict(id=seat["id"], seat=seat["id"], kind="harness", instruction=prompt["instruction"], paths=[], timeout_seconds=90) for seat in voters]
        spec = dict(jobs=jobs, work_contract=dict(max_activations=3, max_attempts_per_job=1),
                    review=dict(authors=[j["id"] for j in jobs], criteria=[dict(id="ballot-"+str(i), requested="Inspect ballot JSON", evidence=[j["id"]]) for i,j in enumerate(jobs)]))
        exe = self.area / "codex"
        exe.write_text(script_help(f"#!{sys.executable}\n" + '''import sys,json
from pathlib import Path
if sys.argv[1:] == ['--version']:
 print('codex-cli ''' + adapters.CODEX_VERSION + '''')
elif sys.argv[1:] == ['login', 'status']:
 print('Logged in using ChatGPT')
else:
 supplied=json.loads(sys.stdin.read().split('\\n\\n')[-1])
 assert 'source' not in supplied and 'dependencies' not in supplied
 manifest=json.loads(supplied['job'].split('\\n')[-1]); ids=[x['run'] for x in manifest['candidates']]
 ranking=ids if supplied['seat']!='judge-c' else list(reversed(ids))
 value=dict(version=1,kind='candidate-ballot',pool=manifest['pool'],ranking=ranking,veto=[])
 Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(json.dumps(value, indent=2 if supplied['seat']=='judge-b' else None), encoding='utf-8')
'''), encoding="utf-8")
        exe.chmod(0o700)
        home = self.area / "codex-home"
        home.mkdir()
        with patched_environment({"APOLLO_CODEX_EXECUTABLE": str(exe), "CODEX_HOME": str(home)}), mock.patch.object(adapters, "PROBE_TIMEOUT", 30):
            plan = planner.make_plan(self.project, ticket["id"], spec)
            run = digest(plan)
            journal.save_approval(self.project, plan, run)
            status = scheduler.execute(self.project, run)
        self.assertEqual(status["state"], "completed", status)
        references = [dict(run=run, job=j["id"]) for j in jobs]
        requested = dict(method="ranked", report_ballots=references, required_voters=[j["id"] for j in jobs], minimum_sources=2)
        with self.assertRaisesRegex(ValueError, "human-approved"):
            selection.preview(self.project, pool, requested)
        h = review.inspect(self.project, run)
        review.decide(self.project, run, handoff=h["handoff_id"], verdict="approved", by="Operator", note="Review typed preferences")
        result = runs.perform(self.project, "candidate-decision", dict(id=first, alternatives=[second], policy=requested))
        outcome = result["outcome"]
        self.assertEqual(len(outcome["report_sources"]), 3)
        self.assertEqual(len({x["attempt"] for x in outcome["report_sources"]}), 3)
        self.assertEqual(outcome["distinct_contributing_sources"], 2)
        self.assertEqual(outcome["reason"], "abstain-tied-or-no-preference")
        self.assertFalse(outcome["ballots"][1]["counted_source"])
        self.assertIsNone(outcome["selected_tree"])
        with self.assertRaisesRegex(ValueError, "Duplicate ballot"):
            selection.preview(self.project, pool, dict(requested, report_ballots=[references[0], references[0]]))
        with self.assertRaisesRegex(ValueError, "exact pool instruction"):
            selection.preview(self.project, list(reversed(pool)), requested)
        with self.assertRaises(ValueError):
            selection.preview(self.project, pool, dict(requested, ballots=[]))
        saved = selection.save(self.project, pool, requested, approval=result["id"])
        self.assertTrue(saved["saved"])
        self.assertTrue(selection.load(self.project, first, result["id"])["current"])
        attempt = status["jobs"]["judge-b"]["attempts"][0]["id"]
        report_path = scheduler.attempt_path(self.project, run, attempt) / "candidate.txt"
        original = report_path.read_bytes()
        report_path.write_bytes(original + b" ")
        self.assertFalse(selection.load(self.project, first, result["id"])["current"])
        with self.assertRaises(ValueError):
            selection.save(self.project, pool, requested, approval=result["id"])
        report_path.write_bytes(original)
        self.assertTrue(selection.load(self.project, first, result["id"])["current"])
        self.assertIsNone(review.inspect(self.project, first)["verdict"])
