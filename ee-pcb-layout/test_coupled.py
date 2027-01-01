import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/crosstalk.kicad_pcb").read_text()


class CoupledTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.cfg = json.loads((ROOT/"assets/coupled.json").read_text())

    def run_case(self, expected=1, board=BOARD, out=False):
        (self.path/"board.kicad_pcb").write_text(board)
        (self.path/"config.json").write_text(json.dumps(self.cfg))
        cmd = ["uv", "run", ROOT/"scripts/coupled.py", "board.kicad_pcb", "config.json"]
        proc = subprocess.run(cmd+(["--out", "sim"] if out else []), cwd=self.path, text=True, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if expected != 2:
            return json.loads(proc.stdout)

    def test_closed_form_first_step_and_artifacts(self):
        report = self.run_case(out=True)
        self.assertAlmostEqual(report["run"]["length_mm"], 13.2)
        self.assertAlmostEqual(report["next"]["peak_mv"], 500*(60/110-40/90), places=4)
        self.assertAlmostEqual(report["fext"]["peak_mv"], -27.15, delta=.25)
        self.assertLess(report["fext"]["margin_mv"], 0)
        folder = self.path/"sim"
        self.assertEqual(json.loads((folder/"report.json").read_text()), report)
        self.assertIn("Teven", (folder/"pair.cir").read_text())
        with (folder/"wave.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertAlmostEqual(float(rows[-1]["time_ps"]), 800)
        self.assertAlmostEqual(min(float(r["fext_mv"]) for r in rows), report["fext"]["peak_mv"])
        # Check delayed reflection trains independent of the controlled-source deck.
        def reflected(t, z, delay):
            gamma = (50-z)/(50+z)
            launch = .5*z/(50+z)
            def ramp(at):
                return min(1, max(0, (t-at)/60))
            near = launch*ramp(0)
            far = 0
            for i in range(6):
                far += launch*gamma**(2*i)*(1+gamma)*ramp((2*i+1)*delay)
                near += launch*gamma**(2*i+1)*(1+gamma)*ramp((2*i+2)*delay)
            return near, far
        errors = []
        for row in rows:
            t = float(row["time_ps"])
            even, odd = reflected(t, 60, 85.8), reflected(t, 40, 79.2)
            for i, key in enumerate(("next_mv", "fext_mv")):
                errors.append(abs(float(row[key])-1000*(even[i]-odd[i])))
        self.assertLess(max(errors), .3)
        self.run_case(2, out=True)

    def test_identical_modes_cancel(self):
        self.cfg.update(even_ohm=52, odd_ohm=52, even_ps_per_mm=6, source_ohm=25,
                        victim_near_ohm=90, victim_far_ohm=100)
        report = self.run_case(0)
        for name in ("next", "fext"):
            self.assertAlmostEqual(report[name]["peak_mv"], 0, places=6)

    def test_delay_only_matched_modes(self):
        self.cfg.update(even_ohm=50, odd_ohm=50)
        report = self.run_case()
        self.assertAlmostEqual(report["next"]["peak_mv"], 0, places=6)
        self.assertAlmostEqual(report["fext"]["peak_mv"], -250*6.6/60, places=5)
        self.cfg.update(even_ps_per_mm=6, odd_ps_per_mm=6.5)
        self.assertAlmostEqual(self.run_case()["fext"]["peak_mv"], 27.5, places=5)

    def test_reverse_drive_and_step_convergence(self):
        self.cfg.update(aggressor_near_mm=[26.6, 10], victim_near_mm=[26.6, 10.6], step_ps=.125)
        report = self.run_case()
        self.assertEqual(report["run"]["victim_far_mm"], [13.4, 10.6])
        self.assertAlmostEqual(report["fext"]["peak_mv"], -27.15, delta=.25)

    def test_model_must_match(self):
        for key, value in [("gap_mm", .41), ("width_mm", .15), ("layer", "B.Cu"),
                           ("victim_near_mm", [26.6, 10.6]), ("observe_ps", 70), ("step_ps", 0),
                           ("model_source", ""), ("even_ohm", "60\n.end")]:
            with self.subTest(key=key):
                old = self.cfg[key]
                self.cfg[key] = value
                self.run_case(2)
                self.cfg[key] = old
        self.run_case(2, BOARD.replace("(width 0.2)", "(width 0.25)", 1))
