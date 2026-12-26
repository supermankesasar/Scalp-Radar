import unittest, tempfile, json, time
from pathlib import Path
from unittest.mock import patch, Mock
from research import unified_runner as runner

class OfficeBoot(unittest.TestCase):
    def test_current_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'signals.sqlite3'
            hb=db.with_name('r10-heartbeat.json')
            start=time.time()
            for age,done,expected in [(50,5,False),(0,2,False),(0,5,True)]:
                hb.write_text(json.dumps(dict(started=start-age,time=start,workers={
                    'local-cache-seed':dict(processed=done,total=5)})))
                self.assertEqual(runner.cache_ready(db,start),expected)
            hb.write_text('{')
            self.assertFalse(runner.cache_ready(db,start))
    def test_timeout_and_cancel(self):
        stop=Mock()
        stop.is_set.return_value=False
        with patch.object(runner,'listening',return_value=True),patch.object(runner,'log') as log,patch.object(runner,'cache_ready',return_value=False),patch.object(runner.time,'monotonic',side_effect=[0,1,1,182]):
            runner.reserve_startup(None,0,stop)
            self.assertIn('limit',log.call_args.args[0])
        with patch.object(runner,'listening',return_value=False):
            stop.wait.return_value=True
            runner.reserve_startup(None,0,stop)
            stop.wait.assert_called_once_with(.5)
