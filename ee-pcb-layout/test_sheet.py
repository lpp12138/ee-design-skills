import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/split.kicad_pcb").read_text()
NOTCH = "(xy 14 8) (xy 14 13) (xy 16 13)\n        (xy 16 8)"
PLAIN = BOARD.replace(NOTCH, "")


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/sheet.json").read_text())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def run_sheet(self, board=BOARD, code=1, drc=False):
        src = self.base/"input.kicad_pcb"
        src.write_text(board)
        (self.base/"input.json").write_text(json.dumps(self.cfg))
        cmd = ["uv", "run", ROOT/"scripts/sheet.py", src, "input.json", "--svg", "map.svg"]
        if drc:
            report = dict(source=src.name, violations=[dict(type="isolated_copper", items=[
                dict(uuid="c3a899bf-4c6f-46db-84da-e0bf6ef54a3c")])])
            (self.base/"drc.json").write_text(json.dumps(report))
            cmd += ["--drc", "drc.json"]
        run = subprocess.run(cmd, cwd=self.base, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertEqual(src.read_text(), board)
        if code == 2:
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        return json.loads(run.stdout)

    def test_uniform_sheet_analytic(self):
        self.cfg["source"] = [8, 8, 9, 18]
        self.cfg["loads"]["right"]["box"] = [21, 8, 22, 18]
        result = self.run_sheet(PLAIN, 0)
        for mesh in [result, result["coarse"]]:
            self.assertAlmostEqual(mesh["loads"]["right"]["drop_mv"], 2*0.588657*12/10)
            self.assertAlmostEqual(mesh["source_a"], 2)
            self.assertAlmostEqual(mesh["copper_mm2"], 140)

    def test_notch_and_grading(self):
        base = self.run_sheet(PLAIN, 0)
        result = self.run_sheet()
        self.assertGreater(result["loss_mw"], base["loss_mw"])
        self.assertEqual(result["cells"], 13000)
        self.assertAlmostEqual(result["domain_mm2"], 130)
        self.assertAlmostEqual(result["loads"]["right"]["drop_mv"], 1.938778, places=5)
        ElementTree.parse(self.base/"map.svg")
        self.cfg["tolerance_mv"] = .0001
        self.assertTrue(self.run_sheet(code=3)["incomplete"])
        self.cfg["tolerance_mv"] = .02
        self.cfg["loads"]["right"]["max_drop_mv"] = 1.94
        self.assertEqual(self.run_sheet(code=3)["sampled_status"], "unconfirmed")

    def test_subgrid_slit(self):
        narrow = BOARD.replace(NOTCH, "(xy 14.99 8) (xy 14.99 13) (xy 15.01 13) (xy 15.01 8)")
        base = self.run_sheet(PLAIN, 0)
        self.cfg["loads"]["right"]["max_drop_mv"] = 3
        self.cfg["tolerance_mv"] = .1
        result = self.run_sheet(narrow, 0)
        self.assertGreater(result["loss_mw"], base["loss_mw"]*1.2)

    def test_multi_load_conservation(self):
        self.cfg["loads"]["extra & test"] = dict(box=[14, 15, 16, 16], current_a=.25, max_drop_mv=5)
        result = self.run_sheet()
        self.assertAlmostEqual(result["source_a"], 2.25)
        self.assertAlmostEqual(result["loss_mw"], sum(row["current_a"]*row["drop_mv"]
                                                      for row in result["loads"].values()))
        ElementTree.parse(self.base/"map.svg")

    def test_absent_fill_island_and_contacts(self):
        self.run_sheet(BOARD.replace("filled_polygon", "polygon"), 3)
        self.run_sheet(code=3, drc=True)
        self.cfg["source"] = [14, 10, 16, 11]
        self.assertIn("void", self.run_sheet(code=3)["reason"])
        self.cfg["source"] = [20, 10, 21, 11]
        self.assertIn("overlap", self.run_sheet(code=2))
