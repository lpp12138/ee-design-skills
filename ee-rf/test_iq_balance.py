import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"


class BalanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.cfg = json.loads((ROOT/"assets/iq-balance.json").read_text())
        self.path = ROOT/"assets/iq-balance.csv"

    def check_fit(self, code):
        cfg = self.tmp/"config.json"
        cfg.write_text(json.dumps(self.cfg))
        p = subprocess.run(["uv","run",ROOT/"scripts/iq_balance.py",self.path,cfg],
                           capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        if code != 2:
            return json.loads(p.stdout)
        self.assertNotIn("Traceback",p.stderr)

    def test_noncoherent_fit(self):
        row = self.check_fit(1)
        self.assertAlmostEqual(row["q_over_i_db"],20*math.log10(1.04))
        self.assertAlmostEqual(row["phase_error_deg"],2.)
        self.assertAlmostEqual(row["dc_i_v"],.003)
        self.assertAlmostEqual(row["dc_q_v"],-.002)
        cross = 2*1.04*math.cos(math.radians(2))
        total = 1+1.04**2
        self.assertAlmostEqual(row["irr_db"],10*math.log10((total+cross)/(total-cross)))
        self.assertEqual(row["image_hz"],2399926875)

    def test_signed_tone_and_boundary(self):
        self.cfg["offset_hz"] *= -1
        self.path = self.tmp/"negative.csv"
        for ratio,code in [(.009,0),(.01,3),(.012,1),(0,0)]:
            with self.path.open("w") as stream:
                print("index,i_v,q_v",file=stream)
                for n in range(193):
                    t = 2*math.pi*self.cfg["offset_hz"]*n/1e6+.3
                    print(f"{n+500},{(1+ratio)*math.cos(t)},{(1-ratio)*math.sin(t)}",file=stream)
            row = self.check_fit(code)
            self.assertAlmostEqual(row["image_pct"],ratio*100)
            self.assertEqual(row["first_index"],500)
            if code == 3:
                self.assertIn("uncertainty",row["reasons"])
            if ratio == 0:
                self.assertIsNone(row["irr_db"])

    def test_bad_fit(self):
        for offset, reason in [(74125,"residual"),(-73125,"weak_desired"),
                               (499999,"insufficient_cycles"), (5,"insufficient_cycles")]:
            self.cfg["offset_hz"] = offset
            self.assertIn(reason,self.check_fit(3)["reasons"])
        for offset in [0,500000, True]:
            self.cfg["offset_hz"] = offset
            self.check_fit(2)

    def test_integer_rails(self):
        self.path = self.tmp/"data.sigmf-meta"
        self.path.write_text(json.dumps({"global":{"core:datatype":"ci16_le","core:version":"1.2.0",
                              "core:sample_rate":1e6},"captures":[{"core:sample_start":0,
                              "core:frequency":2400000000}]}))
        self.cfg["sigmf"] = dict(volts_per_unit=1e-5)
        for scale,code in [(10000,0),(32767,3)]:
            with self.path.with_suffix(".sigmf-data").open("wb") as stream:
                for n in range(257):
                    t = 2*math.pi*73125*n/1e6
                    stream.write(struct.pack("<hh",round(scale*math.cos(t)),round(scale*math.sin(t))))
            row = self.check_fit(code)
            self.assertEqual("rail_samples" in row["reasons"],code==3)

    def test_project(self):
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",VERIFY/"assets/iq-balance.json",
                            "--out","review"],cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,1,p.stderr or p.stdout)
        self.assertIn("镜像幅度比 2.5252% 至 2.7252%",(self.tmp/"review.md").read_text())
