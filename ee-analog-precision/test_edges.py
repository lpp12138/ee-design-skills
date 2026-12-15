import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class EdgeTests(unittest.TestCase):
    def run_csv(self, rows, *args, code=0):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"capture.csv"
            path.write_text(rows)
            run = subprocess.run([sys.executable, ROOT/"scripts/edges.py", path, "--hz", "1e9", *args],
                                 text=True, capture_output=True)
            self.assertEqual(run.returncode, code, run.stderr)
            return json.loads(run.stdout) if run.stdout else run.stderr

    def test_epoch_and_frequency_offset(self):
        data = self.run_csv("time_s\n"+"".join(f"1700000000.{1000100*i:015d}\n" for i in range(100)))
        self.assertAlmostEqual(data["frequency_error_ppm"], -100/1.0001)
        self.assertAlmostEqual(data["period_error"]["rms_ps"], .1)
        self.assertAlmostEqual(data["period_error"]["std_ps"], 0)
        self.assertAlmostEqual(data["fitted_tie"]["rms_ps"], 0)
        self.assertAlmostEqual(data["nominal_tie"]["pp_ps"], 9.9)

    def test_alternating_error(self):
        data = self.run_csv("time_s\n"+"".join(f"{i*1000+(-1)**i}e-12\n" for i in range(10)))
        self.assertEqual(data["cycle_delta"]["count"], 8)
        self.assertAlmostEqual(data["cycle_delta"]["peak_abs_ps"], 4)
        self.assertAlmostEqual(data["period_error"]["rms_ps"], 2)

    def test_interpolated_edges_with_chatter(self):
        for sign in (1,-1):
            rows = ["time_s,voltage_v"]
            for i in range(7):
                for t,v in [(0,-1),(100,.01),(150,-.05),(200,-.4),(300,.6),(400,1)]:
                    shift = i if t >= 200 else 0
                    rows.append(f"{1000*i+t+shift}e-12,{sign*v}")
            extra = ["--falling"] if sign == -1 else []
            data = self.run_csv("\n".join(rows),"--threshold-v","0","--hysteresis-v",".2",*extra)
            self.assertEqual(data["edge_count"],7)
            self.assertAlmostEqual(data["period_error"]["mean_ps"],1)

    def test_independent_timestamp_noise(self):
        rng = random.Random(20)
        data = self.run_csv("time_s\n"+"".join(f"{i*1000+rng.gauss(0,1)}e-12\n" for i in range(20000)))
        for key,variance in [("fitted_tie",1),("period_error",2),("cycle_delta",6)]:
            self.assertAlmostEqual(data[key]["rms_ps"],math.sqrt(variance),delta=.04)

    def test_interval_diagnostics(self):
        data = self.run_csv("time_s\n0\n1e-9\n3e-9\n3.2e-9\n",code=2)
        self.assertEqual([d["index"] for d in data["suspect_intervals"]],[1,2])
        self.assertIsNone(data["fitted_tie"])

    def test_bad_capture(self):
        for rows in ["time_s\n0\n1e-9\n", "time_s\n0\n0\n", "time_s,voltage_v\n0,0\n",
                     "time_s\n0\nNaN\n"]:
            self.assertIn("error:",self.run_csv(rows,code=2))

    def test_spice_phase_modulation(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/edges.cir"], cwd=tmp,
                           capture_output=True, check=True)
            rows = Path(tmp, "clock.dat").read_text().splitlines()
            data = self.run_csv("time_s,voltage_v\n"+"\n".join(",".join(row.split()) for row in rows),
                                "--hz", "125e6", "--threshold-v", "0.9", "--hysteresis-v", "0.1")
            self.assertEqual(data["edge_count"], 256)
            self.assertAlmostEqual(data["nominal_tie"]["std_ps"], math.sqrt(2), delta=.001)
            self.assertAlmostEqual(data["period_error"]["peak_abs_ps"], 4*math.sin(math.pi/32), delta=.002)
