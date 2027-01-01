import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class RailTests(unittest.TestCase):
    def rail(self, extra, code=0):
        cmd = [sys.executable, ROOT / "scripts/rail.py", ROOT / "assets/rail.csv",
               "--target-v", "3.3", "--start-s", "0"]
        p = subprocess.run(cmd+extra.split(), capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_reentry(self):
        r = self.rail("--band-mv 20 --hold-s 4e-6 --max-settle-s 3e-6")
        self.assertEqual(r["settling_s"], 3e-6)
        self.assertEqual(r["undershoot_mv"], 80)
        self.assertEqual(r["overshoot_mv"], 40)
        self.assertEqual(r["max_at_s"], 2e-6)
        self.assertEqual(r["checks"]["settling_s"]["margin"], 0)

    def test_ripple(self):
        r = self.rail("--start-s 4e-6 --max-pkpk-mv 10")
        self.assertEqual(r["mean_v"], 3.3)
        self.assertEqual(r["pkpk_mv"], 10)
        self.assertEqual(r["ac_rms_mv"], 5)
        self.assertEqual(self.rail("--max-pkpk-mv 100", 1)["sampled_status"], "over")

    def test_short_record(self):
        r = self.rail("--end-s 4e-6 --band-mv 20 --hold-s 2e-6 --max-settle-s 5e-6", 3)
        self.assertIsNone(r["settling_s"])
        self.assertEqual(r["sampled_status"], "unconfirmed")

    def test_outside_at_deadline(self):
        r = self.rail("--end-s 2e-6 --band-mv 20 --hold-s 2e-6 --max-settle-s 2e-6", 1)
        self.assertIsNone(r["settling_s"])
        self.assertTrue(r["checks"]["settling_s"]["outside_at_or_after_deadline"])

    def test_invalid(self):
        for args in ("--band-mv 2", "--hold-s 0", "--end-s 1", "--target-v nan",
                     "--time-col missing", "--max-pkpk-mv -1"):
            self.rail(args, 2)

    def irregular(self, args, code=0):
        cmd = [sys.executable, ROOT/"scripts/rail.py", ROOT/"assets/rail-irregular.csv",
               "--target-v", "3.3", *args.split()]
        p = subprocess.run(cmd,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_analytic_triangle(self):
        r = self.irregular("--max-gap-s 3e-6 --max-time-ac-rms-mv 3.5")
        self.assertEqual(r["time_mean_v"],3.306)
        self.assertEqual(r["mean_v"],3.3042)
        self.assertAlmostEqual(r["time_ac_rms_mv"],12**.5)
        self.assertAlmostEqual(r["checks"]["time_ac_rms_mv"]["margin"],3.5-12**.5)
        self.assertEqual(r["span_s"],4e-6)
        self.assertFalse(r["incomplete"])
        self.assertEqual(self.irregular("--max-time-ac-rms-mv 3.4",1)["sampled_status"],"over")

    def test_gap_blocks_integration_and_settling(self):
        r = self.irregular("--max-gap-s 1e-6 --max-time-ac-rms-mv 5 --band-mv 20 --hold-s 1e-6 --max-settle-s 2e-6",3)
        self.assertEqual(r["gaps"],[dict(start_s=1e-6,end_s=4e-6,duration_s=3e-6)])
        self.assertIsNone(r["time_ac_rms_mv"])
        self.assertIsNone(r["time_mean_v"])
        self.assertIsNone(r["checks"]["time_ac_rms_mv"]["margin"])
        self.assertIsNone(r["settling_s"])
        self.assertIsNone(r["observed_hold_s"])
        self.assertTrue(r["incomplete"])

    def test_gap_preserves_observed_failures(self):
        r = self.irregular("--max-gap-s 1e-6 --max-pkpk-mv 11",1)
        self.assertEqual(r["checks"]["pkpk_mv"]["margin"],-1)
        self.assertTrue(r["incomplete"])
        late = self.irregular("--max-gap-s 1e-6 --band-mv 8 --hold-s 1e-6 --max-settle-s 1e-6",1)
        self.assertTrue(late["checks"]["settling_s"]["outside_at_or_after_deadline"])

    def test_gap_at_unsampled_boundary(self):
        r = self.irregular("--end-s 3.5e-6 --max-gap-s 1e-6",3)
        self.assertEqual(r["gaps"][0]["duration_s"],2.5e-6)
        self.assertEqual(r["max_gap_s"],5e-7)
        for args in ("--max-gap-s 0","--max-time-ac-rms-mv -1","--time-col voltage_v"):
            self.irregular(args,2)

    def test_rail_report(self):
        import tempfile
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            project = verify/"assets/rail-ripple.json"
            cfg = json.loads(project.read_text())
            args = cfg["checks"][0]["args"]
            args[0] = str((project.parent/args[0]).resolve())
            for limit,code,expected in (("3e-6",0,"分段线性交流 RMS 3.464102 mV"),
                                        ("1e-6",3,"最长缺口 1e-06 至 4e-06 s")):
                args[args.index("--max-gap-s")+1] = limit
                Path(tmp,"cfg.json").write_text(json.dumps(cfg))
                p = subprocess.run([sys.executable,verify/"scripts/project.py","cfg.json","--out","test"],
                                   cwd=tmp,text=True,capture_output=True)
                self.assertEqual(p.returncode,code,p.stderr or p.stdout)
                self.assertIn(expected,Path(tmp,"test.md").read_text())
