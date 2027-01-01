import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class SpectrumTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.profile = json.loads((ASSETS/"spectrum.json").read_text())
        self.trace = (ASSETS/"spectrum.csv").read_text().splitlines()

    def screen(self, code):
        trace, config = self.folder/"raw.csv", self.folder/"settings.json"
        trace.write_text("\n".join(self.trace))
        config.write_text(json.dumps(self.profile))
        p = subprocess.run([sys.executable, ROOT/"scripts/spectrum.py", trace, config],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if code == 2:
            self.assertNotIn("Traceback", p.stderr)
            self.assertFalse(p.stdout)
            return
        return json.loads(p.stdout)

    def test_example(self):
        report = self.screen(1)
        self.assertAlmostEqual(report["main"]["power_dbm"], 10*math.log10(2))
        self.assertAlmostEqual(report["adjacent"]["lower"]["aclr_db"], 40)
        self.assertAlmostEqual(report["adjacent"]["upper"]["relative_dbc"], -30)
        self.assertEqual(report["worst_channel"], "upper")
        self.assertEqual(report["violations"], [{"metric": "aclr", "channel": "upper"}])
        self.assertAlmostEqual(report["occupied"]["width_hz"], 1982178)
        self.profile.update(min_aclr_db=30, max_obw_hz=1982178)
        self.assertEqual(self.screen(0)["sampled_status"], "within")
        self.profile.update(max_obw_hz=1982177)
        self.assertEqual(self.screen(1)["violations"], [{"metric": "obw"}])

    def test_fractional_bins_and_density_equivalence(self):
        self.profile = dict(span_hz=[1, 9], main_hz=[3, 7], adjacent_hz={"low":[1, 3], "high":[7, 9]},
                            max_bin_hz=6, occupied_percent=80)
        self.trace = ["lo_hz,hi_hz,psd_dbm_hz", "0,2,0", "2,8,0", "8,10,0"]
        report = self.screen(0)
        self.assertEqual(report["sampled_status"], "unrated")
        self.assertAlmostEqual(report["main"]["power_dbm"], 10*math.log10(4))
        self.assertAlmostEqual(report["occupied"]["power_dbm"], 10*math.log10(8))
        self.assertAlmostEqual(report["occupied"]["low_hz"], 1.8)
        self.assertAlmostEqual(report["occupied"]["high_hz"], 8.2)
        self.trace = ["lo_hz,hi_hz,power_dbm", *(f"{a},{b},{10*math.log10(b-a)}"
                       for a,b in [(0,2),(2,8),(8,10)])]
        other = self.screen(0)
        self.assertAlmostEqual(other["minimum_aclr_db"], report["minimum_aclr_db"])
        self.assertAlmostEqual(other["occupied"]["width_hz"], 6.4)

    def test_missing_and_coarse(self):
        del self.trace[2]
        r = self.screen(1)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["occupied"]["gaps_hz"], [[2397500000, 2398000000]])
        self.assertIsNone(r["occupied"]["width_hz"])
        self.assertIsNone(r["adjacent"]["lower"]["aclr_db"])
        self.assertAlmostEqual(r["minimum_aclr_db"], 30)
        self.profile["min_aclr_db"] = 25
        self.assertEqual(self.screen(3)["sampled_status"], "partial")
        self.profile["max_bin_hz"] = 499999
        r = self.screen(3)
        self.assertIsNone(r["minimum_aclr_db"])
        self.assertEqual(len(r["occupied"]["coarse_bins_hz"]), 11)

    def test_obw_only_and_asymmetric_bins(self):
        self.trace = ["lo_hz,hi_hz,power_dbm", "0,1,0", "1,3,10"]
        self.profile = dict(main_hz=[0, 3], span_hz=[0, 3], max_bin_hz=2,
                            occupied_percent=80, max_obw_hz=2)
        report = self.screen(0)
        self.assertEqual(report["sampled_status"], "within")
        self.assertAlmostEqual(report["occupied"]["low_hz"], 1.02)
        self.assertAlmostEqual(report["occupied"]["high_hz"], 2.78)
        self.assertIsNone(report["minimum_aclr_db"])
        self.profile["min_aclr_db"] = 10
        self.screen(2)

    def test_invalid_bins_and_config(self):
        for row in ("2402000000,2404000000,-50", "2403000000,2404000000,nan",
                    "2403000000,2403000000,-50"):
            self.trace.append(row)
            self.screen(2)
            self.trace.pop()
        self.trace[0] += ",power_dbm"
        self.screen(2)
        self.trace[0] = "lo_hz,hi_hz,psd_dbm_hz"
        self.profile["main_hz"][0] -= 10
        self.screen(2)

    def test_project(self):
        plan = json.loads((ROOT.parent/"ee-sim-verify/assets/spectrum-project.json").read_text())
        plan["checks"][0]["args"] = ["raw.csv", "settings.json"]
        (self.folder/"project.json").write_text(json.dumps(plan))
        del self.trace[1]
        self.screen(1)
        p = subprocess.run([sys.executable, ROOT.parent/"ee-sim-verify/scripts/project.py",
                            "project.json", "--out", "result"], cwd=self.folder, capture_output=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"outside": 1})
        text = (self.folder/"result.md").read_text()
        self.assertIn("覆盖不全", text)
        self.assertIn("频谱缺口 1 段", text)
