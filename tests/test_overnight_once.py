import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tools import overnight_once as once


class OneShot(unittest.TestCase):
    def test_shutdown_only_after_clean_drain(self):
        for code in (0, 1):
            with self.subTest(code=code), patch.object(once.sys, 'platform', 'win32'), \
                    patch.object(once, 'existing_database', return_value=Path('existing.sqlite3')), \
                    patch.object(once.socket, 'SO_EXCLUSIVEADDRUSE', 1, create=True), \
                    patch.object(once.socket, 'socket', MagicMock()), \
                    patch.dict(once.sys.modules, {'websockets': SimpleNamespace(__version__='15.0.1')}), \
                    patch.object(once.ctypes, 'windll', MagicMock(), create=True), \
                    patch.object(once.subprocess, 'CREATE_NEW_PROCESS_GROUP', 512, create=True), \
                    patch.object(once.subprocess, 'Popen') as popen, \
                    patch.object(once.subprocess, 'run') as shutdown:
                child = popen.return_value
                def wait(timeout=None):
                    if timeout is not None:
                        raise subprocess.TimeoutExpired('app.py', timeout)
                    request = Path(popen.call_args.kwargs['env']['SCANNER_SHUTDOWN_FILE'])
                    self.assertTrue(request.is_file())
                    shutdown.assert_not_called()
                    return code
                child.wait.side_effect = wait
                if code:
                    with self.assertRaises(RuntimeError):
                        once.run(6, True)
                    shutdown.assert_not_called()
                else:
                    self.assertEqual(once.run(6, True), 0)
                    shutdown.assert_called_once_with(['shutdown.exe', '/s', '/t', '0'], check=True)
                self.assertEqual(popen.call_args.kwargs['env']['SCANNER_LIVE_UPDATE'], '0')
