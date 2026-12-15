import csv
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SAMPLE = (ROOT / "assets/prescan.csv").read_text()


class PreScanTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "assets/prescan.json").read_text())

    def sweep(self, data=SAMPLE, reserve=3, expected=1):
        with tempfile.TemporaryDirectory() as tmp:
            source, profile, out = [Path(tmp, f) for f in ("raw.csv", "settings.json", "out.csv")]
            source.write_text(data, encoding="utf-8-sig")
            profile.write_text(json.dumps(self.cfg))
            out.write_text("stale result")
            p = subprocess.run([sys.executable, ROOT / "scripts/prescan.py", source, profile,
                                "--reserve-db", str(reserve), "--csv", out],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, expected, p.stderr)
            if not p.stdout:
                self.assertEqual(expected, 2)
                return None
            rows = list(csv.reader(io.StringIO(out.read_text())))
            self.assertEqual(rows[0][0], "Hz")
            self.rows = rows[1:]
            if expected == 1 and data == SAMPLE and reserve == 3:
                other = ROOT.parent / "ee-sim-verify/scripts/check.py"
                q = subprocess.run(["uv", "run", other, "emi", out, "--limit", "-3"],
                                   capture_output=True, text=True)
                self.assertEqual(q.returncode, 1, q.stderr)
                self.assertEqual(json.loads(q.stdout)["margin"], -6)
            return json.loads(p.stdout)

    def test_chain_and_discontinuity(self):
        r = self.sweep()
        self.assertEqual(r["worst"]["level"], 47)
        self.assertEqual(r["worst"]["signed_terms_db"]["preamp_gain"], -20)
        self.assertEqual(r["worst"]["limit"], 44)
        self.assertEqual(r["above_limit"], 1)
        self.assertEqual(r["below_reserve"], 1)
        self.assertAlmostEqual(float(self.rows[1][2]), 50-2*math.log2(1.5))

    def test_retest_order(self):
        r = self.sweep(reserve=6)
        self.assertEqual(r["above_limit"], 1)
        self.assertEqual(r["below_reserve"], 3)
        self.assertEqual([x["samples"] for x in r["retest"]], [2, 1])
        self.assertEqual(r["retest"][0]["peak"]["hz"], 60e6)

    def test_no_extrapolation(self):
        self.cfg["corrections"]["antenna_factor"][0][0] = 60e6
        r = self.sweep(expected=2)
        self.assertEqual(r["sampled_status"], "partial")
        self.assertEqual(len(self.rows), 5)
        self.assertEqual(r["unrated"][0]["missing"], ["antenna_factor"])
        self.cfg["limits"] = []
        self.assertIsNone(self.sweep(expected=2)["worst"])
        self.assertEqual(self.rows, [])

    def test_already_corrected(self):
        self.cfg.update(unit="dBuV", corrections={}, delimiter=";",
                        limits=[[30e6, 120e6, 50, 50, "linear"]])
        r = self.sweep(SAMPLE.replace(",", ";"), reserve=0, expected=0)
        self.assertEqual(r["worst"]["margin_db"], 0)
        self.assertEqual(r["sampled_status"], "within")

    def test_invalid_frequency_or_unit(self):
        self.assertIsNone(self.sweep(SAMPLE.replace("45,44", "30,44"), expected=2))
        self.cfg["unit"] = "dBuV"
        self.assertIsNone(self.sweep(expected=2))
