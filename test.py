"""Exercise the published CLI, including deliberate limit violations."""
import json
import re
import subprocess
import unittest


class Examples(unittest.TestCase):
    def check_trace(self, mode, name, args, status, expected):
        p = subprocess.run(["uv", "run", "ee-sim-verify/scripts/check.py", mode,
                            "ee-sim-verify/assets/" + name, *args.split()],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, status, p.stderr)
        if status != 2:
            r = json.loads(p.stdout)
            self.assertAlmostEqual(r["maximum"], expected, delta=abs(expected)*0.01)
            self.assertEqual(r["sampled_status"], ["within", "over"][status])

    def test_examples(self):
        for case in [
            ("spice", "line.cir", "--limit 1.2", 1, 1.5865),
            ("spice", "pdn.cir", "--limit 0.1", 1, 0.48668),
            ("spice", "settle.cir", "--target 1 --lo 1e-6 --limit 0.00012207", 0, 4.5664e-5),
            ("rf", "demo.s1p", "--limit -10", 1, -7.9588),
            ("rf", "demo.s1p", "--lo 2e9", 2, None),
            ("emi", "demo.csv", "", 1, 2),
        ]:
            with self.subTest(case=case):
                self.check_trace(*case)

    def test_damping(self):
        out = subprocess.check_output(["ngspice", "-n", "-b", "ee-power-emi/assets/filter.cir"],
                                      text=True)
        for key, expected in [("bare_peak", 4.60), ("damp_peak", 0.441)]:
            val = re.search(key + r"\s*=\s*(\S+)", out)
            self.assertAlmostEqual(float(val[1]), expected, delta=0.01)


if __name__ == "__main__":
    unittest.main()
