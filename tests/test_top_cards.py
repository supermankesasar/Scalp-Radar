"""Responsive active-signal UI contract, with no market access."""
import shutil
import subprocess
import unittest
from pathlib import Path


class TopCardsUI(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node optional for Python-only installs')
    def test_active_signal_cards(self):
        subprocess.run([shutil.which('node'), str(Path(__file__).with_name('top_cards_ui.mjs'))],
                       check=True, timeout=20)
