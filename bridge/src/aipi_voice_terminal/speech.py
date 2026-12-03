# SPDX-License-Identifier: Apache-2.0
"""Bounded speech adapters. Optional libraries are loaded only when selected.

HTTP tests inject MockTransport. Production endpoints are fixed, not device input.
No adapter launches Hermes or reads another application's environment/config files.
"""
import asyncio
import importlib
import json
from pathlib import Path

import httpx

MAX_AUDIO = 8 * 1024 * 1024
MAX_JSON = 1024 * 1024


class SpeechFailure(Exception):
    """Only project-owned, credential-free diagnostic messages cross this boundary."""


class Speech:
    def __init__(self, runtime, elevenlabs_key='', transport=None, local_timeout=120, hermes_speech_token='', hermes_transport=None, hermes_speech_session_file=None):
        self.runtime = runtime
        self.key = elevenlabs_key
        self.transport = transport
        self.local_timeout = local_timeout
        self.local_task = None
        self.model = None
        self.model_name = None
        from .hermes_speech import HermesSpeech
        self.hermes = HermesSpeech(runtime, hermes_speech_token, hermes_transport, hermes_speech_session_file)

    async def metadata(self):
        return {'hermes': await self.hermes.status(), 'custom_providers': ['edge', 'elevenlabs']}

    async def prepare(self, settings):
        if self.settings(settings)['provider'] == 'hermes':
            status = await self.hermes.status()
            active = next((p for p in status['providers'] if p['active']), None)
            if not status['available'] or (active and active['status'] in ('needs_keys', 'needs_auth', 'needs_setup')):
                raise SpeechFailure('Hermes speech is unavailable or needs setup. Check the selected profile and speech connection before sending another recording. No agent run was dispatched.')

    @staticmethod
    def settings(values):
        # Validate again at the adapter boundary, including persisted old defaults.
        from .app import Settings
        try:
            return Settings(**values).model_dump()
        except (ValueError, TypeError):
            raise SpeechFailure('Invalid saved speech settings; select supported providers/models') from None

    async def request(self, endpoint, *, limit, **kwargs):
        if not self.key:
            raise SpeechFailure('ELEVENLABS_API_KEY unavailable; no request sent')
        try:
            async with asyncio.timeout(120):
                async with httpx.AsyncClient(base_url='https://api.elevenlabs.io', headers={'xi-api-key':self.key}, timeout=60, follow_redirects=False, trust_env=False, transport=self.transport) as client:
                    async with client.stream('POST', endpoint, **kwargs) as response:
                        if response.status_code != 200:
                            raise SpeechFailure('ElevenLabs response unverified; no retry or provider fallback sent. Generation may have been charged.')
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > limit:
                                raise SpeechFailure('ElevenLabs output exceeded limit; no retry sent. Generation may have been charged.')
                        return bytes(content), response.headers.get('content-type','').split(';')[0]
        except SpeechFailure:
            raise
        except Exception:
            raise SpeechFailure('ElevenLabs transport/response unverified; no retry sent. Generation may have been charged.') from None

    async def transcribe(self, path, settings):
        settings = self.settings(settings)
        if settings['stt_provider'] == 'elevenlabs':
            try:
                with Path(path).open('rb') as source:
                    data, _ = await self.request('/v1/speech-to-text', limit=MAX_JSON,
                        files={'file':('audio.wav',source,'audio/wav')},
                        data={'model_id':settings['stt_model'], 'tag_audio_events':'false', 'diarize':'false'})
                body = json.loads(data)
                text = body.get('text') if isinstance(body, dict) else None
                if not isinstance(text, str) or not text.strip() or len(text) > 8000:
                    raise ValueError()
                return text
            except SpeechFailure:
                raise
            except Exception:
                raise SpeechFailure('ElevenLabs transcription unverified; no retry sent. Generation may have been charged.') from None
        if self.local_task is not None and not self.local_task.done():
            raise SpeechFailure('Local STT busy after timeout; wait or stop the bridge before more work')
        model_path = self.runtime.models/settings['stt_model']
        if not (model_path/'model.bin').is_file() or not (model_path/'config.json').is_file():
            raise SpeechFailure('Local model missing; run aipi-voice-terminal setup-model '+settings['stt_model']+' explicitly, or configure --model-dir')
        self.local_task = asyncio.create_task(asyncio.to_thread(self.local_transcribe, path, model_path, settings['stt_model']))
        # Consume late exceptions after timeout/cancellation; never launch another model while busy.
        self.local_task.add_done_callback(lambda task: task.exception() if not task.cancelled() else None)
        try:
            return await asyncio.wait_for(asyncio.shield(self.local_task), timeout=self.local_timeout)
        except TimeoutError:
            raise SpeechFailure('Local STT timed out; underlying computation may continue. No second local job will start while busy.') from None

    def local_transcribe(self, path, model_path, name):
        try:
            module = importlib.import_module('faster_whisper')
        except ImportError:
            raise SpeechFailure('Local STT dependency missing; install aipi-voice-terminal[local]') from None
        try:
            if self.model_name != name:
                self.model = None
                self.model_name = None
                self.model = module.WhisperModel(str(model_path), device='cpu', compute_type='int8', cpu_threads=2, num_workers=1, local_files_only=True)
                self.model_name = name
            segments, _ = self.model.transcribe(str(path), beam_size=1, vad_filter=True)
            parts = []; size = 0
            for segment in segments:
                size += len(segment.text)
                if size > 8000:
                    raise ValueError()
                parts.append(segment.text)
            text = ''.join(parts).strip()
            if not text:
                raise ValueError()
            return text
        except Exception:
            raise SpeechFailure('Local STT failed; check the configured installed model and [local] dependency with doctor') from None

    async def synthesize(self, text, path, settings):
        settings = self.settings(settings)
        path = Path(path)
        try:
            if not isinstance(text, str) or not text.strip() or len(text) > 12000:
                raise SpeechFailure('Reply is empty or exceeds speech limit')
            if settings['provider'] == 'hermes':
                await self.hermes.synthesize(text, path)
            elif settings['provider'] == 'elevenlabs':
                if settings['voice'] not in self.runtime.elevenlabs_voices:
                    raise SpeechFailure('ElevenLabs voice is not configured by the operator; no request sent')
                data, media = await self.request('/v1/text-to-speech/'+settings['voice'], limit=MAX_AUDIO,
                    params={'output_format':'mp3_44100_128'},
                    json={'text':text, 'model_id':settings['tts_model'], 'voice_settings':{'stability':0.5,'similarity_boost':0.75,'speed':settings['speed']}})
                if media != 'audio/mpeg' or not data:
                    raise SpeechFailure('ElevenLabs audio unverified; no retry sent. Generation may have been charged.')
                path.write_bytes(data)
            else:
                try:
                    module = importlib.import_module('edge_tts')
                except ImportError:
                    raise SpeechFailure('Edge dependency missing; install aipi-voice-terminal[edge]') from None
                rate = f"{round((settings['speed']-1)*100):+d}%"
                async with asyncio.timeout(120):
                    size = 0
                    with path.open('wb') as target:
                        async for chunk in module.Communicate(text, settings['voice'], rate=rate).stream():
                            if chunk['type'] != 'audio':
                                continue
                            size += len(chunk['data'])
                            if size > MAX_AUDIO:
                                raise SpeechFailure('Edge audio exceeded output limit')
                            target.write(chunk['data'])
                    if not size:
                        raise SpeechFailure('Edge produced no audio; no fallback sent')
            return path
        except BaseException as exc:
            path.unlink(missing_ok=True)
            if isinstance(exc, (SpeechFailure, asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                raise
            raise SpeechFailure('Speech synthesis failed; check selected provider/dependency with doctor. No retry or fallback sent.') from None
