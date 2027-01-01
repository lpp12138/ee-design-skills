import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"
CFG = VERIFY/"assets/rail-pin.json"


class ResetPinTests(unittest.TestCase):
    def check(self, levels, code, *extra):
        args = json.loads(CFG.read_text())["checks"][0]["args"][1:]
        lines = (ROOT/"assets/rail-pin.csv").read_text().splitlines()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"scope.csv")
            path.write_text(lines[0]+"\n"+"\n".join(
                line.rsplit(",",1)[0]+","+str(v) for line,v in zip(lines[1:],levels))+"\n")
            p = subprocess.run([sys.executable,ROOT/"scripts/rail.py",path,*args,*extra],
                               capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
            self.assertNotIn("Traceback",p.stderr)
            if code!=2:
                return json.loads(p.stdout)["reset_pin"]

    def test_release_delay_and_polarity(self):
        low = [3.3]*2+[0]*4+[3.3]*3
        hit = self.check(low,1)["worst"]
        self.assertEqual((hit["edge"],hit["delta_s"],hit["margin_s"]),("release",4e-7,-2e-7))
        high = self.check([3.3-v for v in low],0,"--reset-active","high","--reset-tolerance-s","4e-7")
        self.assertEqual(high["worst"]["margin_s"],0)
        self.assertEqual(high["edges"][0]["delta_s"],0)

    def test_mismatched_counts_prevent_pairing(self):
        missing = self.check([3.3]*9,1)
        self.assertEqual(missing["status"],"missing")
        extra = self.check([3.3]*2+[0]*2+[3.3]*2+[0]*2+[3.3],1)
        self.assertEqual(extra["count_delta"],1)
        self.assertEqual(extra["edges"],[])
        self.assertIsNone(extra["worst"])
        self.assertEqual(self.check([3.3]*9,0,"--sense-delay-s","2e-6")["status"],"both_idle")

    def test_clipping_and_ambiguity(self):
        for levels in ([0]*3+[3.3]*6,[3.3]*2+[0]*7):
            self.assertEqual(self.check(levels,3)["reason"],"incomplete_capture")
        for levels in ([3.3,1.65]+[3.3]*7,[3.3,1.65,1.65]+[0]*3+[3.3]*3):
            self.assertEqual(self.check(levels,3)["reason"],"ambiguous_threshold")
        pin = self.check([3.3,1.65]+[0]*4+[3.3]*3,1)
        self.assertEqual(pin["edges"][0]["delta_s"],-5e-7)
        self.assertEqual(self.check([3.3]*9,3,"--max-gap-s","5e-7")["status"],"unconfirmed")

    def test_bad_options(self):
        for opt in (("--reset-col","voltage_v"),("--reset-col","missing"),
                    ("--reset-tolerance-s","-1"),("--reset-active","other")):
            self.check([3.3]*9,2,*opt)

    def test_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",CFG,"--out","pin"],
                               cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"pin.md").read_text()
            self.assertIn("RESET_N 边沿偏差超限",text)
            self.assertIn("最差第 1 次释放沿",text)
            self.assertIn("偏差 +4e-07 s",text)
