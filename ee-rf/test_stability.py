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
            report = Path(tmp,"rf.md").read_text()
            self.assertIn("受限范围未通过 0 点",report)
            self.assertIn("0.956695 dB",report)
            self.assertIn("+0.551217 dB",report)
            self.assertIn("负载端全部被动反射范围",report)

    def test_one_port_boundary_and_strict_crossing(self):
        b = self.run_tool("--source-max",".8","--load-max",".9",code=1)["bounded"]
        src = b["source_boundary"]
        self.assertEqual(src["at_hz"],1e8)
        self.assertAlmostEqual(src["critical_abs"],1/(.5+.45/.73))
        self.assertAlmostEqual(src["critical_rl_db"],-20*math.log10(src["critical_abs"]))
        self.assertAlmostEqual(src["radius_margin"],src["critical_abs"]-.8)
        self.assertEqual(b["load_boundary"]["status"],"all_passive")
        for shift, failed in [(-1e-7,[]),(0.,[1e8]),(1e-7,[1e8])]:
            check = self.run_tool("--source-max",str(src["critical_abs"]+shift),"--load-max",".9",code=1)
            self.assertEqual(check["bounded"]["failed_hz"],failed)

    def test_boundary_witness_complex_and_opposite_ports(self):
        data = "1 .35 .3 4 -2 .2 .13 -.25 .35\n"
        b = self.run_tool("--source-max",".8","--load-max",".95",data=data,code=1)["bounded"]
        a,z,p = .35+.3j,-.25+.35j,(4-2j)*(.2+.13j)
        for key,limit,x,y in [("source_boundary",.95,a,z),("load_boundary",.8,z,a)]:
            edge = b[key]
            self.assertEqual(edge["status"],"strict")
            v,f = complex(*edge["variable_ri"]),complex(*edge["fixed_ri"])
            self.assertAlmostEqual(abs(v),edge["critical_abs"])
            self.assertAlmostEqual(abs(f),limit)
            self.assertLess(abs((1-x*v)*(1-y*f)-p*v*f),1e-12)

    def test_boundary_matched_impossible_and_unit_edge(self):
        data = "1 0 0 2 0 .1 0 2 0\n2 1 0 2 0 0 0 0 0\n"
        r = self.run_tool("--source-max",".25","--load-max",".5",data=data,code=1)
        edge = r["bounded"]["source_boundary"]
        self.assertEqual(edge["status"],"blocked")
        self.assertEqual(edge["critical_abs"],0)
        self.assertIsNone(edge["critical_rl_db"])
        self.assertEqual(edge["fixed_ri"],[.5,0])
        other = r["points"][1]["bounded"]["source_boundary"]
        self.assertEqual(other["status"],"strict")
        self.assertEqual(other["critical_abs"],1)
        self.assertEqual(other["critical_rl_db"],0)

    def test_joint_boundary_matches_real_quadratic(self):
        sweep = self.run_tool("--source-max",".8","--load-max",".9",code=1)
        edge = sweep["bounded"]["joint"]
        # Positive real S parameters. At the first crossing both phases are
        # zero by the triangle inequality: 1 = .67*t + .252*t^2.
        scale = 2/(.67+math.sqrt(.67**2+4*.252))
        self.assertAlmostEqual(edge["margin_db"],20*math.log10(scale),places=12)
        self.assertAlmostEqual(edge["source_abs"],.8*scale)
        self.assertAlmostEqual(edge["load_abs"],.9*scale)
        self.assertLess(edge["last_pass_db"],edge["margin_db"])
        self.assertEqual(edge["at_hz"],1e8)
        self.assertLess(edge["singular_pair"]["residual_abs"],1e-12)

    def test_joint_passive_cap_and_matched_port(self):
        data = "1 2 0 4 0 0 0 0 0\n"
        for load in ("0",".9"):
            edge = self.run_tool("--source-max",".1","--load-max",load,data=data,code=1)["bounded"]["joint"]
            self.assertAlmostEqual(edge["margin_db"],20*math.log10(5))
            self.assertAlmostEqual(edge["source_abs"],.5)
            self.assertEqual(edge["load_abs"],0 if load=="0" else 1)
        for source,load in [("0","0"),("0","1")]:
            edge = self.run_tool("--source-max",source,"--load-max",load,data=data,code=1)["bounded"]["joint"]
            self.assertEqual(edge["status"],"no_crossing")
            self.assertIsNone(edge["margin_db"])

    def test_joint_negative_and_zero_margins(self):
        data = "1 0 0 2 0 .5 0 0 0\n2 0 0 4 0 1 0 0 0\n"
        r = self.run_tool("--source-max","1","--load-max","1",data=data,code=1)
        self.assertEqual(r["points"][0]["bounded"]["joint"]["margin_db"],0)
        edge = r["bounded"]["joint"]
        self.assertEqual(edge["at_hz"],2e6)
        self.assertAlmostEqual(edge["margin_db"],-20*math.log10(2))
        self.assertAlmostEqual(edge["source_abs"],.5)
        self.assertAlmostEqual(edge["load_abs"],.5)

    def test_joint_complex_feedback(self):
        data = "1 .35 .3 4 -2 .2 .13 -.25 .35\n"
        edge = self.run_tool("--source-max",".8","--load-max",".95",data=data,code=1)["bounded"]["joint"]
        pair = edge["singular_pair"]
        gs,gl = complex(*pair["source_ri"]),complex(*pair["load_ri"])
        self.assertAlmostEqual(abs(gs),edge["source_abs"])
        self.assertAlmostEqual(abs(gl),edge["load_abs"])
        self.assertLess(abs((1-(.35+.3j)*gs)*(1-(-.25+.35j)*gl)-(4-2j)*(.2+.13j)*gs*gl),1e-12)

    def test_grid_against_denominator_at_every_corner(self):
        from xml.etree import ElementTree
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"bounds.svg")
            r = self.run_tool("--source-max",".8","--load-max",".9","--svg",str(path),code=1)
            grid = r["bounded"]["grid"]
            self.assertEqual(grid["steps"],100)
            self.assertEqual(len(grid["columns"]),100)
            # At 100 MHz all feedback terms align at phase zero. Multiply
            # by 200000 to evaluate cell corners using integer arithmetic.
            def passes(i,j):
                return 1000*i+600*j+7*i*j < 200000
            for i,column in enumerate(grid["columns"]):
                for j in range(100):
                    if j < column["within"]:
                        self.assertTrue(passes(i+1,j+1),(i,j))
                    elif j >= 100-column["outside"]:
                        self.assertFalse(passes(i,j),(i,j))
                    else:
                        self.assertTrue(passes(i,j),(i,j))
                        self.assertFalse(passes(i+1,j+1),(i,j))
            self.assertEqual(path.read_bytes(),(ROOT/"assets/stability.svg").read_bytes())
            tree = ElementTree.parse(path)
            self.assertIn("First singular pair at 100 MHz",path.read_text())
            self.assertTrue(tree.findall('.//{*}rect[@class="unresolved"]'))

    def test_grid_all_passive_or_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"bounds.svg")
            args = ("--source-max","1","--load-max","1","--svg",str(path))
            r = self.run_tool(*args,"--lo","9e8")
            self.assertTrue(all(c["within"]==100 for c in r["bounded"]["grid"]["columns"]))
            self.assertIn("No crossing",path.read_text())
            r = self.run_tool(*args,data="1 2 0 3 0 0 0 0 0\n",code=1)
            cols = r["bounded"]["grid"]["columns"]
            self.assertEqual(cols[49]["unresolved"],100)
            self.assertEqual(cols[50]["outside"],100)
            before = path.read_bytes()
            self.run_tool("--svg",str(path),code=2)
            self.run_tool(*args,"--svg",str(path.with_suffix(".s2p")),code=2)
            self.assertEqual(path.read_bytes(),before)

    def test_gap_plan_and_unmeasured_edges(self):
        audit = self.run_tool("--lo","9e8","--max-gap-hz","3e8",code=3)["coverage"]
        self.assertEqual(audit["additional_points"],3)
        self.assertEqual(audit["proposed_hz"],[1.2e9,1.5e9,2.1e9])
        self.assertEqual([s["intervals"] for s in audit["segments"]],[3,2])
        self.assertEqual(audit["failure_groups"],[])
        audit = self.run_tool("--lo","8e8","--hi","2.3e9","--max-gap-hz","3e8",code=3)["coverage"]
        self.assertEqual(audit["missing_edges_hz"],[8e8,2.3e9])
        self.assertEqual([s["additional_points"] for s in audit["segments"]],[1,2,2])
        self.assertEqual(audit["segments"][-1]["edge"],"upper")
        self.assertEqual(audit["additional_points"],5)
        self.assertEqual(audit["proposed_hz"],[8e8,1.2e9,1.5e9,2.05e9,2.3e9])
        dense = self.run_tool("--lo","9e8","--max-gap-hz","1",code=3)["coverage"]
        self.assertIsNone(dense["proposed_hz"])
        self.assertEqual(dense["additional_points"],1499999998)

    def test_gap_boundary_and_single_point(self):
        r = self.run_tool("--lo","9e8","--max-gap-hz","9e8")
        self.assertFalse(r["incomplete"])
        self.assertEqual(r["coverage"]["max_gap_hz"],9e8)
        r = self.run_tool("--lo","9e8","--hi","9e8","--max-gap-hz","1")
        self.assertIsNone(r["coverage"]["max_gap_hz"])
        self.assertFalse(r["incomplete"])
        for gap in ("0","-1","nan","inf"):
            self.run_tool("--max-gap-hz",gap,code=2)

    def test_distinct_reasons_and_failure_priority(self):
        r = self.run_tool("--min-mu","2","--max-gap-hz","5e8",
                          "--source-max","1","--load-max","1",code=1)
        self.assertTrue(r["incomplete"])
        groups = r["coverage"]["failure_groups"]
        self.assertEqual([g["reason"] for g in groups],["conditional","mu_floor","bounded"])
        self.assertEqual(groups[1]["previous_hz"],1e8)
        self.assertEqual(groups[1]["next_hz"],1.8e9)
        self.assertEqual(groups[1]["first_index"],1)

    def test_do_not_bridge_gap_between_failing_points(self):
        data = "".join(f"{f} 0.5 0 5 0 0.1 0 0.3 0\n" for f in (1,2,10,11))
        audit = self.run_tool("--max-gap-hz","1e6",data=data,code=1)["coverage"]
        self.assertEqual([g["count"] for g in audit["failure_groups"]],[2,2])
        self.assertEqual(audit["additional_points"],7)
        self.assertEqual(audit["failure_groups"][1]["start_hz"],1e7)

    def test_resweep_project(self):
        import sys
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/stability-resweep.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,3,p.stderr or p.stdout)
            self.assertIn("补扫 2 段，共 3 点",Path(tmp,"report.md").read_text())
