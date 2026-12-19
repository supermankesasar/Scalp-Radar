"""Offline inspector contract; never requests market or production data."""
import shutil
import subprocess
import unittest
from pathlib import Path


class WorkspaceUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node optional for Python-only installs')
    def test_event_identity_and_refresh(self):
        subprocess.run([shutil.which('node'), str(Path(__file__).with_name('workspace_ui.mjs'))],
                       check=True, timeout=20)
