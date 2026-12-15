import csv
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).parent
BOARD = (HERE / "assets/pair.kicad_pcb").read_text()
CONFIG = json.loads((HERE / "assets/pair.json").read_text())


class KiCadTests(unittest.TestCase):
    def convert(self, board=BOARD, config=CONFIG, error=False):
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp, "example.kicad_pcb")
            pcb.write_text(board)
            model = Path(tmp, "timing.json")
            model.write_text(json.dumps(config))
            p = subprocess.run(["uv", "run", HERE / "scripts/kicad_routes.py", pcb, model],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 2 if error else 0, p.stderr)
            self.assertEqual(pcb.read_text(), board)
            if error:
                self.assertFalse(p.stdout)
                return p.stderr
            return p.stdout

    def test_end_to_end(self):
        data = self.convert()
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "routes.csv")
            file.write_text(data)
            p = subprocess.run([sys.executable, HERE / "scripts/delay.py", file,
                                "--limit-ps", "12"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 1, p.stderr)
            r = json.loads(p.stdout)
            self.assertEqual(r["paths"]["DP"]["total_ps"], 77.5)
            self.assertEqual(r["paths"]["DM"]["via_ps"], 5)
            self.assertAlmostEqual(r["skew_ps"], 6*(2*math.pi-5)+5)

    def test_tree(self):
        extra = '(segment (start 15 10) (end 15 13) (layer "F.Cu") (net 1))'
        board = BOARD.rstrip()[:-1] + extra + ")"
        self.assertIn("branched", self.convert(board, error=True))
        paths = {"side": {"net": "DP", "package_ps": 0,
                          "from": ["F.Cu", 10, 10], "to": ["F.Cu", 15, 13]}}
        data = self.convert(board, dict(CONFIG, paths=paths))
        rows = list(csv.DictReader(io.StringIO(data)))
        self.assertEqual(sum(float(r["length_mm"]) for r in rows), 8)
        self.assertEqual(sum(float(r["via_ps"]) for r in rows), 0)

    def test_major_arc_and_named_net(self):
        board = BOARD.replace("(mid 12 14) (end 14 16)", "(mid 12 14) (end 12 18)")
        board = board.replace("(at 14 16)", "(at 12 18)").replace("(start 14 16)", "(start 12 18)")
        board = board.replace("(net 2)", '(net "DM")')
        rows = csv.DictReader(io.StringIO(self.convert(board)))
        length = sum(float(r["length_mm"]) for r in rows if r["net"] == "DM")
        self.assertAlmostEqual(length, 3*math.pi+math.sqrt(53))

    def test_bad_topology(self):
        for extra in ['(segment (start 10 10) (end 15 10) (layer "F.Cu") (net 1))',
                      '(segment (start 40 40) (end 45 40) (layer "F.Cu") (net 1))']:
            self.convert(BOARD.rstrip()[:-1] + extra + ")", error=True)
        self.convert("", error=True)
        self.convert(config=dict(CONFIG, via_ps={}), error=True)
