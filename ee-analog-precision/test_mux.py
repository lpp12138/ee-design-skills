import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class MuxTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/mux.json").read_text())

    def solve(self, code=1, flags=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "plan.json")
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run(["uv", "run", ROOT/"scripts/mux.py", path, *flags],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:200])
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_steady_state_against_transient(self):
        result = self.solve()
        self.assertEqual(result["failed"], ["alternate"])
        row = result["scans"]["discard_first"]
        self.assertEqual(row["retained_sps"], {"A": 125000, "B": 125000})
        self.assertGreater(abs(row["slots"][0]["error_lsb"]), .5)
        self.assertAlmostEqual(row["max_abs_lsb"], .068464836)
        output = subprocess.check_output(["ngspice", "-n", "-b", ROOT/"assets/mux.cir"], text=True)
        samples = dict(re.findall(r"^([ab][12])\s*=\s*(\S+)", output, re.M))
        for key, step in zip(("a1", "a2", "b1", "b2"), row["slots"]):
            self.assertAlmostEqual(float(samples[key]), step["sample_v"], delta=1e-6)
        self.assertEqual(result["scans"]["longer"]["retained_sps"]["A"], 156250)

    def test_no_external_capacitors(self):
        for channel in self.cfg["channels"].values():
            channel.update(shunt_pf=0, source_ohm=4900)
        self.cfg["scans"] = {"ab": [{"channel": n, "acquire_ns": 100} for n in "AB"]}
        r = self.solve()["scans"]["ab"]
        # tau = 5 kohm * 20 pF = 100 ns. Solve the symmetric two-step recurrence.
        e = 2.8/(1+math.e)
        self.assertAlmostEqual(r["slots"][0]["error_uv"], 1e6*e, places=5)
        self.assertAlmostEqual(r["slots"][1]["error_uv"], -1e6*e, places=5)
        self.assertAlmostEqual(r["slots"][0]["first_scan_error_lsb"], 0)

    def test_initial_condition_and_steady_state(self):
        self.cfg["scans"] = {"only_b": [{"channel": "B", "acquire_ns": 500}]}
        steady = self.solve(0)["scans"]["only_b"]
        self.assertAlmostEqual(steady["max_abs_lsb"], 0)
        self.assertFalse(steady["first_scan_passed"])
        first = self.solve(flags=["--include-startup"])["scans"]["only_b"]
        self.assertTrue(first["periodic_passed"])
        self.assertLess(first["margin_lsb"], 0)

    def test_discard_still_changes_state(self):
        before = self.solve()["scans"]["discard_first"]
        for step in self.cfg["scans"]["discard_first"]:
            step["discard"] = False
        after = self.solve()["scans"]["discard_first"]
        self.assertEqual([s["sample_v"] for s in before["slots"]], [s["sample_v"] for s in after["slots"]])
        self.assertFalse(after["passed"])
        self.assertEqual(after["retained_sps"]["A"], 250000)

    def test_intermediate_peak_and_warmup(self):
        self.cfg = json.loads((ROOT/"assets/mux-startup.json").read_text())
        row = self.solve(flags=["--startup-scans", "8"])["scans"]["probe"]
        self.assertTrue(row["periodic_passed"] and row["first_scan_passed"])
        self.assertFalse(row["passed"])
        peak = row["startup"]
        self.assertEqual((peak["scan"], peak["sample_ns"], peak["channel"]), (2, 2580, "A"))
        self.assertEqual((peak["first_failed_scan"], peak["last_failed_scan"]), (2, 5))
        self.assertEqual(peak["passing_suffix_start_scan"], 6)
        self.assertAlmostEqual(peak["max_abs_lsb"], .700888263)
        self.assertAlmostEqual(row["margin_lsb"], .5-peak["max_abs_lsb"])
        output = subprocess.check_output(["ngspice", "-n", "-b", ROOT/"assets/mux-startup.cir"], text=True)
        samples = dict(re.findall(r"^(a[256]) = (\S+)", output, re.M))
        for index in (2, 5, 6):
            r = self.solve(int(index < 6), ["--warmup-scans", str(index-1)])["scans"]["probe"]
            self.assertEqual(r["warmup_ns"], (index-1)*2390)
            self.assertEqual(r["startup"]["passing_suffix_start_scan"], 6 if index == 6 else None)
            estimate = .2+r["startup"]["error_lsb"]*.00025
            self.assertAlmostEqual(float(samples[f"a{index}"]), estimate, delta=3e-7)
        warmed = self.solve(0, ["--warmup-scans", "5", "--startup-scans", "16"])["scans"]["probe"]
        self.assertEqual(warmed["startup"]["scan"], 6)
        self.assertEqual(warmed["retained_sps"], row["retained_sps"])

    def test_pin_initial_voltage(self):
        self.cfg["channels"]["B"]["initial_pin_v"] = 0
        cold = self.solve()["scans"]["alternate"]
        del self.cfg["channels"]["B"]["initial_pin_v"]
        normal = self.solve()["scans"]["alternate"]
        self.assertEqual(cold["max_abs_lsb"], normal["max_abs_lsb"])
        self.assertGreater(cold["first_scan_max_abs_lsb"], normal["first_scan_max_abs_lsb"])

    def test_window_inputs(self):
        self.solve(2, ["--startup-scans", "0"])
        self.solve(2, ["--warmup-scans", "-1"])
        self.cfg["channels"]["B"].update(initial_pin_v=4.5)
        self.solve(2)
        self.cfg["channels"]["B"].update(initial_pin_v=0, shunt_pf=0)
        self.solve(2)

    def test_invalid(self):
        for slot in ({"channel": "C", "acquire_ns": 100}, {"channel": "A", "acquire_ns": -1},
                     {"channel": "A", "acquire_ns": 20, "discard": True}):
            self.cfg["scans"] = {"bad": [slot]}
            self.solve(2)
