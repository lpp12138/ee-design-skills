import cmath
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"


class IQTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/iq.json").read_text())
        self.raw = self.folder/"input.csv"
        self.output = self.folder/"power.csv"

    def tone(self, n, k):
        self.cfg.update(segment_samples=n, overlap_samples=0, sample_rate_hz=n*1000, window="rect")
        with self.raw.open("w") as stream:
            stream.write("index,i_v,q_v\n")
            for i in range(n):
                v = cmath.exp(2j*math.pi*k*i/n)
                stream.write(f"{i},{v.real},{v.imag}\n")

    def convert(self, code=0):
        cfg = self.folder/"iq.json"
        cfg.write_text(json.dumps(self.cfg))
        p = subprocess.run(["uv", "run", ROOT/"scripts/iq.py", self.raw, cfg, "--csv", self.output],
                           text=True, capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if code:
            self.assertNotIn("Traceback", p.stderr)
            self.assertFalse(p.stdout)
            return
        with self.output.open() as stream:
            self.rows = [tuple(map(float, row)) for row in list(csv.reader(stream))[1:]]
        return json.loads(p.stdout)

    def test_complex_sign_odd_even_voltage(self):
        for n, k in [(9,-3), (8,2), (8,0)]:
            self.tone(n, k)
            r = self.convert()
            self.assertEqual(r["peak_hz"], 2400000000 + k*1000)
            self.assertAlmostEqual(r["weighted_power_mw"], 20)
            self.assertAlmostEqual(sum((b-a)*p for a,b,p in self.rows), 20)
            self.assertEqual(len(self.rows), n + int(n%2 == 0))
            self.assertEqual(self.rows[-1][1]-self.rows[0][0], n*1000)
        self.cfg["voltage"] = "peak"
        self.assertAlmostEqual(self.convert()["power_dbm"], 10)
        self.assertAlmostEqual(r["power_dbm"]-10, 10*math.log10(2))

    def test_nyquist_split(self):
        self.tone(8, 4)
        self.convert()
        for a,b,p in (self.rows[0], self.rows[-1]):
            self.assertEqual(b-a, 500)
            self.assertAlmostEqual((b-a)*p, 10)

    def test_zero_channels_unknown(self):
        self.tone(8, 0)
        self.convert()
        path = self.folder/"spectrum.json"
        path.write_text(json.dumps(dict(span_hz=[2399996000,2400004000],
            main_hz=[2399999000,2400001000], adjacent_hz={"upper":[2400001000,2400003000]},
            min_aclr_db=50, max_bin_hz=1000)))
        p = subprocess.run([sys.executable, ROOT/"scripts/spectrum.py", self.output, path],
                           text=True, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        r = json.loads(p.stdout)
        self.assertIsNone(r["minimum_aclr_db"])
        self.assertTrue(r["adjacent"]["upper"]["zero_power"])
        self.assertAlmostEqual(r["occupied"]["width_hz"], 990)

    def test_input_rejection(self):
        self.tone(8, 1)
        good = self.raw.read_text()
        self.output.write_text("untouched")
        for content in (good.replace("\n3,", "\n4,"), good+"8,0,0\n", good.replace("1.0,", "nan,", 1)):
            self.raw.write_text(content)
            self.convert(2)
            self.assertEqual(self.output.read_text(), "untouched")
        self.raw.write_text(good)
        self.output = self.raw
        self.convert(2)
        self.assertEqual(self.raw.read_text(), good)

    def test_chain_and_revision(self):
        plan = json.loads((VERIFY/"assets/iq-project.json").read_text())
        for check in plan["checks"]:
            check["args"] = [str((VERIFY/"assets"/a).resolve()) for a in check["args"]]
        plan["checks"][0]["args"][1] = "config.json"
        (self.folder/"plan.json").write_text(json.dumps(plan))
        for name, window in (("before", "hann"), ("after", "rect")):
            self.cfg["window"] = window
            (self.folder/"config.json").write_text(json.dumps(self.cfg))
            p = subprocess.run([sys.executable, VERIFY/"scripts/project.py", "plan.json", "--only", "TX",
                                "--out", name], cwd=self.folder, text=True, capture_output=True)
            self.assertEqual(p.returncode, 1, p.stderr)
            iq, tx = json.loads((self.folder/f"{name}.json").read_text())["results"]
            self.assertEqual(iq["data"]["frames"], 3)
            self.assertAlmostEqual(iq["data"]["enbw_hz"], 150000 if window == "hann" else 100000)
            self.assertLess(iq["data"]["relative_power_error"], 1e-12)
            self.assertIn("psd_mw_hz", iq["export_csv"])
            self.assertEqual(tx["data"]["file"], "IQ")
            self.assertEqual(tx["data"]["source_path"], str(ROOT/"assets/iq.csv"))
            self.assertAlmostEqual(tx["data"]["main"]["power_dbm"], 0)
            self.assertAlmostEqual(tx["data"]["adjacent"]["lower"]["aclr_db"], 40)
            self.assertAlmostEqual(tx["data"]["adjacent"]["upper"]["aclr_db"], 30)
        p = subprocess.run([sys.executable, VERIFY/"scripts/compare.py", "before.json", "after.json",
                            "--out", "diff"], cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"changed": 2})
