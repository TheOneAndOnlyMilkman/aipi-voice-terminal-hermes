import json
import tempfile
import unittest
from pathlib import Path
import httpx
from aipi_voice_terminal.app import create_app
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech


class SetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_optional_speech_access_is_reported_as_missing_not_a_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=RuntimeConfig(data_dir=Path(tmp)/'data')
            transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'features':{'run_submission':True}}))
            app=create_app(runtime=runtime,admin_token='fixture-admin',hermes_key='',speech=Speech(runtime,hermes_transport=transport),agent_transport=transport)
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers={'Authorization':'Bearer fixture-admin'}) as c:
                    result=await c.post('/api/setup/check',json={'profile':'default','hermes_origin':runtime.hermes_origin,'hermes_speech_origin':runtime.hermes_speech_origin,'api_key':'fixture-runs'})
                    self.assertEqual(result.status_code,200,result.text)
                    self.assertTrue(result.json()['runs_available'])
                    self.assertFalse(result.json()['speech']['available'])
            finally:app.state.store.db.close()

    async def test_fresh_install_checks_then_requires_approval_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=RuntimeConfig(data_dir=Path(tmp)/'data')
            calls=[]
            def upstream(request):
                calls.append((request.method,request.url.path,request.headers.get('authorization')))
                if request.url.path=='/v1/capabilities':
                    return httpx.Response(200,json={'features':{'run_submission':True}})
                if request.url.path=='/api/profiles':
                    return httpx.Response(200,json={'profiles':[{'name':'default','display_name':'My agent'},{'name':'other','display_name':'Other'}]})
                if request.url.path=='/api/config/schema':
                    return httpx.Response(200,json={'fields':{'tts.provider':{'options':['edge']}}})
                return httpx.Response(200,json={'name':'tts','providers':[{'tts_provider':'edge','is_active':True,'status':'ready'}]})
            transport=httpx.MockTransport(upstream)
            def build():
                return create_app(runtime=runtime,admin_token='fixture-admin',hermes_key='',speech=Speech(runtime,hermes_transport=transport),agent_transport=transport)
            app=build()
            body={'profile':'default','hermes_origin':runtime.hermes_origin,'hermes_speech_origin':runtime.hermes_speech_origin,'api_key':'fixture-new-runs','speech_token':'fixture-new-speech'}
            headers={'Authorization':'Bearer fixture-admin'}
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers=headers) as client:
                    preview=await client.post('/api/setup/check',json=body)
                    self.assertEqual(preview.status_code,200,preview.text)
                    check=preview.json()
                    self.assertTrue(check['runs_available']);self.assertTrue(check['speech']['available'])
                    for value in (body['api_key'],body['speech_token']):self.assertNotIn(value,preview.text)
                    self.assertFalse((runtime.data_dir/'connections.json').exists(),'checking is not approval or durable storage')
                    string_approval=await client.post('/api/setup/save',json={'check_id':check['check_id'],'approve':'true','replace':False})
                    self.assertEqual(string_approval.status_code,422,'approval must be an actual JSON boolean, not coercion')
                    rejected=await client.post('/api/setup/save',json={'check_id':check['check_id'],'approve':False,'replace':False})
                    self.assertEqual(rejected.status_code,422)
                    saved=await client.post('/api/setup/save',json={'check_id':check['check_id'],'approve':True,'replace':False})
                    self.assertEqual(saved.status_code,201,saved.text)
                    for value in (body['api_key'],body['speech_token']):self.assertNotIn(value,saved.text)
                    self.assertEqual((await client.post('/api/setup/save',json={'check_id':check['check_id'],'approve':True,'replace':False})).status_code,409,'no repeat save after consuming a draft')
            finally:app.state.store.db.close()
            manifest=runtime.data_dir/'connections.json';state=json.loads(manifest.read_text())
            self.assertEqual(manifest.stat().st_mode&0o777,0o600)
            for value in (body['api_key'],body['speech_token']):self.assertNotIn(value,manifest.read_text())
            target=state['agents']['default']
            self.assertEqual(Path(target['api_key_file']).read_text(),body['api_key'])
            self.assertEqual(Path(target['speech_token_file']).stat().st_mode&0o777,0o600)
            app=build()
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers=headers) as client:
                    self.assertEqual((await client.get('/api/health')).json()['agent_credentials'],'provided')
                    agents=(await client.get('/api/agents')).json()['agents']
                    self.assertEqual(next(a for a in agents if a['profile']=='default')['label'],'My agent (default)')
                    self.assertTrue(next(a for a in agents if a['profile']=='default')['available'])
                    self.assertFalse(next(a for a in agents if a['profile']=='other')['available'])
                    self.assertEqual((await client.get('/api/speech')).json()['hermes']['active_provider'],'edge')
            finally:app.state.store.db.close()
            self.assertTrue(all(method=='GET' for method,_,_ in calls),'setup checks must never generate a run or audio')
            self.assertTrue(all(auth in ('Bearer fixture-new-runs','Bearer fixture-new-speech') for _,_,auth in calls))
