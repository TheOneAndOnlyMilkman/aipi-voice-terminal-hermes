"""Offline portability tests; no personal config or network is used."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from aipi_voice_terminal.app import create_app


class PortableTests(unittest.IsolatedAsyncioTestCase):
    async def test_normalizer_subprocess_never_inherits_master_keys(self):
        from aipi_voice_terminal.app import normalize
        from test_protocol import wav_bytes
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'normalized.wav'; target.write_bytes(wav_bytes())
            process=type('Process',(),{'wait':AsyncMock(return_value=0),'returncode':0})()
            with patch.dict('os.environ',{'HERMES_API_KEY':'fixture-master','ELEVENLABS_API_KEY':'fixture-provider','AIPI_ADMIN_TOKEN':'fixture-admin'}), patch('asyncio.create_subprocess_exec',AsyncMock(return_value=process)) as launch:
                await normalize(Path(tmp)/'input.wav',target)
            env=launch.call_args.kwargs.get('env')
            self.assertIsNotNone(env,'normalization must have an explicit allowlisted environment')
            for key in ('HERMES_API_KEY','ELEVENLABS_API_KEY','AIPI_ADMIN_TOKEN'):
                self.assertNotIn(key,env)

    def test_local_decoder_accepts_normalized_pcm_when_extra_installed(self):
        import importlib.util
        import io
        if importlib.util.find_spec('faster_whisper') is None:
            self.skipTest('local speech extra is optional; bridge CI installs it')
        from faster_whisper.audio import decode_audio
        from test_protocol import wav_bytes
        audio = decode_audio(io.BytesIO(wav_bytes()), sampling_rate=16000)
        self.assertEqual(len(audio), 1600)
        self.assertTrue((audio == 0).all())

    async def test_static_assets_work_outside_source_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path.cwd()
            try:
                os.chdir(tmp)
                app = create_app(admin_token='fixture', data_dir=Path(tmp)/'data', speech=object(), hermes_key='')
                self.addCleanup(app.state.store.db.close)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1') as client:
                    for asset in ('/', '/app.mjs', '/protocol.mjs', '/app.css', '/tokens.css'):
                        response = await client.get(asset)
                        self.assertEqual(response.status_code, 200)
                        self.assertTrue(response.content)
                    self.assertIn('<title>AIPI / Hermes</title>', (await client.get('/')).text)
            finally:
                os.chdir(previous)

    def test_project_metadata_declares_entrypoint_and_assets(self):
        import tomllib
        metadata = tomllib.loads((Path(__file__).parents[1]/'pyproject.toml').read_text())
        self.assertEqual(metadata['project']['scripts']['aipi-voice-terminal'], 'aipi_voice_terminal.cli:main')
        self.assertEqual(metadata['project']['requires-python'], '>=3.11')
        self.assertIn('static/*', metadata['tool']['setuptools']['package-data']['aipi_voice_terminal'])
        self.assertIn('local', metadata['project']['optional-dependencies'])
        self.assertIn('edge', metadata['project']['optional-dependencies'])
