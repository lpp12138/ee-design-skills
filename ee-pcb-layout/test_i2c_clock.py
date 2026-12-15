import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


def waveform(high=600, low=1300, rise=300, fall=300, cycles=2):
    """Exact crossing timestamps in ns. Drive both SDA edges before the first clock."""
    rows = ["time_s,scl_v,sda_v", "0,0,0", "100e-9,0,1.65", "200e-9,0,3.3",
            "300e-9,0,1.65", "400e-9,0,0"]
    period = rise + high + fall + low
    for i in range(cycles):
        r = 1000 + i * period
        f = r + rise + high
        for t, v in [(r-100, 0), (r, .99), (r+rise/2, 1.65), (r+rise, 2.31),
                     (r+rise+100, 3.3), (f, 2.31), (f+fall/2, 1.65),
                     (f+fall, .99), (f+fall+100, 0)]:
            rows.append(f"{t}e-9,{v},0")
    return "\n".join(rows)


class ClockTests(unittest.TestCase):
    def measure(self, text, code):
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp, "capture.csv")
            capture.write_text(text)
            p = subprocess.run([sys.executable, ROOT / "scripts/i2c.py", ASSETS / "i2c.json",
                                "--scope", capture, "--vdd", "3.3", "--clock"],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout)
            return json.loads(p.stdout)

    def test_short_high_despite_correct_frequency(self):
        report = self.measure((ASSETS / "i2c-clock.csv").read_text(), 1)
        self.assertFalse(report["incomplete"])
        for channel in report["scope"].values():
            for edge in channel.values():
                self.assertEqual(edge["status"], "within")
        clock = report["clock"]
        self.assertEqual(clock["period"]["count"], 2)
        self.assertAlmostEqual(clock["max_hz"], 400000)
        self.assertEqual(clock["period"]["status"], "within")
        self.assertAlmostEqual(clock["period"]["at_s"] * 1e9, 1200)
        self.assertEqual(clock["low"]["status"], "within")
        self.assertAlmostEqual(clock["low"]["minimum_ns"], 1700)
        self.assertEqual(clock["high"]["status"], "over")
        self.assertAlmostEqual(clock["high"]["minimum_ns"], 500)
        self.assertAlmostEqual(clock["high"]["at_s"] * 1e9, 3100)

    def test_exact_limits(self):
        clock = self.measure(waveform(), 0)["clock"]
        for name, limit in (("high", 600), ("low", 1300), ("period", 2500)):
            self.assertAlmostEqual(clock[name]["minimum_ns"], limit)
            self.assertAlmostEqual(clock[name]["limit_ns"], limit)
            self.assertEqual(clock[name]["status"], "within")

    def test_fast_with_valid_high_and_low(self):
        clock = self.measure(waveform(rise=200, fall=100), 1)["clock"]
        self.assertAlmostEqual(clock["max_hz"], 1e9/2200)
        self.assertEqual(clock["period"]["status"], "over")
        self.assertEqual(clock["high"]["status"], "within")
        self.assertEqual(clock["low"]["status"], "within")

    def test_short_low(self):
        clock = self.measure(waveform(high=800, low=1200), 1)["clock"]
        self.assertEqual(clock["low"]["status"], "over")
        self.assertAlmostEqual(clock["low"]["minimum_ns"], 1200)
        self.assertEqual(clock["period"]["status"], "within")

    def test_one_pulse_is_not_a_period(self):
        report = self.measure(waveform(cycles=1), 3)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["clock"]["period"]["count"], 0)
        self.assertIsNone(report["clock"]["max_hz"])
        self.assertEqual(report["clock"]["period"]["status"], "unconfirmed")

    def test_coarse_and_aborted_edges_break_period(self):
        for damaged in (
            waveform().replace("3650.0e-9,1.65,0\n", ""),
            waveform().replace("3400e-9,0,0", "3100e-9,1.65,0\n3400e-9,0,0"),
        ):
            with self.subTest(capture=damaged):
                report = self.measure(damaged, 3)
                self.assertTrue(report["incomplete"])
                self.assertEqual(report["clock"]["interruptions"], 1)
                self.assertEqual(report["clock"]["period"]["count"], 0)

    def test_keep_violation_despite_later_gap(self):
        damaged = waveform(high=500, low=1500).replace("3750.0e-9,1.65,0\n", "")
        report = self.measure(damaged, 1)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["clock"]["high"]["status"], "over")
        self.assertEqual(report["clock"]["period"]["count"], 0)
