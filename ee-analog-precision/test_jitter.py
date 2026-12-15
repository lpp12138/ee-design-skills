import cmath
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class JitterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/jitter.json").read_text())
        self.csv = (ROOT/"assets/clock.csv").read_text()

    def solve(self,code=1):
        path = self.tmp/"jitter.json"
        path.write_text(json.dumps(self.cfg))
        (self.tmp/"clock.csv").write_text(self.csv)
        p = subprocess.run([sys.executable,ROOT/"scripts/jitter.py",path],cwd=ROOT,
                           text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_analog_frequency_and_inverse_budget(self):
        d = self.solve()
        self.assertAlmostEqual(d["clock_fs"],288.18779866)
        self.assertAlmostEqual(sum(x["variance_fraction"] for x in d["segments"]),1)
        high = d["cases"]["if"]
        self.assertEqual(high["alias_hz"],55e6)
        self.assertAlmostEqual(high["combined_snr_db"],68.715123726)
        self.assertAlmostEqual(d["cases"]["baseband"]["jitter_snr_db"]-high["jitter_snr_db"],
                               20*math.log10(18))
        limit = math.hypot(high["clock_allowance_fs"],100,65)
        self.assertAlmostEqual(-10*math.log10(1e-8+(math.tau*180e6*limit*1e-15)**2),75)
        self.cfg["cases"].pop("if")
        self.solve(0)

    def test_clipped_power_laws(self):
        self.cfg["band_hz"] = [2000,8000]
        self.cfg["cases"].pop("if")
        for level,expected in [(-120,6000e-12),(-130,1e-9*math.log(4)),(-140,1e-6*(1/2000-1/8000))]:
            self.csv = f"offset_hz,ssb_dbc_hz\n1000,-120\n10000,{level}\n"
            d = self.solve(0)
            self.assertAlmostEqual(d["integrated_ssb_dbc"],10*math.log10(expected))
            self.assertAlmostEqual(d["phase_rms_rad"],math.sqrt(2*expected))

    def test_clock_pm_against_sampled_tone(self):
        high = self.solve()["cases"]["if"]
        line = high["sidebands"][0]
        # Directly modulate the sample times. 1250 points give 100 kHz spacing.
        n = 1250
        beta = 2*10**(line["clock_ssb_dbc"]/20)
        t = [(i+beta*math.sin(math.tau*i/n)/math.tau)/125e6 for i in range(n)]
        signal = [math.cos(math.tau*180e6*x) for x in t]
        def amp(freq):
            return abs(sum(v*cmath.exp(-1j*math.tau*freq*i/125e6) for i,v in enumerate(signal)))
        for f in [line["lower_hz"],line["upper_hz"]]:
            self.assertAlmostEqual(20*math.log10(amp(f)/amp(high["alias_hz"])),line["adc_ssb_dbc"],delta=.001)

    def test_random_timing_errors(self):
        d = self.solve()
        rng = random.Random(283)
        power,error = 0.,0.
        for i in range(50000):
            angle = math.tau*(i*180%125)/125
            delta = math.tau*180e6*rng.gauss(0,d["total_fs"]*1e-15)
            power += math.cos(angle)**2
            error += (math.cos(angle+delta)-math.cos(angle))**2
        self.assertAlmostEqual(10*math.log10(power/error),d["cases"]["if"]["jitter_snr_db"],delta=.12)

    def test_spur_separation_and_no_budget(self):
        original = self.solve()
        self.cfg["spurs"] = [dict(offset_hz=10e6,ssb_dbc=-100)]
        d = self.solve()
        self.assertTrue(d["cases"]["baseband"]["sideband_collision"])
        self.assertEqual(d["total_fs"],original["total_fs"])
        self.cfg["cases"]["if"]["other_snr_db"] = 74
        self.assertIsNone(self.solve()["cases"]["if"]["clock_allowance_fs"])

    def test_invalid(self):
        self.cfg["band_hz"] = [1,1000]
        self.solve(2)
        self.cfg["band_hz"] = [1000,10000]
        self.csv = "offset_hz,ssb_dbc_hz\n1000,-120\n1000,-100\n10000,-130\n"
        self.solve(2)
        self.csv = "offset_hz,ssb_dbc_hz\n1000,-120\n10000,-130\n"
        self.cfg["cases"]["if"]["input_hz"] = 125e6
        self.solve(2)
