import cmath
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
AMP = ROOT / "assets/amplifier.s2p"


class StabilityTests(unittest.TestCase):
    def run_tool(self, *args, code=0, data=None, path=AMP):
        with tempfile.TemporaryDirectory() as tmp:
            if data:
                path = Path(tmp) / "device.s2p"
                path.write_text("# MHz S RI R 50\n"+data)
            proc = subprocess.run(["uv", "run", ROOT / "scripts/stability.py", path, *args],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_band_and_margin(self):
        sweep = self.run_tool(code=1)
        self.assertEqual(sweep["failed_hz"], [1e8])
        point = sweep["points"][0]
        self.assertAlmostEqual(point["k"], .7825)
        self.assertAlmostEqual(point["mu"], 10/13)
        self.assertAlmostEqual(point["mu_prime"], 14/17)
        self.assertEqual(self.run_tool("--lo", "9e8")["samples"], 3)
        result = self.run_tool("--lo", "9e8", "--min-mu", "2", code=1)
        self.assertEqual(result["conditional_count"], 0)
        self.assertEqual(result["failed_hz"], [9e8])

    def test_complex_terminations_against_scan(self):
        point = self.run_tool("--lo", "9e8", "--hi", "9e8")["points"][0]
        a, b = .3-.2j, -.2+.1j
        p = (2-3j)*(-.04+.02j)
        for name, x, y in [("input", a, b), ("output", b, a)]:
            def magnitude(deg):
                gamma = cmath.exp(1j*math.radians(deg))
                return abs(x+p*gamma/(1-y*gamma))
            report = point[name]
            self.assertAlmostEqual(magnitude(report["termination_deg"]), report["max_abs"])
            best = max(magnitude(i/100) for i in range(36000))
            self.assertAlmostEqual(best, report["max_abs"], places=7)

    def test_unilateral(self):
        ideal, finite = self.run_tool(data="1 0 0 4 0 0 0 0 0\n2 .2 0 4 0 0 0 .5 0\n")["points"]
        self.assertIsNone(ideal["k"])
        self.assertIsNone(ideal["min_mu"])
        self.assertTrue(ideal["unconditional"])
        self.assertEqual(finite["mu"], 2)
        self.assertEqual(finite["mu_prime"], 5)
        self.run_tool(data="1 1 0 4 0 0 0 0 0\n", code=1)

    def test_boundary_and_large_determinant(self):
        result = self.run_tool(data="1 0 0 2 0 .5 0 0 0\n2 0 0 4 0 .5 0 0 0\n3 .2 0 4 0 .1 0 1 0\n", code=1)
        first, second, third = result["points"]
        self.assertEqual(first["mu"], 1)
        self.assertGreater(second["k"], 1)
        self.assertGreater(second["delta_abs"], 1)
        self.assertIsNone(third["input"])
        self.assertEqual(result["violations"], 3)

    def test_invalid_inputs(self):
        self.run_tool(path=ROOT / "assets/load.s1p", code=2)
        self.run_tool("--lo", "1e9", "--hi", "1.1e9", code=2)
        self.run_tool("--hi", "3e9", code=2)
        self.run_tool("--min-mu", ".8", code=2)

    def test_limited_mismatch_keeps_unconditional_failure(self):
        r = self.run_tool("--source-max",".8","--load-max",".9",code=1)
        self.assertEqual(r["bounded"]["failed_hz"],[])
        self.assertEqual(r["failed_hz"],[1e8])
        p = r["points"][0]["bounded"]
        self.assertGreater(p["input"]["max_abs"],1)
        self.assertAlmostEqual(p["source_loop_max"],.8*(.5+.45/.73))
        self.assertTrue(p["passed"])

    def test_complex_bounded_extrema_and_singular_pair(self):
        r = self.run_tool("--source-max",".8","--load-max",".95",code=1,
                          data="1 .35 .3 4 -2 .2 .13 -.25 .35\n")
        case = r["points"][0]["bounded"]
        a,b,p = .35+.3j,-.25+.35j,(4-2j)*(.2+.13j)
        for key,x,y,radius in [("input",a,b,.95),("output",b,a,.8)]:
            def direct(t):
                g = cmath.rect(radius,t)
                return abs(x+p*g/(1-y*g))
            self.assertAlmostEqual(case[key]["max_abs"],max(direct(i*math.tau/36000) for i in range(36000)),places=7)
            self.assertAlmostEqual(direct(math.radians(case[key]["termination_deg"])),case[key]["max_abs"])
        pair = case["singular_pair"]
        gs,gl = complex(*pair["source_ri"]),complex(*pair["load_ri"])
        self.assertLessEqual(abs(gs),.8+1e-12)
        self.assertLessEqual(abs(gl),.95+1e-12)
        self.assertLess(abs((1-a*gs)*(1-b*gl)-p*gs*gl),1e-12)

    def test_bounds_pole_zero_and_unilateral(self):
        data = "1 0 0 2 0 .5 0 2 0\n2 2 0 4 0 0 0 0 0\n3 0 0 4 0 1 0 0 0\n"
        r = self.run_tool("--source-max",".5","--load-max",".5",data=data,code=1)
        self.assertEqual(r["bounded"]["failed_hz"],[1e6,2e6,3e6])
        for row in r["points"]:
            self.assertEqual(row["bounded"]["singular_pair"]["residual_abs"],0)
        self.assertEqual(self.run_tool("--source-max","0","--load-max","0",data=data,code=1)["bounded"]["violations"],0)
        for args in [("--source-max","1"),("--source-max","1.1","--load-max","0"),
                     ("--source-max","0","--load-max","nan")]:
            self.run_tool(*args,code=2)

    def test_project_shows_separate_results(self):
        verify = ROOT.parent/"ee-sim-verify"
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/bounded-stability.json",
                                "--out","rf"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            self.assertIn("受限范围未通过 0 点",Path(tmp,"rf.md").read_text())
