import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.cfg = dict(source_k=290, enbw_hz=1e6, required_snr_db=10,
                        stages={"pad": dict(loss_db=10*math.log10(2), physical_k=350),
                                "amp": dict(gain_db=20, nf_db=10*math.log10(1.5))},
                        chains={"first": ["pad", "amp"], "last": ["amp", "pad"]})

    def solve(self, code=0, path=None):
        if not path:
            path = self.base / "test.json"
            path.write_text(json.dumps(self.cfg))
        proc = subprocess.run([sys.executable, ROOT / "scripts/receiver.py", path],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_reference_planes(self):
        r = self.solve()
        self.assertEqual(r["sampled_status"], "unrated")
        self.assertEqual(r["best"], "last")
        a, b = r["chains"].values()
        self.assertAlmostEqual(a["receiver_k"], 640)
        self.assertAlmostEqual(b["receiver_k"], 148.5)
        self.assertAlmostEqual(a["gain_db"], b["gain_db"])
        self.cfg["source_k"] = 100
        cold = self.solve()["chains"]["first"]
        self.assertEqual(cold["noise_figure_db"], a["noise_figure_db"])
        self.assertAlmostEqual(cold["system_k"], 740)
        self.assertAlmostEqual(cold["input_noise_dbm"], 10*math.log10(1.380649e-23*740*1e9))

    def test_ngspice_noise(self):
        self.cfg["stages"]["pad"] = dict(loss_db=10*math.log10(4), physical_k=290)
        self.cfg["chains"] = {"pad": ["pad"]}
        text = subprocess.check_output(["ngspice", "-n", "-b", ROOT / "assets/pad-noise.cir"], text=True)
        density = next(float(line.split()[3]) for line in text.splitlines()
                       if line.split()[:1] == ["0"] and len(line.split()) == 4)
        factor = density**2/(4*1.380649e-23*290*50)
        row = self.solve()["chains"]["pad"]
        self.assertAlmostEqual(10**(row["noise_figure_db"]/10), factor, delta=1e-4)

    def test_bandwidth_and_budget(self):
        r = self.solve(1, ROOT / "assets/receiver.json")
        self.assertEqual(r["failed"], ["filter_first"])
        self.assertAlmostEqual(r["spread_db"], 1.84848632)
        del self.cfg["enbw_hz"]
        self.cfg.update(response_csv="response.csv", max_sensitivity_dbm=-80)
        (self.base/"response.csv").write_text("offset_hz,gain_db\n-100,0\n0,10\n300,0\n")
        r = self.solve()
        self.assertEqual(r["sampled_status"], "within")
        self.assertAlmostEqual(r["bandwidth"]["enbw_hz"], 220)

    def test_energy_per_bit(self):
        del self.cfg["required_snr_db"]
        self.cfg.update(required_eb_n0_db=7, bit_rate_bps=1e5)
        r = self.solve()
        self.assertAlmostEqual(r["required_snr_db"], -3)
        self.cfg["enbw_hz"] *= 2
        self.assertAlmostEqual(self.solve()["chains"]["first"]["sensitivity_dbm"],
                               r["chains"]["first"]["sensitivity_dbm"])

    def test_inconsistent_inputs(self):
        for key, value in [("source_k", -1), ("enbw_hz", 0), ("chains", {}),
                           ("response_csv", "other.csv"), ("required_eb_n0_db", 8)]:
            old = self.cfg.copy()
            self.cfg[key] = value
            self.solve(2)
            self.cfg = old
        self.cfg["stages"]["pad"]["nf_db"] = 3
        self.solve(2)
