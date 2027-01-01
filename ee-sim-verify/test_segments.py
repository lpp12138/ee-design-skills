import csv
from decimal import Decimal
from functools import lru_cache
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"scripts"))
from segments import partition
sys.path.pop(0)


class SegmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def run_script(self, script, *args, code=0):
        p = subprocess.run([sys.executable,ROOT/"scripts"/script,*args],cwd=self.folder,
                           capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def convert(self,points=201,segments=16,code=0):
        return self.run_script("segments.py","requests.csv","--out","segments.csv",
                               "--max-points",str(points),"--max-segments",str(segments),code=code)

    def write(self,values):
        with (self.folder/"requests.csv").open("w",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow("check_id report stage file hz reason source_path".split())
            for value in values:
                writer.writerow(["RF","a.json","input","a.s2p",value,"gap","x,a/a.s2p"])

    def replay(self):
        expanded = []
        with (self.folder/"segments.csv").open() as stream:
            for row in csv.DictReader(stream):
                start,step = Decimal(row["start_hz"]),Decimal(row["step_hz"])
                n = int(row["points"])
                self.assertEqual(start+step*(n-1),Decimal(row["stop_hz"]))
                self.assertEqual(row["mode"],"spot" if n==1 else "linear")
                expanded.extend((row["report"],start+k*step) for k in range(n))
        return expanded

    def test_dual_grid_end_to_end(self):
        for name in ("a","b"):
            self.run_script("project.py",ROOT/"assets/stability-resweep.json","--out",name,code=3)
        self.run_script("retest.py","a.json","--align-with","b.json","--frequency-step-hz","1e8",
                        "--peer-frequency-step-hz","1.5e8","--out","requests.csv")
        self.assertEqual(self.convert(),dict(groups=2,batches=2,segments=4,spots=2,points=6))
        self.assertEqual(self.replay(),[(file,f) for file in ("a.json","b.json") for f in (1.2e9,1.5e9,2.1e9)])

    def test_fractional_ticks_and_batch(self):
        values = [Decimal("2400000000")+Decimal(i)/10 for i in range(7)]
        self.write(reversed(values))
        self.assertEqual(self.convert(3,2),dict(groups=1,batches=2,segments=3,spots=0,points=7))
        self.assertEqual(self.replay(),[("a.json",v) for v in values])
        with (self.folder/"segments.csv").open() as stream:
            rows = list(csv.DictReader(stream))
            self.assertEqual([(r["batch"],r["segment"]) for r in rows],[("1","1"),("1","2"),("2","1")])
            self.assertTrue(all(r["source_path"]=="x,a/a.s2p" for r in rows))

    def test_brute_force_optimum(self):
        for size in range(1,10):
            for values in itertools.combinations(range(9),size):
                for cap in range(1,6):
                    @lru_cache(None)
                    def best(i):
                        if i==size:
                            return 0,0
                        choices = []
                        for j in range(i+1,min(size,i+cap)+1):
                            if len({values[k]-values[k-1] for k in range(i+1,j)})>1:
                                break
                            n,s = best(j)
                            choices.append((1+n,s+(j-i==1)))
                        return min(choices)
                    plan = list(partition(values,cap))
                    self.assertEqual((len(plan),sum(j-i==1 for i,j in plan)),best(0))
                    self.assertEqual([k for i,j in plan for k in range(i,j)],list(range(size)))

    def test_bad_requests_and_protection(self):
        output = self.folder/"segments.csv"
        for bad in (["1","1.0"],["NaN"],["Infinity"],[-1],["1e-1000000"],["abc"]):
            self.write(bad)
            self.convert(code=2)
            self.assertFalse(output.exists())
        self.write([100,200])
        self.convert(points=0,code=2)
        output.write_text("user data")
        self.convert(code=2)
        self.assertEqual(output.read_text(),"user data")

    def test_empty(self):
        self.write([])
        self.assertEqual(self.convert()["points"],0)
        self.assertEqual(self.replay(),[])

    def test_batch_cap_roundtrip(self):
        self.write(range(1,13))
        result = self.run_script("segments.py","requests.csv","--out","segments.csv",
                                 "--max-points","4","--max-segments","2","--max-batch-points","6")
        self.assertEqual(result,dict(groups=1,batches=2,segments=4,spots=0,points=12))
        self.assertEqual(self.replay(),[("a.json",i) for i in range(1,13)])
        with (self.folder/"segments.csv").open() as stream:
            rows = list(csv.DictReader(stream))
            self.assertEqual([r["segment"] for r in rows],["1","2","1","2"])
            for batch in ("1","2"):
                self.assertEqual(sum(int(r["points"]) for r in rows if r["batch"]==batch),6)

    def test_batch_limit_invalid(self):
        self.write([100,200])
        for v in ("0","-1","2.5"):
            self.run_script("segments.py","requests.csv","--out","segments.csv","--max-points","2",
                            "--max-segments","1","--max-batch-points",v,code=2)
            self.assertFalse((self.folder/"segments.csv").exists())

    def test_minimum_batches_exhaustive(self):
        from segments import batch_plan
        for n in range(1,8):
            for values in itertools.combinations(range(7),n):
                for cap,slots,budget in itertools.product(range(1,5),range(1,4),range(1,8)):
                    @lru_cache(None)
                    def segments(i,j):
                        if i==j:
                            return 0
                        return 1+min(segments(k,j) for k in range(i+1,min(i+cap,j)+1)
                                     if len({values[t]-values[t-1] for t in range(i+1,k)})<=1)
                    @lru_cache(None)
                    def optimal(i):
                        if i==n:
                            return 0
                        return 1+min(optimal(j) for j in range(i+1,min(i+budget,n)+1)
                                     if segments(i,j)<=slots)
                    batches = batch_plan(values,cap,slots,budget)
                    self.assertEqual(len(batches),optimal(0))
                    self.assertEqual([k for batch in batches for i,j in batch for k in range(i,j)],list(range(n)))
                    for batch in batches:
                        self.assertLessEqual(len(batch),slots)
                        self.assertLessEqual(sum(j-i for i,j in batch),budget)
                        for i,j in batch:
                            self.assertLessEqual(j-i,cap)
                            self.assertLessEqual(len({values[t]-values[t-1] for t in range(i+1,j)}),1)
