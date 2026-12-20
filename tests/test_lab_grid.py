import unittest
from research.lab_grid import outcome,robust,config,side,M
from research.shadow_replay import Bar

class LabGrid(unittest.TestCase):
    def test_same_bar_stop_and_inverse(self):
        p=[Bar(M-1,M,100,105,95,103,100,50)]
        e={"kind":"FIXED","tp":3,"sl":1}
        self.assertEqual(outcome(p,"LONG",e,None),(-1,5,-5))
        self.assertEqual(outcome(p,"SHORT",e,None),(-1,5,-5))
        self.assertIsNone(outcome(p,"LONG",{"kind":"ATR","tp":2,"sl":1},None))
    def test_nonoverlap_and_contributor_exclusion(self):
        rows=[("A",M,(4,5,-1),"RANGE"),("A",2*M,(4,5,-1),"RANGE"),
              ("B",M,(3,4,-1),"RANGE"),("C",M,(2,3,-1),"RANGE"),
              ("D",M,(-1,2,-2),"RANGE")]
        report=robust(rows,5,[.20])
        self.assertEqual(report["raw"]["n"],5)
        self.assertEqual(report["nonoverlap"]["n"],4)
        self.assertEqual(report["exTop3"]["n"],1)
        self.assertAlmostEqual(report["exTop3"]["costs"]["0.2"]["expectancy"],-1.2)
        self.assertIsNone(report["raw"]["probabilityCalibrated"])
        self.assertEqual(report["validation"],"SAMPLE_ONLY")
    def test_config_default(self):
        self.assertIn(480,config()["horizons"])
        self.assertIsNone(side("WATCH"))
