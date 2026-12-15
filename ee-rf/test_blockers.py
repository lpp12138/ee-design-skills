import json
import math
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class BlockerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.rx = dict(source_k=290, enbw_hz=1e6, required_snr_db=10,
                       stages={"amp": dict(gain_db=0, nf_db=3)}, chains={"rx": ["amp"]})
        self.stage = dict(iip3_dbm=0, input_p1db_dbm=-10, rejection_db=[0, 0])
        self.tones = [dict(offset_hz=5e6, power_dbm=-30), dict(offset_hz=10e6, power_dbm=-30)]
        self.cfg = dict(receiver="rx.json", tones=self.tones, half_channel_hz=5e5,
                        min_below_noise_db=6, min_headroom_db=10, stages={"amp": self.stage})

    def solve(self, code=1, example=False):
        (self.base/"rx.json").write_text(json.dumps(self.rx))
        path = self.base/"test.json"
        path.write_text(json.dumps(self.cfg))
        if example:
            path = ROOT / "assets/blockers.json"
        proc = subprocess.run([sys.executable, ROOT / "scripts/blockers.py", path],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_topology(self):
        r = self.solve(example=True)
        self.assertEqual(r["failed"], ["lna_first"])
        self.assertEqual(r["product_offsets_hz"], [0, 15e6])
        self.assertAlmostEqual(r["chains"]["filter_first"]["im3_margin_db"], 45.74250564)
        self.assertAlmostEqual(r["chains"]["lna_first"]["common_tone_margin_db"], -6.19387853)

    def test_unequal_tones_against_spice(self):
        text = subprocess.check_output(["ngspice", "-n", "-b", ROOT / "assets/two-tone.cir"], text=True)
        peaks = {name: float(val) for name, val in re.findall(r"peak_(low|high)\s*=\s*(\S+)", text)}
        self.assertEqual(set(peaks), {"low", "high"}, text)
        self.tones[1]["power_dbm"] = -30-20*math.log10(2)
        for offsets, side in [([5e6, 10e6], "low"), ([-10e6, -5e6], "high")]:
            for row, f in zip(self.tones, offsets):
                row["offset_hz"] = f
            actual = self.solve()["chains"]["rx"]["im3_upper_dbm"]
            self.assertGreater(peaks[side], 0)
            self.assertAlmostEqual(actual, 10*math.log10(peaks[side]**2/100*1000), delta=.03)

    def test_coherent_sum_and_backoff(self):
        self.rx["chains"]["rx"] *= 2
        r = self.solve()["chains"]["rx"]
        self.assertAlmostEqual(r["im3_upper_dbm"], -90+20*math.log10(2))
        self.assertAlmostEqual(r["min_headroom_db"], 20-10*math.log10(2))
        self.assertAlmostEqual(r["min_peak_headroom_db"], 20-20*math.log10(2))
        for tone in self.tones:
            tone["power_dbm"] += r["common_tone_margin_db"]-.1
        self.assertAlmostEqual(self.solve(0)["chains"]["rx"]["im3_margin_db"], .3)

    def test_no_inband_spur_still_checks_compression(self):
        self.tones[1]["offset_hz"] = 14e6
        r = self.solve(0)
        self.assertIsNone(r["chains"]["rx"]["im3_upper_dbm"])
        self.cfg["min_headroom_db"] = 0
        self.stage["input_p1db_dbm"] = -26
        r = self.solve()
        self.assertTrue(r["incomplete"])
        self.assertGreater(r["chains"]["rx"]["min_headroom_db"], 0)

    def test_bad_data(self):
        self.tones[0]["offset_hz"] = 0
        self.solve(2)
        self.tones[0]["offset_hz"] = 5e6
        self.stage["rejection_db"] = [0]
        self.solve(2)
        self.stage["rejection_db"] = [0, 0]
        del self.stage["iip3_dbm"]
        self.solve(2)
