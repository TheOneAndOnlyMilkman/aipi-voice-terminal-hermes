import asyncio
import json
import time
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
import httpx
from aipi_voice_terminal.app import create_app
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech


@asynccontextmanager
async def fixture(upstream=None,key='',speech_token='',native=False):
    with tempfile.TemporaryDirectory() as tmp:
        runtime=RuntimeConfig(data_dir=Path(tmp)/'data')
        calls=[]
        async def gateway(request):
            calls.append((request.method,request.url.path,request.headers.get('authorization')))
            if upstream:return await upstream(request)
            if request.url.path.endswith('/v1/capabilities'):return httpx.Response(200,json={'features':{'run_submission':True}})
            if request.url.path=='/api/profiles':return httpx.Response(200,json={'profiles':[{'name':'default','display_name':'Primary'},{'name':'other','display_name':'Secondary'}]})
            if request.url.path=='/api/config/schema':return httpx.Response(200,json={'fields':{'tts.provider':{'options':['edge']}}})
            return httpx.Response(200,json={'name':'tts','providers':[{'tts_provider':'edge','is_active':True,'status':'ready'}]})
        transport=httpx.MockTransport(gateway)
        session_file=None
        if native:
            runtime.data_dir.mkdir(mode=0o700)
            session_file=runtime.data_dir/'startup-session.json'
            session_file.write_text(json.dumps({'origin':runtime.hermes_speech_origin,'profile':'default','provider':'fixture','access_token':'fixture-startup-access','refresh_token':'fixture-startup-refresh','expires_at':int(time.time())+600,'refresh_pending':False}));session_file.chmod(0o600)
        app=create_app(runtime=runtime,admin_token='fixture-admin',hermes_key=key,speech=Speech(runtime,hermes_speech_token=speech_token,hermes_speech_session_file=session_file,hermes_transport=transport),agent_transport=transport)
        body={'profile':'default','hermes_origin':runtime.hermes_origin,'hermes_speech_origin':runtime.hermes_speech_origin,'api_key':'fixture-owner-runs'}
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787',headers={'Authorization':'Bearer fixture-admin'}) as c:
                yield c,app,runtime,body,calls
        finally:app.state.store.db.close()


class SetupSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_does_not_confirm_an_unsynced_registry_reference(self):
        from unittest.mock import patch
        from aipi_voice_terminal.connections import Connections
        async with fixture() as (c,app,runtime,body,calls):
            checked=(await c.post('/api/setup/check',json=body)).json()
            publish=Connections.publish;sync=Connections.sync_directory
            def fail_root(path):
                if Path(path)==runtime.data_dir:raise OSError('fixture directory durability unavailable')
                return sync(path)
            def publish_with_failed_final_sync(path,raw):
                if path.name=='connections.json':
                    with patch.object(Connections,'sync_directory',side_effect=fail_root):publish(path,raw)
                else:publish(path,raw)
            with patch.object(Connections,'publish',side_effect=publish_with_failed_final_sync):
                response=await c.post('/api/setup/save',json={'check_id':checked['check_id'],'approve':True})
            self.assertEqual(response.status_code,503)
            with patch.object(Connections,'sync_directory',side_effect=fail_root):
                self.assertEqual((await c.get('/api/setup')).status_code,503,'readback cannot claim durability while directory sync still fails')
            recovered=(await c.get('/api/setup')).json()
            self.assertEqual(recovered['connections'][0]['publication_id'],checked['check_id'])

    async def test_cancel_or_expiry_during_save_probe_prevents_publication(self):
        for cancel in (False,True):
            with self.subTest(cancel=cancel):
                gate=False;entered=asyncio.Event();release=asyncio.Event()
                async def upstream(request):
                    if gate:entered.set();await release.wait()
                    return httpx.Response(200,json={'features':{'run_submission':True}})
                async with fixture(upstream) as (c,app,runtime,body,calls):
                    checked=(await c.post('/api/setup/check',json=body)).json();gate=True
                    pending=asyncio.create_task(c.post('/api/setup/save',json={'check_id':checked['check_id'],'approve':True}))
                    try:
                        await asyncio.wait_for(entered.wait(),3)
                        self.assertIn(checked['check_id'],(await c.get('/api/setup')).json().get('pending_publications',[]))
                        if cancel:await c.delete('/api/setup/check/'+checked['check_id'])
                        else:app.state.setup.drafts[checked['check_id']]['deadline']=0
                        release.set();self.assertEqual((await pending).status_code,409)
                        self.assertFalse((runtime.data_dir/'connections.json').exists())
                    finally:release.set();await asyncio.gather(pending,return_exceptions=True)

    async def test_existing_target_uncertainty_has_exact_publication_readback(self):
        from unittest.mock import patch
        from aipi_voice_terminal.connections import Connections
        for after_publish in (False,True):
            with self.subTest(after_publish=after_publish):
                async with fixture() as (c,app,runtime,body,calls):
                    old=(await c.post('/api/setup/check',json=body)).json()
                    self.assertEqual((await c.post('/api/setup/save',json={'check_id':old['check_id'],'approve':True})).status_code,201)
                    new=(await c.post('/api/setup/check',json={**body,'api_key':'fixture-new-key-still-valid'})).json()
                    publish=Connections.publish
                    def interrupted(path,raw):
                        if path.name=='connections.json' and not after_publish:raise OSError('fixture pre-publication failure')
                        publish(path,raw)
                        if path.name=='connections.json':raise OSError('fixture post-publication failure')
                    with patch.object(Connections,'publish',side_effect=interrupted):
                        result=await c.post('/api/setup/save',json={'check_id':new['check_id'],'approve':True,'replace':True})
                    self.assertEqual(result.status_code,503)
                    status=(await c.get('/api/setup')).json()
                    target=next(v for v in status['connections'] if v['profile']=='default')
                    self.assertEqual(target.get('publication_id'),new['check_id'] if after_publish else old['check_id'])
                    self.assertEqual(target['hermes_origin'],body['hermes_origin'])
                    self.assertEqual(target['hermes_speech_origin'],body['hermes_speech_origin'])
                    self.assertEqual(status['revision'],2 if after_publish else 1)
                    self.assertNotIn('fixture-new-key-still-valid',json.dumps(status))
                    self.assertEqual((await c.post('/api/setup/save',json={'check_id':new['check_id'],'approve':True,'replace':True})).status_code,409)

    async def test_startup_speech_without_runs_remains_read_only(self):
        for speech_token,native in (('fixture-startup-speech',False),('',True)):
            with self.subTest(native=native):
                async with fixture(speech_token=speech_token,native=native) as (c,app,runtime,body,calls):
                    result=await c.post('/api/setup/check',json=body)
                    self.assertEqual(result.status_code,409,result.text)
                    self.assertEqual(calls,[],'partial startup authorization must be protected before new network I/O')
                    self.assertFalse((runtime.data_dir/'connections.json').exists())
                    self.assertIn('default',app.state.setup.directory.external_profiles())

    async def test_credential_parent_directories_are_synced_before_registry_publication(self):
        import os
        import stat
        from unittest.mock import patch
        from aipi_voice_terminal.connections import Connections
        async with fixture() as (c,app,runtime,body,calls):
            preview=(await c.post('/api/setup/check',json=body)).json()
            events=[];opened={};original_open=os.open;original_sync=os.fsync;original_publish=Connections.publish
            def opened_file(path,*args,**kwargs):
                fd=original_open(path,*args,**kwargs);opened[fd]=str(path);return fd
            def sync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):events.append(('sync',opened.get(fd)))
                return original_sync(fd)
            def publish(path,raw):events.append(('publish',str(path)));return original_publish(path,raw)
            with patch('os.open',side_effect=opened_file),patch('os.fsync',side_effect=sync),patch.object(Connections,'publish',side_effect=publish):
                response=await c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True})
            self.assertEqual(response.status_code,201,response.text)
            target=json.loads((runtime.data_dir/'connections.json').read_text())['agents']['default']
            generation=Path(target['api_key_file']).parent
            publication=events.index(('publish',str(runtime.data_dir/'connections.json')))
            for parent in (generation,generation.parent,runtime.data_dir):
                self.assertIn(('sync',str(parent)),events[:publication],str(parent)+' must be durable before references are published')

    async def test_auth_validation_origin_and_size_never_echo_credentials(self):
        async with fixture() as (c,app,runtime,body,calls):
            c.headers.clear()
            for path in ('/api/setup/check','/api/setup/save'):
                response=await c.post(path,content=b'not-json-private-fixture')
                self.assertEqual(response.status_code,401);self.assertNotIn('private-fixture',response.text)
            self.assertEqual((await c.get('/api/setup')).status_code,401)
            c.headers['Authorization']='Bearer fixture-admin'
            for changed in ({'api_key':'fixture-secret\nforbidden'},{'hermes_origin':'https://remote.example'},{'unexpected':'fixture-hidden'}, {'speech_token':'fixture-token','speech_session_file':'fixture-file'}):
                response=await c.post('/api/setup/check',json={**body,**changed})
                self.assertEqual(response.status_code,422,response.text)
                for value in changed.values():self.assertNotIn(value,response.text)
            self.assertEqual((await c.post('/api/setup/check',json=body,headers={'Origin':'https://foreign.example'})).status_code,403)
            large=await c.post('/api/setup/check',content=b'x'*65537)
            self.assertEqual(large.status_code,413);self.assertEqual(calls,[])
            d=(await c.post('/api/devices',json={'name':'fixture-device'})).json()
            c.headers['Authorization']='Bearer '+d['token']
            self.assertEqual((await c.post('/api/setup/check',json=body)).status_code,401)

    async def test_named_connection_is_selected_only_after_explicit_device_action(self):
        async with fixture(key='fixture-primary') as (c,app,runtime,body,calls):
            self.assertEqual((await c.post('/api/setup/check',json=body)).status_code,409)
            self.assertEqual(calls,[],'externally configured targets cannot be overwritten or probed with new keys')
            d=(await c.post('/api/devices',json={'name':'fixture-device'})).json();base='/api/devices/'+d['id']
            other={**body,'profile':'other','speech_token':'fixture-other-speech'}
            preview=(await c.post('/api/setup/check',json=other)).json()
            result=await c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True})
            self.assertEqual(result.status_code,201,result.text)
            current=(await c.get(base)).json();self.assertEqual(current['agent_profile'],'default');self.assertEqual(current['desired_revision'],1)
            selected=await c.put(base+'/agent',json={'profile':'other','expected_revision':1})
            self.assertEqual(selected.status_code,200,selected.text)
            self.assertEqual((await c.get('/api/speech',params={'device_id':d['id']})).json()['hermes']['profile'],'other')
            self.assertTrue(any(path=='/p/other/v1/capabilities' and auth=='Bearer fixture-owner-runs' for _,path,auth in calls))

    async def test_replacement_consent_revision_expiry_and_cancellation(self):
        async with fixture() as (c,app,runtime,body,calls):
            first=(await c.post('/api/setup/check',json=body)).json()
            stale=(await c.post('/api/setup/check',json=body)).json()
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':first['check_id'],'approve':True})).status_code,201)
            before=(runtime.data_dir/'connections.json').read_bytes()
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':stale['check_id'],'approve':True,'replace':True})).status_code,409)
            self.assertEqual((runtime.data_dir/'connections.json').read_bytes(),before)
            changed=(await c.post('/api/setup/check',json={**body,'api_key':'fixture-new-runs'})).json()
            self.assertTrue(changed['replacing'])
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':changed['check_id'],'approve':True})).status_code,422)
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':changed['check_id'],'approve':True,'replace':True})).status_code,201)
            self.assertEqual(app.state.setup.directory.resolve('default')[0].key,'fixture-new-runs')
            expired=(await c.post('/api/setup/check',json=body)).json();app.state.setup.drafts[expired['check_id']]['deadline']=0
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':expired['check_id'],'approve':True,'replace':True})).status_code,409)
            pending=(await c.post('/api/setup/check',json=body)).json()
            self.assertEqual((await c.delete('/api/setup/check/'+pending['check_id'])).status_code,204)
            self.assertNotIn(pending['check_id'],app.state.setup.drafts)

    async def test_save_rechecks_active_state_after_await_and_blocks_before_io(self):
        from aipi_voice_terminal.app import ACTIVE
        gate=False;entered=asyncio.Event();release=asyncio.Event()
        async def upstream(request):
            if gate:entered.set();await release.wait()
            return httpx.Response(200,json={'features':{'run_submission':True}})
        async with fixture(upstream) as (c,app,runtime,body,calls):
            preview=(await c.post('/api/setup/check',json=body)).json()
            d=(await c.post('/api/devices',json={'name':'fixture'})).json()
            gate=True
            pending=asyncio.create_task(c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True}))
            try:
                await asyncio.wait_for(entered.wait(),3)
                app.state.store.execute('INSERT INTO turns(device,id,digest,status,settings,created) VALUES(?,?,?,?,?,?)',(d['id'],'fixture-turn','digest','queued','{}',0))
                release.set();self.assertEqual((await pending).status_code,409)
                count=len(calls)
                for status in ACTIVE:
                    app.state.store.update(d['id'],'fixture-turn',status=status)
                    self.assertEqual((await c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True})).status_code,409)
                    self.assertEqual(len(calls),count)
                self.assertFalse((runtime.data_dir/'connections.json').exists())
            finally:release.set();await asyncio.gather(pending,return_exceptions=True)

    async def test_uncertain_publication_is_read_back_not_replayed(self):
        from unittest.mock import patch
        from aipi_voice_terminal.connections import Connections
        async with fixture() as (c,app,runtime,body,calls):
            preview=(await c.post('/api/setup/check',json=body)).json()
            original=Connections.publish
            def publish(path,raw):
                original(path,raw)
                if path.name=='connections.json':raise OSError('fixture post-publication interruption')
            with patch.object(Connections,'publish',side_effect=publish):
                result=await c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True})
            self.assertEqual(result.status_code,503)
            self.assertEqual((await c.post('/api/setup/save',json={'check_id':preview['check_id'],'approve':True})).status_code,409)
            self.assertTrue(next(a for a in (await c.get('/api/setup')).json()['connections'] if a['profile']=='default'))
            self.assertEqual(app.state.setup.directory.resolve('default')[0].key,body['api_key'])


    async def test_setup_never_rotates_an_expiring_native_session(self):
        async with fixture() as (c,app,runtime,body,calls):
            path=runtime.data_dir/'fixture-session.json'
            value={'origin':runtime.hermes_speech_origin,'profile':'default','provider':'fixture-auth','access_token':'fixture-access','refresh_token':'fixture-refresh','expires_at':int(time.time())+30,'refresh_pending':False}
            path.write_text(json.dumps(value));path.chmod(0o600);before=path.read_bytes()
            result=await c.post('/api/setup/check',json={**body,'speech_session_file':str(path)})
            self.assertEqual(result.status_code,422,result.text)
            self.assertEqual(path.read_bytes(),before)
            self.assertTrue(all(method=='GET' for method,_,_ in calls))
            self.assertFalse(app.state.setup.drafts)
            value['expires_at']=int(time.time())+600;path.write_text(json.dumps(value));before=path.read_bytes()
            valid=await c.post('/api/setup/check',json={**body,'speech_session_file':str(path)})
            self.assertEqual(valid.status_code,200,valid.text);self.assertTrue(valid.json()['speech']['available'])
            self.assertEqual(path.read_bytes(),before)
            self.assertNotIn(value['access_token'],valid.text);self.assertNotIn(value['refresh_token'],valid.text)
            value['profile']='other';path.write_text(json.dumps(value))
            self.assertEqual((await c.post('/api/setup/check',json={**body,'speech_session_file':str(path)})).status_code,422)
            value['profile']='default';path.write_text(json.dumps(value));path.chmod(0o644)
            self.assertEqual((await c.post('/api/setup/check',json={**body,'speech_session_file':str(path)})).status_code,422)
            self.assertTrue(all(method=='GET' for method,_,_ in calls))


    async def test_concurrent_checks_cannot_exceed_pending_secret_limit(self):
        entered=0;all_entered=asyncio.Event();release=asyncio.Event()
        async def gateway(request):
            nonlocal entered
            entered+=1
            if entered==8:all_entered.set()
            await release.wait()
            return httpx.Response(200,json={'features':{'run_submission':True}})
        async with fixture(gateway) as (c,app,runtime,body,calls):
            tasks=[asyncio.create_task(c.post('/api/setup/check',json=body)) for _ in range(8)]
            try:
                await asyncio.wait_for(all_entered.wait(),3);release.set()
                results=await asyncio.gather(*tasks)
                self.assertEqual(sum(r.status_code==200 for r in results),5)
                self.assertEqual(sum(r.status_code==409 for r in results),3)
                self.assertEqual(len(app.state.setup.drafts),5)
            finally:release.set();await asyncio.gather(*tasks,return_exceptions=True)
