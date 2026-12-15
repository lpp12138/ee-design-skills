import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class ScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"xtscope.json").read_text())
        self.cfg["model"] = str(ASSETS/self.cfg["model"])
        for cap in self.cfg["captures"]:
            cap["file"] = str(ASSETS/cap["file"])

    def measure(self, code):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        result = subprocess.run(["uv","run",ROOT/"scripts/xtscope.py","cfg.json"], cwd=self.tmp,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout[-350:])
        self.assertNotIn("Traceback", result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def test_independent_transient(self):
        d = self.measure(1)
        self.assertEqual(d["violations"], 4)
        self.assertFalse(d["incomplete"])
        self.assertAlmostEqual(d["max_error_ps"], .247957, places=5)
        subprocess.run(["ngspice","-n","-b", ASSETS/"xtiming.cir"], cwd=self.tmp,
                       capture_output=True, check=True)
        rows = [list(map(float,line.split())) for line in (self.tmp/"xtiming.dat").read_text().splitlines()]
        for col in (1,2,3):
            crossings = [(a[0]+(.6-a[col])/(b[col]-a[col])*(b[0]-a[0]))*1e12
                         for a,b in zip(rows,rows[1:]) if (a[col]<.6) != (b[col]<.6)]
            self.assertEqual(len(crossings), 2)
            if col == 1:
                base = crossings
            else:
                for i, t in enumerate(crossings):
                    self.assertAlmostEqual(d["events"][2*(col-2)+i]["shift_ps"], t-base[i], delta=.1)

    def test_model_budget_and_missing_baseline(self):
        self.cfg.update(max_advance_ps=12, max_delay_ps=12, max_model_error_ps=.2)
        self.assertEqual(self.measure(1)["model_over"], 3)
        self.cfg.pop("model")
        self.assertIsNone(self.measure(0)["max_error_ps"])
        self.cfg["captures"].pop(0)
        self.assertIsNone(self.measure(3)["worst"])

    def test_repeated_capture_with_skew_and_trigger_offset(self):
        self.cfg.pop("model")
        original = self.measure(1)
        with (ASSETS/"xtscope.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        with (self.tmp/"offset.csv").open("w") as stream:
            stream.write("time_s,tx_v,rx_v\n")
            for i in range(len(rows)):
                stream.write(f'4.{i*20:012d},{rows[max(i-2,0)]["tx_v"]},{rows[max(i-3,0)]["late_v"]}\n')
        self.cfg["captures"].append(dict(file="offset.csv", first_rise_ps=440, cycles=1,
                                         phase_ps=290, deskew_ps=20))
        d = self.measure(1)
        for group in d["groups"]:
            if group["phase_ps"] == 290:
                self.assertEqual(group["count"], 2)
                self.assertAlmostEqual(group["stdev_ps"], 0)
        self.assertEqual(d["worst"], original["worst"])

    def test_gap_bounce_and_truncation(self):
        self.cfg.pop("model")
        rows = (ASSETS/"xtscope.csv").read_text().splitlines()
        cap = self.cfg["captures"][1]
        cap.update(file="bad.csv", cycles=2)
        for i, value in enumerate(("1.0","0.1","0.3"), 31):
            fields = rows[i].split(",")
            fields[3] = value
            rows[i] = ",".join(fields)
        del rows[121]
        (self.tmp/"bad.csv").write_text("\n".join(rows))
        d = self.measure(1)
        self.assertEqual([r["reason"] for r in d["skipped"]],
                         ["3 crossings","sampling gap","truncated window","truncated window"])
        self.cfg.update(max_advance_ps=12, max_delay_ps=12)
        self.assertTrue(self.measure(3)["incomplete"])

    def test_input_errors(self):
        for key, value in (("window_radius_ps",1000), ("rx_threshold_mv",610),
                           ("period_ps",4100), ("max_gap_ps",0)):
            original = self.cfg[key]
            self.cfg[key] = value
            self.measure(2)
            self.cfg[key] = original
