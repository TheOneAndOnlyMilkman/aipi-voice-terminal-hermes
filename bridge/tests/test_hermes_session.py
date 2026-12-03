"""Session refresh fixtures: no real sign-in or provider calls."""
import inspect
import asyncio
import json

import tempfile
import time
import unittest
from pathlib import Path

import httpx
from aipi_voice_terminal.config import RuntimeConfig
from aipi_voice_terminal.speech import Speech


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'session.json'
        self.initial = dict(origin='http://127.0.0.1:9119', profile='default', provider='basic',
                            access_token='fixture-old-access', refresh_token='fixture-refresh',
                            expires_at=0, refresh_pending=False)
        self.path.write_text(json.dumps(self.initial))
        self.path.chmod(0o600)
        self.calls = []

    async def test_expired_session_refreshes_once_and_persists_rotated_tokens_without_password(self):
        self.assertIn('hermes_speech_session_file', inspect.signature(Speech).parameters)
        def gateway(request):
            self.calls.append(request)
            if request.url.path == '/auth/native/refresh':
                self.assertEqual(request.method, 'POST')
                self.assertEqual(json.loads(request.content), {'provider': 'basic', 'refresh_token': 'fixture-refresh'})
                self.assertTrue(json.loads(self.path.read_text())['refresh_pending'])
                return httpx.Response(200, json=dict(access_token='fixture-new-access', refresh_token='fixture-rotated-refresh',
                    expires_at=int(time.time()) + 3600, provider='basic', token_type='Bearer'))
            self.assertEqual(request.headers['authorization'], 'Bearer fixture-new-access')
            if request.url.path == '/api/config/schema':
                return httpx.Response(200, json={'fields': {'tts.provider': {'options': ['edge']}}})
            return httpx.Response(200, json={'name': 'tts', 'providers': [{'tts_provider': 'edge', 'is_active': True, 'status': 'ready'}]})
        speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(gateway))
        result = await speech.metadata()
        self.assertTrue(result['hermes']['available'])
        self.assertEqual([r.url.path for r in self.calls].count('/auth/native/refresh'), 1)
        stored = json.loads(self.path.read_text())
        self.assertEqual(stored['refresh_token'], 'fixture-rotated-refresh')
        self.assertFalse(stored['refresh_pending'])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('fixture-new-access', json.dumps(result))
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ['session.json'])

    async def test_ambiguous_or_refused_refresh_is_not_repeated_even_after_reopening(self):
        for mode in ('timeout', 'redirect', 'unauthorized', 'malformed', 'wrong-provider', 'expired', 'oversize'):
            self.path.write_text(json.dumps(self.initial)); self.path.chmod(0o600)
            calls = []
            def gateway(request):
                calls.append(request)
                if mode == 'timeout': raise httpx.ReadTimeout('fixture-secret /private/path')
                if mode == 'redirect': return httpx.Response(302, headers={'Location': 'http://127.0.0.1:9'})
                if mode == 'unauthorized': return httpx.Response(401, json={'detail': 'fixture-secret'})
                if mode == 'malformed': return httpx.Response(200, json=[])
                if mode == 'oversize': return httpx.Response(200, content=b'x' * 65537)
                return httpx.Response(200, json=dict(access_token='fixture-new', refresh_token='fixture-new-refresh',
                    token_type='Bearer', provider='other' if mode == 'wrong-provider' else 'basic',
                    expires_at=int(time.time()) + 3600 if mode == 'wrong-provider' else 0))
            with self.subTest(mode=mode):
                for _ in range(2):
                    speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(gateway))
                    result = await speech.metadata()
                    self.assertFalse(result['hermes']['available'])
                    self.assertNotIn('fixture-secret', json.dumps(result))
                    self.assertNotIn('/private/path', json.dumps(result))
                self.assertEqual(len(calls), 1)
                self.assertTrue(json.loads(self.path.read_text())['refresh_pending'])

    async def test_private_mode_and_origin_profile_binding_are_required_before_any_request(self):
        for field, value in (('origin', 'http://127.0.0.1:9'), ('profile', 'another'), ('refresh_pending', True)):
            state = {**self.initial, field: value}
            self.path.write_text(json.dumps(state)); self.path.chmod(0o600)
            before = self.path.read_bytes()
            speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(lambda r: self.fail('no request allowed')))
            self.assertFalse((await speech.metadata())['hermes']['available'])
            self.assertEqual(self.path.read_bytes(), before)
        self.path.write_text(json.dumps(self.initial)); self.path.chmod(0o644)
        speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(lambda r: self.fail('no request allowed')))
        self.assertFalse((await speech.metadata())['hermes']['available'])
        with self.assertRaises(ValueError):
            Speech(RuntimeConfig(), hermes_speech_token='fixture', hermes_speech_session_file=self.path)

    async def test_unexpired_session_is_used_without_authentication_writes(self):
        self.initial['expires_at'] = int(time.time()) + 3600
        self.path.write_text(json.dumps(self.initial)); self.path.chmod(0o600)
        before = self.path.read_bytes()
        calls = []
        def gateway(request):
            calls.append(request)
            self.assertEqual(request.method, 'GET')
            self.assertEqual(request.headers['authorization'], 'Bearer fixture-old-access')
            if request.url.path == '/api/config/schema':
                return httpx.Response(200, json={'fields': {'tts.provider': {'options': ['edge']}}})
            return httpx.Response(200, json={'name': 'tts', 'providers': []})
        speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(gateway))
        self.assertTrue((await speech.metadata())['hermes']['available'])
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.path.read_bytes(), before)

    async def test_concurrent_discovery_uses_one_refresh_for_the_shared_client(self):
        calls = []
        async def gateway(request):
            calls.append(request.url.path)
            if request.url.path == '/auth/native/refresh':
                await asyncio.sleep(.01)
                return httpx.Response(200, json=dict(access_token='fixture-new', refresh_token='fixture-new-refresh',
                    token_type='Bearer', provider='basic', expires_at=int(time.time()) + 3600))
            if request.url.path == '/api/config/schema':
                return httpx.Response(200, json={'fields': {'tts.provider': {'options': ['edge']}}})
            return httpx.Response(200, json={'name': 'tts', 'providers': []})
        speech = Speech(RuntimeConfig(), hermes_speech_session_file=self.path, hermes_transport=httpx.MockTransport(gateway))
        results = await asyncio.gather(speech.metadata(), speech.metadata())
        self.assertTrue(all(r['hermes']['available'] for r in results))
        self.assertEqual(calls.count('/auth/native/refresh'), 1)
