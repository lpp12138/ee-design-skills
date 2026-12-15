import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DATA = (ROOT / "assets/thermal-fit.csv").read_text()


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "measurements.csv"

    def fit(self, text=DATA, code=0):
        self.path.write_text(text)
        run = subprocess.run([sys.executable, ROOT / "scripts/thermal_fit.py", self.path],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def test_holdout_and_no_leakage(self):
        fit = self.fit()
        self.assertAlmostEqual(fit["max_error_c"], .2)
        self.assertAlmostEqual(fit["checks"][1]["predicted_c"], 47.8)
        changed = self.fit(DATA.replace(",48\n", ",58\n"))
        self.assertEqual(changed["fits"], fit["fits"])
        self.assertAlmostEqual(changed["max_error_c"], 10.2)
        self.assertEqual(len(fit["checks"]), 3)

    def test_board_weighting_and_extrapolation(self):
        # Extra probes at low power must not change the common slope.
        data = DATA.replace("26.5", "26.4").replace("43.1,20", "43.1,40")
        fit = self.fit(data+"low,fit,25,26.4,10,segment,1,27.2\n")
        self.assertEqual(fit["fits"]["board"]["fit_count"], 2)
        self.assertAlmostEqual(fit["board_k_w"], 149)
        self.assertTrue(all(row["extrapolated"] for row in fit["checks"]))

    def test_inadequate_measurements(self):
        for data in (DATA.replace("check", "fit"), DATA.replace("34.8", "30"),
                     DATA.replace("via,1.5", "via,0.5"), ""):
            result = self.fit(data, 3)
            self.assertTrue(result["issues"])
            self.assertIsNone(result["max_error_c"])

    def test_conflicting_or_invalid_measurements(self):
        for data in (DATA.replace("low,fit", "low,check", 1), DATA.replace("26.5", "nan"),
                     DATA.replace("segment,3,", "segment,11,")):
            self.fit(data, 2)

    def test_apply_to_board(self):
        config = json.loads((ROOT / "assets/thermal.json").read_text())
        config["thermal"] = {"ambient_c": 40}
        path = self.path.with_suffix(".json")
        path.write_text(json.dumps(config))
        cmd = ["uv", "run", ROOT / "scripts/irdrop.py", ROOT / "assets/supply.kicad_pcb",
               path, "--calibration", self.path]
        self.path.write_text(DATA)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertAlmostEqual(r["thermal"]["peak_c"], 46.78636, places=5)
        self.assertFalse(r["thermal"]["board_extrapolated"])
        self.assertEqual(sum(e["local_extrapolated"] for e in r["edges"]), 2)
        self.path.write_text("".join(s for s in DATA.splitlines(True) if ",via," not in s))
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertIn("via", json.loads(proc.stdout)["reason"])
