import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class BurstTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.network = json.loads((ROOT/"assets/transfer.json").read_text())
        self.spec = json.loads((ROOT/"assets/burst.json").read_text())

    def solve(self,code=0):
        (self.tmp/"transfer.json").write_text(json.dumps(self.network))
        (self.tmp/"burst.json").write_text(json.dumps(self.spec))
        result = subprocess.run(["uv","run",ROOT/"scripts/burst.py","burst.json","--export","out"],
                                cwd=self.tmp,text=True,capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr or result.stdout[-500:])
        self.assertNotIn("Traceback",result.stderr)
        if code!=2:
            return json.loads(result.stdout)

    def test_offset_peak_and_check(self):
        data = self.solve(1)
        self.assertEqual(data["worst"]["offset_ns"],200)
        self.assertEqual(data["best"]["offset_ns"],-300)
        self.assertAlmostEqual(data["worst"]["ports"]["adc"]["droop_mv"],11.7,delta=.02)
        self.assertGreater(data["schedules"][5]["margin_mv"],0)
        self.assertLess(data["check_error_mv"],.02)
        self.assertEqual(len(data["windows"]),12)
        self.assertGreater(data["best_window"]["margin_mv"],0)
        with (self.tmp/"out/worst.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertAlmostEqual(-min(float(r["adc_mv"]) for r in rows),data["direct"]["adc"]["droop_mv"])
        self.assertTrue((self.tmp/"out/worst.cir").exists())

    def test_resistive_common_path(self):
        self.network["branches"] = [dict(pins=["v","0"],r_mohm=10)]
        for p in self.network["ports"].values():
            p["pins"] = ["v","0"]
        self.spec["offsets_ns"] = [-500,0,800]
        data = self.solve()
        self.assertAlmostEqual(data["worst"]["ports"]["cpu"]["droop_mv"],6.8,delta=.001)
        self.assertAlmostEqual(data["best"]["ports"]["cpu"]["droop_mv"],6,delta=.001)
        self.assertEqual(data["best_window"]["left_ns"],-500)
        self.assertEqual(data["best_window"]["right_ns"],800)

    def test_single_pulse_and_unresolved(self):
        self.spec["pulses"].pop("cpu")
        self.spec["offsets_ns"] = [0]
        self.spec["tolerance_mv"] = 1e-10
        d = self.solve(3)
        self.assertTrue(d["incomplete"])
        self.assertIsNone(d["best_window"])

    def test_invalid_inputs(self):
        self.spec["offsets_ns"] = [-501]
        self.solve(2)
        self.spec["offsets_ns"] = []
        self.solve(2)
        self.spec["offsets_ns"] = [0]
        self.network["branches"].append(dict(pins=["isolated","0"],r_mohm=1,c_uf=1))
        self.solve(2)
