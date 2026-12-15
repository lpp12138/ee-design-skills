import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT / "assets/supply.kicad_pcb").read_text()


class DropTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "assets/supply.json").read_text())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def solve(self, board=BOARD, code=1):
        source = self.base / "power.kicad_pcb"
        source.write_text(board)
        (self.base / "config.json").write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv", "run", ROOT / "scripts/irdrop.py", source, "config.json",
                               "--spice", "verify.cir"], cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertEqual(source.read_text(), board)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr
        return json.loads(proc.stdout)

    def test_shared_feed_and_ngspice(self):
        r = self.solve()
        self.assertEqual(r["worst_load"], "TP3")
        self.assertAlmostEqual(r["edges"][0]["current_a"], 1.4)
        self.assertEqual(len(r["edges"]), 6)
        self.assertAlmostEqual(r["total_loss_mw"], sum(load["drop_mv"] * load["current_a"]
                                                      for load in r["loads"].values()))
        sheet = 17.241/35*1.195
        common = 1.4*5*sheet
        self.assertAlmostEqual(r["loads"]["TP3"]["drop_mv"], common+0.6*(20+8)*sheet)
        self.assertAlmostEqual(r["loads"]["TP2"]["drop_mv"], common+0.8*(15*sheet+1.2*1.195))
        text = subprocess.check_output(["ngspice", "-n", "-b", "verify.cir"], cwd=self.base, text=True)
        nodes = dict(re.findall(r"v\(n(\d+)\)\s*=\s*(\S+)", text))
        for load in r["loads"].values():
            self.assertAlmostEqual(float(nodes[str(load["node"])]), load["voltage_v"], places=7)

    def test_copper_temperature_and_width(self):
        hot = self.solve()
        self.cfg["copper_c"] = 20
        cold = self.solve(code=0)
        self.assertAlmostEqual(hot["total_loss_mw"]/cold["total_loss_mw"], 1.195)
        self.cfg["copper_c"] = 70
        wider = self.solve(BOARD.replace("(width 0.2)", "(width 0.5)"), code=0)
        self.assertLess(wider["loads"]["TP3"]["drop_mv"], 12)
        self.assertAlmostEqual(wider["loads"]["TP2"]["drop_mv"], hot["loads"]["TP2"]["drop_mv"])

    def test_parallel_arc_current(self):
        # A semicircle in parallel with the straight feed has pi/2 times its resistance.
        arc = '(arc (start 10 10) (mid 12.5 7.5) (end 15 10) (width 1) (layer "F.Cu") (net 1))'
        model = BOARD.rstrip()[:-1]+arc+")"
        r = self.solve(model)
        row, = [e for e in r["edges"] if e["kind"] == "arc"]
        self.assertAlmostEqual(row["length_mm"], math.pi*2.5)
        self.assertAlmostEqual(row["current_a"], 1.4/(1+math.pi/2))

    def test_zone_and_missing_endpoint(self):
        zone = '(zone (net 1) (net_name "VCC") (layer "F.Cu"))'
        self.assertIn("zone", self.solve(BOARD.rstrip()[:-1]+zone+")", 3)["reason"])
        self.cfg["loads"]["TP3"]["at"][1] += 1
        self.assertTrue(self.solve(code=3)["incomplete"])
        self.assertFalse((self.base / "verify.cir").exists())

    def test_disconnected_and_duplicate(self):
        for s in ("(start 10 10) (end 15 10)", "(start 50 10) (end 55 10)"):
            track = f'(segment {s} (width 1) (layer "F.Cu") (net 1))'
            self.assertTrue(self.solve(BOARD.rstrip()[:-1]+track+")", 3)["incomplete"])

    def test_bad_model(self):
        self.cfg["copper_um"]["F.Cu"] = 0
        self.assertIn("positive", self.solve(code=2))

    def thermal(self):
        self.cfg = json.loads((ROOT / "assets/thermal.json").read_text())
        return self.cfg["thermal"]

    def test_common_temperature_closed_form(self):
        self.cfg["copper_c"] = 20
        p20 = self.solve(code=0)["total_loss_mw"]/1000
        model = self.thermal()
        model["local_k_w"] = {"segment": 0, "via": 0}
        model["board_k_w"] = 500
        result = self.solve()
        # Uniform temperature scales every resistance equally, preserving currents.
        power = p20*1.078/(1-.0039*500*p20)
        self.assertAlmostEqual(result["thermal"]["peak_c"], 40+500*power, places=5)
        self.assertAlmostEqual(result["total_loss_mw"], power*1000, places=5)

    def test_hot_deck_and_budget(self):
        self.thermal()
        result = self.solve()
        self.assertLess(result["thermal"]["residual_c"], 1e-6)
        load = result["loads"]["TP3"]
        self.assertLess(load["cold_drop_mv"], load["max_drop_mv"])
        self.assertLess(load["margin_mv"], 0)
        text = subprocess.check_output(["ngspice", "-n", "-b", "verify.cir"], cwd=self.base, text=True)
        nodes = dict(re.findall(r"v\(n(\d+)\)\s*=\s*(\S+)", text))
        self.assertAlmostEqual(float(nodes[str(load["node"])]), load["voltage_v"], places=7)
        for edge in result["edges"]:
            theta = self.cfg["thermal"]["local_k_w"][edge["kind"]]
            self.assertAlmostEqual(edge["copper_c"], result["thermal"]["board_c"]+
                                   theta*edge["loss_mw"]/1000, places=5)

    def test_redistribution(self):
        model = self.thermal()
        model["local_k_w"]["arc"] = 0
        arc = '(arc (start 10 10) (mid 12.5 7.5) (end 15 10) (width 1) (layer "F.Cu") (net 1))'
        result = self.solve(BOARD.rstrip()[:-1]+arc+")", code=0)
        row, = [e for e in result["edges"] if e["kind"] == "arc"]
        self.assertGreater(row["current_a"], row["cold_current_a"])
        self.assertAlmostEqual(result["total_loss_mw"], sum(load["current_a"]*load["drop_mv"]
                                                             for load in result["loads"].values()))

    def test_unresolved_feedback(self):
        model = self.thermal()
        model["board_k_w"] = 20000
        self.assertIn("converge", self.solve(code=3)["reason"])
        self.assertFalse((self.base / "verify.cir").exists())
        model["board_k_w"] = -1
        self.assertIn("positive", self.solve(code=2))
        self.cfg["copper_c"] = 70
        self.assertIn("Choose", self.solve(code=2))
