import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT / "assets/vias.kicad_pcb").read_text()


class ViaTests(unittest.TestCase):
    def assess(self, board=BOARD, code=0, nets=("DP",), limit=1.5, drc=None):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "input.kicad_pcb")
            src.write_text(board)
            cmd = ["uv", "run", ROOT / "scripts/stitch.py", src, "--transition",
                   "F.Cu", "In1.Cu", "B.Cu", "In2.Cu", "--reference-net", "GND",
                   "--max-mm", str(limit)]
            if drc:
                report = Path(tmp, "drc.json")
                report.write_text(json.dumps(drc))
                cmd.extend(["--drc", report])
            for name in nets:
                cmd.extend(["--net", name])
            p = subprocess.run(cmd, text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            self.assertEqual(src.read_text(), board)
            return json.loads(p.stdout)

    def test_distance_and_arc(self):
        result = self.assess(code=1, nets=["DP", "DM"], limit=1.2)
        self.assertEqual(result["violations"], 1)
        dp, dm = result["transitions"]
        self.assertAlmostEqual(dp["best_qualified_mm"], 1.2)
        self.assertAlmostEqual(dm["nearest_same_net_mm"], math.sqrt(24.04))
        self.assertIsNone(dm["best_qualified_mm"])
        for area in dp["candidates"][0]["overlap_mm2"].values():
            self.assertAlmostEqual(area, math.pi*(.35**2-.15**2), delta=.0001)

    def test_wrong_span(self):
        text = BOARD.replace('(layers "F.Cu" "B.Cu") (net 3)', '(layers "F.Cu" "In1.Cu") (net 3)')
        row = self.assess(text, 1)["transitions"][0]
        self.assertEqual(row["candidates"][0]["result"], "wrong_span")

    def test_clearance_on_second_plane(self):
        start, rest = BOARD.split('(filled_polygon (layer "In2.Cu")')
        text = start+'(filled_polygon (layer "In2.Cu")'+rest.replace("10.6)", "12.5)")
        candidate = self.assess(text, 1)["transitions"][0]["candidates"][0]
        self.assertEqual(candidate["result"], "no_overlap")
        self.assertEqual(candidate["overlap_mm2"]["In2.Cu"], 0)

    def test_isolated_zone(self):
        report = dict(source="input.kicad_pcb", violations=[
            dict(type="isolated_copper", items=[dict(uuid="61ac76f6-8347-4536-8d4a-b19a5d9ea05c")])])
        uid = report["violations"][0]["items"][0]["uuid"]
        for board in (BOARD, BOARD.replace(f"(tstamp {uid})", f'(uuid "{uid}")')):
            result = self.assess(board, code=3, drc=report)
            self.assertEqual(result["missing_fills"], ["In1.Cu"])
            self.assertTrue(result["incomplete"])

    def test_missing_zone(self):
        text = BOARD.replace('(filled_polygon (layer "In2.Cu")', '(polygon (layer "In2.Cu")')
        self.assertEqual(self.assess(text, 3)["missing_fills"], ["In2.Cu"])

    def test_absent_and_distant(self):
        result = self.assess(code=1, nets=["DM", "not-routed"])
        self.assertEqual(result["no_matching_transition"], ["not-routed"])
        self.assertTrue(result["incomplete"])

    def test_no_reference_via(self):
        board = "\n".join(line for line in BOARD.splitlines() if "(via (at 15 11.2)" not in line)
        self.assertIsNone(self.assess(board, 1)["transitions"][0]["nearest_same_net_mm"])
