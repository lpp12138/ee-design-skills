import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class CapacitorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.trace = ROOT / "assets/cap_current.csv"

    def analyze(self, *args, code=0):
        result = subprocess.run(["uv", "run", ROOT/"scripts/cap_current.py", self.trace, *args],
                                cwd=self.base, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def samples(self, values):
        self.trace = self.base/"current.csv"
        self.trace.write_text("time_s,current_a\n" + "".join(
            f"{k/len(values)},{v}\n" for k, v in enumerate(values)))

    def table(self, contents):
        path = self.base/"model.csv"
        path.write_text("hz,esr_mohm\n"+contents)
        return path

    def test_two_tones(self):
        data = self.analyze("--esr-table", ROOT/"assets/cap_esr.csv", "--max-rms-a", "1.5",
                            "--max-loss-mw", "50", code=1)
        self.assertEqual(data["exceeded"], ["loss_mw"])
        self.assertAlmostEqual(data["loss_mw"], 61.25)
        self.assertAlmostEqual(data["ac_rms_a"], math.sqrt(2.125))
        self.assertAlmostEqual(data["spectral_rms_a"], data["ac_rms_a"])
        self.assertEqual([b["hz"] for b in data["top_loss_bins"]], [1e6, 3e6])

    def test_nyquist_dc_and_buck_square(self):
        self.samples([3, -1]*8)
        data = self.analyze("--esr-mohm", "10", "--max-abs-dc-a", ".5", code=1)
        self.assertEqual(data["exceeded"], ["abs_dc_a"])
        self.assertEqual(data["loss_mw"], 40)
        self.assertEqual(data["dc_a"], 1)
        self.samples([3]*4 + [-1]*12)
        data = self.analyze("--esr-mohm", "20")
        self.assertAlmostEqual(data["spectral_rms_a"], 4*math.sqrt(.25*.75))
        self.assertAlmostEqual(data["loss_mw"], 60)

    def test_odd_last_bin_log_interpolation(self):
        self.samples([math.sin(2*math.pi*4*k/9) for k in range(9)])
        data = self.analyze("--esr-table", self.table("2,10\n8,30\n"))
        self.assertAlmostEqual(data["loss_mw"], 10)
        self.assertAlmostEqual(data["top_loss_bins"][0]["esr_mohm"], 20)

    def test_missing_band_and_known_overload(self):
        table = self.table("500000,30\n1000000,30\n")
        for limit, code in [(65, 3), (55, 1)]:
            data = self.analyze("--esr-table", table, "--max-loss-mw", str(limit), code=code)
            self.assertTrue(data["incomplete"])
            self.assertIsNone(data["loss_mw"])
            self.assertAlmostEqual(data["known_loss_mw"], 60)
            self.assertAlmostEqual(data["missing_rms_a"], math.sqrt(.125))

    def test_constant_current(self):
        self.samples([.1]*11)
        data = self.analyze("--esr-mohm", "10")
        self.assertEqual(data["loss_mw"], 0)
        self.assertEqual(data["top_loss_bins"], [])

    def test_bad_inputs(self):
        for table in ("1,2\n1,3\n", "1,-1\n2,3\n", "1,2\n2,nan\n"):
            self.analyze("--esr-table", self.table(table), code=2)
        self.analyze("--esr-mohm", "-1", code=2)
        self.samples(range(8))
        self.trace.write_text(self.trace.read_text().replace("0.25,", "0.27,"))
        self.analyze("--esr-mohm", "1", code=2)
