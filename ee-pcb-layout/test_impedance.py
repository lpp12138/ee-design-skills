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

    def joint(self):
        self.cfg = json.loads((ASSETS / "stack_joint.json").read_text())
        return self.cfg["layers"]["B.Cu"]

    def test_joint_geometry_and_recommendation(self):
        layer = self.joint()
        result = self.screen(1)["layers"]["B.Cu"]
        current = result["current"]
        self.assertEqual(current["corners"], 12)
        self.assertEqual(current["violations"], ["width_um"])
        self.assertEqual(current["finished"]["width_um"]["margin"], -5)
        self.assertEqual(result["best_width_um"], 200)
        self.assertEqual([o["width_um"] for o in result["options"] if o["feasible"]], [210])
        self.assertEqual(current["lowest"]["case"], "wide")
        self.assertEqual(current["highest"]["case"], "narrow")
        for point in ("lowest", "highest"):
            row = current[point]
            for k, delta in layer["joint_offsets"][row["case"]].items():
                self.assertEqual(row["geometry"][k], layer["nominal"][k] + delta)
        layer["nominal"]["width_um"] = 210
        self.assertEqual(self.screen()["layers"]["B.Cu"]["current"], result["recommended"])

    def test_joint_no_feasible_width(self):
        layer = self.joint()
        layer["minimum_finished_um"] = {"gap_um": 146}
        result = self.screen(1)["layers"]["B.Cu"]
        self.assertIsNone(result["recommended"])
        self.assertTrue(all("gap_um" in o["violations"] for o in result["options"]))
        layer["minimum_finished_um"]["gap_um"] = 145
        self.assertTrue(self.screen()["layers"]["B.Cu"]["current"]["feasible"])

    def test_joint_excludes_impossible_combinations(self):
        layer = self.joint()
        layer["variation"] = {}
        layer["minimum_finished_um"] = {}
        layer["joint_offsets"] = {"a": {"width_um": -10, "gap_um": -10},
                                  "b": {"width_um": 10, "gap_um": 10}}
        joint = self.screen()["layers"]["B.Cu"]["current"]
        del layer["joint_offsets"]
        layer["variation"] = {"width_um": 10, "gap_um": 10}
        independent = self.screen()["layers"]["B.Cu"]["current"]
        self.assertEqual(joint["corners"], 2)
        self.assertGreater(joint["lowest"]["z_ohm"], independent["lowest"]["z_ohm"])
        self.assertLess(joint["highest"]["z_ohm"], independent["highest"]["z_ohm"])

    def test_invalid_joint(self):
        for override in ({"variation": {"width_um": 1}}, {"joint_offsets": {}},
                         {"joint_offsets": {"a": {"width_um": 1}, "b": {"gap_um": 2}}},
                         {"joint_offsets": {"a": {"gap_um": -150}}},
                         {"joint_offsets": {"a": {"gap_um": True}}},
                         {"minimum_finished_um": {"gap": 120}}):
            with self.subTest(override=override):
                self.joint().update(override)
                self.screen(2)
        self.cfg["layers"] = json.loads((ASSETS / "stack.json").read_text())["layers"]
        self.cfg["layers"]["F.Cu"]["minimum_finished_um"] = {"gap_um": 80}
        self.screen(2)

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
