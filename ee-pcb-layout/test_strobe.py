import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class StrobeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = json.loads((ROOT/"assets/strobe.json").read_text())
        with (ROOT/"assets/strobe.csv").open() as f:
            self.rows = list(csv.DictReader(f))

    def run_case(self,code=1):
        p = self.root/"input.json"
        p.write_text(json.dumps(self.cfg))
        with (self.root/"strobe.csv").open("w",newline="") as f:
            w = csv.DictWriter(f,fieldnames=["time_s","clk","qa","qb"])
            w.writeheader()
            w.writerows(self.rows)
        r = subprocess.run([sys.executable,ROOT/"scripts/strobe.py",p],cwd=self.root,
                           capture_output=True,text=True)
        self.assertEqual(r.returncode,code,r.stderr)
        self.assertNotIn("Traceback",r.stderr)
        return json.loads(r.stdout) if r.stdout else None

    def test_common_shift(self):
        r = self.run_case()
        self.assertEqual((r["checked"],r["failed"]),(16,3))
        self.assertEqual(r["worst_setup"]["lane"],"qa")
        self.assertEqual(r["worst_hold"]["lane"],"qb")
        self.assertEqual(r["worst_setup"]["clock_offset_ps"],-90)
        delta = r["clock_delay_range"]
        self.cfg["clock_delay_ps"] = delta["mid_ps"]
        moved = self.run_case(0)
        self.assertAlmostEqual(moved["worst_setup"]["setup_margin_ps"],98.11018487)
        self.assertAlmostEqual(moved["worst_hold"]["hold_margin_ps"],98.11018487)
        for key in ("min_ps","max_ps"):
            self.cfg["clock_delay_ps"] = delta[key]+(-1 if key=="min_ps" else 1)
            self.assertGreater(self.run_case()["failed"],0)

    def test_missing_pair_preserves_indices(self):
        self.cfg.update(clock_delay_ps=140)
        for row in self.rows:
            if 1.3e-9<float(row["time_s"])<2.6e-9:
                row["clk"]="1.2"
        r = self.run_case(2)
        self.assertEqual(r["skipped"],[dict(index=i,reason="missing") for i in (1,2)])
        self.assertIsNone(r["clock_delay_range"])
        self.assertEqual(r["checks"][2]["index"],3)

    def test_extra_crossings_and_gap(self):
        self.rows[16]["clk"]="1.2"
        del self.rows[318:321]
        r = self.run_case()
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["skipped"],[dict(index=0,reason="multiple"),dict(index=6,reason="coverage")])
        self.assertGreater(r["failed"],0)

    def test_single_edge_and_inversion(self):
        self.cfg.update(mode="rising",ui_ps=2000,lanes={"qa":"0011","qb":"1101"})
        r = self.run_case(0)
        self.assertEqual(r["checked"],8)
        self.assertTrue(all(x["edge"]=="rising" for x in r["checks"]))
        self.cfg.update(mode="falling",first_edge="falling",first_s=1.5e-9,
                        lanes={"qa":"1101","qb":"0100"})
        self.assertEqual(self.run_case()["failed"],3)
        self.cfg["lanes"]["qb"]="1100"
        self.assertIsNone(self.run_case()["clock_delay_range"])

    def test_alignment_bound(self):
        self.cfg["alignment_ps"]=50
        r = self.run_case(2)
        self.assertEqual([s["index"] for s in r["skipped"]],[1,3,5,7])
        self.cfg["first_edge"]="falling"
        self.assertEqual(self.run_case(2)["checked"],0)

    def test_clock_plateau(self):
        self.rows[25]["clk"] = self.rows[26]["clk"] = "0.6"
        r = self.run_case()
        self.assertEqual(r["skipped"],[dict(index=0,reason="ambiguous")])

    def test_no_common_delay(self):
        self.cfg.update(hold_ps=430)
        self.assertIsNone(self.run_case()["clock_delay_range"])

    def test_invalid_inputs(self):
        for k,v in (("ui_ps",0),("alignment_ps",500),("lanes",{"qa":"11","qb":"0"})):
            old=self.cfg[k]
            self.cfg[k]=v
            self.assertIsNone(self.run_case(2))
            self.cfg[k]=old

    def test_spice_capture(self):
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/strobe.cir"],cwd=self.root,
                       capture_output=True,check=True)
        lines = (self.root/"strobe.dat").read_text().splitlines()
        self.assertEqual(len(lines),len(self.rows))
        for line,row in zip(lines,self.rows):
            for k,v in zip(row,map(float,line.split())):
                self.assertAlmostEqual(float(row[k]),v,delta=1e-18 if k=="time_s" else .001)
