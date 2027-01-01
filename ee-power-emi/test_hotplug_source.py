import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/hotplug.json").read_text())
        del self.cfg["rise_us"], self.cfg["source_v"]
        self.cfg["source_trace"] = dict(csv="src.csv",max_gap_ns=500,settled_us=1,settled_span_v=.01)
        self.text = "time_s,source_v\n0,0\n5e-7,6\n1e-6,12\n1.5e-6,12\n2e-6,12\n"

    def run_source(self, code, raw=None):
        (self.tmp/"src.csv").write_text(raw or self.text)
        (self.tmp/"case.json").write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/hotplug.py",self.tmp/"case.json"],
                           cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[:500])
        if code != 2:
            return json.loads(p.stdout)
        self.assertNotIn("Traceback",p.stderr)

    def test_linear_equivalence_and_provenance(self):
        v = self.run_source(0)
        altered = self.run_source(0,self.text.replace("5e-7,6","5e-7,5"))
        cfg = v["criteria"]
        self.assertNotIn("rise_us",cfg)
        self.assertNotEqual(cfg["source_trace"]["sha256"],altered["criteria"]["source_trace"]["sha256"])
        del self.cfg["source_trace"]
        self.cfg.update(source_v=12,rise_us=1)
        ref = self.run_source(0)
        for name in ("damped","baseline"):
            for metric in self.cfg["limits"]:
                self.assertAlmostEqual(v[name][metric],ref[name][metric],delta=.005)
            for result in (v[name],v[name]["coarse"]):
                self.assertEqual(result["verified_source_points"],5)

    def test_reject_invalid_captures(self):
        for old,new in [("0,0","0,1"), ("5e-7,6\n",""), ("5e-7,6","0,6"),
                        ("5e-7,6","5e-7,nan"), ("2e-6,12","2e-6,11"),
                        ("source_v","pin_v"), ("5e-7,6","5e-7,-1")]:
            self.run_source(2,self.text.replace(old,new))
        self.cfg["source_v"] = 12
        self.run_source(2)

    def test_plateau_boundary(self):
        self.cfg["source_trace"]["settled_us"] = 1.01
        self.run_source(2)
        self.cfg["source_trace"]["settled_us"] = .75
        self.cfg["stop_us"] = 2
        self.run_source(2)

    def test_project(self):
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",VERIFY/"assets/hotplug-source.json",
                            "--out","review"],cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,1,p.stderr or p.stdout)
        shaped, ramp = (r["data"] for r in json.loads((self.tmp/"review.json").read_text())["results"])
        self.assertEqual((shaped["passing_count"],ramp["passing_count"]),(0,2))
        short = shaped["candidates"]["small"]["cases"]["short"]
        self.assertEqual(short["verified_source_points"],57)
        self.assertAlmostEqual(short["inrush_a"],30.49,delta=.02)
        self.assertEqual(short["failed"],["inrush_a"])
        self.assertIn("57 点，最大间隔 250 ns",(self.tmp/"review.md").read_text())
