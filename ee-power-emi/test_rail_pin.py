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
        if "--width-only" in extra:
            extra = tuple(x for x in extra if x!="--width-only")
            args = args[:args.index("--below-v")]+args[args.index("--reset-col"):args.index("--reset-tolerance-s")]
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

    def test_width_only_checks_each_pulse(self):
        levels = [3.3,0,3.3,0,0,0,3.3,3.3,3.3]
        result = self.check(levels,1,"--width-only","--min-pin-s","2e-6","--max-pin-s","2.5e-6")
        self.assertEqual(result["status"],"width_only")
        self.assertEqual(result["widths"]["min"]["worst"]["index"],0)
        self.assertEqual(result["widths"]["max"]["worst"]["index"],1)
        self.assertEqual(result["widths"]["min"]["worst"]["margin_s"],-1e-6)
        self.assertEqual(result["widths"]["max"]["worst"]["margin_s"],-5e-7)
        self.check(levels,0,"--width-only","--min-pin-s","1e-6","--max-pin-s","3e-6")

    def test_clipped_duration_and_missing_pulse(self):
        args = ("--width-only","--min-pin-s","3e-6","--max-pin-s","4e-6")
        r = self.check([0]*2+[3.3]*7,3,*args)
        self.assertIsNone(r["widths"]["min"]["worst"])
        self.assertEqual(r["widths"]["max"]["status"],"unconfirmed")
        r = self.check([0]*6+[3.3]*3,1,*args)
        self.assertTrue(r["widths"]["max"]["worst"]["lower_bound"])
        r = self.check([3.3]*9,3,*args)
        self.assertIsNone(r["widths"]["max"]["worst"])

    def test_pin_width_options(self):
        for opts in (("--min-pin-s","-1"),("--max-pin-s","1","--min-pin-s","2"),()):
            self.check([3.3]*9,2,"--width-only",*opts)

    def test_width_report_even_if_edges_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",CFG.with_name("rail-width.json"),
                                "--out","width"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"width.md").read_text()
            self.assertIn("边沿偏差满足",text)
            self.assertIn("引脚脉宽下限 3e-06 s（满足）",text)
            self.assertIn("引脚脉宽上限 3.8e-06 s（超限）",text)
