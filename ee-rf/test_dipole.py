"""Check the postprocessor locally. The openems CI job runs the solver."""
from pathlib import Path
import tempfile
import unittest

from scripts.dipole import summarize


class DipoleTests(unittest.TestCase):
    def test_impedance(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp, "strip.s1p")
            with trace.open("w") as f:
                print("! synthetic\n# Hz S RI R 50", file=f)
                for i in range(241):
                    print(i+1, "-0.2 -0.4" if i == 17 else "0.8 0", file=f)
            result = summarize(trace)
            self.assertFalse(result["at_edge"])
            self.assertEqual(result["minimum_hz"], 18)
            self.assertAlmostEqual(result["resistance_at_min_ohm"], 25)
            self.assertAlmostEqual(result["reactance_at_min_ohm"], -25)
            self.assertAlmostEqual(result["minimum_db"], -6.9897, places=4)

    def test_interrupted_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp, "strip.s1p")
            trace.write_text("# Hz S RI R 50\n100 0 0\n")
            with self.assertRaises(ValueError):
                summarize(trace)
