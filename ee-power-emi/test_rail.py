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

    def test_duration_thresholds(self):
        result = self.rail("--start-s -1e-6 --below-v 3.28 --above-v 3.32 --max-below-s 1.5e-6 --max-above-s 1e-6",1)
        events = result["excursions"]
        low = events["below"]["longest"]
        self.assertEqual((low["start_s"],low["end_s"]),(-.75e-6,1e-6))
        self.assertEqual((low["peak_at_s"],low["excess_mv"]),(0,60))
        self.assertEqual(result["checks"]["below_s"]["margin"],-.25e-6)
        self.assertEqual(result["checks"]["above_s"]["margin"],0)
        self.assertFalse(result["incomplete"])

    def test_clipped_lower_bound(self):
        for limit,code in (("1e-6",3),("5e-7",1)):
            result = self.rail("--below-v 3.28 --max-below-s "+limit,code)
            self.assertTrue(result["incomplete"])
            self.assertIsNone(result["checks"]["below_s"]["margin"])
            self.assertTrue(result["excursions"]["below"]["longest"]["clipped_start"])
            self.assertEqual(result["checks"]["below_s"]["observed_over"],code==1)
        result = self.rail("--end-s 2e-6 --above-v 3.32",3)
        self.assertTrue(result["excursions"]["above"]["longest"]["clipped_end"])

    def test_gap_splits_event(self):
        result = self.irregular("--below-v 3.32 --max-below-s 2e-6 --max-gap-s 1e-6",3)
        low = result["excursions"]["below"]
        self.assertEqual([r["duration_s"] for r in low["events"]],[1e-6,0])
        self.assertEqual(low["clipped"],2)
        self.assertEqual(low["total_s"],1e-6)
        self.assertFalse(result["checks"]["below_s"]["observed_over"])

    def test_repeated_dips_and_zero_tolerance(self):
        result = self.rail("--start-s 3e-6 --below-v 3.3 --max-below-s 1e-6")
        low = result["excursions"]["below"]
        self.assertEqual(low["count"],2)
        self.assertAlmostEqual(low["total_s"]*1e6,1+1/3+1/2)
        self.assertEqual(low["longest_s"],1e-6)
        self.assertEqual(low["longest"]["peak_at_s"],6e-6)
        self.rail("--start-s 3e-6 --below-v 3.3 --max-below-s 0",1)
        result = self.rail("--below-v 3.22 --max-below-s 0")
        self.assertEqual(result["excursions"]["below"]["count"],0)
        self.assertIsNone(result["excursions"]["below"]["longest"])

    def test_event_options(self):
        for args in ("--max-below-s 1", "--max-above-s 1", "--below-v 3.3 --above-v 3.3",
                     "--below-v 3.29 --max-below-s -1", "--above-v inf"):
            self.rail(args,2)

    def test_duration_report(self):
        import tempfile
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/rail-events.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"report.md").read_text()
            self.assertIn("欠压门限 3.28 V",text)
            self.assertIn("单次上限 1.5e-06 s（超限）",text)
            self.assertIn("单次上限 1e-06 s（满足）",text)

    def hyst(self, extra, code=0):
        p = subprocess.run([sys.executable,ROOT/"scripts/rail.py",ROOT/"assets/rail-hysteresis.csv",
                            "--target-v","3.3",*extra.split()],text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_hysteresis_merges_chatter_both_polarities(self):
        r = self.hyst("--below-v 3.28 --below-release-v 3.3 --max-below-s 3e-6 "
                      "--above-v 3.32 --above-release-v 3.3 --max-above-s 3.5e-6",1)
        for key,peak in (("below",3.25),("above",3.35)):
            e = r["excursions"][key]
            self.assertEqual((e["count"],e["strict"]["count"]),(1,2))
            self.assertEqual(e["longest"]["peak_v"],peak)
            self.assertEqual(e["strict"]["longest_s"],1.35e-6)
            self.assertEqual(e["longest_s"],3.5e-6)
        self.assertEqual(r["checks"]["above_s"]["margin"],0)
        self.assertEqual(r["checks"]["below_s"]["margin"],-.5e-6)

    def test_release_interpolation_and_zero_hysteresis(self):
        r = self.hyst("--below-v 3.28 --below-release-v 3.295")
        self.assertEqual(r["excursions"]["below"]["longest"]["end_s"],3.9e-6)
        self.assertEqual(self.hyst("--above-v 3.32 --above-release-v 3.32"),
                         self.hyst("--above-v 3.32"))

    def test_unknown_state_at_start_of_capture(self):
        args = "--start-s 2e-6 --below-v 3.28 --below-release-v 3.30 "
        r = self.hyst(args+"--max-below-s 3e-6",3)
        e = r["excursions"]["below"]
        self.assertEqual(e["unknown_starts_s"],[2e-6])
        self.assertTrue(e["longest"]["clipped_start"])
        self.assertEqual(e["longest_s"],1.75e-6)
        self.assertIsNone(r["checks"]["below_s"]["margin"])
        self.hyst(args+"--max-below-s 1e-6",1)
        r = self.hyst("--start-s 2e-6 --below-v 3.24 --below-release-v 3.3 --max-below-s 2e-6",3)
        self.assertEqual(r["excursions"]["below"]["count"],0)
        self.assertTrue(r["incomplete"])

    def test_release_and_gap_reset(self):
        r = self.irregular("--above-v 3.309 --above-release-v 3.3 --max-gap-s 1e-6",3)
        hit = r["excursions"]["above"]["longest"]
        self.assertTrue(hit["clipped_end"])
        self.assertEqual(hit["end_s"],1e-6)
        r = self.hyst("--below-v 3.28 --below-release-v 3.30 --end-s 2e-6",3)
        self.assertEqual(r["excursions"]["below"]["longest_s"],1.5e-6)
        for args in ("--below-release-v 3.30","--above-release-v 3.3",
                     "--below-v 3.28 --below-release-v 3.27","--above-v 3.32 --above-release-v 3.33"):
            self.hyst(args,2)

    def test_hysteresis_report(self):
        import tempfile
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/rail-hysteresis.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"report.md").read_text()
            self.assertEqual(text.count("恢复门限 3.3 V，无迟滞时 2 段"),2)

    def test_reset_retrigger_and_filter(self):
        args = "--below-v 3.28 --reset-hold-s 1.5e-6 "
        r = self.hyst(args+"--sense-delay-s 1e-6 --max-reset-s 3e-6",1)
        self.assertEqual(r["checks"]["reset_s"]["margin"],-6e-7)
        pulse, = r["reset"]["pulses"]
        self.assertEqual(len(pulse["faults"]),2)
        self.assertEqual((pulse["start_s"],pulse["end_s"]),(1.5e-6,5.1e-6))
        r = self.hyst(args+"--sense-delay-s 1.35e-6 --max-reset-s 1.5e-6")
        self.assertEqual(len(r["reset"]["filtered"]),1)
        self.assertEqual(r["reset"]["longest_s"],1.5e-6)
        self.assertEqual(r["checks"]["reset_s"]["margin"],0)
        r = self.hyst(args+"--sense-delay-s 2e-6 --max-reset-s 0")
        self.assertEqual(r["reset"]["count"],0)
        self.assertEqual(len(r["reset"]["filtered"]),2)

    def test_reset_polarities_and_shared_timer(self):
        args = "--below-v 3.28 --above-v 3.32 --sense-delay-s 0 "
        r = self.hyst(args+"--reset-hold-s 0")
        self.assertEqual(r["reset"]["count"],4)
        r = self.hyst(args+"--reset-hold-s 1e-6",3)
        self.assertEqual(r["reset"]["count"],1)
        pulse = r["reset"]["pulses"][0]
        self.assertEqual([f["sources"][0]["direction"] for f in pulse["faults"]],
                         ["below","below","above","above"])
        self.assertTrue(pulse["clipped_end"])

    def test_reset_lower_bound(self):
        args = "--below-v 3.28 --sense-delay-s 1e-6 --reset-hold-s 1.5e-6 --end-s 4e-6 "
        for limit,code in (("3e-6",3),("2e-6",1)):
            r = self.hyst(args+"--max-reset-s "+limit,code)
            self.assertEqual(r["reset"]["reason"],"release_pending")
            self.assertEqual(r["reset"]["longest_s"],2.5e-6)
            self.assertIsNone(r["checks"]["reset_s"]["margin"])
        r = self.hyst("--below-v 3.28 --sense-delay-s 1e-6 --reset-hold-s 0 --end-s 1e-6",3)
        self.assertEqual(r["reset"]["reason"],"qualification_pending")
        self.assertEqual(r["reset"]["filtered"],[])

    def test_reset_rejects_unknown_start_or_gap(self):
        args = "--below-v 3.28 --below-release-v 3.30 --sense-delay-s 0 --reset-hold-s 0 "
        for option in ("--start-s 1e-6","--start-s 2e-6","--max-gap-s 0.5e-6"):
            r = self.hyst(args+option,3)
            self.assertEqual(r["reset"]["reason"],"gap_or_unknown_start")
            self.assertIsNone(r["reset"]["count"])
        for option in ("--sense-delay-s 1e-6","--sense-delay-s 0 --reset-hold-s 0",
                       "--max-reset-s 1","--below-v 3 --sense-delay-s -1 --reset-hold-s 0"):
            self.hyst(option,2)

    def test_reset_report(self):
        import tempfile
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/rail-reset.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"report.md").read_text()
            self.assertIn("复位 1 次，最长观测 3.6e-06 s",text)
            self.assertIn("复位上限 3e-06 s（超限）",text)

    def test_short_fault_during_hold_restarts_timer(self):
        r = self.hyst("--below-v 3.28 --above-v 3.32 --sense-delay-s 1.3e-6 --reset-hold-s 1e-6 --end-s 6e-6",3)
        self.assertEqual(len(r["reset"]["filtered"]),1)
        pulse, = r["reset"]["pulses"]
        self.assertEqual(len(pulse["faults"]),2)
        self.assertEqual(pulse["start_s"],3.55e-6)
        self.assertEqual(pulse["end_s"],6e-6)
        self.assertTrue(pulse["clipped_end"])
