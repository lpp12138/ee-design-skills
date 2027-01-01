import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
VERIFY = ROOT.parent/"ee-sim-verify"


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.ref = ASSETS/"iq-balance.csv"
        self.ref_cfg = ASSETS/"iq-balance.json"
        self.capture = ASSETS/"iq-check.csv"
        self.cfg = ASSETS/"iq-check.json"
        self.output = self.tmp/"fixed.csv"

    def run_fit(self, code, condition="2"):
        cmd = ["uv","run",ROOT/"scripts/iq_balance.py",self.capture,self.cfg,"--calibration",
               self.ref,self.ref_cfg,"--max-condition",condition,"--corrected-csv",self.output]
        p = subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        if code != 2:
            return json.loads(p.stdout)
        self.assertNotIn("Traceback",p.stderr)

    def test_fixed_matrix_and_replay(self):
        result = self.run_fit(0)
        self.assertEqual(result["before"]["sampled_status"],"over")
        self.assertAlmostEqual(result["after"]["irr_db"],55.7844,places=3)
        self.assertAlmostEqual(result["after"]["dc_i_v"],.0002)
        m = result["correction"]["matrix"][1]
        self.assertAlmostEqual(m[0],-math.tan(math.radians(2)))
        self.assertAlmostEqual(m[1],1/(1.04*math.cos(math.radians(2))))
        p = subprocess.run(["uv","run",ROOT/"scripts/iq_balance.py", self.output, self.cfg],
                           text=True,capture_output=True,check=True)
        replay = json.loads(p.stdout)
        self.assertEqual(replay["first_index"],1000)
        self.assertAlmostEqual(replay["irr_db"],result["after"]["irr_db"])
        saved = self.output.read_bytes()
        self.run_fit(2)
        self.assertEqual(saved,self.output.read_bytes())

    def test_same_data_and_mismatched_rate(self):
        self.capture = self.ref
        self.run_fit(2)
        self.capture = self.tmp/"copy.csv"
        self.capture.write_bytes(self.ref.read_bytes())
        self.run_fit(2)
        self.capture = ASSETS/"iq-check.csv"
        cfg = json.loads(self.cfg.read_text())
        self.cfg = self.tmp/"case.json"
        self.cfg.write_text(json.dumps(dict(cfg,sample_rate_hz=2e6)))
        self.run_fit(2)
        self.assertFalse(self.output.exists())

    def test_unusable_calibration_or_failed_validation(self):
        self.assertIn("ill_conditioned_or_reversed",self.run_fit(3,"1.02")["reasons"])
        cfg = json.loads(self.cfg.read_text())
        self.cfg = self.tmp/"case.json"
        self.cfg.write_text(json.dumps(dict(cfg,min_irr_db=70,ratio_error_pct=.001)))
        self.assertEqual(self.run_fit(1)["after"]["sampled_status"],"over")
        self.cfg.write_text(json.dumps(dict(cfg,offset_hz=20)))
        self.assertIn("verification_insufficient_cycles",self.run_fit(3)["reasons"])
        self.assertFalse(self.output.exists())

    def test_sigmf_overlap_and_clipping(self):
        self.ref = self.capture = self.tmp/"tone.sigmf-meta"
        self.ref.write_text(json.dumps({"global":{"core:datatype":"ci16_le","core:version":"1.2.0",
                              "core:sample_rate":1e6},"captures":[{"core:sample_start":0,
                              "core:frequency":2400000000}]}))
        cfg = json.loads(self.ref_cfg.read_text())
        self.ref_cfg,self.cfg = self.tmp/"train.json",self.tmp/"verify.json"
        opts = dict(start=0,count=128,volts_per_unit=1e-5)
        self.ref_cfg.write_text(json.dumps(dict(cfg,sigmf=opts)))
        with self.ref.with_suffix(".sigmf-data").open("wb") as stream:
            for n in range(256):
                t = 2*math.pi*73125*n/1e6
                stream.write(struct.pack("<hh",32767 if n==0 else round(10000*math.cos(t)),
                                         round(10000*math.sin(t))))
        for start,code in [(127,2),(128,3)]:
            self.cfg.write_text(json.dumps(dict(cfg,sigmf=dict(opts,start=start))))
            row = self.run_fit(code)
        self.assertIn("calibration_rail_samples",row["reasons"])
        self.assertFalse(self.output.exists())

    def test_project(self):
        plan = json.loads((VERIFY/"assets/iq-check.json").read_text())
        args = plan["checks"][0]["args"]
        for i in (0,1,3,4):
            args[i] = str(VERIFY/"assets"/args[i])
        for limit,code in [("2",0),("1.01",3)]:
            args[-1] = limit
            (self.tmp/"plan.json").write_text(json.dumps(plan))
            p = subprocess.run([sys.executable,VERIFY/"scripts/project.py","plan.json","--out","review"],
                               cwd=self.tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
