import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
FEED = ROOT / "assets/feed.s2p"
FILTER = ROOT / "assets/filter.s2p"


class CascadeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def chain(self, *args, code=0):
        run = subprocess.run(["uv", "run", ROOT / "scripts/cascade.py", *args],
                             cwd=self.base, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        if code == 2:
            self.assertNotIn("Traceback", run.stderr)
            return run.stderr
        return json.loads(run.stdout)

    def test_multiple_reflections(self):
        path = self.base / "chain.s2p"
        r = self.chain(FEED, FILTER, "--max-il-db", "5", "--min-output-rl-db", "10",
                       "--export", path, code=1)
        self.assertEqual(r["insertion_loss"]["violations"], 1)
        self.assertEqual(r["insertion_loss"]["at_hz"], 2.45e9)
        self.assertEqual(r["output_return_loss"]["violations"], 0)
        rows = path.read_text().splitlines()[1:]
        self.assertEqual(len(rows), 3)
        for i, gamma in enumerate((0.2, -0.4, 0.3j)):
            d = 1 - 0.3*gamma
            values = list(map(float, rows[i].split()))
            self.assertEqual(values[0], r["hz"][i])
            expected = (0.05 + 0.8**2*gamma/d, 0.6/d, 0.6/d, 0.05 + 0.75**2*0.3/d)
            for j, s in enumerate(expected):
                self.assertAlmostEqual(complex(*values[1+2*j:3+2*j]), s)
            self.assertAlmostEqual(r["mismatch_correction_db"][i], 20*math.log10(abs(d)))
            self.assertAlmostEqual(r["insertion_loss_db"][i], -20*math.log10(abs(0.6/d)))
        reread = json.loads(subprocess.check_output([
            "uv", "run", ROOT.parent / "ee-sim-verify/scripts/check.py", "rf",
            path, "--parameter", "S21"], text=True))
        self.assertAlmostEqual(reread["maximum"], -min(r["insertion_loss_db"]))

    def test_direction_and_three_stages(self):
        block = self.base / "directional.s2p"
        block.write_text("# MHz S RI R 50\n" + "".join(
            f"{f} 0 0 0.8 0 0.1 0 0 0\n" for f in (2400, 2450, 2500)))
        path = self.base / "output.s2p"
        r = self.chain(block, block, block, "--reverse", "2", "--export", path)
        self.assertEqual(r["sampled_status"], "unrated")
        self.assertAlmostEqual(r["insertion_loss"]["worst_db"], -20*math.log10(.8*.1*.8))
        row = list(map(float, path.read_text().splitlines()[1].split()))
        self.assertAlmostEqual(row[3], .8*.1*.8)
        self.assertAlmostEqual(row[5], .1*.8*.1)

    def test_grid_and_interpolation(self):
        sparse = self.base / "sparse.s2p"
        sparse.write_text("\n".join(line for line in FILTER.read_text().splitlines()
                                    if not line.startswith("2450"))+"\n")
        self.assertIn("Grid mismatch", self.chain(FEED, sparse, code=2))
        result = self.chain(FEED, sparse, "--interpolate", "--lo", "2425000000")
        self.assertEqual(result["hz"], [2.425e9, 2.45e9, 2.5e9])
        self.assertEqual([r["interpolated"] for r in result["stages"]], [1, 2])
        self.assertAlmostEqual(result["insertion_loss_db"][1],
                               -20*math.log10(abs(.6/(1-.3*(.1+.15j)))))
        self.assertIn("not covered", self.chain(FEED, sparse, "--lo", "2e9", "--interpolate", code=2))

    def test_reference_and_singularity(self):
        other = self.base / "other.s2p"
        other.write_text(FEED.read_text().replace("R 50", "R 75"))
        self.assertIn("Z0", self.chain(FEED, other, code=2))
        other.write_text("# MHz S RI R 50\n2400 1 0 0 0 0 0 1 0\n")
        self.assertIn("Singular", self.chain(other, other, code=2))

    def test_one_point_reverse_and_return_loss(self):
        result = self.chain(FEED, FILTER, "--lo", "2.45e9", "--hi", "2.45e9",
                            "--reverse", "2", "--min-input-rl-db", "20",
                            "--min-output-rl-db", "15", code=1)
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["input_return_loss"]["violations"], 0)
        self.assertEqual(result["output_return_loss"]["violations"], 1)
        self.assertAlmostEqual(result["insertion_loss"]["worst_db"],
                               -20*math.log10(.6/(1-.3*.05)))
