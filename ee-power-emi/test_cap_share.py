import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent


class CapShareTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.spec = json.loads((ROOT/"assets/cap_share.json").read_text())

    def solve(self, *args, code=0):
        path = self.folder/"model.json"
        path.write_text(json.dumps(self.spec))
        result = subprocess.run(["uv", "run", ROOT/"scripts/cap_share.py",
                                 ROOT/"assets/cap_current.csv", path, *args],
                                cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def test_shared_path_and_per_part(self):
        self.spec["population"] = dict(bulk=2, local=0)
        case = self.solve()["cases"]["nominal"]
        bulk = case["banks"]["bulk"]
        self.assertNotIn("local", case["banks"])
        self.assertAlmostEqual(bulk["part_rms_a"], math.sqrt(2.125)/2)
        self.assertAlmostEqual(bulk["part_loss_mw"], 2.125*5/4)
        self.assertAlmostEqual(case["cap_loss_mw"], 2*bulk["part_loss_mw"])
        def voltage(l_nh):
            def square(f):
                w = 2*math.pi*f
                return .0025**2 + (w*l_nh*1e-9 - 1/(w*20e-6))**2
            return 1000*math.sqrt(2*square(1e6)+.125*square(3e6))
        self.assertAlmostEqual(case["rail_rms_mv"], voltage(2))
        other = self.solve("--shared-scale", "0")["cases"]["nominal"]
        self.assertAlmostEqual(other["rail_rms_mv"], voltage(1))

    def test_short_return_and_balance(self):
        data = self.solve(code=1)
        self.assertEqual(data["worst_loss_case"], "nominal")
        alt = data["cases"]["short_return"]
        self.assertFalse(alt["exceeded"])
        self.assertAlmostEqual(alt["rail_rms_mv"], 16.735733196)
        for row in data["cases"].values():
            self.assertAlmostEqual(row["balance_error_mw"], 0)

    def test_selection_and_feed(self):
        self.spec = json.loads((ROOT/"assets/decap.json").read_text())
        data = self.solve("--select", "--include-feed", code=1)
        self.assertEqual(data["population"], dict(bulk=3, mid=4, local=0))
        self.assertEqual(data["selection"]["sampled_status"], "over")
        for row in data["cases"].values():
            self.assertGreater(row["feed_loss_mw"], 0)
            self.assertAlmostEqual(row["input_real_mw"], row["feed_loss_mw"] + row["cap_loss_mw"])

    def test_empty_and_dnp(self):
        self.spec["population"] = dict(bulk=0, local=0)
        self.solve(code=2)
        self.spec["feed"] = dict(r_mohm=10, l_nh=0)
        data = self.solve("--include-feed")
        self.assertEqual(data["sampled_status"], "unrated")
        row = data["cases"]["nominal"]
        self.assertEqual(row["cap_loss_mw"], 0)
        self.assertAlmostEqual(row["feed_loss_mw"], 21.25)

    def test_bad_inputs(self):
        self.solve("--include-feed", code=2)
        for counts in ({"bulk": 1}, {"bulk": True, "local": 1}, {"bulk": -1, "local": 1}):
            self.spec["population"] = counts
            self.solve(code=2)
