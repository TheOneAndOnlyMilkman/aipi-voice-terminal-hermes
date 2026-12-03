import tempfile
import unittest
from pathlib import Path
import httpx
from aipi_voice_terminal.app import Agent, AgentFailure, Store

class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_idempotency_key_is_scoped_to_dedicated_session(self):
        import json
        keys=[];session=''
        def fixture(request):
            nonlocal session
            if request.method=='POST':
                session=json.loads(request.content)['session_id']
                keys.append(request.headers['Idempotency-Key'])
                return httpx.Response(202,json={'run_id':'run_fixture'})
            return httpx.Response(200,json={'run_id':'run_fixture','status':'completed','session_id':session,'output':'fixture answer'})
        agent=Agent('http://127.0.0.1:8642','fixture',httpx.MockTransport(fixture))
        for selected in ('evo-first','evo-second','evo-first'):
            await agent.reply('fixture',selected,'same-request-id',lambda run:None)
        self.assertNotEqual(keys[0],keys[1],'separate devices must not share upstream identity')
        self.assertEqual(keys[0],keys[2],'an exact same-session retry must retain its identity')

    async def test_approval_never_sends_resolution(self):
        requests=[]
        def fixture(r):
            requests.append(r)
            if r.method=='POST': return httpx.Response(202,json={'run_id':'run_fixture'})
            return httpx.Response(200,json={'run_id':'run_fixture','status':'waiting_for_approval'})
        agent=Agent('http://127.0.0.1:8642','fixture',httpx.MockTransport(fixture))
        with self.assertRaises(AgentFailure) as caught:
            await agent.reply('fixture','evo-fixture','fixture-id',lambda run:None)
        self.assertEqual(caught.exception.state,'approval_required')
        self.assertEqual([r.method for r in requests],['POST','GET'])
    async def test_mismatched_session_is_unknown_not_spoken(self):
        def fixture(r):
            return httpx.Response(202,json={'run_id':'run_fixture'}) if r.method=='POST' else httpx.Response(200,json={'run_id':'run_fixture','status':'completed','session_id':'foreign','output':'must not speak'})
        agent=Agent('http://127.0.0.1:8642','fixture',httpx.MockTransport(fixture))
        with self.assertRaises(AgentFailure) as caught:
            await agent.reply('fixture','evo-fixture','fixture-id',lambda run:None)
        self.assertEqual(caught.exception.state,'unknown')
    def test_non_loopback_destinations_refused(self):
        for url in ('https://example.com','http://127.0.0.1/secret','http://user@127.0.0.1','http://127.0.0.1?x=y'):
            with self.subTest(url=url),self.assertRaises(ValueError): Agent(url,'fixture')
    def test_restart_preserves_session_and_marks_dispatch_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp))
            store.execute('INSERT INTO devices(id,session) VALUES(?,?)',('fixture','evo-session'))
            store.execute('INSERT INTO turns(device,id,status) VALUES(?,?,?)',('fixture','turn','dispatch_started'))
            store.db.close(); store=Store(Path(tmp))
            self.assertEqual(store.one('SELECT session FROM devices')['session'],'evo-session')
            self.assertEqual(store.one('SELECT status FROM turns')['status'],'unknown')
            store.db.close()
