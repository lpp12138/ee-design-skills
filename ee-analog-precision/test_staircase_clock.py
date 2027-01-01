import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"
ASSETS = ROOT/"assets"


class ClockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        with (ASSETS/"staircase-clock.csv").open() as stream:
            self.header, *self.rows = csv.reader(stream)

    def ideal(self):
        for i, row in enumerate(self.rows):
            row[4] = str(Decimal(row[3])+Decimal(2000+100*(i%8))/1000000)

    def run_scan(self, code, tolerance=".000005"):
        path = self.base/"input.csv"
        with path.open("w", newline="") as stream:
            csv.writer(stream).writerows([self.header,*self.rows])
        cmd = [sys.executable,ROOT/"scripts/staircase.py",path,"--plan",ASSETS/"staircase-clock.json",
               "--setpoint-tolerance-v",".00005","--max-step-v",".0005",
               "--input-error-v",".00002","--max-hysteresis-v",".0005"]
        if tolerance is not None:
            cmd.extend(["--period-tolerance-s",tolerance])
        p = subprocess.run(cmd,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr)
        if code == 2:
            self.assertNotIn("Traceback",p.stderr)
            self.assertFalse(p.stdout)
            return
        return json.loads(p.stdout)

    def test_timing_blocks_otherwise_valid_votes(self):
        r = self.run_scan(3)
        audit = r["plan_audit"]
        self.assertEqual(audit["accepted_steps"], {"up":1,"down":1})
        self.assertEqual([item["reason"] for item in audit["issues"]],["short_settle","period"])
        self.assertEqual(audit["issues"][1]["worst_pair_s"],[.0113,.0115])
        self.assertEqual(audit["timing"]["intervals"],28)
        self.assertEqual(audit["timing"]["max_period_error_s"],.0001)
        self.assertIsNone(r["max_abs_v"])
        self.ideal()
        r = self.run_scan(0, "0")
        self.assertEqual(r["max_abs_v"],.00044)
        self.assertEqual(r["plan_audit"]["timing"]["elapsed_s"],.0117)

    def test_inclusive_limits(self):
        self.ideal()
        self.rows[2][4] = ".002205"
        self.assertEqual(self.run_scan(0)["plan_audit"]["timing"]["max_period_error_s"],.000005)
        self.rows[2][4] = ".002206"
        audit = self.run_scan(3)["plan_audit"]
        self.assertEqual(audit["issues"][0]["bad_intervals"],2)
        self.assertEqual(audit["timing"]["rejected_steps"],1)

    def test_timestamp_requirements(self):
        self.run_scan(2,None)
        self.run_scan(2,".0001")
        self.header = self.header[:3]
        self.rows = [row[:3] for row in self.rows]
        r = self.run_scan(3)
        self.assertEqual(r["plan_audit"]["issues"],[{"reason":"missing_timestamps"}])
        self.assertIsNone(self.run_scan(0,None)["plan_audit"]["timing"])

    def test_malformed(self):
        for i,j,value in [(1,3,"0.0001"),(1,4,".002"),(1,4,"nan"),(0,4,"-1")]:
            with self.subTest(i=i,j=j,value=value):
                old = self.rows[i][j]
                self.rows[i][j] = value
                self.run_scan(2)
                self.rows[i][j] = old
        for row in self.rows[8:16]:
            row[3] = ".0027"
        self.run_scan(2)

    def test_project(self):
        p = subprocess.run([sys.executable,VERIFY/"scripts/project.py",VERIFY/"assets/staircase-clock.json",
                            "--only","CLOCK-READ","--out","report"],cwd=self.base,capture_output=True,text=True)
        self.assertEqual(p.returncode,3,p.stderr)
        self.assertEqual(json.loads(p.stdout),{"within":1,"incomplete":1})
        self.assertIn("核对 28 个间隔，时序不符 2 阶",(self.base/"report.md").read_text())
