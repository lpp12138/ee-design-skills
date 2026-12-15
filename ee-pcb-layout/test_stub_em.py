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
            path.write_text("".join(f"{15e9+i*50e6} " + ("1 0 0 0 0 0\n" if i == notch else "0 0 0 1 0 0\n")
                                    for i in range(321)))
            data = stub_em.sweep(path)
            return stub_em.scatter(data, data)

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
            for text in ("15000000000 0 0 1 0 0 0", "15000000000 0 0 nan 0 0 0", "123 0 0 1 0 0 0"):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    stub_em.sweep(path)
        with self.assertRaises(ValueError):
            stub_em.compare(self.samples(), self.samples()[1:], 1.4)

    def test_asymmetric_network_with_passive_incidence(self):
        a, b, c, d = .1j, .72-.2j, -.3+.2j, .05
        p, q = .03+.04j, -.06j
        forward = [(15e9, a+c*p, b+d*p, p)]
        reverse = [(15e9, d+b*q, c+a*q, q)]
        rows = stub_em.scatter(forward, reverse)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"asym.s2p"
            stub_em.write_network(path, rows, .025, 1.4)
            lines = path.read_text().splitlines()
            self.assertEqual(lines[1], "# Hz S RI R 50")
            values = list(map(float, lines[2].split()))
            self.assertEqual(len(values), 9)
            for i, expected in enumerate([a, b, c, d]):
                self.assertAlmostEqual(complex(*values[1+2*i:3+2*i]), expected)
        self.assertAlmostEqual(stub_em.diagnostics(rows)["max_reciprocity_error"], abs(b-c))

    def test_orthogonality_and_singular_incidence(self):
        excitation = [(1, 2**-.5, 2**-.5, 0)]
        rows = stub_em.scatter(excitation, excitation)
        self.assertAlmostEqual(rows[0][6], 1)
        self.assertAlmostEqual(stub_em.diagnostics(rows)["max_unitarity_error"], 1)
        with self.assertRaises(ValueError):
            stub_em.scatter([(1, 1, 0, 1)], [(1, 1, 0, 1)])
        with self.assertRaises(ValueError):
            stub_em.scatter(excitation, [(2, 1, 0, 0)])
