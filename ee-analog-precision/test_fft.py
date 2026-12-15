import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class SpectrumTests(unittest.TestCase):
    def run_fft(self, data=None, *, n=128, tone=19, args=(), code=0):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = ["uv", "run", ROOT / "scripts/fft.py", "--fs-hz", str(n), "--tone-hz", str(tone)]
            if data is not None:
                trace = Path(tmp, "adc.csv")
                trace.write_text("i,code\n"+"".join(f"{i},{v}\n" for i, v in enumerate(data)))
                cmd.extend([trace, "--index", "i"])
            proc = subprocess.run([*cmd, *args], text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code == 0:
                return json.loads(proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr

    def test_analytic_powers(self):
        for n in [127, 128]:
            t = [2*math.pi*i/n for i in range(n)]
            values = [3+math.sin(19*x)+.1*math.sin(38*x)+.01*math.cos(7*x) for x in t]
            r = self.run_fft(values, n=n, args=["--span", "4"])
            self.assertAlmostEqual(r["dc"], 3)
            self.assertAlmostEqual(r["snr_db"], 40)
            self.assertAlmostEqual(r["thd_dbc"], -20)
            self.assertAlmostEqual(r["sinad_db"], -10*math.log10(.0101))
            self.assertAlmostEqual(r["sfdr_dbc"], 20)
            self.assertAlmostEqual(r["tone_dbfs"], -20*math.log10(2))
            self.assertAlmostEqual(r["normalized_enob_bits"]-r["enob_bits"], 20*math.log10(2)/6.02)

    def test_nyquist_power(self):
        data = [math.sin(2*math.pi*19*i/128)+.01*(-1)**i for i in range(128)]
        r = self.run_fft(data)
        self.assertAlmostEqual(r["noise_rms"], .01)
        self.assertAlmostEqual(r["spur_hz"], 64)

    def test_fixture_and_alias(self):
        r = self.run_fft(n=256000, tone=205000, args=[ROOT/"assets/tone.csv", "--index", "index"])
        self.assertEqual(r["tone_hz"], 51000)
        self.assertEqual(r["harmonics"][1]["hz"], 103000)
        self.assertAlmostEqual(r["sinad_db"], 45.02536, places=4)

    def test_plan(self):
        r = self.run_fft(tone=20.2, args=["--plan-samples", "128"])
        self.assertEqual(r["suggested_hz"], 21)
        self.assertEqual(r["folded_bins"], [21, 42, 63, 44, 23])

    def test_invalid_capture(self):
        data = [math.cos(2*math.pi*16*i/128) for i in range(128)]
        self.assertIn("H4", self.run_fft(data, tone=16, code=2))
        self.assertIn("Noncoherent", self.run_fft(data, tone=16.1, code=2))
        self.assertIn("largest", self.run_fft(data, tone=17, code=2))
        self.assertIn("discontinuity", self.run_fft(args=[ROOT/"assets/tone.csv", "--index", "code"], code=2))
