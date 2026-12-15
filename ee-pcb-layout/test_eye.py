import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent


class EyeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/eye.json").read_text())
        self.wave = self.tmp/"eye.csv"
        self.wave.write_bytes((ROOT/"assets/eye.csv").read_bytes())

    def run_case(self, code=1):
        cfg = self.tmp/"input.json"
        cfg.write_text(json.dumps(self.cfg))
        result = subprocess.run([sys.executable,ROOT/"scripts/eye.py",cfg,"--svg",self.tmp/"eye.svg"],
                                text=True,capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr)
        self.assertNotIn("Traceback",result.stderr)
        if result.stdout:
            return json.loads(result.stdout)

    def test_phase_correction(self):
        data = self.run_case()
        self.assertGreater(data["sample_margin_v"],.25)
        self.assertAlmostEqual(data["aperture_margin_v"],-.1180691306)
        self.assertEqual(data["worst"]["bit_index"],8)
        self.assertAlmostEqual(data["setup_margin_ps"],-42.72420644)
        svg = ET.parse(self.tmp/"eye.svg")
        self.assertEqual(len(svg.findall(".//{*}polyline")),16)
        self.cfg["sample_ui"] = data["best_sample_ui"]
        moved = self.run_case(0)
        self.assertAlmostEqual(moved["setup_margin_ps"],moved["hold_margin_ps"])
        self.assertGreater(moved["aperture_margin_v"],0)

    def test_export_precision_at_ui_boundary(self):
        lines = self.wave.read_text().splitlines()
        lines[-1] = "1.59999999999997e-08,"+lines[-1].split(",")[1]
        self.wave.write_text("\n".join(lines))
        self.assertEqual(self.run_case()["skipped"],[])
        lines[-1] = "1.59999e-08,"+lines[-1].split(",")[1]
        self.wave.write_text("\n".join(lines))
        self.assertEqual(self.run_case()["skipped"],[15])

    def test_nearby_samples_at_ui_boundary(self):
        with self.wave.open("a") as f:
            f.write("1.6999999999999024e-08,0.001\n1.6999999999999997e-08,0.001\n")
        self.assertEqual(self.run_case()["skipped"],[])
        with self.wave.open("a") as f:
            f.write("1.6999999999999997e-08,0.001\n")
        self.assertIsNone(self.run_case(2))

    def test_gap_and_observed_failure(self):
        lines = self.wave.read_text().splitlines()
        del lines[12:16]
        self.wave.write_text("\n".join(lines))
        data = self.run_case()
        self.assertEqual(data["skipped"],[0])
        self.assertTrue(data["incomplete"])
        self.assertIsNone(data["best_sample_ui"])
        self.cfg["sample_ui"] = .7
        self.assertEqual(self.run_case(2)["sampled_status"],"partial")

    def test_split_eye_at_glitch(self):
        self.cfg.update(bits="01",max_gap_ui=.5,vil_v=.25,vih_v=.75,setup_ps=100,hold_ps=100)
        self.wave.write_text("time_s,voltage_v\n0,0\n5e-10,0\n1e-9,0\n1.2e-9,1\n1.4e-9,1\n"
                             "1.5e-9,0\n1.6e-9,1\n2e-9,1\n")
        data = self.run_case()
        self.assertEqual(len(data["windows_ui"]),2)
        self.assertAlmostEqual(data["eye_width_ps"],425)
        self.assertAlmostEqual(data["best_sample_ui"],.7875)
        self.assertIsNone(data["hold_margin_ps"])
        self.assertAlmostEqual(data["aperture_margin_v"],-.75)

    def test_reversed_bits_close_eye(self):
        self.cfg["bits"] = self.cfg["bits"].translate(str.maketrans("01","10"))
        data = self.run_case()
        self.assertLess(data["eye_height_v"],0)
        self.assertEqual(data["windows_ui"],[])
        self.assertIsNone(data["best_sample_ui"])

    def test_spice_capture(self):
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/eye.cir"],cwd=self.tmp,
                       check=True,capture_output=True)
        rows = [list(map(float,s.split())) for s in (self.tmp/"eye.dat").read_text().splitlines()]
        with self.wave.open() as stream:
            recorded = list(csv.DictReader(stream))
        self.assertEqual(len(rows),len(recorded))
        for (t,v),ref in zip(rows,recorded):
            self.assertAlmostEqual(t,float(ref["time_s"]),delta=1e-18)
            self.assertAlmostEqual(v,float(ref["voltage_v"]),delta=.001)

    def test_missing_coverage_and_invalid_sample(self):
        self.wave.write_text("time_s,voltage_v\n0,0\n1e-11,0\n")
        data = self.run_case(2)
        self.assertIsNone(data["eye_height_v"])
        self.assertEqual(data["observed"],0)
        self.cfg["sample_ui"] = .95
        self.assertIsNone(self.run_case(2))
