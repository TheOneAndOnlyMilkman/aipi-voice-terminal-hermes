"""Configuration and CLI tests use temporary credential fixtures only."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aipi_voice_terminal import config
from aipi_voice_terminal import cli
import httpx


class ConfigTests(unittest.TestCase):
    def test_secrets_env_file_exclusive_and_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = Path(tmp)/'key'
            secret.write_text('fixture-master\n')
            credentials = config.Credentials.from_env({'HERMES_API_KEY_FILE':str(secret)})
            self.assertEqual(credentials.hermes_key, 'fixture-master')
            self.assertNotIn('fixture-master', repr(credentials))
            with self.assertRaisesRegex(ValueError, 'both'):
                config.Credentials.from_env({'HERMES_API_KEY':'x','HERMES_API_KEY_FILE':str(secret)})
            with self.assertRaises(ValueError) as caught:
                config.Credentials.from_env({'HERMES_API_KEY_FILE':str(Path(tmp)/'absent')})
            self.assertNotIn(str(tmp), str(caught.exception))

    def test_toml_cli_precedence_and_no_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'config.toml'
            source.write_text('[bridge]\nport=8788\nhermes_origin="http://127.0.0.1:9999"\n')
            settings = cli.configuration(cli.parser().parse_args(['--config',str(source),'--port','8789','doctor']))
            self.assertEqual(settings.port,8789)
            self.assertEqual(settings.hermes_origin,'http://127.0.0.1:9999')
            source.write_text('[bridge]\nhermes_key="fixture-secret"\n')
            with self.assertRaises(ValueError) as caught:
                cli.configuration(cli.parser().parse_args(['--config',str(source),'doctor']))
            self.assertNotIn('fixture-secret',str(caught.exception))

    def test_config_refuses_remote_urls_and_nonloopback_bind(self):
        for origin in ('http://example.org','http://user:key@127.0.0.1','http://@127.0.0.1','http://127.0.0.1/path','http://127.0.0.1:bad','http://127.0.0.1?x=y','http://127.0.0.1?','http://127.0.0.1#'):
            with self.subTest(origin=origin),self.assertRaises(ValueError):
                config.RuntimeConfig(hermes_origin=origin)
        with self.assertRaises(ValueError): config.RuntimeConfig(host='0.0.0.0')

    def test_doctor_without_credentials_does_not_create_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'absent'
            output = io.StringIO()
            with patch.dict('os.environ',{},clear=True), contextlib.redirect_stdout(output):
                code = cli.main(['--data-dir',str(root/'data'),'--cache-dir',str(root/'cache'),'doctor'])
            self.assertIn('ffmpeg',output.getvalue())
            self.assertIn('faster_whisper',output.getvalue())
            self.assertIn('not probed',output.getvalue())
            self.assertFalse(root.exists())
            self.assertIn(code,(0,1))

    def test_doctor_reports_missing_optional_dependencies_without_importing_them(self):
        with tempfile.TemporaryDirectory() as tmp, patch('aipi_voice_terminal.cli.importlib.util.find_spec',return_value=None), patch('aipi_voice_terminal.cli.shutil.which',return_value=None), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(['--data-dir',tmp+'/data','--cache-dir',tmp+'/cache','doctor']),1)
        self.assertIn('"faster_whisper": false',output.getvalue())

    def test_cli_passes_explicit_config_and_injected_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root/'admin'; key.write_text('fixture-admin')
            with patch.dict('os.environ',{'AIPI_ADMIN_TOKEN_FILE':str(key)},clear=True), patch.object(cli,'create_app') as create, patch.object(cli.uvicorn,'run') as run:
                self.assertEqual(cli.main(['--data-dir',str(root/'data'),'--cache-dir',str(root/'cache'),'serve']),0)
            self.assertEqual(create.call_args.kwargs['admin_token'],'fixture-admin')
            self.assertEqual(create.call_args.kwargs['runtime'].data_dir,root/'data')
            self.assertEqual(run.call_args.kwargs['workers'],1)
            self.assertFalse(run.call_args.kwargs['access_log'])


    def test_speech_connection_is_explicit_loopback_profile_scoped_and_credentials_exclusive(self):
        args = cli.parser().parse_args(['--hermes-speech-origin', 'http://127.0.0.1:9120', '--hermes-profile', 'voice-profile', 'doctor'])
        runtime = cli.configuration(args)
        self.assertEqual(runtime.hermes_speech_origin, 'http://127.0.0.1:9120')
        self.assertEqual(runtime.hermes_profile, 'voice-profile')
        self.assertEqual(runtime.hermes_origin, 'http://127.0.0.1:8642')
        for origin in ('https://example.org', 'http://user:pass@127.0.0.1', 'http://127.0.0.1/path'):
            with self.assertRaises(ValueError): config.RuntimeConfig(hermes_speech_origin=origin)
        for profile in ('../other', '', 'a' * 65, 'with space'):
            with self.assertRaises(ValueError): config.RuntimeConfig(hermes_profile=profile)
        with self.assertRaises(ValueError):
            config.Credentials.from_env({'HERMES_SPEECH_TOKEN': 'fixture-token', 'HERMES_SPEECH_SESSION_FILE': 'fixture-session.json'})
        credentials = config.Credentials.from_env({'HERMES_SPEECH_SESSION_FILE': 'fixture-session.json'})
        self.assertEqual(credentials.hermes_speech_session_file, 'fixture-session.json')
        self.assertNotIn('fixture-session', repr(credentials))


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_uses_only_authenticated_get_no_redirect(self):
        requests=[]
        def fixture(request):
            requests.append(request)
            return httpx.Response(200,json={'runs':[]})
        result = await cli.probe(config.RuntimeConfig(), 'fixture-key', httpx.MockTransport(fixture))
        self.assertTrue(result)
        self.assertEqual(len(requests),1)
        self.assertEqual(requests[0].method,'GET')
        self.assertEqual(requests[0].url.path,'/v1/runs')
        self.assertEqual(requests[0].headers['authorization'],'Bearer fixture-key')
        self.assertFalse(await cli.probe(config.RuntimeConfig(), 'fixture-key', httpx.MockTransport(lambda r:httpx.Response(302,headers={'Location':'https://example.org'}))))
