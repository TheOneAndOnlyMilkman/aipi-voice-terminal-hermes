# SPDX-License-Identifier: Apache-2.0
"""Optional server-held Hermes login session with bounded, fail-closed refresh.

An interrupted refresh is not repeated: reconnect rather than reuse a possibly
rotated refresh token. This is a single-process, trusted-operator credential file.
"""
import asyncio
import json
import os
import stat
import tempfile
import time
from pathlib import Path

import httpx
from .speech import SpeechFailure

_FIELDS = {'origin', 'profile', 'provider', 'access_token', 'refresh_token', 'expires_at', 'refresh_pending'}


def _token(value):
    return isinstance(value, str) and 0 < len(value) <= 16384 and not any(c in value for c in '\r\n\0')


class SpeechSession:
    def __init__(self, filename, runtime, transport=None):
        self.path = Path(filename).expanduser().absolute()
        self.runtime = runtime
        self.transport = transport
        self.lock = asyncio.Lock()

    def load(self):
        metadata = self.path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077 or metadata.st_size > 65536:
            raise ValueError('private regular session file required')
        raw = self.path.read_bytes()
        state = json.loads(raw)
        if (not isinstance(state, dict) or set(state) != _FIELDS
                or state['origin'] != self.runtime.hermes_speech_origin or state['profile'] != self.runtime.hermes_profile
                or not _token(state['provider']) or not _token(state['access_token']) or not _token(state['refresh_token'])
                or type(state['expires_at']) is not int or state['expires_at'] < 0
                or type(state['refresh_pending']) is not bool):
            raise ValueError('invalid or mismatched speech session')
        return state, raw

    def publish(self, state, predecessor):
        # Do not overwrite a session the operator replaced while a refresh was in flight.
        if self.path.read_bytes() != predecessor:
            raise ValueError('speech session changed')
        raw = (json.dumps(state, sort_keys=True) + '\n').encode()
        fd, name = tempfile.mkstemp(prefix='.speech-session-', dir=self.path.parent)
        try:
            with os.fdopen(fd, 'wb') as target:
                target.write(raw)
                target.flush()
                os.fsync(target.fileno())
            os.replace(name, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(name).unlink(missing_ok=True)
        return raw

    async def access_token(self):
        async with self.lock:
            try:
                state, raw = self.load()
                if state['refresh_pending']:
                    raise ValueError('refresh outcome unresolved; reconnect')
                if state['expires_at'] > time.time() + 60:
                    return state['access_token']
                state['refresh_pending'] = True
                pending = self.publish(state, raw)
                # The marker is durable BEFORE a refresh that may rotate the credential.
                async with asyncio.timeout(15):
                    async with httpx.AsyncClient(base_url=self.runtime.hermes_speech_origin, timeout=15,
                            trust_env=False, follow_redirects=False, transport=self.transport) as client:
                        async with client.stream('POST', '/auth/native/refresh',
                                json={'provider': state['provider'], 'refresh_token': state['refresh_token']}) as response:
                            if response.status_code != 200:
                                raise ValueError('refresh refused')
                            content = bytearray()
                            async for chunk in response.aiter_bytes():
                                content.extend(chunk)
                                if len(content) > 65536:
                                    raise ValueError('refresh response too large')
                result = json.loads(content)
                if (not isinstance(result, dict) or result.get('token_type') != 'Bearer'
                        or result.get('provider') != state['provider']
                        or not _token(result.get('access_token')) or not _token(result.get('refresh_token'))
                        or type(result.get('expires_at')) is not int or result['expires_at'] <= time.time() + 60):
                    raise ValueError('refresh response unverified')
                state.update(access_token=result['access_token'], refresh_token=result['refresh_token'],
                             expires_at=result['expires_at'], refresh_pending=False)
                self.publish(state, pending)
                return state['access_token']
            except Exception:
                raise SpeechFailure('Hermes speech sign-in unavailable or refresh unverified. Reconnect securely; an interrupted refresh is not automatically repeated.') from None
