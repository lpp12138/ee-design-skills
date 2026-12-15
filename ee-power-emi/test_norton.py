import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class NortonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        with (ASSETS/"norton.csv").open() as f:
            self.rows = list(csv.DictReader(f))

    def write(self, name, rows):
        with (self.tmp/name).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def fit(self, code=0, spread=2, capture="input.csv"):
        self.write("input.csv", self.rows)
        run = subprocess.run(["uv", "run", ROOT/"scripts/norton.py", capture, "--reference", "ref",
                              "--min-spread-uv", str(spread), "--max-error-uv", "1", "--export", "out.csv"],
                             cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout[:300])
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def replay(self):
        run = subprocess.run(["uv", "run", ROOT/"scripts/choke.py", ASSETS/"choke.json", "--capture", "out.csv"],
                             cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1, run.stderr)
        return json.loads(run.stdout)

    def test_circuit_and_impedance(self):
        subprocess.run(["ngspice", "-n", "-b", ASSETS/"norton.cir"], check=True,
                       cwd=self.tmp, capture_output=True)
        lines = (self.tmp/"norton.dat").read_text().splitlines()
        report = self.fit()
        self.assertEqual(report["accepted"], 3)
        for i, (row, line) in enumerate(zip(report["tones"], lines, strict=True)):
            hz, *v = map(float, line.split())
            self.assertAlmostEqual(hz, row["hz"])
            for j, sample in enumerate(self.rows[4*i:4*i+4]):
                for k, key in enumerate(("v1_re_v","v1_im_v","v2_re_v","v2_im_v")):
                    self.assertAlmostEqual(float(sample[key]), v[4*j+k], delta=5.001e-8)
            for mode, g, cap in [("cm", .01, 1e-9), ("dm", .2, 5e-9)]:
                measured = complex(row[mode]["z_re"], row[mode]["z_im"])
                self.assertLess(abs(measured*(g+2j*math.pi*hz*cap)-1), .003)
        self.assertAlmostEqual(report["worst"]["error_uv"], .0893158165)
        self.assertAlmostEqual(self.replay()["worst"]["peak_dbuv"], 59.83557953)

    def test_phase_shift_in_check_only(self):
        before = self.fit()
        for num in ("v1", "v2"):
            a, b = num+"_re_v", num+"_im_v"
            self.rows[3][a], self.rows[3][b] = -float(self.rows[3][b]), self.rows[3][a]
        after = self.fit(1)
        self.assertEqual(before["tones"][0]["dm"], after["tones"][0]["dm"])
        self.assertEqual(after["accepted"], 2)
        self.assertEqual(self.replay()["skipped"], [{"hz": 800000, "reason": "over"}])

    def test_missing_and_weak(self):
        self.assertEqual(self.fit(3, spread=22)["accepted"], 1)
        self.rows = self.rows[:3]
        self.assertIn("need_independent_load", self.fit(3)["tones"][0]["reasons"])
        self.rows = self.rows[:1]
        self.assertIn("need_distinct_fit_loads", self.fit(3)["tones"][0]["reasons"])
        self.rows.append(self.rows[0])
        self.fit(2)

    def test_repeated_check_load(self):
        self.rows = self.rows[:4]
        for k in self.rows[0]:
            if k.startswith("load_"):
                self.rows[3][k] = self.rows[0][k]
        self.assertIn("rc_repeats_fit_load", self.fit(3)["tones"][0]["reasons"])

    def test_multiple_capture_files(self):
        expected = self.fit()
        config = {}
        for i, sample in enumerate(self.rows[:4]):
            name = sample["state"]
            records = [dict(status="ok", **row) for row in self.rows[i::4]]
            config[name] = dict(capture=name+".csv", role=sample["role"], load_minus=[sample["load_minus_re"], 0])
            for r in records:
                for k in ("role", "state", "load_minus_re", "load_minus_im"):
                    del r[k]
            self.write(name+".csv", records)
        (self.tmp/"states.json").write_text(json.dumps(config))
        self.assertEqual(expected, self.fit(capture="states.json"))
        records[1]["status"] = "uncalibrated"
        self.write("rc.csv", records)
        self.assertEqual(self.fit(3, capture="states.json")["accepted"], 2)
