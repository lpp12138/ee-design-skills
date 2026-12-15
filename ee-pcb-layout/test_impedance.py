import csv
import io
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class StackTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ASSETS / "stack.json").read_text())

    def screen(self, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "stack.json")
            file.write_text(json.dumps(self.cfg))
            p = subprocess.run(["uv", "run", ROOT / "scripts/impedance.py", file],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr)
            if code != 2:
                return json.loads(p.stdout)

    def test_corner_envelope(self):
        layers = self.screen()["layers"]
        for name, nominal, corners in [("F.Cu", 50.27, 16), ("B.Cu", 49.08, 16)]:
            layer = layers[name]
            result = layer["current"]
            self.assertEqual(result["corners"], corners)
            self.assertAlmostEqual(result["nominal"]["z_ohm"], nominal, delta=.1)
            self.assertGreater(result["lowest"]["z_ohm"], 45)
            self.assertLess(result["highest"]["z_ohm"], 55)
            self.assertTrue(3.33 < result["nominal"]["phase_ps_per_mm"] < math.sqrt(4.2)/.29979)
            self.assertEqual(layer["best_width_um"], 200)

    def test_current_vs_candidate(self):
        self.cfg["layers"]["F.Cu"]["nominal"]["width_um"] = 180
        r = self.screen(1)["layers"]["F.Cu"]
        self.assertLess(r["current"]["margin_ohm"], 0)
        self.assertEqual(r["best_width_um"], 200)

    def test_bad_geometry(self):
        self.cfg["layers"]["F.Cu"]["variation"]["height_um"] = 110
        self.screen(2)

    def test_board_width_and_group_delay(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self.screen()
            path = Path(tmp, "report.json")
            path.write_text(json.dumps(report))
            cmd = ["uv", "run", ROOT / "scripts/kicad_routes.py", ASSETS / "pair.kicad_pcb",
                   ASSETS / "pair.json", "--stack-report", path]
            csv_data = subprocess.check_output(cmd, text=True)
            rows = list(csv.DictReader(io.StringIO(csv_data)))
            self.assertEqual(len(rows), 6)
            for row in rows:
                nominal = report["layers"][row["layer"]]["current"]["nominal"]
                self.assertEqual(float(row["ps_per_mm"]), nominal["group_ps_per_mm"])
            board = Path(tmp, "neck.kicad_pcb")
            board.write_text((ASSETS / "pair.kicad_pcb").read_text().replace("(width 0.2)", "(width 0.14)", 1))
            cmd[3] = board
            p = subprocess.run(cmd, text=True, capture_output=True)
            self.assertEqual(p.returncode, 2)
            self.assertIn("140.0 um track", p.stderr)
            self.assertFalse(p.stdout)
