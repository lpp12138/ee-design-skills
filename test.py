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

    def test_two_port(self):
        for parameter, expected in [("S11", -13.9794), ("S12", -33.9794),
                                    ("S21", -1.9382), ("S22", -10.4576)]:
            with self.subTest(parameter=parameter):
                self.check_trace("rf", "forward.s2p", f"--parameter {parameter} --limit 0",
                                 0, expected)
        self.check_trace("rf", "demo.s1p", "--parameter S21", 2, None)

    def test_window(self):
        cmd = ["uv", "run", "ee-sim-verify/scripts/check.py", "rf",
               "ee-sim-verify/assets/forward.s2p", "--parameter", "s21"]
        p = subprocess.run(cmd + ["--lower", "-3", "--limit", "-2"], capture_output=True)
        self.assertEqual(p.returncode, 1)
        report = json.loads(p.stdout)
        self.assertEqual(report["sampled_status"], "under")
        self.assertEqual(report["violations"], 3)
        self.assertEqual(report["worst_at"], 200e6)
        self.assertAlmostEqual(report["margin"], -3.0206, places=4)
        self.assertEqual(report["parameter"], "S21")
        self.check_trace("emi", "demo.csv", "--lower -6 --limit 2", 0, 2)
        self.check_trace("emi", "demo.csv", "--lower 2 --limit 1", 2, None)
        self.check_trace("emi", "demo.csv", "--limit nan", 2, None)

    def test_damping(self):
        out = subprocess.check_output(["ngspice", "-n", "-b", "ee-power-emi/assets/filter.cir"],
                                      text=True)
        for key, expected in [("bare_peak", 4.60), ("damp_peak", 0.441)]:
            val = re.search(key + r"\s*=\s*(\S+)", out)
            self.assertAlmostEqual(float(val[1]), expected, delta=0.01)


if __name__ == "__main__":
    unittest.main()
