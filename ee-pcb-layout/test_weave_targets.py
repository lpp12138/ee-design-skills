import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class CalibrationTargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.svg = self.tmp/"plot.svg"
        self.cfg = json.loads((ASSETS/"weave.json").read_text())
        self.cfg["pairs"] = {"first": {}, "other": {"cases": self.cfg["cases"]}}

    def run_fit(self, *args, code=0, threshold=.1):
        src = self.tmp/"case.json"
        src.write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/weave_fit.py", src,
                               ASSETS/"weave_coupons.csv", "--case", "nominal",
                               "--max-error-ps", str(threshold), "--svg", self.svg, *args],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertEqual(json.loads(src.read_text()), self.cfg)
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_inherited_only(self):
        data = self.run_fit()
        self.assertEqual(data["applied_pairs"], ["first"])
        pairs = data["prediction"]["pairs"]
        self.assertAlmostEqual(pairs["first"]["installed"]["worst_abs_ps"], 9.68)
        self.assertAlmostEqual(pairs["other"]["installed"]["worst_abs_ps"], 10.4)
        self.assertIn("other", self.svg.read_text())

    def test_explicit_override(self):
        data = self.run_fit("--pair", "other")
        self.assertEqual(data["applied_pairs"], ["other"])
        self.assertAlmostEqual(data["prediction"]["pairs"]["first"]["installed"]["worst_abs_ps"], 10.4)
        self.assertAlmostEqual(data["prediction"]["pairs"]["other"]["installed"]["worst_abs_ps"], 9.68)

    def test_reject_shadowed_calibration(self):
        del self.cfg["pairs"]["first"]
        self.run_fit(code=2)
        self.run_fit("--pair", "unknown", code=2)
        self.assertFalse(self.svg.exists())

    def test_preserve_chart_when_check_failed(self):
        self.svg.write_text("prior")
        data = self.run_fit(code=1, threshold=.01)
        self.assertEqual(data["target_pairs"], ["first"])
        self.assertEqual(data["applied_pairs"], [])
        self.assertIsNone(data["prediction"])
        self.assertEqual(self.svg.read_text(), "prior")

    def test_layer_target(self):
        self.cfg = json.loads((ASSETS/"weave-layers.json").read_text())
        board = ASSETS/"pair.kicad_pcb"
        self.run_fit("--board", board, code=2)
        data = self.run_fit("--board", board, "--layer", "F.Cu")
        cases = data["prediction"]["installed"]["cases"]
        self.assertAlmostEqual(cases["nominal"]["layers"]["F.Cu"]["radius_ps"], .34040388677)
        self.assertAlmostEqual(cases["via_offset"]["layers"]["F.Cu"]["radius_ps"], .36819885760)
        self.assertEqual(cases["nominal"]["layers"]["B.Cu"], cases["via_offset"]["layers"]["B.Cu"])
        self.assertTrue(self.svg.exists())
