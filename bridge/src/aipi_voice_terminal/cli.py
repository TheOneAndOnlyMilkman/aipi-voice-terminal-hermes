# SPDX-License-Identifier: Apache-2.0
"""Portable CLI. Doctor is read-only and offline unless --probe-hermes is explicit."""
import argparse
import asyncio
import importlib.util
import json
import os
import shutil
import sys

import httpx
import uvicorn
from .app import create_app
from .config import Credentials, RuntimeConfig, load_toml


def parser():
    result = argparse.ArgumentParser(prog='aipi-voice-terminal')
    result.add_argument('--config', help='Optional project TOML (non-secrets only)')
    for name in ('data-dir', 'cache-dir', 'model-dir', 'hermes-origin', 'hermes-speech-origin', 'hermes-profile', 'host'):
        result.add_argument('--'+name)
    result.add_argument('--port', type=int)
    result.add_argument('--elevenlabs-voice', action='append', dest='elevenlabs_voices')
    commands = result.add_subparsers(dest='command', required=True)
    commands.add_parser('serve', help='Run one loopback bridge process')
    doctor = commands.add_parser('doctor', help='Read-only dependency diagnostics')
    doctor.add_argument('--probe-hermes', action='store_true', help='Explicit authenticated GET /v1/runs (no run creation)')
    setup = commands.add_parser('setup-model', help='Explicitly download a local faster-whisper model')
    setup.add_argument('model', choices=('tiny', 'base', 'small', 'medium', 'large-v3'))
    return result


def configuration(args):
    values = load_toml(args.config) if args.config else {}
    for name in RuntimeConfig.__dataclass_fields__:
        value = getattr(args, name, None)
        if value is not None:
            values[name] = value
    try:
        return RuntimeConfig(**values)
    except (TypeError, OSError):
        raise ValueError('Invalid non-secret runtime configuration') from None


async def probe(runtime, key, transport=None):
    if not key:
        return False
    try:
        async with httpx.AsyncClient(base_url=runtime.hermes_origin, headers={'Authorization':'Bearer '+key}, timeout=10, trust_env=False, follow_redirects=False, transport=transport) as client:
            response = await client.get('/v1/runs')
            # Existence/authentication only; never claim model/turn readiness from this read.
            return response.status_code == 200 and isinstance(response.json(), (dict, list))
    except (httpx.HTTPError, ValueError):
        return False


def doctor(runtime):
    checks: dict[str, bool | str] = {'ffmpeg': shutil.which('ffmpeg') is not None}
    for name in ('faster_whisper', 'edge_tts'):
        checks[name] = importlib.util.find_spec(name) is not None
    checks['base_model_present'] = (runtime.models/'base'/'model.bin').is_file() and (runtime.models/'base'/'config.json').is_file()
    checks['hermes'] = 'not probed; use doctor --probe-hermes explicitly'
    print(json.dumps(checks, indent=2))
    return checks


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        runtime = configuration(args)
        if args.command == 'doctor':
            checks = doctor(runtime)
            if args.probe_hermes:
                from .config import secret
                available = asyncio.run(probe(runtime, secret('HERMES_API_KEY', os.environ)))
                print('Hermes authenticated Runs read: '+('available; generation not tested' if available else 'unavailable or unsupported'))
                return 0 if available else 1
            return 0 if all(value for key, value in checks.items() if key != 'hermes') else 1
        if args.command == 'setup-model':
            try:
                from faster_whisper.utils import download_model
                runtime.models.mkdir(parents=True, exist_ok=True, mode=0o700)
                download_model(args.model, output_dir=str(runtime.models/args.model))
            except Exception:
                print('Model setup failed; install the [local] extra and check explicit download connectivity.', file=sys.stderr)
                return 1
            print('Local model setup complete: '+args.model)
            return 0
        credentials = Credentials.from_env()
        os.umask(0o077)
        app = create_app(admin_token=credentials.admin_token, hermes_key=credentials.hermes_key, elevenlabs_key=credentials.elevenlabs_key,
                         hermes_speech_token=credentials.hermes_speech_token, hermes_speech_session_file=credentials.hermes_speech_session_file, runtime=runtime)
        uvicorn.run(app, host=runtime.host, port=runtime.port, workers=1, access_log=False)
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
