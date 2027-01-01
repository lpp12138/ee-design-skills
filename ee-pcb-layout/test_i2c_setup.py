import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


def wave(first=150, second=75, control=False):
    # 100 ns rail-to-rail ramps, SCL rising 30% at 1500, 4000 and 6500 ns.
    def voltage(t, transitions):
        level = 0
        for start in transitions:
            if t < start:
                break
            if t < start + 100:
                return level + (3.3 - 2*level)*(t-start)/100
            level = 3.3 - level
        return level

    data = [1500-first-70, 4000-second-70]
    if control:
        data.append(6900)
    rows = ["time_s,scl_v,sda_v"]
    for t in range(0, 7601, 25):
        scl = voltage(t, [1470, 2270, 3970, 4770, 6470, 7270])
        rows.append(f"{t}e-9,{scl:.6f},{voltage(t,data):.6f}")
    return "\n".join(rows)+"\n"


class SetupTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.cfg = json.loads((ASSETS / "i2c.json").read_text())

    def measure(self, text, code, gap=True):
        (self.tmp / "cfg.json").write_text(json.dumps(self.cfg))
        (self.tmp / "data.csv").write_text(text)
        args = ["cfg.json", "--scope", "data.csv", "--vdd", "3.3", "--data-setup"]
        if gap:
            args += ["--max-gap-ns", "25"]
        p = subprocess.run([sys.executable, ROOT / "scripts/i2c.py", *args], cwd=self.tmp,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        if code != 2:
            return json.loads(p.stdout)["data_setup"]

    def test_fixture(self):
        self.assertEqual(wave(), (ASSETS/"i2c-setup.csv").read_text())
        row = self.measure(wave(), 1)
        self.assertEqual((row["count"], row["stable_pulses"]), (2, 1))
        self.assertAlmostEqual(row["minimum_ns"], 75)
        self.assertAlmostEqual(row["worst"]["valid_s"]*1e9, 3925)
        self.assertAlmostEqual(row["worst"]["scl_start_s"]*1e9, 4000)
        self.assertEqual(row["worst"]["sda_edge"], "fall")
        self.assertAlmostEqual(row["worst"]["margin_ns"], -25)

    def test_interpolation_and_overlap(self):
        for ns in (100, 108, 99, -15, -65):
            row = self.measure(wave(ns, 160), 0 if ns >= 100 else 1)
            self.assertAlmostEqual(row["minimum_ns"], ns)
            self.assertEqual(row["worst"]["sda_edge"], "rise")

    def test_control_and_gap(self):
        row = self.measure(wave(125, 100, True), 0)
        self.assertEqual((row["control_candidates"], row["stable_pulses"]), (1, 0))
        self.assertEqual(row["count"], 2)
        for first, code in [(125, 3), (50, 1)]:
            text = "\n".join(r for r in wave(first,75).splitlines() if not r.startswith("3900e-9,"))
            row = self.measure(text, code)
            self.assertEqual(row["count"], 1)
            self.assertAlmostEqual(row["minimum_ns"], first)
            self.assertGreater(row["interruptions"], 0)

    def test_modes_and_required_limit(self):
        self.measure(wave(), 2, gap=False)
        self.cfg["mode"] = "standard"
        self.assertEqual(self.measure(wave(250,250), 0)["limit_ns"], 250)
        self.cfg["mode"] = "fast-plus"
        for key in ("sda", "scl"):
            self.cfg[key]["cb_pf"] = [40,50]
        self.assertEqual(self.measure(wave(50,50), 0)["limit_ns"], 50)

    def test_short_capture_and_ambiguous_high(self):
        rows = wave(120, 110).splitlines()
        truncated = "\n".join(rows[:170])
        self.assertEqual(self.measure(truncated, 3)["status"], "unconfirmed")
        for i in range(273, 284):
            t, v, _ = rows[i].split(",")
            data = min(1, (i-273)/3, (283-i)/3)*3.3
            rows[i] = f"{t},{v},{data}"
        self.assertGreater(self.measure("\n".join(rows), 3)["interruptions"], 0)
        self.assertAlmostEqual(self.measure(wave(120,110), 0)["stable_min_ns"],1660)

    def test_project(self):
        verify = ROOT.parent / "ee-sim-verify"
        p = subprocess.run([sys.executable, verify / "scripts/project.py",
                            verify / "assets/i2c-setup.json", "--out", "review"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr or p.stdout)
        self.assertIn("最短 75 ns，裕量 -25 ns", (self.tmp / "review.md").read_text())
