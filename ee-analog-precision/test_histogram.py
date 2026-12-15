import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
RAMP = (ROOT / "assets/ramp.csv").read_text()


class HistogramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_case(self, text, *opts, code=0, bits=4, source="ramp", hits=100):
        data = self.dir / "capture.csv"
        data.write_text(text)
        cmd = [sys.executable, ROOT / "scripts/histogram.py", data, "--bits", str(bits),
               "--stimulus", source, "--min-expected-hits", str(hits), *opts]
        proc = subprocess.run(cmd, cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        self.assertEqual(data.read_text(), text)
        if code == 2:
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stderr
        return json.loads(proc.stdout)

    def test_ramp_endpoint_and_transition_identity(self):
        r = self.run_case(RAMP, "--max-abs-dnl", ".8", "--max-abs-inl", ".5",
                          "--require-all-codes", "--csv", "edges.csv", code=1)
        self.assertEqual(r["failed"], ["dnl", "zero_hit_codes"])
        self.assertEqual(r["dnl"]["min"], {"code": 7, "lsb": -1})
        self.assertEqual(r["inl"]["margin_lsb"], 0)
        self.assertEqual(r["zero_hit_ranges"], [[7, 7]])
        with (self.dir/"edges.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 15)
        self.assertEqual(rows[-1]["dnl_lsb"], "")
        self.assertAlmostEqual(sum(float(x["dnl_lsb"]) for x in rows[:-1]), 0)
        for a, b in zip(rows, rows[1:]):
            self.assertAlmostEqual(float(b["inl_lsb"])-float(a["inl_lsb"]), float(a["dnl_lsb"]))

    def test_signed_raw_and_repeated_counts(self):
        raw = "index,code\n" + "".join(f"{i},{i%8-4}\n" for i in range(800))
        r = self.run_case(raw, "--signed", "--require-all-codes", bits=3)
        self.assertEqual(r["sampled_status"], "within")
        self.assertEqual(r["dnl"]["max_abs_lsb"], 0)
        split = "code,count\n"+"".join(f"{i},40\n{i},60\n" for i in range(-4,4))
        self.assertEqual(self.run_case(split, "--signed", bits=3)["inl"], r["inl"])

    def test_ideal_sine_raw_samples(self):
        # Phase sweep through an independent ideal quantizer with endpoint saturation.
        n = 65536
        values = (int(8 + 7.9*math.sin(2*math.pi*(i+.5)/n)) for i in range(n))
        raw = "code\n"+"".join(f"{v}\n" for v in values)
        r = self.run_case(raw, "--max-abs-inl", ".002", "--max-abs-dnl", ".002", source="sine")
        self.assertLess(r["expected_hits"], n/16)
        self.assertEqual(r["sampled_status"], "within")
        self.assertGreater(self.run_case(raw)["dnl"]["max_abs_lsb"], .1)

    def test_insufficient_coverage(self):
        r = self.run_case(RAMP, "--require-all-codes", code=3, hits=1001)
        self.assertIsNone(r["dnl"])
        self.assertEqual(r["expected_hits"], 1000)
        for text in ("code\n", "code\n0\n1\n", "code\n0\n15\n"):
            self.assertTrue(self.run_case(text, code=3)["incomplete"])

    def test_sparse_requires_explicit_zero_policy(self):
        sparse = RAMP.replace("7,0\n", "")
        self.assertIsNone(self.run_case(sparse, code=3)["zero_hit_codes"])
        self.assertEqual(self.run_case(sparse, "--sparse")["dnl"], self.run_case(RAMP)["dnl"])
        grouped = "code,count\n0,12\n1,1800\n14,2400\n15,16\n"
        summary = self.run_case(grouped, "--sparse")
        full = self.run_case(grouped, "--sparse", "--csv", "all.csv")
        self.assertEqual(summary, full)
        self.assertEqual(summary["zero_hit_ranges"], [[2,13]])

    def test_bad_inputs(self):
        for text in ("code\n-1\n", "code,count\n2,-1\n", "code\n3.5\n", "index\n1\n"):
            self.run_case(text, code=2)
        self.run_case(RAMP, "--csv", "capture.csv", code=2)
