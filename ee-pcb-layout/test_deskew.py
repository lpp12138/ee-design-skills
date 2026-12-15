import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class DeskewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/deskew.json").read_text())
        self.cfg["channel"] = str(ROOT/"assets/differential.json")

    def run_case(self,code=1):
        path = self.tmp/"input.json"
        path.write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv","run",ROOT/"scripts/deskew.py",path,"--export",self.tmp],
                              cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,code,proc.stderr)
        self.assertNotIn("Traceback",proc.stderr)
        if code!=2:
            return json.loads(proc.stdout)

    def test_selection_across_corners(self):
        r = self.run_case()
        self.assertEqual(r["feasible"],["P4","P5","P6"])
        self.assertEqual(r["recommended"]["code"],"P5")
        self.assertEqual(r["recommended"]["worst_corner"],"slow")
        self.assertLess(r["candidates"]["P3"]["bounds"]["common"]["margin_v"],0)
        self.assertGreater(r["candidates"]["P3"]["cases"]["nominal"]["margin_v"],0)
        self.cfg["installed"]="P5"
        self.assertEqual(self.run_case(0)["installed"],r["recommended"])

    def test_common_delay_preserves_skew_not_aperture(self):
        self.cfg["corners"]={"nominal":{"delays_ps":{"P0":[0,0],"both":[320,320]}}}
        r = self.run_case()
        base,shift = (r["candidates"][k]["cases"]["nominal"] for k in ("P0","both"))
        self.assertEqual(base["launch_skew_ps"],shift["launch_skew_ps"])
        self.assertAlmostEqual(base["common_pp_v"],shift["common_pp_v"],delta=.001)
        self.assertLess(shift["margins_v"]["aperture"],0)
        self.assertIsNone(r["recommended"])

    def test_identical_codes_prefer_installed(self):
        self.cfg.update(installed="B",corners={"nominal":{"delays_ps":{"A":[80,0],"B":[80,0]}}})
        self.assertEqual(self.run_case(0)["recommended"]["code"],"B")

    def test_invalid_tables(self):
        for table in ({"P0":[-1,0]},{"P0":[10]},{}):
            self.cfg["corners"]={"one":{"delays_ps":table}}
            self.run_case(2)
        self.cfg["corners"]={"a":{"delays_ps":{"P0":[0,0]}},"b":{"delays_ps":{"P1":[1,0]}}}
        self.run_case(2)

    def test_physical_delay_against_spice(self):
        self.cfg.update(installed="A",corners={"nominal":{"delays_ps":{"A":[100,20]}}})
        result = self.run_case(0)
        case = result["installed"]["cases"]["nominal"]
        self.assertEqual(case["launch_skew_ps"],-60)
        self.assertEqual(case["reference_delay_ps"],200)
        original = (ROOT/"assets/differential.cir").read_text()
        deck = original.replace(" 2n 150p"," 2.1n 150p").replace(" 2.02n 150p"," 2.04n 150p")
        (self.tmp/"check.cir").write_text(deck)
        subprocess.run(["ngspice","-n","-b","check.cir"],cwd=self.tmp,capture_output=True,check=True)
        samples = [tuple(map(float,s.split())) for s in (self.tmp/"pair.dat").read_text().splitlines()]
        i = 0
        with (self.tmp/"installed/wave.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows),1025)
        for row in rows:
            t = 12.3e-9+float(row["time_s"])
            while samples[i+1][0]<t:
                i+=1
            (a,x,y),(b,u,v) = samples[i:i+2]
            p,n = x+(u-x)*(t-a)/(b-a),y+(v-y)*(t-a)/(b-a)
            self.assertAlmostEqual(float(row["voltage_v"]),p-n,delta=.003)
            self.assertAlmostEqual(float(row["common_v"]),(p+n)/2,delta=.003)
