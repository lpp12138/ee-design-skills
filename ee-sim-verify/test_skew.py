import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MODEL = ROOT/"assets/skew.s4p"


class SkewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def solve(self, path=MODEL, ports="1234", bound=100, limit=-20, args=(), code=1):
        cmd = ["uv","run",ROOT/"scripts/skew.py",path,"--ports",*ports,
               "--bound-ps",str(bound),"--max-scd-db",str(limit),"--trace",*args]
        run = subprocess.run(cmd,cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(run.returncode,code,run.stderr or run.stdout[:200])
        self.assertNotIn("Traceback",run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def test_signed_delay_and_amplitude_floor(self):
        for ports, sign in [("1234",1),("2143",-1)]:
            d = self.solve(ports=ports,args=["--trim-ps","24","--trim-ps","-24"])
            self.assertAlmostEqual(d["min_skew_ps"],-24*sign)
            self.assertAlmostEqual(d["max_skew_ps"],-24*sign)
            self.assertEqual(d["best"]["trim_ps"],24*sign)
            self.assertAlmostEqual(d["best"]["max_scd_db"],20*math.log10(.05))
            self.assertAlmostEqual(d["amplitude_bound_db"],d["best"]["max_scd_db"])
            self.assertAlmostEqual(d["amplitude_power"],.05**2)
            self.assertEqual(d["worst_hz"],5e9)
            self.assertEqual(d["sampled_status"],"over")
            for row in d["points"]:
                self.assertAlmostEqual(row["amplitude_power"]+row["phase_power"],10**(row["scd21_db"]/10))

    def test_cross_terms_against_mixed_mode(self):
        path = ROOT/"assets/pair.s4p"
        d = self.solve(path,limit=-19,code=0)
        for name in ("SDD21","SCD21","SDD11","SDD22"):
            other = json.loads(subprocess.check_output(["uv","run",ROOT/"scripts/check.py","rf",path,
                   "--ports","1","2","3","4","--parameter",name,"--complex-trace"],cwd=self.tmp))
            for actual,ref in zip(d["points"],other["trace"],strict=True):
                self.assertAlmostEqual(actual[name.lower()+"_db"],ref["db"],places=6)

    def test_ngspice(self):
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/skew.cir"],cwd=self.tmp)
        rows = (self.tmp/"skew.dat").read_text().splitlines()
        for line,point in zip(rows,self.solve()["points"],strict=True):
            f,dr,di,cr,ci = map(float,line.split())
            self.assertAlmostEqual(f,point["hz"],delta=.01)
            self.assertAlmostEqual(20*math.log10(abs(complex(dr,di))),point["sdd21_db"])
            self.assertAlmostEqual(20*math.log10(abs(complex(cr,ci))),point["scd21_db"])

    def test_missing_phase_evidence(self):
        for bound,opts,reason in [(1000,[],"ambiguous_phase"),(20,[],"exceeds_assumption"),
                                  (100,["--floor-db","-1"],"weak_leg")]:
            d = self.solve(bound=bound,args=opts,limit=0,code=3)
            self.assertIsNone(d["max_skew_ps"])
            self.assertTrue(all(x["reason"]==reason for x in d["intervals"]))
        self.assertTrue(self.solve(bound=1000)["incomplete"])

    def test_band_and_input_errors(self):
        d = self.solve(args=["--hi","1e9"],code=0)
        self.assertEqual(d["samples"],3)
        self.assertAlmostEqual(d["max_skew_ps"],-24)
        self.solve(ports="1124",code=2)
        self.solve(args=["--lo","4.9e9"],code=2)
        self.solve(bound=0,code=2)
        self.solve(args=["--trim-ps","nan"],code=2)

    def compare(self, path, extra=(), code=0, tolerance=.001, ports="1234"):
        return self.solve(limit=0, code=code, args=["--compare", path, "--compare-ports", *ports,
                          "--max-vector-error", str(tolerance), *extra])

    def test_same_magnitude_reversed_mode(self):
        same = self.compare(MODEL)["comparison"]
        self.assertEqual(same["compared"], 11)
        self.assertTrue(all(v["max_error"] == 0 for v in same["parameters"].values()))
        swapped = self.compare(MODEL, code=1, ports="2143")["comparison"]
        terms = swapped["parameters"]
        self.assertEqual(terms["SDD21"]["max_error"], 0)
        self.assertGreater(terms["SCD21"]["max_error"], .6)
        self.assertEqual(terms["SCD21"]["primary_ri"], [-v for v in terms["SCD21"]["external_ri"]])

    def test_union_grid_interpolation_and_no_extrapolation(self):
        lines = MODEL.read_text().splitlines()
        src = self.tmp/"partial.s4p"
        src.write_text("\n".join(lines[:6]+lines[10:-4])+"\n")
        d = self.compare(src, code=3)["comparison"]
        self.assertEqual(d["external_missing_hz"], [5e8, 5e9])
        d = self.compare(src, ["--interp-gap-hz", "1e9"], code=1)["comparison"]
        self.assertEqual(d["external_missing_hz"], [5e9])
        self.assertEqual(d["external_interpolated_hz"], [5e8])
        self.assertEqual(d["failed_hz"], [5e8])
        self.assertGreater(d["trace"][1]["errors"]["SDD21"], .001)
        self.assertTrue(d["incomplete"])
        d = self.compare(src, ["--interp-gap-hz", "999999999"], code=3)["comparison"]
        self.assertEqual(d["external_interpolated_hz"], [])
        d = self.compare(src, ["--hi", "4.5e9", "--lo", "1e9"])["comparison"]
        self.assertEqual(d["compared"], 8)

    def test_external_only_samples_and_empty_intersection(self):
        src = self.tmp/"offset.s4p"
        lines = MODEL.read_text().splitlines()
        for i in range(2, len(lines), 4):
            f, rest = lines[i].split(" ", 1)
            lines[i] = str(float(f)+.25)+" "+rest
        src.write_text("\n".join(lines)+"\n")
        d = self.compare(src, code=3)["comparison"]
        self.assertEqual(d["compared"], 0)
        self.assertEqual(d["trace"], [])
        self.assertIsNone(d["parameters"]["SDD21"])
        self.assertEqual(len(d["primary_missing_hz"]), 10)
        d = self.compare(src, ["--interp-gap-hz", "5e8"], tolerance=1, code=3)["comparison"]
        self.assertEqual(d["external_missing_hz"], [0])
        self.assertEqual(len(d["primary_interpolated_hz"]), 10)
        self.assertEqual(len(d["external_interpolated_hz"]), 10)

    def test_comparison_rejects_mismatch_and_invalid_options(self):
        src = self.tmp/"75.s4p"
        src.write_text(MODEL.read_text().replace("R 50", "R 75"))
        self.compare(src, code=2)
        self.compare(MODEL, ports="1124", code=2)
        self.compare(MODEL, tolerance=-.1, code=2)
        self.compare(MODEL, ["--interp-gap-hz", "nan"], code=2)
        self.solve(args=["--compare", MODEL], code=2)

    def test_skew_margin_and_sign_convention(self):
        for ports, sign in [("1234", 1), ("2143", -1)]:
            r = self.solve(ports=ports, limit=0, code=0, args=[
                "--relative-phase-error-deg", ".1", "--max-abs-skew-ps", "26"])
            self.assertEqual(r["skew_convention"], "P_minus_N")
            self.assertEqual(r["skew_status"], "within")
            row = r["worst_skew_interval"]
            self.assertAlmostEqual(row["margin_ps"], 2-10/9)
            self.assertAlmostEqual(row["skew_ps"], -24*sign)
            self.assertAlmostEqual(row["n_minus_p_ps"], 24*sign)
            self.assertAlmostEqual(row["skew_range_ps"][0], -24*sign-10/9)

    def test_skew_uncertainty_is_not_missing_data(self):
        r = self.solve(limit=0, code=3, args=["--relative-phase-error-deg", ".1",
                                             "--max-abs-skew-ps", "25"])
        self.assertEqual(r["skew_unconfirmed"], 10)
        self.assertEqual(r["sampled_status"], "unconfirmed")
        self.assertFalse(r["incomplete"])
        self.assertEqual(r["skew_violations"], 0)

    def test_skew_failure_survives_trim_and_comparison(self):
        r = self.solve(limit=0, args=["--trim-ps", "24", "--relative-phase-error-deg", ".1",
                       "--max-abs-skew-ps", "22", "--compare", MODEL,
                       "--compare-ports", *"1234", "--max-vector-error", "0"])
        self.assertEqual(r["skew_violations"], 10)
        self.assertEqual(r["violations"], 0)
        self.assertEqual(r["comparison"]["violations"], 0)
        self.assertEqual(r["sampled_status"], "over")

    def test_phase_error_budget_at_wrap(self):
        r = self.solve(bound=999, limit=0, code=3, args=["--relative-phase-error-deg", ".09",
                                                        "--max-abs-skew-ps", "30"])
        self.assertTrue(r["incomplete"])
        self.assertIsNone(r["worst_skew_interval"])
        self.assertEqual(r["intervals"][0]["reason"], "ambiguous_phase")

    def test_phase_error_allows_bound_overlap(self):
        r = self.solve(bound=23, limit=0, code=0, args=["--relative-phase-error-deg", ".1",
                                                       "--max-abs-skew-ps", "26"])
        self.assertFalse(r["incomplete"])
        self.assertAlmostEqual(r["intervals"][0]["error_ps"], 10/9)

    def test_exact_skew_limit(self):
        r = self.solve(limit=0, code=0, args=["--relative-phase-error-deg", "0",
                                             "--max-abs-skew-ps", "24", "--hi", "1e9"])
        self.assertEqual(r["skew_status"], "within")
        self.assertEqual(len(r["intervals"]), 2)

    def test_invalid_skew_limits(self):
        self.solve(args=["--max-abs-skew-ps", "25"], code=2)
        for opts in [("--relative-phase-error-deg", "-1"), ("--relative-phase-error-deg", "nan"),
                     ("--max-abs-skew-ps", "inf"), ("--max-abs-skew-ps", "-1"),
                     ("--lo", "1e8"), ("--hi", "1.1e9")]:
            self.solve(args=["--relative-phase-error-deg", ".1", "--max-abs-skew-ps", "25", *opts],
                       code=2)
