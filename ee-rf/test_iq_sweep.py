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


class SweepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.plan = json.loads((ASSETS/"iq-sweep.json").read_text())
        self.targets = self.plan["targets"]
        for item in [self.plan["calibration"], *self.targets]:
            for key in ("capture","config"):
                if key in item:
                    item[key] = str(ASSETS/item[key])

    def run_plan(self, code):
        plan = self.tmp/"plan.json"
        plan.write_text(json.dumps(self.plan))
        p = subprocess.run(["uv","run",ROOT/"scripts/iq_sweep.py",plan],
                           text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-750:])
        if code == 2:
            self.assertNotIn("Traceback",p.stderr)
        else:
            return json.loads(p.stdout)

    def test_mixed_results_and_order(self):
        self.targets.reverse()
        row = self.run_plan(1)
        self.assertEqual(row["failed_hz"],[2400321250])
        self.assertEqual(row["missing_hz"],[2400126250])
        self.assertEqual(row["frequency_hz"],[2399873750,2400321250])
        self.assertAlmostEqual(row["worst"]["irr_db"],32.94078,places=4)
        self.assertAlmostEqual(row["points"][0]["after"]["irr_db"],55.78443,places=4)
        self.assertTrue(row["incomplete"])

    def test_missing_only_and_passing(self):
        self.targets.pop()
        self.assertEqual(self.run_plan(3)["verified_count"],1)
        self.targets.pop()
        self.assertFalse(self.run_plan(0)["incomplete"])
        self.targets[0].pop("capture")
        self.assertIsNone(self.run_plan(3)["worst"])

    def test_condition_and_uncertainty(self):
        self.plan["max_condition"] = 1.01
        row = self.run_plan(3)
        self.assertIsNone(row["correction"])
        self.assertEqual(len(row["unconfirmed_hz"]),2)
        self.plan["max_condition"] = 2
        self.plan["verification"]["ratio_error_pct"] = 1
        row = self.run_plan(1)
        self.assertEqual(row["unconfirmed_hz"],[2399873750])
        self.assertEqual(row["frequency_hz"],[2400321250])

    def test_wrong_grid_and_reused_data(self):
        self.targets[1]["capture"] = self.targets[0]["capture"]
        self.run_plan(2)
        del self.targets[1]["capture"]
        for f in (0,-126250,500000,True):
            self.targets[1]["offset_hz"] = f
            self.run_plan(2)

    def test_sigmf_overlap_and_clipping(self):
        meta = self.tmp/"sweep.sigmf-meta"
        meta.write_text(json.dumps({"global":{"core:version":"1.2.0","core:datatype":"ci16_le",
                        "core:sample_rate":1000000},"captures":[{"core:sample_start":0,
                        "core:frequency":2400000000}]}))
        self.targets.pop()
        with meta.with_suffix(".sigmf-data").open("wb") as stream:
            for j,target in enumerate(self.targets):
                target.update(capture=meta.name,sigmf=dict(start=j*128,count=128,volts_per_unit=1e-5))
                for i in range(128):
                    t = 2*math.pi*target["offset_hz"]*i/1e6
                    stream.write(struct.pack("<hh",32767 if j and not i else round(10000*math.cos(t)),
                                             round(10400*math.sin(t+math.radians(2)))))
        row = self.run_plan(3)
        self.assertEqual(row["frequency_hz"],[2399873750])
        self.assertIn("verification_rail_samples",row["points"][1]["reasons"])
        self.targets[1]["sigmf"]["start"] = 127
        self.run_plan(2)

    def test_project(self):
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",VERIFY/"assets/iq-sweep.json",
                            "--out","review"],cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,1,p.stderr or p.stdout)
        row = json.loads((self.tmp/"review.json").read_text())["results"][0]
        self.assertTrue(row["incomplete"])
        self.assertEqual(row["coverage"]["missing_hz"],[2400126250])
        self.assertIn("已判定 2/3 个频点",(self.tmp/"review.md").read_text())
