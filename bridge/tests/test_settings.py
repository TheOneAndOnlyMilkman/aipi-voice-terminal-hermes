"""Provider settings exercise the actual HTTP API; credentials are synthetic."""
import unittest
import json
from aipi_voice_terminal.app import Settings
from aipi_voice_terminal.config import RuntimeConfig
from test_protocol import ProtocolTests


class SettingsTests(unittest.TestCase):
    def test_independent_provider_validation(self):
        settings = Settings(stt_provider='elevenlabs', stt_model='scribe_v1', provider='edge')
        self.assertEqual(settings.stt_model,'scribe_v1')
        settings = Settings(provider='elevenlabs',voice='fixtureVoice',tts_model='eleven_multilingual_v2')
        self.assertEqual(settings.stt_provider,'faster-whisper')
        with self.assertRaises(ValueError):
            Settings(provider='elevenlabs',voice='fixtureVoice',tts_model='eleven_multilingual_v2',speed=1.5)
        for values in ({'stt_provider':'other'},{'stt_model':'https://example.org/model'}, {'stt_provider':'elevenlabs','stt_model':'base'}, {'provider':'elevenlabs','voice':'../secret','tts_model':'eleven_multilingual_v2'}, {'provider':'edge','tts_model':'arbitrary'}, {'api_key':'fixture-secret'}):
            with self.subTest(values=values),self.assertRaises(ValueError): Settings(**values)


class ProviderProtocolTests(ProtocolTests):
    async def test_all_stages_receive_persisted_turn_settings(self):
        import uuid
        observed=[]
        class Speech:
            async def transcribe(self, path, settings):
                observed.append(('stt', settings.copy()))
                return 'fixture question'
            async def synthesize(self, text, path, settings):
                observed.append(('tts',settings.copy()))
                path.write_bytes(b'fixture audio')
        from aipi_voice_terminal.app import create_app
        import httpx
        from pathlib import Path
        app=create_app(admin_token='test-admin-only',data_dir=Path(self.tmp.name)/'settings',speech=Speech(),hermes_key='fixture-key',agent_transport=httpx.MockTransport(self.gateway),runtime=RuntimeConfig(elevenlabs_voices=('fixtureVoice',)))
        self.addCleanup(app.state.store.db.close)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:8787')
        self.addAsyncCleanup(self.client.aclose)
        d,h=await self.device()
        saved=await self.client.put('/api/devices/'+d['id']+'/settings',headers=self.headers,json={'stt_provider':'elevenlabs','stt_model':'scribe_v1','provider':'elevenlabs','voice':'fixtureVoice','tts_model':'eleven_multilingual_v2','volume':27})
        self.assertEqual(saved.status_code,200,saved.text)
        d=saved.json(); rid=str(uuid.uuid4()); await self.submit(d,h,rid)
        result=await self.settled(d,h,rid)
        self.assertEqual(result['status'],'completed',result)
        self.assertEqual([s for s,_ in observed],['stt','tts'])
        persisted=json.loads(app.state.store.one('SELECT settings FROM turns WHERE id=?',(rid,))['settings'])
        for _,values in observed: self.assertEqual(values,persisted)
        self.assertNotIn('fixture-key',json.dumps(persisted))
        self.assertIsNone(d['applied_revision'])

    async def test_unconfigured_elevenlabs_voice_refused(self):
        d,h=await self.device()
        response=await self.client.put('/api/devices/'+d['id']+'/settings',headers=self.headers,json={'provider':'elevenlabs','voice':'fixtureVoice','tts_model':'eleven_multilingual_v2'})
        self.assertEqual(response.status_code,422)

    async def test_provider_valueerror_does_not_expose_secret_or_private_path(self):
        import uuid
        class UnsafeSpeech:
            async def transcribe(self,path,settings):
                raise ValueError('fixture-master-key /private/fixture')
        # Exercise the real pipeline rather than a string/source assertion.
        from unittest.mock import patch
        with patch('test_protocol.SpeechFixture.transcribe',UnsafeSpeech.transcribe):
            d,h=await self.device(); rid=str(uuid.uuid4()); await self.submit(d,h,rid)
            result=await self.settled(d,h,rid)
        self.assertEqual(result['status'],'failed')
        self.assertNotIn('fixture-master-key',json.dumps(result))
        self.assertNotIn('/private/fixture',json.dumps(result))

    async def test_output_revocation_and_stream_revocation_are_enforced(self):
        import uuid
        from test_protocol import wav_bytes
        d,h=await self.device(); rid=str(uuid.uuid4()); await self.submit(d,h,rid)
        await self.settled(d,h,rid)
        other,oh=await self.device()
        audio=f"/api/devices/{d['id']}/turns/{rid}/audio"
        self.assertEqual((await self.client.get(audio,headers=oh)).status_code,401)
        async def chunks():
            yield wav_bytes()[:30]
            await self.client.delete('/api/devices/'+d['id'],headers=self.headers)
            yield wav_bytes()[30:]
        response=await self.client.put(f"/api/devices/{d['id']}/turns/{uuid.uuid4()}",headers={**h,'Content-Type':'audio/wav','X-Settings-Revision':'1'},content=chunks())
        self.assertEqual(response.status_code,401)
        self.assertEqual((await self.client.get(audio,headers=h)).status_code,401)


def load_tests(loader, tests, pattern):
    # Reuse the real protocol harness without rerunning its inherited cases.
    return unittest.TestSuite([
        loader.loadTestsFromTestCase(SettingsTests),
        ProviderProtocolTests('test_all_stages_receive_persisted_turn_settings'),
        ProviderProtocolTests('test_unconfigured_elevenlabs_voice_refused'),
        ProviderProtocolTests('test_provider_valueerror_does_not_expose_secret_or_private_path'),
        ProviderProtocolTests('test_output_revocation_and_stream_revocation_are_enforced'),
    ])
