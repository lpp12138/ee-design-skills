from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent/"scripts"))
import stub_em
sys.path.pop(0)


class FieldTests(unittest.TestCase):
    def samples(self, notch=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sweep.dat"
            path.write_text("".join(f"{15e9+i*50e6} " + ("1 0 0 0\n" if i == notch else "0 0 0 1\n")
                                    for i in range(321)))
            return stub_em.sweep(path)

    def test_comparison(self):
        ref = self.samples()
        cases = {key: stub_em.compare(self.samples(i), ref, depth) for key, i, depth in
                 [("coarse", 130, 1.4), ("fine", 135, 1.4), ("short", 203, 1.2)]}
        report = stub_em.evaluate(cases)
        self.assertEqual(report["errors"], [])
        self.assertEqual(cases["fine"]["notch_ghz"], 21.75)
        self.assertAlmostEqual(cases["fine"]["ideal_ghz"], 26.76718375)
        cases["fine"]["max_power_error"] = .2
        cases["coarse"]["notch_ghz"] = 20
        cases["short"] = stub_em.compare(self.samples(0), ref, 1.2)
        self.assertEqual(len(stub_em.evaluate(cases)["errors"]), 4)

    def test_incomplete_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"sweep.dat"
            for text in ("15000000000 0 0 1 0", "15000000000 0 0 nan 0", "123 0 0 1 0"):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    stub_em.sweep(path)
        with self.assertRaises(ValueError):
            stub_em.compare(self.samples(), self.samples()[1:], 1.4)
