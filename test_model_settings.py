import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import whatif_server as server


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class SavedSettingsTest(unittest.TestCase):
    def test_encrypted_configuration_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.dpapi"
            values = dict(base="https://example.invalid/v1", model="test-model",
                          key="test-only-secret", auto_score=True)
            server.save_settings(path, values)
            self.assertNotIn(values["key"].encode(), path.read_bytes())
            subprocess.run([sys.executable, "-B", "-c", """
from pathlib import Path
import sys
import whatif_server as server
server.restore_settings(Path(sys.argv[1]))
assert server.config['base'] == 'https://example.invalid/v1'
assert server.config['model'] == 'test-model'
assert server.config['key'] == 'test-only-secret'
assert server.config['auto_score'] is True
""", str(path)], cwd=Path(__file__).parent, check=True)

    def test_unreadable_file_preserves_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.dpapi"
            path.write_bytes(b"invalid")
            before = server.config.copy()
            server.restore_settings(path)
            self.assertEqual(server.config, before)
