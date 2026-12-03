"""Hermes speech integration: local HTTP fixtures, never paid provider calls."""
import unittest
from aipi_voice_terminal.app import Settings


import asyncio
import base64
import io
import json
import tempfile
import wave
from pathlib import Path


import httpx
from aipi_voice_terminal.app import create_app
from aipi_voice_terminal.speech import Speech, SpeechFailure


class InheritanceSettingsTests(unittest.TestCase):
    def test_new_devices_follow_hermes_but_explicit_legacy_settings_stay_custom(self):
        self.assertEqual(Settings().provider, 'hermes')
        legacy = dict(provider='edge', voice='en-US-GuyNeural', tts_model='edge',
                      stt_provider='faster-whisper', stt_model='base', speed=1.0, volume=80)
        self.assertEqual(Settings(**legacy).model_dump(), legacy)


class HermesRelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.requests = []
        self.provider = 'gemini'

    def gateway(self, request):
        self.requests.append(request)
        self.assertEqual(request.url.params['profile'], 'default')
        self.assertEqual(request.headers['authorization'], 'Bearer fixture-speech-only')
        if request.url.path == '/api/config/schema':
            return httpx.Response(200, json={'fields': {'tts.provider': {'options': ['edge', 'gemini', 'my-plugin']}, 'unrelated': {'api_key': 'fixture-hidden'}}})
        if request.url.path == '/api/tools/toolsets/tts/config':
            return httpx.Response(200, json={'name': 'tts', 'has_category': True, 'providers': [
                {'name': 'Edge TTS', 'tts_provider': 'edge', 'is_active': self.provider == 'edge', 'status': 'ready'},
                {'name': 'Gemini', 'tts_provider': 'gemini', 'is_active': self.provider == 'gemini', 'status': 'ready', 'env_vars': [{'api_key': 'fixture-hidden'}]},
            ]})
        self.fail('Unexpected endpoint: ' + request.url.path)

    def speech(self, gateway=None, token='fixture-speech-only'):
        from aipi_voice_terminal.config import RuntimeConfig
        return Speech(RuntimeConfig(), hermes_speech_token=token, hermes_transport=httpx.MockTransport(gateway or self.gateway))

    async def test_inherited_speech_uses_current_profile_each_time_and_normalizes_wav_to_mp3(self):
        audio = io.BytesIO()
        with wave.open(audio, 'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
            wav.writeframes(b'\0\0' * 3200)
        def gateway(request):
            self.requests.append(request)
            self.assertEqual(request.url.path, '/api/audio/speak')
            self.assertEqual(request.url.params['profile'], 'default')
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.headers['authorization'], 'Bearer fixture-speech-only')
            self.assertEqual(json.loads(request.content), {'text': 'fixture answer'})
            return httpx.Response(200, json={'ok': True, 'provider': self.provider,
                'mime_type': 'audio/wav', 'data_url': 'data:audio/wav;base64,' + base64.b64encode(audio.getvalue()).decode()})
        speech = self.speech(gateway)
        with tempfile.TemporaryDirectory() as directory:
            for provider in ('gemini', 'edge'):
                self.provider = provider
                target = Path(directory) / (provider + '.mp3')
                await speech.synthesize('fixture answer', target, Settings().model_dump())
                self.assertTrue(target.is_file())
                self.assertGreater(target.stat().st_size, 0)
                proc = await asyncio.create_subprocess_exec('ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(target), '-f', 's16le', '-', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                decoded, error = await proc.communicate()
                self.assertEqual(proc.returncode, 0, error)
                self.assertGreater(len(decoded), 0)
            self.assertEqual(sorted(p.suffix for p in Path(directory).iterdir()), ['.mp3', '.mp3'])
        self.assertEqual(len(self.requests), 2)

    async def test_managed_and_direct_rows_for_same_provider_are_one_catalog_entry(self):
        def gateway(request):
            response = self.gateway(request)
            if request.url.path.endswith('/config'):
                body = response.json()
                body['providers'].extend([
                    {'tts_provider': 'openai', 'is_active': False, 'status': 'needs_auth'},
                    {'tts_provider': 'openai', 'is_active': False, 'status': 'ready'},
                ])
                return httpx.Response(200, json=body)
            return response
        result = (await self.speech(gateway).metadata())['hermes']
        self.assertTrue(result['available'])
        self.assertEqual(result['active_provider'], 'gemini')
        rows = [p for p in result['providers'] if p['id'] == 'openai']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'unknown', 'mixed inactive auth paths cannot promise readiness')

    async def test_audio_failure_shapes_are_bounded_sanitized_and_never_retried_or_fallback(self):
        from unittest.mock import patch
        for mode in ('unauthorized', 'redirect', 'timeout', 'null', 'empty', 'bad-base64', 'wrong-mime', 'bad-audio', 'oversize', 'ok-false'):
            calls = []
            def gateway(request):
                calls.append(request)
                if mode == 'unauthorized': return httpx.Response(401, json={'detail': 'fixture-private-secret /private/path'})
                if mode == 'redirect': return httpx.Response(302, headers={'Location': 'http://127.0.0.1:9'})
                if mode == 'timeout': raise httpx.ReadTimeout('fixture-private-secret /private/path')
                if mode == 'null': return httpx.Response(200, json=None)
                if mode == 'oversize': return httpx.Response(200, content=b'x' * (12 * 1024 * 1024))
                value = '' if mode == 'empty' else '***' if mode == 'bad-base64' else base64.b64encode(b'not actual audio').decode()
                return httpx.Response(200, json={'ok': mode != 'ok-false', 'provider': 'gemini',
                    'mime_type': 'text/html' if mode == 'wrong-mime' else 'audio/wav', 'data_url': 'data:audio/wav;base64,' + value})
            with self.subTest(mode=mode), patch('aipi_voice_terminal.speech.importlib.import_module', side_effect=AssertionError('no Edge/provider fallback')):
                target = self.root / 'reply.mp3'
                with self.assertRaises(SpeechFailure) as caught:
                    await self.speech(gateway).synthesize('fixture answer', target, Settings().model_dump())
                self.assertEqual(len(calls), 1)
                self.assertFalse(target.exists())
                self.assertEqual(list(self.root.iterdir()), [])
                self.assertNotIn('fixture-private-secret', str(caught.exception))
                self.assertNotIn('/private/path', str(caught.exception))

    async def test_catalog_failure_is_not_a_usable_connection_or_a_secret_dump(self):
        for body in (None, [], {}, {'fields': {'tts.provider': {'options': ['../private']}}}):
            calls = []
            def gateway(request):
                calls.append(request)
                return httpx.Response(200, json=body)
            result = await self.speech(gateway).metadata()
            self.assertFalse(result['hermes']['available'])
            self.assertEqual(result['hermes']['providers'], [])
            self.assertTrue(all(r.method == 'GET' for r in calls))
        self.assertFalse((await self.speech(token='').metadata())['hermes']['available'])

    async def test_catalog_comes_from_hermes_and_is_allowlisted_not_a_config_or_key_dump(self):
        result = await self.speech().metadata()
        status = result['hermes']
        self.assertTrue(status['available'])
        self.assertEqual(status['active_provider'], 'gemini')
        self.assertEqual([p['id'] for p in status['providers']], ['edge', 'gemini', 'my-plugin'])
        self.assertEqual(status['providers'][2]['status'], 'unknown')
        self.assertFalse(status['tested'])
        self.assertNotIn('fixture-hidden', json.dumps(result))
        self.assertNotIn('fixture-speech-only', json.dumps(result))
        self.assertEqual([r.method for r in self.requests], ['GET', 'GET'])


class SpeechDiscoveryApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_speech_access_fails_before_transcription_or_conversation_dispatch(self):
        from uuid import uuid4
        from test_protocol import wav_bytes
        from aipi_voice_terminal.config import RuntimeConfig
        calls = []
        class BoundSpeech(Speech):
            async def transcribe(self, path, settings):
                calls.append('stt')
                return 'fixture question'
        speech = BoundSpeech(RuntimeConfig())
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(admin_token='fixture-admin', hermes_key='fixture-run-key', speech=speech,
                agent_transport=httpx.MockTransport(lambda r: calls.append('agent') or httpx.Response(500)), data_dir=directory)
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:8787', headers={'Authorization': 'Bearer fixture-admin'}) as client:
                    device = (await client.post('/api/devices', json={'name': 'fixture'})).json()
                    rid = str(uuid4())
                    base = '/api/devices/' + device['id'] + '/turns/' + rid
                    response = await client.put(base, headers={'Content-Type': 'audio/wav', 'X-Settings-Revision': '1'}, content=wav_bytes())
                    self.assertEqual(response.status_code, 202)
                    for _ in range(100):
                        turn = (await client.get(base)).json()
                        if turn['status'] in ('failed', 'unknown', 'completed'):
                            break
                        await asyncio.sleep(.02)
                    self.assertEqual(calls, [], 'unconfigured TTS must fail before STT/agent work')
                    self.assertEqual(turn['status'], 'failed')
                    self.assertIn('Hermes speech', turn['error'])
            finally:
                app.state.store.db.close()

    async def test_discovery_requires_admin_and_reports_missing_connection_without_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(admin_token='fixture-admin', hermes_key='', elevenlabs_key='', data_dir=directory)
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:8787') as client:
                    response = await client.get('/api/speech', headers={'Authorization': 'Bearer fixture-admin'})
                    self.assertEqual(response.status_code, 200)
                    body = response.json()
                    self.assertFalse(body['hermes']['available'])
                    self.assertEqual(body['custom_providers'], ['edge', 'elevenlabs'])
                    self.assertNotIn('fixture-admin', response.text)
                    self.assertEqual((await client.get('/api/speech')).status_code, 401)
            finally:
                app.state.store.db.close()
