import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
FREQ = (1e9, 1.5e9, 2e9)


def measured(gamma, index):
    directivity = .02 + .01j*index
    tracking = .84 - .07j*(index+1)
    source_match = -.12 + .04j*index
    return directivity + tracking*gamma/(1-source_match*gamma)


class OnePortTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.export = self.base/"corrected.s1p"
        standards = [self.pair("open", [.98-.12j, .95-.22j, .92-.32j]),
                     self.pair("short", [-.99+.06j, -.97+.11j, -.95+.16j]),
                     self.pair("load", [.01+.02j, .02+.02j, .03+.02j])]
        self.check = [.4j, -.12+.35j, -.24+.27j]
        self.dut = [.08-.1j, .13j, -.2-.07j]
        self.plan = dict(standards=standards, checks=[self.pair("check", self.check)],
                         measured=self.trace("dut", self.dut, raw=True),
                         max_error=.001, min_rl_db=10)

    def trace(self, name, values, raw=False, freq=FREQ):
        path = self.base/(name+".s1p")
        with path.open("w") as out:
            print("# Hz S RI R 50", file=out)
            for k, (hz, value) in enumerate(zip(freq, values)):
                g = measured(value, k) if raw else value
                print(hz, g.real, g.imag, file=out)
        return path.name

    def pair(self, name, values):
        return dict(ideal=self.trace(name, values), measured=self.trace(name+"_raw", values, raw=True))

    def solve(self, code):
        (self.base/"plan.json").write_text(json.dumps(self.plan))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/osl.py", "plan.json", "--export", self.export],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[-500:])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_against_skrf_and_export(self):
        result = self.solve(0)
        self.assertFalse(result["incomplete"])
        self.assertLess(result["max_check_error"], 1e-12)
        oracle = """
import json
import skrf as rf
from skrf.calibration import OnePort
cfg = json.load(open('plan.json'))
def ports(key):
    return [rf.Network(s[key]) for s in cfg['standards']]
cal = OnePort(measured=ports('measured'), ideals=ports('ideal'))
ref = cal.apply_cal(rf.Network(cfg['measured']))
out = rf.Network('corrected.s1p')
assert (out.f == ref.f).all() and (out.z0 == ref.z0).all()
assert abs(out.s - ref.s).max() < 1e-10
print(json.dumps([[g.real, g.imag] for g in ref.s[:,0,0]]))
"""
        expected = json.loads(subprocess.check_output(
            ["uv", "run", "--with", "numpy", "--with", "scikit-rf", "python", "-c", oracle],
            cwd=self.base, text=True))
        self.assertEqual(len(result["points"]), len(FREQ))
        for point, ref, ideal in zip(result["points"], expected, self.dut):
            self.assertEqual(point["status"], "within")
            self.assertAlmostEqual(complex(*ref), ideal)
            self.assertAlmostEqual(complex(point["gamma"]["real"], point["gamma"]["imag"]), ideal)

    def test_additional_nonideal_standard(self):
        self.plan["standards"].append(self.pair("offset", [.7j, -.35+.63j, -.57+.32j]))
        self.assertLess(self.solve(0)["max_check_error"], 1e-12)

    def test_extra_check_disagrees_in_phase(self):
        # Preserve magnitude, change phase at only the middle frequency.
        other = [.2j, .3j, .4j]
        extra = self.pair("second", other)
        other[1] *= 1j
        extra["measured"] = self.trace("bad", other, raw=True)
        self.plan["checks"].append(extra)
        result = self.solve(1)
        self.assertAlmostEqual(result["max_check_error"], abs(.3+.3j))
        self.assertFalse(self.export.exists())

    def test_dut_failure_still_exports_calibrated_network(self):
        self.plan["measured"] = self.trace("poor", [.1j, .6j, .2j], raw=True)
        result = self.solve(1)
        self.assertEqual(result["sampled_status"], "over")
        self.assertEqual(result["points"][1]["status"], "over")
        self.assertTrue(self.export.is_file())

    def test_singular_at_one_frequency(self):
        self.plan["standards"][2] = self.pair("singular", [.01, .95-.22j, .02])
        result = self.solve(3)
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["points"][1]["status"], "unconfirmed")
        self.assertFalse(self.export.exists())

    def test_missing_check_and_mismatched_grid(self):
        checks = self.plan.pop("checks")
        self.solve(2)
        self.plan["checks"] = checks
        self.plan["measured"] = self.trace("other", self.dut, raw=True, freq=(1e9, 1.6e9, 2e9))
        self.solve(2)

    def test_condition_limit_and_reused_check(self):
        self.plan["max_condition"] = 1
        result = self.solve(3)
        self.assertTrue(all(row["reason"] == "ill_conditioned" for row in result["points"]))
        self.assertFalse(self.export.exists())
        self.plan["checks"] = self.plan["standards"][:1]
        self.solve(2)

    def test_calibrated_s1p_to_feed_plane(self):
        path = ROOT/"assets/osl/plan.json"
        subprocess.run(["uv", "run", ROOT/"scripts/osl.py", path, "--export", self.export],
                       cwd=self.base, capture_output=True, check=True)
        result = subprocess.run(["uv", "run", ROOT/"scripts/feed.py", self.export,
                                 ROOT/"assets/feed.s2p", "--error", ".01", "--min-rl-db", "10"],
                                cwd=self.base, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        feed = json.loads(result.stdout)
        self.assertAlmostEqual(feed["worst_input_db"], 11.13489215)
        self.assertAlmostEqual(feed["worst_nominal_db"], 5.76754126)
