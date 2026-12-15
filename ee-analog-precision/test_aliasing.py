import cmath
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class AliasTests(unittest.TestCase):
    def measure(self, data, args, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            if isinstance(data, str):
                path = Path(tmp, "capture.csv")
                path.write_text("hz,nv_sqrt_hz\n"+data)
            else:
                path = data
            p = subprocess.run([sys.executable, ROOT/"scripts/aliasing.py", path, *args.split()],
                               cwd=tmp, text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout[:250])
            self.assertNotIn("Traceback", p.stderr)
            if code != 2:
                return json.loads(p.stdout)

    def test_sampled_tones_dft(self):
        # Each independent tone represents a 1 Hz bin at 1 uV/sqrt(Hz).
        # Sample in time and sum variances of bins selected by the digital DFT.
        variance = 0
        for f in range(1, 16):
            samples = [math.sqrt(2)*math.cos(2*math.pi*f*n/8+.43) for n in range(8)]
            for k in (1, 2):
                coeff = sum(x*cmath.exp(-2j*math.pi*k*n/8) for n, x in enumerate(samples))/8
                variance += 2*abs(coeff)**2
        result = self.measure("0,1000\n16,1000", "--sample-hz 8 --band-hz 0.5 2.5")
        row = result["cases"]["spectrum"][0]
        self.assertAlmostEqual(variance, 8)
        self.assertAlmostEqual(row["total_rms_uv"]**2, variance)
        self.assertAlmostEqual(row["folded_variance_fraction"], .75)

    def test_full_nyquist_conserves_power(self):
        row = self.measure("0,0\n4,2000\n11,2000", "--sample-hz 8 --band-hz 0 4")["cases"]["spectrum"][0]
        self.assertAlmostEqual(row["total_rms_uv"]**2, 2*4+7*4)
        self.assertEqual([x["band_hz"] for x in row["intervals"]], [[0,4], [4,8], [8,11]])

    def test_clipping_and_zero_baseline(self):
        result = self.measure("0,0\n4,0\n6,2000", "--sample-hz 8 20 --band-hz 0 3")
        a, b = result["cases"]["spectrum"]
        self.assertAlmostEqual(a["folded_rms_uv"]**2, 3)
        self.assertIsNone(a["increase_db"])
        self.assertEqual(b["total_rms_uv"], 0)
        self.assertIsNone(b["largest_image"])

    def test_rate_comparison(self):
        r = self.measure(ROOT/"assets/noise.json",
                         "--sample-hz 20000 100000 --band-hz 1 4000 --max-rms-uv 15", 1)
        slow, fast = r["cases"]["sensor"]
        self.assertEqual(slow["direct_rms_uv"], fast["direct_rms_uv"])
        self.assertEqual(slow["sampled_status"], "over")
        self.assertEqual(fast["sampled_status"], "within")
        self.assertAlmostEqual(slow["folded_variance_fraction"], .55676, places=4)
        self.assertEqual(slow["largest_image"]["zone"], 2)

    def test_invalid_inputs(self):
        for data in ("0,1\n5,-1", "1,1\n4,2", "0,1\n5,nan", "0,1\n0,2"):
            self.measure(data, "--sample-hz 10 --band-hz 0 5", 2)
        self.measure("0,1\n6,2", "--sample-hz 10 --band-hz 0 6", 2)
