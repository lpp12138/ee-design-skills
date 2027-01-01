import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
STEP = ROOT / "assets/step.s1p"


class TdrTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def measure(self, *args, source=STEP, start=0, stop=4, code=0):
        cmd = ["uv", "run", ROOT / "scripts/tdr.py", source,
               "--start-ns", str(start), "--stop-ns", str(stop), *args]
        run = subprocess.run(cmd, cwd=self.base, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        if code == 2:
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        return json.loads(run.stdout)

    def test_impedance_section_and_exports(self):
        r = self.measure("--vf", ".6", "--tolerance-ohm", "5", "--csv", "gate.csv",
                         "--svg", "gate.svg", code=1)
        self.assertEqual(r["dc_method"], "file")
        self.assertAlmostEqual(r["period_ns"], 10)
        self.assertAlmostEqual(r["maximum"]["ohm"], 75, delta=.2)
        interval, = r["excursions"]
        self.assertEqual(interval["direction"], "high")
        self.assertEqual(interval["samples"], r["violations"])
        self.assertAlmostEqual(interval["start_mm"], 90, delta=4)
        self.assertAlmostEqual(interval["stop_mm"], 180, delta=4)
        self.assertFalse(interval["stop_clipped"])
        self.assertIn("svg", ElementTree.parse(self.base/"gate.svg").getroot().tag)
        with (self.base/"gate.csv").open() as stream:
            data = list(csv.DictReader(stream))
        self.assertEqual(len(data), r["samples"])
        for time, target in ((.5, 50), (1.5, 75), (3.5, 50)):
            row = min(data, key=lambda d: abs(float(d["time_ns"])-time))
            self.assertAlmostEqual(float(row["apparent_ohm"]), target, delta=.2)
            self.assertAlmostEqual(float(row["distance_mm"]), float(row["time_ns"])*89.9377374)

    def test_clipped_interval_and_rerating(self):
        r = self.measure("--tolerance-ohm", "5", start=1.3, stop=1.6, code=1)
        self.assertTrue(r["excursions"][0]["start_clipped"])
        self.assertTrue(r["excursions"][0]["stop_clipped"])
        self.assertIsNone(r["maximum"]["mm"])
        r = self.measure("--target-ohm", "75", "--tolerance-ohm", "1", start=1.3, stop=1.6)
        self.assertEqual(r["sampled_status"], "within")

    def test_dc_choices(self):
        path = self.base / "no-dc.s1p"
        path.write_text("# MHz S RI R 50\n"+"".join(f"{i*100} 0 0\n" for i in range(1, 33)))
        self.assertIn("dc-gamma", self.measure(source=path, code=2))
        for args, method in [(("--extrapolate",), "skrf_linear"), (("--dc-gamma", "0"), "specified")]:
            r = self.measure(*args, "--svg", "flat.svg", source=path)
            self.assertEqual(r["dc_method"], method)
            self.assertEqual(r["max_deviation_ohm"], 0)
            self.assertEqual(r["sampled_status"], "unrated")
            ElementTree.parse(self.base/"flat.svg")

    def test_reverse_port_and_reference(self):
        path = self.base / "ports.s2p"
        path.write_text("# MHz S RI R 75\n"+"".join(
            f"{i*100} 0 0 0 0 0 0 -0.2 0\n" for i in range(65)))
        r = self.measure("--port", "2", "--window", "rect", "--tolerance-ohm", "5",
                         source=path, start=1, code=1)
        self.assertEqual(r["excursions"][0]["direction"], "low")
        self.assertAlmostEqual(r["minimum"]["ohm"], 50)
        self.assertEqual(r["target_ohm"], 75)

    def test_invalid_sweeps_and_gates(self):
        path = self.base / "bad.s1p"
        path.write_text("# MHz S RI R 50\n0 0 0\n100 0 0\n230 0 0\n")
        self.assertIn("uniform", self.measure(source=path, code=2))
        self.assertIn("period", self.measure(stop=5, code=2))
        self.assertIn("already", self.measure("--extrapolate", code=2))
        self.assertIn("Port", self.measure("--port", "2", code=2))

    def test_interpolated_point_invalidates_whole_transform(self):
        path = self.base/"filled.s1p"
        path.write_text("! ee-design-skills interpolated_hz 100000000\n"+STEP.read_text())
        report = self.measure("--csv", "trace.csv", "--svg", "trace.svg", source=path, code=3)
        self.assertEqual(report["reason"], "interpolated_spectrum")
        self.assertEqual(report["interpolated_hz"], [1e8])
        self.assertIsNone(report["maximum"])
        self.assertFalse((self.base/"trace.csv").exists())
        self.assertFalse((self.base/"trace.svg").exists())

    def test_synthetic_dc_is_not_an_input_frequency(self):
        path = self.base/"nodc.s1p"
        path.write_text("# MHz S RI R 50\n"+"".join(f"{i*100} 0 0\n" for i in range(1, 33)))
        for opts in (["--dc-gamma","0"], ["--extrapolate"]):
            r = self.measure(*opts, source=path)
            self.assertEqual(r["frequency_hz"], [i*1e8 for i in range(1, 33)])

    def test_dc_range_common_solution_and_exports(self):
        path = ROOT/"assets/dc-gap.s1p"
        r = self.measure("--dc-range", "-.1", ".1", "--tolerance-ohm", "5",
                         "--csv", "dc.csv", "--svg", "dc.svg", source=path, code=3)
        audit = r["dc_sensitivity"]
        self.assertEqual(audit["midpoint_status"], "within")
        self.assertEqual(r["sampled_status"], "unconfirmed")
        self.assertLess(audit["worst_margin_ohm"], 0)
        # A constant DC bin in the odd-length inverse transform contributes
        # gamma / N per integrated step, with sample zero centered at N//2.
        n = 65
        slope = (n//2 + r["samples"] - 1)/n
        lo, hi = audit["passing_gamma"]
        self.assertAlmostEqual(lo, -5/95/slope)
        self.assertAlmostEqual(hi, 5/105/slope)
        self.assertAlmostEqual(audit["maximum_ohm"], 50*(1+.1*slope)/(1-.1*slope))
        with (self.base/"dc.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertAlmostEqual(float(rows[-1]["dc_min_ohm"]), audit["minimum_ohm"])
        self.assertAlmostEqual(float(rows[-1]["dc_max_ohm"]), audit["maximum_ohm"])
        self.assertEqual(float(rows[-1]["apparent_ohm"]), 50)
        self.assertEqual(len(ElementTree.parse(self.base/"dc.svg").findall(".//{*}polygon")), 1)

    def test_dc_range_definite_results(self):
        for bounds, code, status in [((".1",".2"),1,"over"), (("-.01",".01"),0,"within"),
                                     (("-.2",".01"),3,"unconfirmed")]:
            r = self.measure("--dc-range", *bounds, "--tolerance-ohm", "5",
                             source=ROOT/"assets/dc-gap.s1p", code=code)
            self.assertEqual(r["sampled_status"], status)
            self.assertEqual(r["dc_sensitivity"]["passing_gamma"] is None, code == 1)

    def test_dc_range_encloses_independent_transforms(self):
        path = self.base/"nodc.s1p"
        path.write_text("\n".join(s for s in STEP.read_text().splitlines() if not s.startswith("0 ")))
        for window in ("rect", "hann", "hamming"):
            r = self.measure("--dc-range", "-.08", ".04", "--window", window, source=path)
            self.assertEqual(r["sampled_status"], "unrated")
            ends = [self.measure("--dc-gamma", v, "--window", window, source=path)
                    for v in ("-.08", ".04")]
            self.assertAlmostEqual(r["dc_sensitivity"]["minimum_ohm"], min(e["minimum"]["ohm"] for e in ends))
            self.assertAlmostEqual(r["dc_sensitivity"]["maximum_ohm"], max(e["maximum"]["ohm"] for e in ends))

    def test_invalid_dc_range(self):
        for pair in [("nan","1"), ("-1.01","1"), ("0","0"), ("0","inf"), ("1","0")]:
            self.measure("--dc-range", *pair, source=ROOT/"assets/dc-gap.s1p", code=2)
        self.measure("--dc-range", "0", "1", code=2)
        self.measure("--dc-range", "0", "1", "--extrapolate", source=ROOT/"assets/dc-gap.s1p", code=2)

    def test_each_sample_possible_but_no_shared_dc(self):
        path = self.base/"nodc.s1p"
        path.write_text("\n".join(s for s in STEP.read_text().splitlines() if not s.startswith("0 ")))
        r = self.measure("--dc-range", "-.5", ".5", "--tolerance-ohm", "5",
                         "--csv", "range.csv", source=path, code=1)
        with (self.base/"range.csv").open() as f:
            for point in csv.DictReader(f):
                self.assertLess(float(point["dc_min_ohm"]), 50)
                self.assertGreater(float(point["dc_max_ohm"]), 50)
        self.assertIsNone(r["dc_sensitivity"]["passing_gamma"])
        self.assertEqual(r["sampled_status"], "over")

    def test_segment_boundaries_and_csv(self):
        r = self.measure("--path-csv", ROOT/"assets/tdr-path.csv", "--zero-error-ps", "20",
                         "--tolerance-ohm", "5", "--csv", "path.csv", code=1)
        w = r["worst"]
        self.assertEqual(w["location"]["segments"], ["inner"])
        self.assertAlmostEqual(w["location"]["min_mm"],
                               90+((w["ns"]-.02)*149.896229-90/.58)*.54)
        edge = r["excursions"][0]["start_location"]
        self.assertEqual(edge["status"], "boundary")
        self.assertEqual(edge["segments"], ["launch", "inner"])
        self.assertAlmostEqual(edge["min_mm"], 83.09966, places=4)
        with (self.base/"path.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["distance_min_mm"], "")
        row = max(rows, key=lambda x: float(x["apparent_ohm"]))
        self.assertAlmostEqual(float(row["distance_max_mm"]), w["location"]["max_mm"])

    def test_no_extrapolation_beyond_path(self):
        path = self.base/"short.csv"
        path.write_text("segment,length_mm,vf_min,vf_max\nlead,10,0.5,0.6\n")
        r = self.measure("--path-csv", path)
        self.assertIsNone(r["worst"]["mm"])
        loc = r["worst"]["location"]
        self.assertEqual(loc["flags"], ["past_end"])
        self.assertEqual(loc["segments"], [])
        self.assertIsNone(loc["min_mm"])
        self.assertIsNone(loc["max_mm"])

    def test_uniform_bounds_and_clipping(self):
        r = self.measure("--vf",".6","--zero-error-ps","50","--tolerance-ohm","5",
                         start=1.3, stop=1.6, code=1)
        edge = r["excursions"][0]["start_location"]
        self.assertEqual(edge["status"], "gate_clipped")
        self.assertAlmostEqual(edge["max_mm"]-edge["min_mm"], .1*149.896229*.6)
        self.assertAlmostEqual(edge["mm"], (edge["min_mm"]+edge["max_mm"])/2)

    def test_path_validation_and_source_protection(self):
        path = self.base/"spec.csv"
        header = "segment,length_mm,vf_min,vf_max\n"
        for body in ("", "x,0,.5,.6", "x,1,.7,.6", "x,1,.5,nan", "x,1,.5,1.1",
                     "x,1,.5,.6\nx,2,.4,.5", ",1,.5,.6"):
            path.write_text(header+body)
            self.measure("--path-csv", path, code=2)
        path.write_text(header+"a,1,.5,.6")
        self.measure("--path-csv", path, "--csv", path, code=2)
        self.assertEqual(path.read_text(), header+"a,1,.5,.6")
        self.measure("--path-csv", path, "--vf", ".6", code=2)
        self.measure("--zero-error-ps", "1", code=2)
        self.measure("--zero-error-ps", "-1", "--vf", ".6", code=2)

    def test_reverse_reference_bounds_and_csv(self):
        r = self.measure("--path-csv", ROOT/"assets/tdr-path.csv", "--zero-error-ps", "20",
                         "--reverse-path", "--csv", "reverse.csv", "--tolerance-ohm", "5", code=1)
        w = r["worst"]["location"]
        self.assertEqual(w["segments"], ["tail"])
        self.assertAlmostEqual(w["mm"], r["worst"]["ns"] * 149.896229 * .62)
        for loc in [w, r["excursions"][0]["start_location"], r["excursions"][0]["stop_location"]]:
            self.assertAlmostEqual(loc["path_min_mm"], 395-loc["max_mm"])
            self.assertAlmostEqual(loc["path_max_mm"], 395-loc["min_mm"])
        with (self.base/"reverse.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["path_max_mm"], "")
        self.assertAlmostEqual(float(rows[0]["path_mm"]), 395)
        row = max(rows, key=lambda x: float(x["apparent_ohm"]))
        self.assertAlmostEqual(float(row["path_min_mm"]), w["path_min_mm"])
        self.assertAlmostEqual(float(row["path_max_mm"]), w["path_max_mm"])

    def test_reverse_requires_path(self):
        self.measure("--vf", ".6", "--reverse-path", code=2)
        self.measure("--reverse-path", code=2)

    def test_same_reflector_seen_from_both_ports(self):
        import math
        # A positive discontinuity at the junction of two matched sections.
        # Its half-height crossing uses the trapezoidal step integration.
        pair = self.base/"junction.s2p"
        path = self.base/"line.csv"
        dt = 10/129
        left, right = 14, 21
        a, b = left*dt*.55*149.896229, right*dt*.7*149.896229
        path.write_text(f"segment,length_mm,vf_min,vf_max\na,{a},.55,.55\nb,{b},.7,.7\n")
        lines = ["# MHz S MA R 50"]
        for i in range(65):
            phase = -360*i/129
            mid = phase*(left+right)/2
            lines.append(f"{100*i} .2 {phase*left} .8 {mid} .8 {mid} .2 {phase*right}")
        pair.write_text("\n".join(lines))
        for port, flags in [("1", []), ("2", ["--reverse-path"])]:
            r = self.measure("--port", port, "--window", "rect", "--path-csv", path,
                             "--zero-error-ps", "1", "--tolerance-ohm", str(50*1.1/.9-50),
                             *flags, source=pair, code=1)
            loc = r["excursions"][0]["start_location"]
            self.assertTrue(math.isclose(loc["path_mm"], a, abs_tol=1e-7))
            self.assertEqual(set(loc["segments"]), {"a","b"})
            self.assertLess(loc["path_min_mm"], a)
            self.assertGreater(loc["path_max_mm"], a)
