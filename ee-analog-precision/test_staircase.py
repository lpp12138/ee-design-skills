import json
from pathlib import Path
from fractions import Fraction
from math import comb
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"
sys.path.insert(0, str(ROOT/"scripts"))
from staircase import levels, bracket, vote_threshold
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

    def test_exact_cutoffs(self):
        for n in range(1, 55):
            for alpha in [Fraction(1,2), Fraction(1,40), Fraction(1,8160), Fraction(1,2**n)]:
                threshold = next((i for i in range(n//2+1,n+1)
                                  if sum(comb(n,j) for j in range(i,n+1))*alpha.denominator
                                  <= (1<<n)*alpha.numerator), None)
                self.assertEqual(vote_threshold(n, alpha), threshold)

    def test_confidence_and_support(self):
        opts = ["--transitions", "1", "1", "--confidence", "0.95"]
        few = [(0,[0]*7),(1,[1]*7)]
        r = self.scan(few, few, 3, opts)
        self.assertEqual(r["statistics"]["comparisons"], 8)
        self.assertEqual(r["statistics"]["min_unanimous_samples"], 8)
        self.assertEqual(r["statistics"]["required_votes"], {"7":None})
        self.assertEqual(r["sparse_steps"]["down"][0]["reason"], "insufficient_votes")
        enough = [(0,[0]*8),(1,[1]*8)]
        r = self.scan(enough, enough, 0, opts)
        self.assertEqual(r["transitions"]["1"]["up"]["support"]["below"],
                         {"samples":8,"required":8,"votes":8})
        mixed = [(0,[0]*7+[1]),(1,[1]*8)]
        self.assertEqual(self.scan(mixed, enough, 3, opts)["unconfirmed"], [1])
        self.assertEqual(self.scan(mixed, enough, 0, opts[:-2])["sampled_status"], "within")
        for bad in ("1","0","nan","-1"):
            self.scan(few, few, 2, ["--confidence",bad])

    def test_statistical_project(self):
        plan = json.loads((VERIFY/"assets/staircase-project.json").read_text())
        args = plan["checks"][0]["args"]
        args[0] = str(ROOT/"assets/staircase.csv")
        args.extend(["--confidence","0.95"])
        (self.folder/"plan.json").write_text(json.dumps(plan))
        p = subprocess.run([sys.executable, VERIFY/"scripts/project.py","plan.json","--out","result"],
                           cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        r = json.loads((self.folder/"result.json").read_text())["results"][0]["data"]
        self.assertEqual(r["statistics"]["comparisons"],408)
        self.assertEqual(r["unconfirmed"],[1,2,3])
        self.assertEqual(r["failed"],[])
        self.assertIn("整轮置信度 95%，全票一致时至少 13 次/阶", (self.folder/"result.md").read_text())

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
