
import json
import tempfile
import unittest
from pathlib import Path
import httpx
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech
from aipi_voice_terminal.app import Agent


class AgentDirectoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovered_targets_require_explicit_credentials_and_authenticated_capabilities(self):
        self.assertIn('agents',RuntimeConfig.__dataclass_fields__,'operator agent connections are missing')
        from aipi_voice_terminal.agents import AgentDirectory
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/'key';key.write_text('fixture-other-key');key.chmod(0o600)
            calls=[]
            def gateway(r):
                calls.append(r)
                if r.url.path=='/api/profiles':return httpx.Response(200,json={'profiles':[
                    {'name':'default','display_name':'Fixture main','path':'/private/hidden'},
                    {'name':'other','display_name':'Fixture second','api_key':'fixture-hidden'},
                    {'name':'specialist','display_name':'Specialist'}]})
                if r.url.path=='/v1/capabilities':return httpx.Response(200,json={'features':{'run_submission':True}})
                self.assertEqual(r.url.path,'/p/other/v1/capabilities')
                self.assertEqual(r.headers['authorization'],'Bearer fixture-other-key')
                return httpx.Response(200,json={'features':{'run_submission':True}})
            runtime=RuntimeConfig(agents={'other':{'api_key_file':str(key)}})
            speech=Speech(runtime,hermes_speech_token='fixture-speech',hermes_transport=httpx.MockTransport(gateway))
            directory=AgentDirectory(runtime,Agent(runtime.hermes_origin,'fixture-main-key',httpx.MockTransport(gateway)),speech, httpx.MockTransport(gateway))
            result=await directory.catalog()
            by={p['profile']:p for p in result['agents']}
            self.assertTrue(by['other']['available'])
            self.assertFalse(by['specialist']['available'])
            self.assertEqual(by['default']['label'],'Fixture main (default)')
            self.assertNotIn('fixture-hidden',json.dumps(result));self.assertNotIn('/private/',json.dumps(result))
            self.assertTrue(all(r.method=='GET' for r in calls))

    async def test_refused_malformed_or_redirected_capabilities_never_enable_an_agent(self):
        from aipi_voice_terminal.agents import AgentDirectory
        for mode in ('401','403','404','302','null','false','oversize','timeout'):
            calls=[]
            def gateway(r):
                calls.append(r)
                if mode.isdigit():return httpx.Response(int(mode),headers={'Location':'http://127.0.0.1:1'},json={'api_key':'fixture-private'})
                if mode=='timeout':raise httpx.ReadTimeout('fixture-private')
                if mode=='oversize':return httpx.Response(200,content=b'x'*65537)
                return httpx.Response(200,json=None if mode=='null' else {'features':{'run_submission':False}})
            runtime=RuntimeConfig();transport=httpx.MockTransport(gateway)
            directory=AgentDirectory(runtime,Agent(runtime.hermes_origin,'fixture-key',transport),Speech(runtime),transport)
            with self.subTest(mode=mode):
                result=await directory.catalog()
                self.assertFalse(result['agents'][0]['available'])
                self.assertEqual(len(calls),1)
                self.assertNotIn('fixture-private',json.dumps(result))

    async def test_foreign_native_session_binding_is_not_rewritten_to_select_an_agent(self):
        from aipi_voice_terminal.agents import AgentDirectory
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);key=root/'key';key.write_text('fixture-key');key.chmod(0o600)
            session=root/'session.json'
            session.write_text(json.dumps({'origin':'http://127.0.0.1:9119','profile':'default','provider':'password','access_token':'fixture-access','refresh_token':'fixture-refresh','expires_at':9999999999,'refresh_pending':False}));session.chmod(0o600)
            before=session.read_bytes()
            runtime=RuntimeConfig(agents={'other':{'api_key_file':str(key),'speech_session_file':str(session)}})
            speech=Speech(runtime)
            directory=AgentDirectory(runtime,Agent(runtime.hermes_origin,'fixture-main'),speech)
            result=await directory.resolve('other')[1].metadata()
            self.assertFalse(result['hermes']['available'])
            self.assertEqual(session.read_bytes(),before)

    def test_agent_configuration_rejects_secret_values_and_untrusted_origins(self):
        for target in ({'api_key':'secret-value'},{'hermes_origin':'http://example.invalid'},{'hermes_speech_origin':'http://127.0.0.1:9/private'},{'speech_token_file':'a','speech_session_file':'b'}):
            with self.assertRaises(ValueError):RuntimeConfig(agents={'other':target})
        for name in ('../other','Other','default'):
            with self.assertRaises(ValueError):RuntimeConfig(agents={name:{}})
