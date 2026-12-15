"""Check the postprocessor locally. The openems CI job runs the solver."""
from pathlib import Path
import tempfile
import unittest

from scripts.dipole import far_field, summarize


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

    def test_power_reference_planes(self):
        with tempfile.TemporaryDirectory() as tmp:
            power = Path(tmp, "power.dat")
            power.write_text("10 8 5 2")
            report = far_field(power, 2.2e9)
            self.assertEqual(report["radiation_efficiency"], .625)
            self.assertEqual(report["total_efficiency"], .5)
            self.assertAlmostEqual(report["peak_realized_gain_dbi"], 0)
            power.write_text("10 0 5 2")
            with self.assertRaises(ValueError):
                far_field(power, 2.2e9)

    def test_interrupted_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp, "strip.s1p")
            trace.write_text("# Hz S RI R 50\n100 0 0\n")
            with self.assertRaises(ValueError):
                summarize(trace)
