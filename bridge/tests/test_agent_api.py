import asyncio
import base64
import io
import json
import tempfile
import unittest
import uuid
import wave
from pathlib import Path
import httpx
from aipi_voice_terminal.app import create_app
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech
from test_protocol import wav_bytes


class AgentApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_selection_routes_runs_and_speech_and_keeps_histories_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,value in [('run-key','fixture-other-run'),('speech-key','fixture-other-speech')]:
                (root/name).write_text(value);(root/name).chmod(0o600)
            runtime=RuntimeConfig(data_dir=root/'data',agents={'other':{'api_key_file':str(root/'run-key'),'speech_token_file':str(root/'speech-key')}})
            calls=[];sessions={};outputs={};speech_profiles=[]
            def gateway(r):
                calls.append((r.method,r.url.path,r.headers.get('authorization')))
                if r.url.path=='/api/profiles':return httpx.Response(200,json={'profiles':[{'name':'default','display_name':'Main'},{'name':'other','display_name':'Other'}]})
                profile=r.url.params.get('profile','default')
                if r.url.path=='/api/config/schema':return httpx.Response(200,json={'fields':{'tts.provider':{'options':['edge','gemini']}}})
                if r.url.path=='/api/tools/toolsets/tts/config':return httpx.Response(200,json={'name':'tts','providers':[{'tts_provider':'edge' if profile=='default' else 'gemini','is_active':True,'status':'ready'}]})
                if r.url.path=='/api/audio/speak':
                    speech_profiles.append(profile)
                    self.assertEqual(r.headers['authorization'],'Bearer '+('fixture-main-speech' if profile=='default' else 'fixture-other-speech'))
                    audio=io.BytesIO()
                    with wave.open(audio,'wb') as out:out.setnchannels(1);out.setsampwidth(2);out.setframerate(16000);out.writeframes(b'\0\0'*1600)
                    return httpx.Response(200,json={'ok':True,'provider':'edge' if profile=='default' else 'gemini','mime_type':'audio/wav','data_url':'data:audio/wav;base64,'+base64.b64encode(audio.getvalue()).decode()})
                target='other' if r.url.path.startswith('/p/other/') else 'default'
                self.assertEqual(r.headers['authorization'],'Bearer '+('fixture-other-run' if target=='other' else 'fixture-main-run'))
                if r.url.path.endswith('/v1/capabilities'):return httpx.Response(200,json={'features':{'run_submission':True}})
                if r.method=='POST':
                    self.assertEqual(r.url.path,('/p/other' if target=='other' else '')+'/v1/runs')
                    body=json.loads(r.content);run='run_'+uuid.uuid4().hex;sessions.setdefault(target,[]).append(body['session_id']);outputs[run]=body['session_id']
                    return httpx.Response(202,json={'run_id':run})
                run=r.url.path.rsplit('/',1)[-1]
                self.assertIn('/v1/runs/',r.url.path)
                return httpx.Response(200,json={'run_id':run,'status':'completed','session_id':outputs[run],'output':'fixture reply'})
            transport=httpx.MockTransport(gateway)
            class FixtureSTT(Speech):
                async def transcribe(self,path,settings):return 'fixture question'
            speech=FixtureSTT(runtime,hermes_speech_token='fixture-main-speech',hermes_transport=transport)
            app=create_app(admin_token='fixture-admin',runtime=runtime,speech=speech,hermes_key='fixture-main-run',agent_transport=transport)
            store=app.state.store
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers={'Authorization':'Bearer fixture-admin'}) as c:
                    catalog=await c.get('/api/agents');self.assertEqual(catalog.status_code,200)
                    self.assertTrue(all(v['available'] for v in catalog.json()['agents']))
                    d=(await c.post('/api/devices',json={'name':'fixture'})).json();base='/api/devices/'+d['id']
                    async def turn(revision):
                        rid=str(uuid.uuid4());url=base+'/turns/'+rid
                        self.assertEqual((await c.put(url,content=wav_bytes(),headers={'Content-Type':'audio/wav','X-Settings-Revision':str(revision)})).status_code,202)
                        for _ in range(200):
                            value=(await c.get(url)).json()
                            if value['status'] in ('completed','failed','unknown'):break
                            await asyncio.sleep(.01)
                        self.assertEqual(value['status'],'completed',value)
                        return rid
                    first=await turn(1)
                    switched=await c.put(base+'/agent',json={'profile':'other','expected_revision':1});self.assertEqual(switched.status_code,200,switched.text)
                    self.assertIsNone((await c.get(base)).json()['last_turn'])
                    info=(await c.get('/api/speech',params={'device_id':d['id']})).json();self.assertEqual(info['hermes']['active_provider'],'gemini')
                    await turn(2)
                    self.assertEqual((await c.put(base+'/agent',json={'profile':'default','expected_revision':2})).status_code,200)
                    self.assertEqual((await c.get(base)).json()['last_turn']['id'],first)
                    await turn(3)
                    self.assertEqual(sessions['default'][0],sessions['default'][1]);self.assertNotEqual(sessions['other'][0],sessions['default'][0])
                    self.assertEqual(speech_profiles,['default','other','default'])
                    from aipi_voice_terminal.app import ACTIVE
                    for status in ACTIVE:
                        store.update(d['id'],first,status=status);count=len(calls)
                        self.assertEqual((await c.put(base+'/agent',json={'profile':'other','expected_revision':3})).status_code,409)
                        self.assertEqual(len(calls),count,'unresolved turn must block before network I/O')
                    store.update(d['id'],first,status='completed')
                    self.assertEqual((await c.put(base+'/agent',json={'profile':'../other','expected_revision':3})).status_code,422)
                    self.assertEqual((await c.put(base+'/agent',json={'profile':'not-approved','expected_revision':3})).status_code,422)
                    self.assertEqual((await c.put(base+'/agent',json={'profile':'other','expected_revision':1})).status_code,409)
                    c.headers['Authorization']='Bearer '+d['token']
                    self.assertEqual((await c.get('/api/agents')).status_code,401)
                    self.assertEqual((await c.put(base+'/agent',json={'profile':'other','expected_revision':3})).status_code,401)
                    c.headers.clear();self.assertEqual((await c.get('/api/agents')).status_code,401)
            finally:store.db.close()

    async def test_selection_rechecks_revision_after_awaiting_capability_probe(self):
        from aipi_voice_terminal.app import Settings
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/'key';key.write_text('fixture-key');key.chmod(0o600)
            runtime=RuntimeConfig(data_dir=Path(tmp)/'data',agents={'other':{'api_key_file':str(key)}})
            entered=asyncio.Event();release=asyncio.Event()
            async def gateway(request):
                self.assertEqual(request.url.path,'/p/other/v1/capabilities')
                entered.set();await release.wait()
                return httpx.Response(200,json={'features':{'run_submission':True}})
            speech=Speech(runtime)
            app=create_app(admin_token='fixture-admin',runtime=runtime,speech=speech,hermes_key='fixture-main',agent_transport=httpx.MockTransport(gateway))
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers={'Authorization':'Bearer fixture-admin'}) as c:
                    d=(await c.post('/api/devices',json={'name':'fixture'})).json();base='/api/devices/'+d['id']
                    self.assertEqual((await c.put(base+'/settings',json=Settings(provider='edge').model_dump())).status_code,200)
                    pending=asyncio.create_task(c.put(base+'/agent',json={'profile':'other','expected_revision':2}))
                    await asyncio.wait_for(entered.wait(),2)
                    self.assertEqual((await c.put(base+'/settings',json=Settings(provider='edge',volume=60).model_dump())).status_code,200)
                    release.set();self.assertEqual((await pending).status_code,409)
                    self.assertEqual((await c.get(base)).json()['agent_profile'],'default')
            finally:release.set();app.state.store.db.close()
