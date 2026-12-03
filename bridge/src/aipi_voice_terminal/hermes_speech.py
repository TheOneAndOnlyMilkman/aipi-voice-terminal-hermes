# SPDX-License-Identifier: Apache-2.0
"""Server-to-server speech relay; never obtains or forwards provider credentials."""
import asyncio
import base64
import json
import os
import re
import tempfile
from pathlib import Path

import httpx

from .speech import MAX_AUDIO, SpeechFailure

_NAME = re.compile(r'[A-Za-z0-9_.-]{1,80}')
_STATES = {'ready', 'needs_keys', 'needs_auth', 'needs_setup', 'unknown'}


class HermesSpeech:
    def __init__(self, runtime, token='', transport=None, session_file=None):
        if token and session_file:
            raise ValueError('Configure one Hermes speech credential source, not token and session together')
        self.runtime = runtime
        self.token = token
        self.transport = transport
        from .hermes_session import SpeechSession
        self.session = SpeechSession(session_file, runtime, transport) if session_file else None

    async def request(self, method, path, *, limit, payload=None):
        if not (self.token or self.session):
            raise SpeechFailure('Hermes speech connection is not configured. Ask the installer to configure HERMES_SPEECH_TOKEN.')
        try:
            token = await self.session.access_token() if self.session else self.token
            async with asyncio.timeout(120 if method == 'POST' else 15):
                async with httpx.AsyncClient(base_url=self.runtime.hermes_speech_origin,
                        headers={'Authorization': 'Bearer ' + token}, timeout=120 if method == 'POST' else 15,
                        trust_env=False, follow_redirects=False, transport=self.transport) as client:
                    async with client.stream(method, path, params={'profile': self.runtime.hermes_profile}, json=payload) as response:
                        if response.status_code != 200:
                            raise SpeechFailure('Hermes speech request refused or unsupported. Check speech access, profile and Hermes compatibility. No retry or fallback was sent; synthesis may have been charged.')
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > limit:
                                raise ValueError('bounded response exceeded')
                        body = json.loads(content)
                        if not isinstance(body, dict):
                            raise ValueError('object required')
                        return body
        except SpeechFailure:
            raise
        except Exception:
            raise SpeechFailure('Hermes speech response unavailable or unverified. No retry or fallback was sent; synthesis may have been charged.') from None

    async def status(self):
        result = {'available': False, 'profile': self.runtime.hermes_profile,
                  'active_provider': None, 'providers': [], 'tested': False,
                  'message': 'Hermes speech connection is not configured. Ask the installer to configure HERMES_SPEECH_TOKEN.'}
        if not (self.token or self.session):
            return result
        try:
            schema = await self.request('GET', '/api/config/schema', limit=2 * 1024 * 1024)
            matrix = await self.request('GET', '/api/tools/toolsets/tts/config', limit=2 * 1024 * 1024)
            options = schema['fields']['tts.provider']['options']
            rows = matrix['providers']
            if (not isinstance(options, list) or len(options) > 200 or not options
                    or not isinstance(rows, list) or len(rows) > 200 or matrix.get('name') != 'tts'):
                raise ValueError('invalid catalog')
            catalog = {}
            for name in options:
                if not isinstance(name, str) or not _NAME.fullmatch(name):
                    raise ValueError('invalid provider name')
                catalog[name] = {'id': name, 'status': 'unknown', 'active': False}
            active = None
            seen = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError('invalid provider row')
                name = row.get('tts_provider')
                if name is None:
                    continue  # Older Hermes rows cannot be safely mapped from display names.
                if not isinstance(name, str) or not _NAME.fullmatch(name):
                    raise ValueError('invalid provider')
                selected = row.get('is_active', False)
                if type(selected) is not bool:
                    raise ValueError('invalid selection')
                if selected:
                    if active is not None and active != name:
                        raise ValueError('ambiguous selection')
                    active = name
                state = row.get('status', 'unknown')
                state = state if isinstance(state, str) and state in _STATES else 'unknown'
                previous = catalog.get(name)
                if name in seen and previous is not None:
                    # Managed and BYOK routes may share a provider ID. Prefer the active
                    # route; contradictory equally active/inactive routes remain unknown.
                    if previous['active'] == selected and previous['status'] != state:
                        state = 'unknown'
                    elif previous['active'] and not selected:
                        state = previous['status']
                    selected = selected or previous['active']
                seen.add(name)
                catalog[name] = {'id': name, 'status': state, 'active': selected}
            result.update(available=True, active_provider=active, providers=list(catalog.values()),
                          message='Connected. Provider setup is reported by Hermes, not a completed speech test. Change the inherited voice in Hermes.')
        except (SpeechFailure, ValueError, TypeError, KeyError):
            result['message'] = 'Hermes speech discovery unavailable. Check the server-side speech credential, selected profile and compatible Hermes audio/settings routes.'
        return result

    async def synthesize(self, text, target):
        source = output = None
        try:
            body = await self.request('POST', '/api/audio/speak',
                    limit=4 * ((MAX_AUDIO + 2) // 3) + 4096, payload={'text': text})
            media = body.get('mime_type')
            provider = body.get('provider')
            url = body.get('data_url')
            if (body.get('ok') is not True or media not in ('audio/mpeg', 'audio/wav', 'audio/ogg', 'audio/flac', 'audio/x-flac')
                    or not isinstance(provider, str) or not _NAME.fullmatch(provider)
                    or not isinstance(url, str) or not url.startswith('data:' + media + ';base64,')):
                raise ValueError('invalid audio envelope')
            data = base64.b64decode(url.split(',', 1)[1], validate=True)
            if not data or len(data) > MAX_AUDIO:
                raise ValueError('audio size invalid')
            target = Path(target)
            # Hermes can return WAV/OGG/FLAC. Decode and encode rather than relabeling it MP3.
            with tempfile.NamedTemporaryFile(prefix='hermes-', dir=target.parent, delete=False) as handle:
                source = Path(handle.name)
                handle.write(data)
            with tempfile.NamedTemporaryFile(prefix='hermes-', suffix='.mp3', dir=target.parent, delete=False) as handle:
                output = Path(handle.name)
            env = {name: os.environ[name] for name in ('PATH', 'LANG', 'LC_ALL', 'TMPDIR', 'SYSTEMROOT') if name in os.environ}
            proc = await asyncio.create_subprocess_exec('ffmpeg', '-nostdin', '-v', 'error', '-xerror',
                    '-protocol_whitelist', 'file,pipe', '-i', str(source), '-map', '0:a:0', '-vn',
                    '-ac', '1', '-ar', '24000', '-c:a', 'libmp3lame', '-b:a', '64k',
                    '-fs', str(MAX_AUDIO + 1), '-y', str(output),
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, env=env)
            try:
                await asyncio.wait_for(proc.wait(), 30)
            except BaseException:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
                raise
            if proc.returncode or not 0 < output.stat().st_size <= MAX_AUDIO:
                raise ValueError('audio decoding/encoding failed')
            output.replace(target)
        except SpeechFailure:
            raise
        except Exception:
            raise SpeechFailure('Hermes speech audio unverified. No retry or fallback was sent; synthesis may have been charged.') from None
        finally:
            if source is not None:
                source.unlink(missing_ok=True)
            if output is not None:
                output.unlink(missing_ok=True)
