"""Exact status responses, disclosure and a query-first second round."""
import copy
import json
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_engine import foundation, journal, quorum, review, trace
from team_builder import runs
from tests import test_quorum


class TypedReplyTests(TestCase):
    for _name in ('setUp','prepare','git','new_project','assignment','approve','child','run_cli','setup_plan',
                  'request_plan','plan','execute'):
        locals()[_name] = getattr(test_quorum.QuorumTests, _name)
    del _name

    def setup_typed(self):
        ticket,spec=self.request_plan()
        for job in spec['jobs'][:3]:
            job['request_payload']='addressed'
        spec['jobs'][-1]['quorum']['reply_format']='status-v1'
        return ticket,spec

    def request(self, questions):
        return json.dumps(dict(version=2,requests=[dict(job=key,message=text) for key,text in questions.items()],
                               report='PRIVATE requester report'))

    def response(self, plan, key, question, status, text, **override):
        job=next(j for j in plan['jobs'] if j['id']==key)
        value=dict(version=1,kind='request-response',correlation=job['graph_routes'][job['request_gate']]['correlation'],
                   request_sha256=quorum.message_digest(question)['message_sha256'],status=status,text=text)
        value.update(override)
        return json.dumps(value)

    def test_two_statuses_are_exact_responses_not_verified_facts(self):
        ticket,spec=self.setup_typed()
        spec['jobs'][-1]['quorum']['minimum']=2
        # Include a real durable deadline to exercise scoped reconstruction.
        spec['jobs'][-1]['quorum']['timeout_seconds']=60
        plan=self.plan(ticket,spec)
        outputs=dict(required=self.request({'fast':'Question A','late':'Question B'}),
                     fast=self.response(plan,'fast','Question A','unknown','I cannot establish the answer'),
                     late=self.response(plan,'late','Question B','denied','No allowed access to that source'))
        run,result,prompts=self.execute(plan,late_wait=False,outputs=outputs,readers=('fast','late','reader'))
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['jobs']['bad']['state'],'skipped')
        supplied={p['job']:p for p in prompts}
        reader=supplied['FIXTURE-reader']
        self.assertEqual(reader['quorum_reply_format'],'status-v1')
        self.assertEqual({json.loads(dep['content'])['status'] for dep in reader['dependencies']},{'unknown','denied'})
        self.assertNotIn('PRIVATE requester report',json.dumps(prompts))
        self.assertNotIn('Question B',json.dumps(supplied['FIXTURE-fast']))
        self.assertEqual(supplied['FIXTURE-fast']['approved_reply']['request_sha256'],quorum.message_digest('Question A')['message_sha256'])
        handoff=review.inspect(self.project,run)['handoff']
        self.assertFalse(handoff['issues'],handoff['issues'])
        self.assertEqual(handoff['jobs']['fast']['typed_reply']['status'],'unknown')
        self.assertEqual(handoff['jobs']['late']['typed_reply']['status'],'denied')
        status=runs.read_status(self.project,run)
        self.assertEqual({e['job']:e['details']['typed_reply']['status'] for e in status['events'] if 'typed_reply' in e['details']},
                         {'fast':'unknown','late':'denied'})
        events=trace.read(self.project,run,limit=100)['events']
        self.assertEqual({event['job']:event['typed_reply']['status'] for event in events if 'typed_reply' in event},
                         {'fast':'unknown','late':'denied'})
        # The actual sent bytes must be the whole correlated typed reply,
        # never a projection that claims a truncated response is complete.
        sent=next(e for e in events if e['job']=='reader' and e['kind']=='attempt-dispatched')
        self.assertEqual(len(sent['handoffs']),2)
        self.assertTrue(all(not item['truncated'] for item in sent['handoffs']))
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='attempt-dispatched') if e['job']=='reader')
            original=journal.encoded(event)
            event['details']['communications'][0]['truncated']=True
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        damaged=trace.read(self.project,run,limit=100)
        self.assertEqual(damaged['routes']['coverage'],'partial')
        sent=next(e for e in damaged['events'] if e['job']=='reader' and e['kind']=='attempt-dispatched')
        self.assertEqual(len(sent['handoffs']),1)
        with journal.connection(journal.location(self.project),write=True) as db:
            db.execute('UPDATE events SET document=? WHERE id=?',(original,event['id']))
        scoped=foundation.scoped(self.project,run,'reader',query='answer',include_archive=True)
        self.assertEqual({item['job']:item.get('typed_reply',{}).get('status') for item in scoped['handoffs']},
                         {'fast':'unknown','late':'denied','bad':None})
        with journal.connection(journal.location(self.project),write=True) as db:
            event=next(e for e in journal.matching_events(db,run,kind='attempt-passed') if e['job']=='late')
            event['details']['typed_reply']['status']='available'
            db.execute('UPDATE events SET document=? WHERE id=?',(journal.encoded(event),event['id']))
        self.assertTrue(review.inspect(self.project,run)['handoff']['issues'])
        with self.assertRaises(ValueError):
            foundation.scoped(self.project,run,'reader',query='answer')

    def test_second_round_can_acquire_available_fact_after_unavailable_reply(self):
        ticket,spec=self.setup_typed()
        spec['jobs'].extend([
            dict(id='late2',seat='late',kind='harness',instruction='FIXTURE-late2',paths=[],needs=['reader'],
                 disclose=['reader'],request_gate='reader',request_payload='addressed',routes={'reader':dict(kind='request')}),
            dict(id='reader2',seat='reader',kind='harness',instruction='FIXTURE-reader2',paths=[],needs=['reader','late2'],
                 disclose=['late2'],quorum=dict(members=['late2'],minimum=1,reply_format='status-v1'),
                 routes={'late2':dict(kind='reply',request='reader')})])
        spec['work_contract'].update(required_jobs=['required','reader','reader2'],max_activations=7)
        spec['review']=dict(authors=['reader2'],criteria=[dict(id='outcome',requested='Inspect answer',evidence=['reader2'])])
        plan=self.plan(ticket,spec)
        outputs=dict(required=self.request({'fast':'First question'}),
                     fast=self.response(plan,'fast','First question','unavailable','Missing complementary source'),
                     reader=self.request({'late2':'Complementary question'}),
                     late2=self.response(plan,'late2','Complementary question','available','Proposed complementary answer'))
        run,result,prompts=self.execute(plan,late_wait=False,outputs=outputs,readers=('reader','reader2'))
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual([json.loads(p['dependencies'][0]['content'])['status'] for p in prompts],['unavailable','available'])
        self.assertFalse(review.inspect(self.project,run)['handoff']['issues'])
        self.assertEqual(foundation.read(self.project,run)['reservation']['claimed'],5)
        self.assertNotEqual(json.loads(outputs['fast'])['correlation'],json.loads(outputs['late2'])['correlation'])

    def test_malformed_binding_blocks_and_bad_configuration_refused(self):
        ticket,spec=self.setup_typed()
        for change in ('mixed','disclosure','format','retrieval'):
            invalid=copy.deepcopy(spec)
            if change=='mixed': del invalid['jobs'][0]['request_payload']
            elif change=='disclosure': invalid['jobs'][-1]['disclose'].remove('bad')
            elif change=='format': invalid['jobs'][-1]['quorum']['reply_format']='other'
            else: invalid['jobs'][-1]['retrieval_query']='fact'
            with self.subTest(change=change),self.assertRaises(ValueError): self.plan(ticket,invalid)
        plan=self.plan(ticket,spec)
        valid=self.response(plan,'fast','Question','stale','Prior revision is stale')
        parsed=json.loads(valid)
        expected={k:parsed[k] for k in ('correlation','request_sha256')}
        self.assertEqual(quorum.response_document(valid.encode(),expected)['status'],'stale')
        for field,value in [('status','verified'),('correlation','0'*64),('request_sha256','0'*64),('version',True),('text','x'*1024)]:
            invalid=dict(parsed,**{field:value})
            with self.subTest(field=field),self.assertRaises(ValueError):
                quorum.response_document(json.dumps(invalid).encode(),expected)
        run,result,prompts=self.execute(plan,late_wait=False,outputs={'required':self.request({'fast':'Question'}),
                            'fast':json.dumps(dict(parsed,request_sha256='0'*64))},readers=('reader',))
        self.assertEqual(result['jobs']['fast']['state'],'failed')
        self.assertEqual(result['jobs']['reader']['state'],'blocked')
        self.assertEqual(prompts,[])
