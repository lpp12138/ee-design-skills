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
