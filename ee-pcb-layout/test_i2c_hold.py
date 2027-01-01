import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
VERIFY = ROOT.parent / "ee-sim-verify"


def capture(first=120, second=-25, stable=False, reverse=False, complete=False):
    def ramp(t, edges, initial):
        level = initial
        for start, width in edges:
            if t < start:
                break
            if t < start+width:
                return level + (1-2*level)*(t-start)/width
            level = 1-level
        return level

    # SCL reaches 30% at 710 and 3210 ns. SDA leaves its valid level
    # 30 ns after the start of either 100 ns rail-to-rail ramp.
    clocks = [(500, 300), (2300, 100), (3000, 300), (4800, 100)]
    data = [(680+first, 100), (3180+second, 100)]
    if stable:
        clocks.extend([(5500, 300), (7300, 100)])
    if complete:
        clocks.append((8000, 300))
        data.append((8400, 100))
    rows = ["time_s,scl_v,sda_v"]
    for t in range(0, 8601 if complete else 7501 if stable else 5001, 20):
        rows.append(f"{t}e-9,{3.3*ramp(t, clocks, 1):.6f},{3.3*ramp(t, data, int(reverse)):.6f}")
    return "\n".join(rows)+"\n"


class HoldTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def check_trace(self, trace, code, limit=0, gap=True, setup=False):
        (self.tmp / "data.csv").write_text(trace)
        args = [ASSETS/"i2c.json", "--scope", "data.csv", "--vdd", "3.3", "--clock",
                "--data-hold-ns", str(limit)]
        if gap:
            args += ["--max-gap-ns", "20"]
        if setup:
            args += ["--data-setup"]
        p = subprocess.run([sys.executable, ROOT/"scripts/i2c.py", *args], cwd=self.tmp,
                           text=True, capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        if code != 2:
            return json.loads(p.stdout)

    def test_overlap_on_either_direction(self):
        self.assertEqual((ASSETS/"i2c-hold.csv").read_text(), capture())
        for reverse in (True, False):
            for hold in (-105, -40, -25, -1, 0, 1, 63):
                result = self.check_trace(capture(second=hold, reverse=reverse), int(hold < 0))
                row = result["data_hold"]
                self.assertEqual(row["count"], 2)
                self.assertAlmostEqual(row["minimum_ns"], hold)
                self.assertEqual(row["worst"]["sda_edge"], "rise" if reverse else "fall")
                self.assertAlmostEqual(row["worst"]["scl_low_s"]*1e9, 3210)
                self.assertEqual(result["clock"]["period"]["status"], "within")

    def test_device_minimum_and_stable_interval(self):
        for limit in (50, 51):
            row = self.check_trace(capture(second=50, stable=True), int(limit > 50), limit)["data_hold"]
            self.assertEqual(row["stable_intervals"], 1)
            self.assertAlmostEqual(row["worst"]["margin_ns"], 50-limit)

    def test_joint_setup(self):
        partial = self.check_trace(capture(second=50, stable=True), 3, setup=True)
        self.assertEqual(partial["data_setup"]["interruptions"], 1)
        self.assertEqual(partial["data_hold"]["status"], "within")
        result = self.check_trace(capture(second=50, stable=True, complete=True), 0, setup=True)
        self.assertEqual(result["data_setup"]["status"], "within")
        self.assertEqual(result["data_hold"]["status"], "within")

    def test_same_sampling_interval(self):
        for hold in (0, 1, 5, 10, 20):
            result = self.check_trace(capture(second=hold, stable=True, complete=True), 0, setup=True)
            self.assertEqual(result["data_setup"]["count"], 2)
            self.assertAlmostEqual(result["data_hold"]["minimum_ns"], hold)

    def test_gap_and_truncation_preserve_evidence(self):
        for first, code in ((120,3), (-20,1)):
            rows = capture(first=first).splitlines()
            for text in ("\n".join(rows[:159]), "\n".join(r for r in rows if not r.startswith("3200e-9,"))):
                result = self.check_trace(text, code)
                self.assertTrue(result["incomplete"])
                row = result["data_hold"]
                self.assertEqual(row["count"], 1)
                self.assertAlmostEqual(row["minimum_ns"], first)

    def test_invalid_minimum(self):
        for limit in ("inf", "nan", -1):
            self.check_trace(capture(), 2, limit)
        self.check_trace(capture(), 2, gap=False)

    def test_project(self):
        p = subprocess.run([sys.executable, VERIFY/"scripts/project.py",
                            VERIFY/"assets/i2c-hold.json", "--out", "review"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr or p.stdout)
        self.assertIn("最短保持 -25 ns，裕量 -25 ns", (self.tmp/"review.md").read_text())
