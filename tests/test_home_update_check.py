import tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from research import home_update as h
class HomeUpdateCheck(unittest.TestCase):
    def test_only_approved_home(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);trial=root/"trial";(trial/"home-git/.git").mkdir(parents=True)
            h.write(trial/"site.json",{"site":"HOME"})
            h.write(trial/"home-release.json",{"sourceCommit":"a"*40,"upstreamCommit":"b"*40})
            with patch.object(h,"git",side_effect=[h.ORIGIN,"","c"*40]):
                v=h.check(root);self.assertEqual(v["status"],"awaiting_HOME_approval")
            h.write(trial/"home-approved-update.json",{"upstreamCommit":"c"*40,"candidateCommit":"d"*40})
            with patch.object(h,"git",side_effect=[h.ORIGIN,"","c"*40]):
                self.assertEqual(h.check(root)["status"],"approved_pending_idle")
            with patch.object(h,"git",side_effect=[h.ORIGIN,"","b"*40]):
                self.assertEqual(h.check(root)["status"],"up_to_date")
            self.assertEqual(h.INTERVAL,3600)
            self.assertEqual(h.read(trial/"home-release.json")["sourceCommit"],"a"*40)
