import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class SeriesRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.text = (ASSETS/"placement.kicad_pcb").read_text()
        self.cfg = json.loads((ASSETS/"series-route.json").read_text())
        self.cfg["termination"] = str(ASSETS/self.cfg["termination"])

    def simulate(self,code=1):
        board = self.tmp/"board.kicad_pcb"
        board.write_text(self.text)
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        p = subprocess.run(["uv","run",ROOT/"scripts/series_route.py",board,"cfg.json","--export","results"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-300:])
        self.assertNotIn("Traceback",p.stderr)
        self.assertEqual(board.read_text(),self.text)
        if code!=2:
            return json.loads(p.stdout)

    def test_board_and_replay(self):
        data = self.simulate()
        self.assertEqual(data["footprint_value"],"33")
        self.assertEqual(data["paths"]["lead"]["length_mm"],15)
        self.assertEqual(data["paths"]["post"]["layer_mm"],{"F.Cu":15,"B.Cu":20})
        self.assertEqual(data["delays"]["nominal"]["post"]["via_ps"],10)
        self.assertEqual(data["delays"]["nominal"]["flight_ps"],320)
        self.assertEqual(data["delays"]["fast"]["lead"]["total_ps"],81)
        self.assertIsNone(data["recommended"])
        proc = subprocess.run([sys.executable,ROOT/"scripts/termination.py",self.tmp/"results/routed.json"],
                              cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,1,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["installed"]["margin_v"],data["installed"]["margin_v"])

    def test_rotated_and_reversed(self):
        self.text = (self.text.replace("(at 26 10)","(at 26 10 90)")
                     .replace("(at -1 0)","(at 0 -1)").replace("(at 1 0)","(at 0 1)")
                     .replace("(start 10 10) (end 25 10)","(start 25 10) (end 10 10)"))
        self.assertEqual(self.simulate()["paths"]["lead"]["to"],["F.Cu",25,10])

    def test_ambiguous_routes(self):
        original = self.text
        for old,new in [("(end 25 10)","(end 24 10)"),
                        ("(at 42 10)","(at 43 10)"),
                        ('(net 1 "TX") (tstamp','(net 2 "RX") (tstamp'),
                        ('(gr_rect','(segment (start 25 10) (end 26 12) (layer "F.Cu") (net 1)) (gr_rect'),
                        ('(gr_rect','(zone (net 1)) (gr_rect')]:
            self.text = original.replace(old,new,1)
            self.assertTrue(self.simulate(3)["incomplete"])

    def test_missing_config(self):
        self.cfg["corners"]["nominal"]["via_ps"]={}
        self.simulate(2)
        self.cfg["exit"]=["R2","1"]
        self.simulate(2)
