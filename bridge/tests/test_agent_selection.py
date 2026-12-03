import json
import tempfile
import unittest
from aipi_voice_terminal.app import Store, DEFAULTS


class AgentSessionTests(unittest.TestCase):
    def test_legacy_binding_is_pinned_when_runtime_default_later_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(directory)
            try:
                store.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?)',('device','fixture','hash',0,'legacy-session',json.dumps(DEFAULTS),1))
                self.assertTrue(hasattr(store,'bind_legacy'),'legacy profile binding is not durable')
                store.bind_legacy('default');store.db.close();store=Store(directory);store.bind_legacy('changed')
                row=store.one('SELECT * FROM devices WHERE id=?',('device',))
                self.assertEqual(store.agent_route(row,'changed'),('default','legacy-session'))
                self.assertNotEqual(store.switch_agent(row,'changed','changed'),'legacy-session')
            finally:store.db.close()

    def test_switching_agents_preserves_one_session_per_device_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(directory)
            try:
                store.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?)',('device','fixture','original-hash',0,'original-session',json.dumps(DEFAULTS),1))
                original=store.one('SELECT * FROM devices WHERE id=?',('device',))
                self.assertTrue(hasattr(store,'agent_route'),'per-profile session routing is missing')
                self.assertEqual(store.agent_route(original,'default'),('default','original-session'))
                alternate=store.switch_agent(original,'other','default')
                self.assertNotEqual(alternate,'original-session')
                self.assertEqual(store.agent_route(original,'default'),('other',alternate))
                self.assertEqual(store.switch_agent(original,'default','default'),'original-session')
                self.assertEqual(store.switch_agent(original,'other','default'),alternate)
                self.assertEqual(store.db.execute('SELECT count(*) FROM agent_sessions').fetchone()[0],2)
                saved=store.one('SELECT * FROM devices WHERE id=?',('device',))
                for key in ('token_hash','session','settings','revoked'):
                    self.assertEqual(saved[key],original[key])
                store.db.close();store=Store(directory)
                self.assertEqual(store.agent_route(original,'default'),('other',alternate))
                store.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?)',('second','fixture','second-hash',0,'second-session',json.dumps(DEFAULTS),1))
                second=store.one('SELECT * FROM devices WHERE id=?',('second',))
                self.assertNotEqual(store.switch_agent(second,'other','default'),alternate)
            finally:
                store.db.close()
