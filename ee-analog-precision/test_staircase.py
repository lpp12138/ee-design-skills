import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"
sys.path.insert(0, str(ROOT/"scripts"))
from staircase import levels, bracket
sys.path.pop(0)


class StaircaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder/"scan.csv"

    def scan(self, up, down, code=0, extra=()):
        lines = ["direction,input_v,code"]
        for name, records in [("up",up), ("down",reversed(down))]:
            for i, values in records:
                lines.extend(f"{name},{i},{c}" for c in values)
        self.path.write_text("\n".join(lines))
        cmd = [sys.executable, ROOT/"scripts/staircase.py", self.path, "--bits","2",
               "--min-samples","2","--max-step-v","1","--max-hysteresis-v","1",
               "--input-error-v","0",*extra]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        if code == 2:
            self.assertFalse(proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            return
        return json.loads(proc.stdout)

    def test_signed_and_inclusive_limit(self):
        records = [(i,[i,i]) for i in range(-2,2)]
        r = self.scan(records, records, extra=["--signed"])
        self.assertEqual(r["max_abs_v"], 1)
        self.assertEqual(r["transitions"]["0"]["signed_range_v"], [-1,1])
        self.assertEqual(r["transitions"]["-1"]["up"]["below_v"], -2)

    def test_reversal_and_sparse(self):
        normal = [(i,[i,i]) for i in range(4)]
        up = [(0,[0,0]),(1,[2,2]),(2,[1,1]),(3,[3,3])]
        r = self.scan(up, normal, 3, ["--transitions","2","2"])
        self.assertEqual(r["transitions"]["2"]["up"]["reason"], "reversal")
        self.assertIsNone(r["max_abs_v"])
        up[1] = (1,[1])
        r = self.scan(up, normal, 3)
        self.assertEqual(r["sparse_steps"]["up"], [{"input_v":1, "samples":1}])
        self.assertEqual(r["transitions"]["1"]["up"]["reason"], "coarse")
        self.assertEqual(r["unseen_internal_codes"]["up"], [2])

    def test_tie_and_one_sided(self):
        seq = [(0,[0,0]),(1,[0,1]),(2,[1,1])]
        r = self.scan(seq, [], 3, ["--transitions","1","1"])
        self.assertEqual(r["transitions"]["1"]["down"]["reason"], "not_bracketed")
        self.assertEqual(r["transitions"]["1"]["up"]["reason"], "coarse")
        r = self.scan(seq, seq, 0, ["--transitions","1","1","--max-step-v","2","--max-hysteresis-v","2"])
        self.assertEqual(r["transitions"]["1"]["signed_range_v"], [-2,2])

    def test_bad_data(self):
        self.scan([], [], 2)
        self.scan([(1,[0,0]),(0,[1,1])], [], 2)
        self.scan([(0,[4,4])], [], 2)
        self.scan([(0,[0,0])], [], 2, ["--input-error-v","-1"])
        self.scan([(0,[0,0])], [], 2, ["--transitions","0","3"])

    def test_matches_exhaustive_majorities(self):
        rng = random.Random(31415)
        for _ in range(40):
            records = [[rng.randrange(16) for _ in range(rng.randint(2,8))] for _ in range(17)]
            self.path.write_text("direction,input_v,code\n"+"".join(
                f"up,{i},{v}\n" for i,row in enumerate(records) for v in row))
            sweep = levels(self.path, 0, 15, 2)["up"]
            for k in range(1,16):
                lower = [i for i,row in enumerate(records) if 2*sum(v<k for v in row)>len(row)]
                upper = [i for i,row in enumerate(records) if 2*sum(v>=k for v in row)>len(row)]
                report, _ = bracket(sweep, k, 50)
                if not lower or not upper:
                    self.assertEqual(report["reason"], "not_bracketed")
                else:
                    self.assertEqual(report["below_v"], max(lower))
                    self.assertEqual(report["above_v"], min(upper))

    def test_project(self):
        proc = subprocess.run([sys.executable, VERIFY/"scripts/project.py",
                               VERIFY/"assets/staircase-project.json","--out","review"],
                              cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads((self.folder/"review.json").read_text())["results"][0]
        self.assertEqual(result["status"], "outside")
        self.assertTrue(result["incomplete"])
        r = result["data"]
        self.assertEqual(r["failed"], [2])
        self.assertEqual(r["unconfirmed"], [3])
        self.assertEqual(r["transitions"]["2"]["signed_range_v"], [.0028,.0052])
        self.assertIn("超限 1 处，待复测 1 处", (self.folder/"review.md").read_text())
