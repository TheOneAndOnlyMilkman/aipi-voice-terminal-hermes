"""Speech adapters use explicit stub HTTP/package fixtures, never paid APIs/models."""
import asyncio
import json
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from aipi_voice_terminal.app import Settings
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech, SpeechFailure


class SpeechTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.audio=self.root/'audio.wav'; self.audio.write_bytes(b'fixture wav')
        self.runtime=RuntimeConfig(cache_dir=self.root/'cache',elevenlabs_voices=('fixtureVoice',))

    async def test_elevenlabs_stt_and_tts_select_models_and_only_provider_key(self):
        requests=[]
        def fixture(request):
            requests.append(request)
            if request.url.path=='/v1/speech-to-text': return httpx.Response(200,json={'text':'fixture transcript'})
            return httpx.Response(200,content=b'fixture mp3',headers={'content-type':'audio/mpeg'})
        speech=Speech(self.runtime,'fixture-eleven',transport=httpx.MockTransport(fixture))
        settings=Settings(stt_provider='elevenlabs',stt_model='scribe_v1',provider='elevenlabs',voice='fixtureVoice',tts_model='eleven_multilingual_v2',speed=1.1).model_dump()
        with patch.dict('os.environ',{'HERMES_API_KEY':'fixture-hermes','AIPI_ADMIN_TOKEN':'fixture-admin'}):
            self.assertEqual(await speech.transcribe(self.audio,settings),'fixture transcript')
            target=self.root/'reply.mp3'; await speech.synthesize('fixture answer',target,settings)
        self.assertEqual(target.read_bytes(),b'fixture mp3')
        self.assertEqual(len(requests),2)
        self.assertIn(b'scribe_v1',requests[0].content)
        body=json.loads(requests[1].content)
        self.assertEqual(body['model_id'],'eleven_multilingual_v2')
        self.assertEqual(body['voice_settings']['speed'],1.1)
        for request in requests:
            self.assertEqual(request.url.host,'api.elevenlabs.io')
            self.assertEqual(request.headers['xi-api-key'],'fixture-eleven')
            self.assertNotIn('authorization',request.headers)
            self.assertNotIn(b'fixture-hermes',request.content)
            self.assertNotIn(b'fixture-admin',request.content)

    async def test_paid_failures_no_redirect_retry_or_exception_leak(self):
        for mode in ('redirect','timeout','unauthorized','malformed','oversize'):
            calls=[]
            def fixture(request):
                calls.append(request)
                if mode=='timeout': raise httpx.ReadTimeout('fixture-secret /private/path')
                if mode=='redirect': return httpx.Response(302,headers={'Location':'http://127.0.0.1:9'})
                if mode=='unauthorized': return httpx.Response(401,json={'detail':'fixture-secret'})
                if mode=='oversize': return httpx.Response(200,content=b'x'*(1024*1024+1))
                return httpx.Response(200,json=['bad'])
            speech=Speech(self.runtime,'fixture-secret',transport=httpx.MockTransport(fixture))
            with self.subTest(mode=mode),self.assertRaises(SpeechFailure) as caught:
                await speech.transcribe(self.audio,Settings(stt_provider='elevenlabs',stt_model='scribe_v1').model_dump())
            self.assertNotIn('fixture-secret',str(caught.exception))
            self.assertNotIn('/private',str(caught.exception))
            self.assertEqual(len(calls),1)

    async def test_missing_key_does_not_call_provider(self):
        speech=Speech(self.runtime,'',transport=httpx.MockTransport(lambda r:self.fail('must not call')))
        with self.assertRaisesRegex(SpeechFailure,'ELEVENLABS_API_KEY'):
            await speech.transcribe(self.audio,Settings(stt_provider='elevenlabs',stt_model='scribe_v1').model_dump())

    async def test_model_absent_never_imports_or_downloads(self):
        speech=Speech(self.runtime,'')
        with patch('aipi_voice_terminal.speech.importlib.import_module',side_effect=AssertionError('must not import/download')):
            with self.assertRaisesRegex(SpeechFailure,'setup-model'):
                await speech.transcribe(self.audio,Settings().model_dump())
        self.assertFalse(self.runtime.cache_dir.exists())

    def model_files(self):
        model=self.runtime.models/'base'; model.mkdir(parents=True)
        (model/'model.bin').write_bytes(b'fixture'); (model/'config.json').write_text('{}')
        return model

    async def test_local_model_is_reused_off_event_loop_with_saved_model(self):
        model_path=self.model_files(); calls=[]; main_thread=threading.get_ident()
        class Model:
            def __init__(self,path,**kwargs):
                calls.append(('init',path,kwargs,threading.get_ident()))
            def transcribe(self,path,**kwargs):
                calls.append(('transcribe',path,kwargs,threading.get_ident()))
                return iter([types.SimpleNamespace(text='fixture text')]),object()
        speech=Speech(self.runtime,'')
        with patch('aipi_voice_terminal.speech.importlib.import_module',return_value=types.SimpleNamespace(WhisperModel=Model)):
            for _ in range(2): self.assertEqual(await speech.transcribe(self.audio,Settings().model_dump()),'fixture text')
        self.assertEqual([c[0] for c in calls],['init','transcribe','transcribe'])
        self.assertEqual(calls[0][1],str(model_path))
        self.assertTrue(calls[0][2]['local_files_only'])
        self.assertTrue(all(c[3]!=main_thread for c in calls))

    async def test_failed_model_switch_does_not_poison_previous_selection(self):
        self.model_files()
        broken = self.runtime.models/'small'; broken.mkdir()
        (broken/'model.bin').write_bytes(b'fixture'); (broken/'config.json').write_text('{}')
        calls = []
        class Model:
            def __init__(self, path, **kwargs):
                name = Path(path).name; calls.append(name)
                if name == 'small':
                    raise ValueError('fixture invalid model')
            def transcribe(self, path, **kwargs):
                return iter([types.SimpleNamespace(text='recovered')]), object()
        speech = Speech(self.runtime, '')
        with patch('aipi_voice_terminal.speech.importlib.import_module', return_value=types.SimpleNamespace(WhisperModel=Model)):
            self.assertEqual(await speech.transcribe(self.audio, Settings().model_dump()), 'recovered')
            with self.assertRaises(SpeechFailure):
                await speech.transcribe(self.audio, Settings(stt_model='small').model_dump())
            self.assertEqual(await speech.transcribe(self.audio, Settings().model_dump()), 'recovered')
        self.assertEqual(calls, ['base', 'small', 'base'])

    async def test_missing_optional_extras_fail_clearly_and_sanitize(self):
        self.model_files()
        speech=Speech(self.runtime,'')
        with patch('aipi_voice_terminal.speech.importlib.import_module',side_effect=ImportError('fixture-secret')):
            with self.assertRaisesRegex(SpeechFailure,'local') as stt:
                await speech.transcribe(self.audio,Settings().model_dump())
            with self.assertRaisesRegex(SpeechFailure,'edge') as tts:
                await speech.synthesize('text',self.root/'reply.mp3',Settings(provider='edge').model_dump())
        self.assertNotIn('fixture-secret',str(stt.exception)+str(tts.exception))

    async def test_edge_adapter_receives_saved_voice_and_speed(self):
        calls=[]
        class Communicate:
            def __init__(self,text,voice,**kwargs): calls.append((text,voice,kwargs))
            async def stream(self):
                yield {'type':'audio','data':b'fixture edge audio'}
        speech=Speech(self.runtime,'')
        with patch('aipi_voice_terminal.speech.importlib.import_module',return_value=types.SimpleNamespace(Communicate=Communicate)):
            await speech.synthesize('answer',self.root/'reply.mp3',Settings(provider='edge',voice='en-US-JennyNeural',speed=1.25).model_dump())
        self.assertEqual(calls[0][:2],('answer','en-US-JennyNeural'))
        self.assertEqual(calls[0][2]['rate'],'+25%')
        self.assertEqual(self.root.joinpath('reply.mp3').read_bytes(),b'fixture edge audio')

    async def test_tts_bound_failure_removes_partial_output(self):
        speech=Speech(self.runtime,'fixture',transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'x'*(8*1024*1024+1),headers={'content-type':'audio/mpeg'})))
        target=self.root/'reply.mp3'
        with self.assertRaises(SpeechFailure):
            await speech.synthesize('answer',target,Settings(provider='elevenlabs',voice='fixtureVoice',tts_model='eleven_multilingual_v2').model_dump())
        self.assertFalse(target.exists())

    async def test_timed_out_local_work_cannot_launch_more_models(self):
        self.model_files(); entered=threading.Event(); release=threading.Event(); calls=[]
        class Model:
            def __init__(self,*args,**kwargs): calls.append('init')
            def transcribe(self,*args,**kwargs):
                entered.set(); release.wait(3)
                return iter([types.SimpleNamespace(text='done')]),object()
        speech=Speech(self.runtime,'',local_timeout=.05)
        try:
            with patch('aipi_voice_terminal.speech.importlib.import_module',return_value=types.SimpleNamespace(WhisperModel=Model)):
                with self.assertRaisesRegex(SpeechFailure,'timed out'):
                    await speech.transcribe(self.audio,Settings().model_dump())
                self.assertTrue(entered.is_set())
                with self.assertRaisesRegex(SpeechFailure,'busy'):
                    await speech.transcribe(self.audio,Settings().model_dump())
                self.assertEqual(calls,['init'])
        finally:
            release.set()
            if speech.local_task: await asyncio.shield(speech.local_task)
