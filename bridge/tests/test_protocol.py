"""Fixture speech is explicit; HTTP, SQLite, state machine and ffmpeg are real."""
import asyncio
import io
import tempfile
import unittest
import uuid
import wave
from pathlib import Path
import httpx
from aipi_voice_terminal.app import create_app

ADMIN='test-admin-only'

def wav_bytes():
    b=io.BytesIO()
    with wave.open(b,'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(b'\0\0'*1600)
    return b.getvalue()

class SpeechFixture:
    async def transcribe(self,path,settings): return 'fixture question'
    async def synthesize(self,text,path,settings):
        path.write_bytes(wav_bytes()); return path

class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app=create_app(admin_token=ADMIN, data_dir=Path(self.tmp.name), speech=SpeechFixture(), hermes_key='test-hermes-only', agent_transport=httpx.MockTransport(self.gateway))
        self.addCleanup(self.app.state.store.db.close)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:8787')
        self.addAsyncCleanup(self.client.aclose)
        self.headers={'Authorization':'Bearer '+ADMIN}
        self.sessions=[]
    def gateway(self,request):
        import json
        if request.method=='POST':
            body=json.loads(request.content); self.sessions.append(body['session_id'])
            return httpx.Response(202,json={'run_id':'run_fixture','status':'started'})
        return httpx.Response(200,json={'run_id':'run_fixture','status':'completed','session_id':self.sessions[-1],'output':'fixture answer'})
    async def device(self):
        r=await self.client.post('/api/devices',headers=self.headers,json={'name':'Software test'})
        self.assertEqual(r.status_code,201,r.text)
        d=r.json(); return d,{'Authorization':'Bearer '+d['token']}
    async def submit(self,d,h,rid=None,data=None):
        return await self.client.put('/api/devices/'+d['id']+'/turns/'+(rid or str(uuid.uuid4())),headers={**h,'Content-Type':'audio/wav','X-Settings-Revision':str(d['desired_revision'])},content=data or wav_bytes())
    async def settled(self,d,h,rid):
        for _ in range(200):
            r=await self.client.get(f"/api/devices/{d['id']}/turns/{rid}",headers=h)
            if r.json()['status'] not in ('queued','normalizing','transcribing','dispatch_started','agent_running','synthesizing'): return r.json()
            await asyncio.sleep(.01)
        self.fail('fixture pipeline did not settle')
    async def test_latest_turn_survives_device_selection(self):
        d,h=await self.device(); rid=str(uuid.uuid4()); await self.submit(d,h,rid)
        await self.settled(d,h,rid)
        result=await self.client.get('/api/devices/'+d['id'],headers=h)
        self.assertEqual(result.json()['last_turn']['id'],rid)
        self.assertEqual(result.json()['last_turn']['reply'],'fixture answer')

    async def test_device_token_is_hashed_and_master_keys_are_not_persisted_or_returned(self):
        import hashlib
        import json
        d,h=await self.device()
        row=self.app.state.store.one('SELECT * FROM devices WHERE id=?',(d['id'],))
        self.assertEqual(row['token_hash'],hashlib.sha256(d['token'].encode()).hexdigest())
        self.assertNotIn(d['token'],json.dumps(row))
        visible=(await self.client.get('/api/devices',headers=self.headers)).text
        self.assertNotIn(d['token'],visible)
        for secret in (ADMIN,'test-hermes-only'):
            self.assertNotIn(secret,json.dumps(row))
            self.assertNotIn(secret,visible)

    async def test_upload_rechecks_revision_after_stream(self):
        d,h=await self.device()
        async def chunks():
            yield wav_bytes()[:30]
            r=await self.client.put('/api/devices/'+d['id']+'/settings',headers=self.headers,json={'volume':20})
            self.assertEqual(r.status_code,200)
            yield wav_bytes()[30:]
        result=await self.client.put(f"/api/devices/{d['id']}/turns/{uuid.uuid4()}",headers={**h,'Content-Type':'audio/wav','X-Settings-Revision':'1'},content=chunks())
        self.assertEqual(result.status_code,409,'stale upload must not dispatch against obsolete settings')

    async def test_request_retry_and_ownership(self):
        d,h=await self.device(); rid=str(uuid.uuid4())
        self.assertEqual((await self.submit(d,h,rid)).status_code,202)
        await self.settled(d,h,rid)
        self.assertEqual((await self.submit(d,h,rid)).status_code,202)
        self.assertEqual(len(self.sessions),1)
        self.assertEqual((await self.submit(d,h,rid,b'conflict')).status_code,409)
        other,oh=await self.device()
        self.assertEqual((await self.client.get(f"/api/devices/{d['id']}/turns/{rid}",headers=oh)).status_code,401)
        await self.client.delete('/api/devices/'+d['id'],headers=self.headers)
        self.assertEqual((await self.client.get('/api/devices/'+d['id'],headers=h)).status_code,401)

    async def test_settings_invalid_provider_and_revision_are_rejected(self):
        d,h=await self.device()
        r=await self.client.put('/api/devices/'+d['id']+'/settings',headers=self.headers,json={'provider':'elevenlabs'})
        self.assertEqual(r.status_code,422)
        r=await self.client.put('/api/devices/'+d['id']+'/settings',headers=self.headers,json={'voice':'en-US-JennyNeural','speed':1.2,'volume':30})
        self.assertEqual(r.status_code,200); self.assertIsNone(r.json()['applied_revision'])
        self.assertEqual((await self.submit(d,h)).status_code,409)

    async def test_concurrent_and_ambiguous_dispatch_remain_blocked(self):
        entered=asyncio.Event(); release=asyncio.Event()
        async def blocked(request):
            entered.set(); await release.wait(); raise httpx.ReadTimeout('fixture timeout')
        # Recreate with a boundary transport fixture; no synthetic runtime fallback.
        app=create_app(admin_token=ADMIN,data_dir=Path(self.tmp.name)/'ambiguous',speech=SpeechFixture(),hermes_key='fixture-key',agent_transport=httpx.MockTransport(blocked))
        self.addCleanup(app.state.store.db.close)
        await self.client.aclose()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787')
        self.addAsyncCleanup(self.client.aclose)
        d,h=await self.device(); rid=str(uuid.uuid4()); await self.submit(d,h,rid)
        await asyncio.wait_for(entered.wait(),3)
        self.assertEqual(app.state.store.public_turn(d['id'],rid)['status'],'dispatch_started')
        self.assertEqual((await self.submit(d,h)).status_code,409)
        release.set(); result=await self.settled(d,h,rid)
        self.assertEqual(result['status'],'unknown')
        self.assertEqual((await self.submit(d,h)).status_code,409)

    async def test_malformed_poll_preserves_unknown_guard_after_restart(self):
        import json
        for index,payload in enumerate((None,[],7,'malformed')):
            with self.subTest(payload=payload):
                def gateway(request):
                    if request.method=='POST':
                        return httpx.Response(202,json={'run_id':'run_malformed'})
                    return httpx.Response(200,content=json.dumps(payload),headers={'Content-Type':'application/json'})
                root=Path(self.tmp.name)/str(index)
                app=create_app(admin_token=ADMIN,data_dir=root,speech=SpeechFixture(),hermes_key='fixture-key',agent_transport=httpx.MockTransport(gateway))
                self.addCleanup(app.state.store.db.close)
                self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787')
                self.addAsyncCleanup(self.client.aclose)
                d,h=await self.device();rid=str(uuid.uuid4())
                self.assertEqual((await self.submit(d,h,rid)).status_code,202)
                result=await self.settled(d,h,rid)
                self.assertEqual(result['status'],'unknown','a dispatched run with an unverified response must not release its guard')
                self.assertEqual((await self.submit(d,h)).status_code,409)
                reopened=create_app(admin_token=ADMIN,data_dir=root,speech=SpeechFixture(),hermes_key='fixture-key',agent_transport=httpx.MockTransport(gateway))
                self.addCleanup(reopened.state.store.db.close)
                self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=reopened),base_url='http://127.0.0.1:8787')
                self.addAsyncCleanup(self.client.aclose)
                saved=(await self.client.get(f"/api/devices/{d['id']}/turns/{rid}",headers=h)).json()
                self.assertEqual(saved['status'],'unknown')
                self.assertEqual((await self.submit(d,h)).status_code,409)

    async def test_post_dispatch_storage_error_keeps_unknown_guard_after_restart(self):
        from unittest.mock import patch
        d, h = await self.device(); rid = str(uuid.uuid4())
        original = self.app.state.store.update
        def interrupted_record(*args, **kwargs):
            if kwargs.get('status') == 'agent_running':
                raise RuntimeError('fixture internal failure must not leak')
            return original(*args, **kwargs)
        with patch.object(self.app.state.store, 'update', side_effect=interrupted_record):
            self.assertEqual((await self.submit(d, h, rid)).status_code, 202)
            result = await self.settled(d, h, rid)
        self.assertEqual(result['status'], 'unknown')
        self.assertNotIn('fixture internal failure', result['error'])
        self.assertEqual((await self.submit(d, h)).status_code, 409)
        reopened = create_app(admin_token=ADMIN, data_dir=Path(self.tmp.name), speech=SpeechFixture(), hermes_key='fixture-key', agent_transport=httpx.MockTransport(self.gateway))
        self.addCleanup(reopened.state.store.db.close)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=reopened), base_url='http://127.0.0.1:8787')
        self.addAsyncCleanup(self.client.aclose)
        self.assertEqual((await self.client.get(f"/api/devices/{d['id']}/turns/{rid}", headers=h)).json()['status'], 'unknown')
        self.assertEqual((await self.submit(d, h)).status_code, 409)
        self.assertEqual(len(self.sessions), 1)

    async def test_audio_size_and_invalid_media(self):
        d,h=await self.device()
        self.assertEqual((await self.submit(d,h,data=b'x'*(4*1024*1024+1))).status_code,413)
        rid=str(uuid.uuid4()); await self.submit(d,h,rid,b'not audio')
        self.assertEqual((await self.settled(d,h,rid))['status'],'failed')

    async def test_authenticated_audio_reaches_playable_result_with_durable_session(self):
        d,h=await self.device()
        for _ in range(2):
            rid=str(uuid.uuid4()); r=await self.submit(d,h,rid); self.assertEqual(r.status_code,202,r.text)
            result=await self.settled(d,h,rid)
            self.assertEqual(result['status'],'completed',result)
            self.assertEqual(result['transcript'],'fixture question')
            self.assertEqual(result['reply'],'fixture answer')
            self.assertIn('normalize',result['timings'])
            audio=await self.client.get(f"/api/devices/{d['id']}/turns/{rid}/audio",headers=h)
            self.assertEqual(audio.status_code,200); self.assertGreater(len(audio.content),44)
        self.assertEqual(self.sessions[0],self.sessions[1])
        self.assertTrue((Path(self.tmp.name)/'bridge.sqlite3').exists())
