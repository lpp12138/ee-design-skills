import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT / "assets/split.kicad_pcb").read_text()


class CoverageTests(unittest.TestCase):
    def check(self, text=BOARD, names=("DP", "DM"), code=1, extra=0, drc=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "test.kicad_pcb")
            path.write_text(text)
            cmd = ["uv", "run", ROOT / "scripts/return_path.py", path, "--layer", "F.Cu",
                   "--reference-layer", "B.Cu", "--reference-net", "GND", "--extra-mm", str(extra)]
            if drc:
                report = Path(tmp, "drc.json")
                report.write_text(json.dumps(drc))
                cmd.extend(["--drc", report])
            for name in names:
                cmd += ["--net", name]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(path.read_text(), text)
            return json.loads(result.stdout)

    def test_island_prevents_coverage_claim(self):
        report = dict(source="test.kicad_pcb", violations=[
            dict(type="isolated_copper", items=[dict(uuid="c3a899bf-4c6f-46db-84da-e0bf6ef54a3c")])])
        result = self.check(names=["DM"], code=3, drc=report)
        self.assertEqual(result["nets"]["DM"]["status"], "unconfirmed")

    def test_split(self):
        nets = self.check()["nets"]
        self.assertEqual(nets["DM"]["status"], "within")
        self.assertEqual(nets["DP"]["gaps"][0]["start_mm"], [14, 10])
        self.assertEqual(nets["DP"]["gaps"][0]["end_mm"], [16, 10])
        self.assertAlmostEqual(nets["DP"]["uncovered_area_mm2"], .4)

    def test_coverage_not_just_center(self):
        report = self.check(names=["DM"], extra=1.95)
        self.assertEqual(report["nets"]["DM"]["uncovered_mm"], 0)
        self.assertGreater(report["nets"]["DM"]["uncovered_area_mm2"], 0)

    def test_missing_fills(self):
        report = self.check(BOARD.replace("(filled_polygon", "(polygon"), code=3)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["missing_zone_fills"], 1)
        report = self.check(names=["DP", "absent"])
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["sampled_status"], "over")

    def test_arc_directions(self):
        for mid, expected in [(5, 1), (15, 0)]:
            arc = f"(arc (start 10 10) (mid 15 {mid}) (end 20 10)"
            text = BOARD.replace("(segment (start 10 10) (end 20 10)", arc)
            row = self.check(text, names=["DP"], code=expected)["nets"]["DP"]
            self.assertAlmostEqual(row["length_mm"], math.pi*5, delta=.002)

    def test_bridged_hole(self):
        fill = """(filled_polygon (layer "B.Cu") (pts
          (xy 8 8) (xy 13 9) (xy 13 11) (xy 17 11) (xy 17 9) (xy 13 9)
          (xy 8 8) (xy 22 8) (xy 22 18) (xy 8 18)))))"""
        text = BOARD.split("(filled_polygon")[0] + fill
        nets = self.check(text)["nets"]
        self.assertEqual(nets["DP"]["uncovered_mm"], 4)
        self.assertEqual(nets["DM"]["uncovered_mm"], 0)
