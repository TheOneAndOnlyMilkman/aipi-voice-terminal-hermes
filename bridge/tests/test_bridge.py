import unittest
import importlib.util

class BootstrapTests(unittest.TestCase):
    def test_admin_token_required(self):
        self.assertIsNotNone(importlib.util.find_spec('aipi_voice_terminal'), 'bridge implementation is missing')
        from aipi_voice_terminal.app import create_app
        with self.assertRaisesRegex(ValueError, 'AIPI_ADMIN_TOKEN'):
            create_app(admin_token='')
