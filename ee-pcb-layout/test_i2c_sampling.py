import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
PROJECT = ROOT.parent / "ee-sim-verify"


class SamplingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.trace = self.tmp / "scope.csv"
        self.raw = (ASSETS / "i2c-gap.csv").read_text()
        self.trace.write_text(self.raw)
        self.args = [str(ASSETS / "i2c.json"), "--scope", str(self.trace), "--vdd", "3.3"]

    def measure(self, limit, code, clock=True):
        args = self.args + ["--max-gap-ns", str(limit)] + (["--clock"] if clock else [])
        p = subprocess.run([sys.executable, ROOT / "scripts/i2c.py", *args],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        if code == 2:
            self.assertNotIn("Traceback", p.stderr)
            return
        return json.loads(p.stdout)

    def test_plateau_breaks_clock_and_scope(self):
        report = self.measure(500, 3)
        audit = report["sampling"]
        self.assertEqual((audit["gaps"], audit["samples"]), (1, 23))
        self.assertEqual(audit["first_gap"], dict(start_s=2.3e-6, end_s=3.4e-6,
                                                  gap_ns=1100, end_line=16))
        clock = report["clock"]
        self.assertEqual(clock["high"]["count"], 2)
        self.assertEqual(clock["low"]["count"], 0)
        self.assertEqual(clock["period"]["count"], 0)
        self.assertIsNone(clock["max_hz"])
        self.assertTrue(report["incomplete"])
        self.assertEqual(self.measure(500, 3, False)["scope"]["sda"]["fall"]["status"],
                         "unconfirmed")

    def test_exact_limit_and_multiple_gaps(self):
        valid = self.measure(1100, 0)
        self.assertEqual(valid["clock"]["period"]["count"], 1)
        self.assertIsNone(valid["sampling"]["first_gap"])
        audit = self.measure(499.9, 3)["sampling"]
        self.assertEqual(audit["gaps"], 4)
        self.assertEqual(audit["first_gap"]["gap_ns"], 500)
        self.assertEqual(audit["worst"]["gap_ns"], 1100)

    def test_break_both_edges_and_rearm(self):
        self.trace.write_text("time_s,scl_v,sda_v\n0,0,3.3\n50e-9,1.65,1.65\n"
                              "700e-9,3.3,0\n750e-9,1.65,1.65\n800e-9,0,3.3")
        report = self.measure(50, 3)
        for line, interrupted, valid in [("scl", "rise", "fall"), ("sda", "fall", "rise")]:
            edge = report["scope"][line][interrupted]
            self.assertEqual(edge["count"], 0)
            self.assertEqual(edge["incomplete_count"], 1)
            self.assertEqual(report["scope"][line][valid]["count"], 1)

    def test_known_violation_survives_later_gap(self):
        raw = (ASSETS / "i2c-clock.csv").read_text()
        self.trace.write_text(raw)
        self.assertEqual(self.measure(50, 1)["sampling"]["gaps"], 0)
        self.trace.write_text("\n".join(r for r in raw.splitlines() if not r.startswith("6600e-9,")))
        report = self.measure(50, 1)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["clock"]["high"]["status"], "over")
        self.assertEqual(report["sampling"]["worst"]["gap_ns"], 100)

    def test_bad_configuration(self):
        for limit in (0, -5, "nan", "inf"):
            self.measure(limit, 2)
        self.args = self.args[:1]
        self.measure(50, 2, False)

    def test_project(self):
        plan = json.loads((PROJECT / "assets/revision-a.json").read_text())
        item = plan["checks"][0]
        item["args"] = self.args + ["--clock", "--max-gap-ns", "500"]
        (self.tmp / "plan.json").write_text(json.dumps(dict(title="sampling", checks=[item])))
        p = subprocess.run([sys.executable, PROJECT / "scripts/project.py", "plan.json",
                            "--out", "review"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stderr or p.stdout)
        self.assertIn("采样缺口 1 处，最大间隔 1100 ns", (self.tmp / "review.md").read_text())
