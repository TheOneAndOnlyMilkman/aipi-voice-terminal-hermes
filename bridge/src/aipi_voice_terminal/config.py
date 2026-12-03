# SPDX-License-Identifier: Apache-2.0
"""Explicit non-secret configuration; never reads Hermes configuration or dotenv."""
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


def loopback_origin(value):
    try:
        if not isinstance(value,str) or not re.fullmatch(r'http://(?:127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?/?',value):
            raise ValueError()
        url = urlsplit(value)
        port = url.port
        valid = (url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1')
                 and url.username is None and url.password is None and url.path in ('', '/')
                 and not url.query and not url.fragment and (port is None or 1 <= port <= 65535))
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise ValueError('Hermes origin must be a loopback HTTP origin without credentials, path, query or fragment')
    return value.rstrip('/')


@dataclass(frozen=True)
class RuntimeConfig:
    data_dir: Path = field(default_factory=lambda: Path.home()/'.local/share/aipi-voice-terminal')
    cache_dir: Path = field(default_factory=lambda: Path.home()/'.cache/aipi-voice-terminal')
    model_dir: Path | None = None
    hermes_origin: str = 'http://127.0.0.1:8642'
    hermes_speech_origin: str = 'http://127.0.0.1:9119'
    hermes_profile: str = 'default'
    host: str = '127.0.0.1'
    port: int = 8787
    elevenlabs_voices: tuple[str, ...] = ()
    agents: dict = field(default_factory=dict)

    def __post_init__(self):
        for name in ('data_dir', 'cache_dir', 'model_dir'):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, Path(value).expanduser().absolute())
        object.__setattr__(self, 'hermes_origin', loopback_origin(self.hermes_origin))
        object.__setattr__(self, 'hermes_speech_origin', loopback_origin(self.hermes_speech_origin))
        if not isinstance(self.hermes_profile, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', self.hermes_profile):
            raise ValueError('Hermes profile must be a bounded profile name')
        if self.host not in ('127.0.0.1', '::1'):
            raise ValueError('Bridge must bind a loopback address')
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError('Port must be between 1 and 65535')
        if not isinstance(self.elevenlabs_voices, (tuple, list)) or any(not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', v) for v in self.elevenlabs_voices):
            raise ValueError('ElevenLabs voice IDs must be a list of provider IDs')
        object.__setattr__(self, 'elevenlabs_voices', tuple(self.elevenlabs_voices))
        if not isinstance(self.agents, dict) or len(self.agents)>20:
            raise ValueError('Configure at most 20 explicit agent connections')
        allowed={'api_key_file','speech_token_file','speech_session_file','hermes_origin','hermes_speech_origin'}
        for name, target in self.agents.items():
            if not isinstance(name,str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',name) or name==self.hermes_profile or not isinstance(target,dict) or set(target)-allowed:
                raise ValueError('Agent connections require unique canonical profile names and documented fields')
            for key,value in target.items():
                if not isinstance(value,str) or not value or len(value)>4096 or any(c in value for c in ('\r','\n','\0')):
                    raise ValueError('Agent connection values must be bounded strings')
                if key.endswith('origin'):loopback_origin(value)
            if target.get('speech_token_file') and target.get('speech_session_file'):
                raise ValueError('Choose one speech credential source per agent')

    @property
    def models(self):
        return self.model_dir or self.cache_dir/'models'


def load_toml(path):
    try:
        with Path(path).open('rb') as source:
            document = tomllib.load(source)
        if set(document) != {'bridge'} or not isinstance(document['bridge'], dict):
            raise ValueError()
        values = document['bridge']
        if set(values) - set(RuntimeConfig.__dataclass_fields__):
            raise ValueError()
        return values
    except (OSError, ValueError, TypeError):
        raise ValueError('Invalid project TOML; only documented non-secret [bridge] settings are accepted') from None


def secret(name, environ):
    value = environ.get(name, '')
    filename = environ.get(name+'_FILE', '')
    if value and filename:
        raise ValueError(name+' and '+name+'_FILE cannot both be set')
    if filename:
        try:
            with Path(filename).open('rb') as source:
                raw = source.read(16385)
            if len(raw) > 16384:
                raise ValueError()
            value = raw.decode('utf-8').strip()
        except (OSError, ValueError, UnicodeError):
            raise ValueError(name+'_FILE could not be loaded as a bounded UTF-8 credential') from None
    if len(value) > 16384 or any(c in value for c in ('\r', '\n', '\0')):
        raise ValueError(name+' must be a single bounded line')
    return value


@dataclass(frozen=True, repr=False)
class Credentials:
    admin_token: str = ''
    hermes_key: str = ''
    elevenlabs_key: str = ''
    hermes_speech_token: str = ''
    hermes_speech_session_file: str = ''

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        session_file = env.get('HERMES_SPEECH_SESSION_FILE', '')
        if not isinstance(session_file, str) or len(session_file) > 4096 or any(c in session_file for c in ('\r', '\n', '\0')):
            raise ValueError('HERMES_SPEECH_SESSION_FILE must name a bounded private file')
        values = [secret(name, env) for name in ('AIPI_ADMIN_TOKEN', 'HERMES_API_KEY', 'ELEVENLABS_API_KEY', 'HERMES_SPEECH_TOKEN')]
        if values[-1] and session_file:
            raise ValueError('Choose HERMES_SPEECH_TOKEN or HERMES_SPEECH_SESSION_FILE, not both')
        return cls(admin_token=values[0], hermes_key=values[1], elevenlabs_key=values[2],
                   hermes_speech_token=values[3], hermes_speech_session_file=session_file)
