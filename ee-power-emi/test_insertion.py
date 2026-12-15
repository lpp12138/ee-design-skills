import cmath
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class InsertionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/insertion.json").read_text())
        self.trace = self.tmp/"insertion.csv"
        self.trace.write_bytes((ROOT/"assets/insertion.csv").read_bytes())

    def run_case(self,code=1):
        path = self.tmp/"config.json"
        path.write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/insertion.py",path,
                            "--export","result.csv","--impedance","impedance.csv"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr)
        self.assertNotIn("Traceback",p.stderr)
        if p.stdout:
            return json.loads(p.stdout)

    def test_fixture_vs_loaded(self):
        r = self.run_case()
        pi = r["cases"]["pi"]
        self.assertEqual(pi["amplified"],6)
        self.assertAlmostEqual(pi["worst"]["matched_db"],24.2298144)
        self.assertAlmostEqual(pi["worst"]["insertion_db"],-3.9191874)
        self.assertEqual(r["feasible"],["damped"])
        self.cfg["installed"]="damped"
        self.run_case(0)
        self.cfg["reserve_db"]=8
        self.assertIsNone(self.run_case()["recommended"])

    def test_through(self):
        self.cfg["cases"]={"pi":dict(inductor=dict(uh=0,dcr_mohm=0,parallel_pf=0),
                                     converter_side=[],lisn_side=[])}
        self.run_case()
        with (self.tmp/"result.csv").open() as f:
            for row in csv.DictReader(f):
                self.assertAlmostEqual(float(row["insertion_db"]),0)
                self.assertEqual(row["filtered_dbuv"],row["baseline_dbuv"])

    def test_missing_limits(self):
        lines = self.trace.read_text().splitlines()
        lines[1] = lines[1].rsplit(",",1)[0]+","
        self.trace.write_text("\n".join(lines))
        self.assertTrue(self.run_case()["incomplete"])
        self.cfg["installed"]="damped"
        r = self.run_case(2)
        self.assertIsNone(r["recommended"])
        self.assertEqual(r["unrated_hz"],[100000])
        self.trace.write_text("\n".join(lines[:2]))
        self.assertIsNone(self.run_case(2)["cases"]["pi"]["worst"])

    def test_spice(self):
        self.run_case()
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/insertion.cir"],
                       cwd=self.tmp,capture_output=True,check=True)
        raw = [list(map(float,line.split())) for line in (self.tmp/"trace.dat").read_text().splitlines()]
        with (self.tmp/"impedance.csv").open() as stream:
            z = list(csv.DictReader(stream))
        with (self.tmp/"result.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual((len(raw),len(z),len(rows)),(301,301,903))
        for i,line in enumerate(raw):
            for n in range(3):
                row = rows[i+n*301]
                self.assertAlmostEqual(line[0]/float(row["hz"]),1)
                ratio = cmath.rect(10**(-float(row["insertion_db"])/20),math.radians(float(row["phase_deg"])))
                self.assertLess(abs(ratio/complex(*line[1+2*n:3+2*n])-1),1e-6)
            fixture = -20*math.log10(abs(complex(*line[9:11])))
            self.assertAlmostEqual(fixture,float(rows[i+301]["matched_db"]),delta=1e-5)
            impedance = complex(float(z[i]["damped_re"]),float(z[i]["damped_im"]))
            self.assertLess(abs(impedance/complex(*line[7:9])-1),1e-6)

    def test_interaction_replay(self):
        self.run_case()
        proc = subprocess.run([sys.executable,ROOT/"scripts/interaction.py","impedance.csv",
                               "--min-separation-db","6","--min-distance","0.5"],
                              cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,1,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["cases"]["damped"]["violations"],129)

    def test_bad_frequency_and_components(self):
        self.cfg["cases"]["pi"]["inductor"]["uh"]=-1
        self.run_case(2)
        self.cfg["cases"]["pi"]["inductor"]["uh"]=1
        with self.trace.open("a") as stream:
            stream.write("100000,1,0,1,0,20,30\n")
        self.run_case(2)
