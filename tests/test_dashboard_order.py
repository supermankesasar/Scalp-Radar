"""Offline UI contract for signal-first dashboard ordering."""
import shutil
import subprocess
import unittest
from pathlib import Path


class DashboardOrderUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node optional for Python-only installs')
    def test_signal_flow(self):
        subprocess.run([shutil.which('node'), str(Path(__file__).with_name('dashboard_order_ui.mjs'))],
                       check=True, timeout=20)
