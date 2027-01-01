import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "assets/delay.s2p"


class DelayTests(unittest.TestCase):
    def check_trace(self, *args, data=None, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            path = DEMO
            if data:
                path = Path(tmp) / "trace.s2p"
                path.write_text(data)
            run = subprocess.run(["uv", "run", ROOT / "scripts/group_delay.py", path,
                                  "--floor-db", "-50", "--phase-error-deg", "1",
                                  "--bound-ns", "20", *args], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def test_wrap_and_uncertainty(self):
        r = self.check_trace("--max-ripple-ns", "5", code=1)
        self.assertEqual(r["status"], "uncertain")
        self.assertAlmostEqual(r["ripple_ns"], 4)
        self.assertAlmostEqual(r["ripple_range_ns"][1], 4 + 10/9)
        self.assertEqual(r["max_delay"]["center_hz"], 1015e6)
        self.assertAlmostEqual(r["windows"][0]["delay_ns"], 10)

    def test_reverse(self):
        r = self.check_trace("--trace", "S12", "--max-ripple-ns", "2")
        self.assertEqual(r["status"], "within")
        self.assertAlmostEqual(r["min_delay"]["delay_ns"], 5)

    def test_over(self):
        self.assertEqual(self.check_trace("--max-ripple-ns", "2", code=1)["status"], "over")

    def test_aperture_exceeds_half_cycle(self):
        r = self.check_trace("--intervals", "3", "--bound-ns", "40",
                             data=DEMO.read_text().replace("0.8 -150", "0.8 30")
                             .replace("0.8 174", "0.8 -78").replace("0.8 130.8", "0.8 174")
                             .replace("0.8 102", "0.8 66").replace("0.8 66 0.5 -72", "0.8 -42 0.5 -72"))
        self.assertAlmostEqual(r["windows"][0]["delay_ns"], 30)
        self.assertAlmostEqual(r["windows"][0]["error_ns"], 5/27)

    def test_dropouts_break_windows(self):
        for mag in ("0", "0.001"):
            r = self.check_trace("--intervals", "2", code=1,
                                 data=DEMO.read_text().replace("0.8 130.8", mag + " 130.8"))
            self.assertEqual(r["windows"], [])
            self.assertEqual(len(r["rejected_steps"]), 2)
            self.assertEqual(r["rejected_steps"][0]["reason"], "low_magnitude")

    def test_ambiguous_despite_small_apparent_angle(self):
        r = self.check_trace("--bound-ns", "50", "--phase-error-deg", "0", code=1)
        self.assertEqual(r["windows"], [])
        self.assertEqual(r["rejected_steps"][0]["reason"], "ambiguous_step")

    def test_inconsistent(self):
        r = self.check_trace("--bound-ns", "11", code=1)
        self.assertEqual(r["rejected_steps"][0]["reason"], "inconsistent_bound")
        self.assertIsNone(r["ripple_ns"])
        self.assertEqual(len(r["windows"]), 3)

    def test_irregular(self):
        r = self.check_trace(data=DEMO.read_text().replace("1040", "1045"), code=1)
        self.assertEqual(r["status"], "mixed_aperture")
        self.assertEqual(r["windows"][-1]["aperture_hz"], 15e6)
        self.assertIsNone(r["ripple_ns"])

    def test_single_window(self):
        self.assertIsNone(self.check_trace("--intervals", "4", code=1)["ripple_ns"])

    def test_invalid(self):
        for option, value in [("--intervals", "5"), ("--bound-ns", "nan"),
                              ("--phase-error-deg", "-1"), ("--max-ripple-ns", "inf")]:
            self.check_trace(option, value, code=2)
