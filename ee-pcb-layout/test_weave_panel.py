import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(
            installed_deg=0, candidate_deg=[90, 45],
            limit_ps=1, reserve_ps=.1,
            cases={"glass": dict(pitch_mm=[1, 1], amplitude_ps_mm=[0, .1], base_ps_mm=6, axis_deg=0)},
            pairs={"x": dict(positive_mm=[[0, 0], [20, 0]], negative_mm=[[0, .5], [20, .5]]),
                   "y": dict(positive_mm=[[0, 0], [0, 20]], negative_mm=[[.5, 0], [.5, 20]])})

    def solve(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "panel.json")
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/weave.py", path], cwd=tmp,
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:200])
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_common_angle(self):
        data = self.solve(1)
        self.assertEqual(data["feasible_deg"], [45])
        self.assertEqual(data["installed"]["failed_pairs"], ["x"])
        self.assertEqual(data["candidates"][1]["failed_pairs"], ["y"])
        self.assertEqual(data["recommendation_deg"], 45)
        self.cfg["installed_deg"] = 45
        self.assertEqual(self.solve(0)["sampled_status"], "within")

    def test_no_common_angle(self):
        self.cfg["candidate_deg"] = [90]
        data = self.solve(1)
        self.assertTrue(all(row["feasible"] for row in data["pairs"].values()))
        self.assertEqual(data["feasible"], 0)
        self.assertIsNone(data["recommendation_deg"])
        self.assertLess(data["best"]["margin_ps"], 0)

    def test_uncertain_and_failed(self):
        self.cfg.update(angle_tolerance_deg=2, angle_max_samples=3, candidate_deg=[0], installed_deg=45)
        unresolved = self.solve(3)
        self.assertTrue(unresolved["incomplete"])
        self.assertIsNone(unresolved["installed"]["margin_ps"])
        self.assertEqual(unresolved["unresolved_deg"], [45])
        self.assertIsNone(unresolved["recommendation_deg"])
        self.cfg["installed_deg"] = 0
        over = self.solve(1)
        self.assertEqual(over["installed"]["failed_pairs"], ["x"])
        self.assertEqual(over["installed"]["unresolved_pairs"], ["y"])
        self.assertTrue(over["incomplete"])

    def test_overrides_and_ties(self):
        self.cfg["cases"]["glass"]["amplitude_ps_mm"] = [0, 0]
        self.cfg["pairs"]["y"].update(limit_ps=.5, fixed_n_minus_p_ps=.2)
        data = self.solve(0)
        self.assertEqual(data["recommendation_deg"], 0)
        self.assertEqual(data["installed"]["limiting_pair"], "y")
        self.assertAlmostEqual(data["installed"]["margin_ps"], .2)

    def test_reject_per_pair_rotation_and_empty(self):
        self.cfg["pairs"]["x"]["candidate_deg"] = [30]
        self.solve(2)
        self.cfg["pairs"] = {}
        self.solve(2)

    def test_kicad_order_and_limiting_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = (ASSETS/"weave.kicad_pcb").read_text()
            lines = board.splitlines()
            index = [i for i, line in enumerate(lines) if line.strip().startswith("(segment ")]
            self.assertGreaterEqual(len(index), 8)
            reports = []
            for order in (index, index[::-1]):
                output = lines.copy()
                for i, k in zip(index, order):
                    output[i] = lines[k]
                path = Path(tmp, "board.kicad_pcb")
                path.write_text("\n".join(output))
                proc = subprocess.run(["uv", "run", ROOT/"scripts/kicad_weave.py",
                                       path, ASSETS/"weave-panel.json"], text=True, capture_output=True)
                self.assertEqual(proc.returncode, 1, proc.stderr)
                reports.append(json.loads(proc.stdout))
            self.assertEqual(*reports)
            data = reports[0]
            self.assertEqual(data["feasible_deg"], [10, 15, 20])
            self.assertEqual(data["recommendation_deg"], 15)
            self.assertEqual(data["pairs"]["data"]["best"]["angle_deg"], 30)
            self.assertEqual(data["candidates"][4]["failed_pairs"], ["aux"])
