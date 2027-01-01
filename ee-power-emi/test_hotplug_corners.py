import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
VERIFY = ROOT.parent/"ee-sim-verify"


class CornerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"hotplug-corners.json").read_text())

    def run_case(self, code, raw=None):
        (self.tmp/"case.json").write_text(raw or json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/hotplug.py","case.json"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[-400:])
        if code != 2:
            return json.loads(p.stdout)
        self.assertNotIn("Traceback", p.stderr)

    def test_project_and_fixed_bom(self):
        p = subprocess.run([sys.executable, VERIFY/"scripts/project.py",
                            VERIFY/"assets/hotplug-corners.json","--out","review"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode,1,p.stderr or p.stdout)
        fast, slow = (x["data"] for x in json.loads((self.tmp/"review.json").read_text())["results"])
        self.assertIsNone(fast["selected"])
        self.assertEqual(fast["passing_count"],0)
        for candidate in fast["candidates"].values():
            self.assertEqual(candidate["cases"]["nominal"]["status"],"within")
            self.assertEqual(candidate["failed_cases"],["short"])
            self.assertIn("inrush_a",candidate["cases"]["short"]["failed"])
        self.assertEqual(slow["passing_count"],2)
        self.assertEqual(slow["selected"],"small")
        self.assertAlmostEqual(slow["selected_headroom_pct"],11.27,delta=.05)
        chosen = slow["candidates"]["small"]
        self.assertEqual(chosen["limiting"],"pin_v")
        self.assertAlmostEqual(chosen["cases"]["short"]["damper"]["uf"],24.2)
        self.assertAlmostEqual(chosen["cases"]["long"]["damper"]["ohm"],1.05)
        self.assertIn("small（1 Ω，22 µF）",(self.tmp/"review.md").read_text())

    def test_single_case_matches_direct_run(self):
        self.cfg["cases"] = {"nominal": self.cfg["cases"]["nominal"]}
        self.cfg["candidates"] = {"original": self.cfg["candidates"]["original"]}
        sweep = self.run_case(0)
        self.cfg = json.loads((ASSETS/"hotplug.json").read_text())
        direct = self.run_case(0)
        for key in self.cfg["limits"]:
            self.assertAlmostEqual(sweep["candidates"]["original"]["cases"]["nominal"][key],
                                   direct["damped"][key],delta=1e-7)
        self.assertEqual(sweep["selected"],"original")

    def test_tail_cannot_qualify(self):
        self.cfg["stop_us"] = 2
        row = self.run_case(3)
        self.assertEqual(row["pending_count"],3)
        self.assertTrue(row["incomplete"])
        self.assertIsNone(row["selected"])
        self.cfg["limits"]["inrush_a"] = 1
        row = self.run_case(1)
        self.assertTrue(row["incomplete"])
        self.assertEqual(row["pending_count"],0)

    def test_invalid_cases(self):
        self.run_case(2,'{"cases":{},"cases":{}}')
        for bad in ({"ohm":1}, {"uf":1,"ohm":False,"esr_ohm":1},None):
            self.cfg["cases"]["short"]["scale"] = bad
            self.run_case(2)
        self.cfg["cases"] = {}
        self.run_case(2)
