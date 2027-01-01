import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class StabilityRetest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = (ROOT.parent/"ee-rf/assets/amplifier.s2p").read_text().splitlines()

    def project(self, name, args, code, lines=None, sweep=None):
        plan = json.loads((ROOT/"assets/stability-resweep.json").read_text())
        check = plan["checks"][0]
        check["args"] = [name+".s2p",*args]
        if "--lo=8e8" in args:
            check["args"] = [*args,name+".s2p"]
        if sweep:
            check["sweep"] = sweep
        (self.base/(name+".s2p")).write_text("\n".join(lines or self.source)+"\n")
        (self.base/"plan.json").write_text(json.dumps(plan))
        p = subprocess.run([sys.executable,ROOT/"scripts/project.py","plan.json","--out",name],
                           cwd=self.base,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)

    def generate(self, *args, code=0):
        p = subprocess.run([sys.executable,ROOT/"scripts/retest.py","a.json",*args,"--out","plan.csv"],
                           cwd=self.base,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        with (self.base/"plan.csv").open() as stream:
            rows = [(r["source_path"],float(r["hz"]),r["reason"]) for r in csv.DictReader(stream)]
        return rows,json.loads(p.stdout)["unresolved"]

    def test_replay_direct_samples(self):
        args = ["--lo","9e8","--max-gap-hz","3e8"]
        self.project("a",args,3)
        rows,_ = self.generate()
        self.assertEqual(rows,[("a.s2p",f,"gap") for f in (1.2e9,1.5e9,2.1e9)])
        # Add synthetic samples at precisely the requested frequencies.
        lines = self.source.copy()
        for _,hz,_ in rows:
            lines.append(str(int(hz/1e6))+" "+lines[-1].split(" ",1)[1])
        lines[2:] = sorted(lines[2:],key=lambda line:float(line.split()[0]))
        self.project("a",args,0,lines)
        self.assertEqual(self.generate(),([],{}))

    def test_joint_anchors_and_failure(self):
        args = ["--max-gap-hz","5e8"]
        self.project("a",args,1)
        lines = self.source[:2]+self.source[3:]
        lines.insert(3,lines[2].replace("900 ","1350 ",1))
        self.project("b",args,3,lines)
        rows,_ = self.generate("--align-with","b.json")
        self.assertIn(("b.s2p",1e8,"peer_failure"),rows)
        self.assertIn(("a.s2p",1.35e9,"align"),rows)
        self.assertEqual([f for _,f,r in rows if r=="gap"],[5e8,5e8,2.1e9,2.1e9])
        self.assertEqual(len(rows),6)

    def test_required_point_splits_gap_and_adds_edge(self):
        self.project("a",["--lo=8e8","--hi=1.8e9","--max-gap-hz=5e8"],3,
                     sweep={"required_hz":[1.2e9],"max_gap_hz":4e8})
        self.assertEqual(self.generate()[0],[("a.s2p",8e8,"band_edge"),("a.s2p",1.2e9,"required"),
                                             ("a.s2p",1.5e9,"gap")])

    def test_incompatible_bands_and_large_plans(self):
        self.project("a",["--lo=9e8","--max-gap-hz","9e8"],0)
        self.project("b",["--max-gap-hz","9e8"],1)
        self.assertEqual(self.generate("--align-with","b.json",code=3),
                         ([],{"RF-GAP":"incompatible_stability_band"}))
        self.project("a",["--lo","9e8","--max-gap-hz","1"],3)
        self.assertEqual(self.generate(code=3),([],{"RF-GAP":"use_segmented_sweep"}))

    def test_requested_single_point(self):
        self.project("a",["--lo","9e8","--hi","9e8","--max-gap-hz","1"],0)
        self.assertEqual(self.generate(),([],{}))

    def test_instrument_step_replay(self):
        args = ["--lo","9e8","--max-gap-hz","3e8"]
        self.project("a",args,3)
        step = ["--frequency-step-hz","2e8"]
        rows,_ = self.generate(*step)
        self.assertEqual([hz for _,hz,_ in rows],[1.2e9,1.4e9,1.6e9,2e9,2.2e9])
        lines = self.source.copy()
        for _,hz,_ in rows:
            self.assertEqual(hz%2e8,0)
            lines.append(str(int(hz/1e6))+" "+lines[-1].split(" ",1)[1])
        lines[2:] = sorted(lines[2:],key=lambda line:float(line.split()[0]))
        self.project("a",args,0,lines)
        self.assertEqual(self.generate(*step),([],{}))

    def test_unreachable_tick_and_fixed_edge(self):
        self.project("a",["--lo","9e8","--max-gap-hz","3e8"],3)
        self.assertEqual(self.generate("--frequency-step-hz","5e8",code=3),
                         ([],{"RF-GAP":"instrument_resolution"}))
        self.project("a",["--lo","8.5e8","--max-gap-hz","1e9"],3)
        self.assertEqual(self.generate("--frequency-step-hz","2e8",code=3),
                         ([],{"RF-GAP":"instrument_anchor"}))

    def test_distinct_frequency_windows_and_no_tolerance(self):
        targets = [1.19e9,1.21e9]
        args = ["--lo","9e8"]
        self.project("a",args,3,sweep={"required_hz":targets,"tolerance_hz":1.9e8})
        rows,_ = self.generate("--frequency-step-hz","2e8")
        self.assertEqual([hz for _,hz,_ in rows],[1e9,1.2e9])
        self.project("a",args,3,sweep={"required_hz":targets})
        self.assertEqual(self.generate("--frequency-step-hz","2e8",code=3),
                         ([],{"RF-GAP":"instrument_target"}))

    def test_existing_off_grid_peer_not_silently_rounded(self):
        self.project("a",[],1)
        self.project("b",[],0,self.source[:2]+self.source[3:])
        self.assertEqual(self.generate("--align-with","b.json","--frequency-step-hz","2e8",code=3),
                         ([],{"RF-GAP":"instrument_anchor"}))

    def test_invalid_frequency_step(self):
        for step in ["0","-1","nan","inf"]:
            p = subprocess.run([sys.executable,ROOT/"scripts/retest.py","a.json",
                                "--frequency-step-hz",step,"--out","plan.csv"],
                               cwd=self.base,capture_output=True,text=True)
            self.assertEqual(p.returncode,2)
            self.assertIn("positive finite",p.stderr)

    def test_offset_tuning_range(self):
        self.project("a",["--lo","9e8","--max-gap-hz","3e8"],3)
        args = ["--frequency-step-hz","2e8","--frequency-start-hz","1.1e9","--frequency-stop-hz"]
        rows,_ = self.generate(*args,"2.15e9")
        self.assertEqual([hz for _,hz,_ in rows],[1.1e9,1.3e9,1.5e9,2.1e9])
        self.assertEqual(self.generate(*args,"2.09e9",code=3),([],{"RF-GAP":"instrument_resolution"}))

    def test_offset_peer_anchor(self):
        self.project("a",[],1)
        self.project("b",[],0,self.source[:2]+self.source[3:])
        args = ["--align-with","b.json","--frequency-step-hz","2e8","--frequency-start-hz"]
        self.assertEqual(self.generate(*args,"1e8")[0],[("b.s2p",1e8,"peer_failure")])
        self.assertEqual(self.generate(*args,"3e8",code=3),([],{"RF-GAP":"instrument_anchor"}))

    def test_invalid_tuning_range(self):
        for options in (["--frequency-start-hz","0"],["--frequency-stop-hz","0"],
                        ["--frequency-step-hz","1","--frequency-start-hz","-1"],
                        ["--frequency-step-hz","1","--frequency-stop-hz","inf"],
                        ["--frequency-step-hz","1","--frequency-start-hz","2","--frequency-stop-hz","1"]):
            p = subprocess.run([sys.executable,ROOT/"scripts/retest.py","a.json",*options,"--out","plan.csv"],
                               cwd=self.base,text=True,capture_output=True)
            self.assertEqual(p.returncode,2)
            self.assertNotIn("No such file",p.stderr)

    def test_peer_shared_gaps_and_replay(self):
        args = ["--lo","9e8","--max-gap-hz","3e8"]
        for name in ("a","b"):
            self.project(name,args,3)
        options = ["--align-with","b.json","--frequency-step-hz","1e8","--peer-frequency-step-hz","1.5e8"]
        rows,_ = self.generate(*options)
        self.assertEqual(rows,[(file,hz,"gap") for hz in (1.2e9,1.5e9,2.1e9)
                               for file in ("a.s2p","b.s2p")])
        for name in ("a","b"):
            lines = self.source.copy()
            for path,hz,_ in rows:
                if path==name+".s2p":
                    lines.append(str(int(hz/1e6))+" "+self.source[-1].split(" ",1)[1])
            lines[2:] = sorted(lines[2:],key=lambda line:float(line.split()[0]))
            self.project(name,args,0,lines)
        self.assertEqual(self.generate(*options),([],{}))

    def test_one_sided_alignment_without_any_common_tick(self):
        self.project("a",[],1)
        self.project("b",[],0,self.source[:2]+self.source[3:])
        options = ["--align-with","b.json","--frequency-step-hz","2e8",
                   "--peer-frequency-step-hz","2e8","--peer-frequency-start-hz","1e8"]
        self.assertEqual(self.generate(*options),([("b.s2p",1e8,"peer_failure")],{}))
        self.assertEqual(self.generate(*options,"--peer-frequency-start-hz","3e8",code=3),
                         ([],{"RF-GAP":"instrument_anchor"}))

    def test_disjoint_grids_and_incompatible_limits(self):
        for name in ("a","b"):
            self.project(name,["--lo","9e8","--max-gap-hz","3e8"],3)
        options = ["--align-with","b.json","--frequency-step-hz","2e8","--peer-frequency-step-hz","2e8"]
        for more in (["--peer-frequency-start-hz","1e8"],
                     ["--frequency-start-hz","2e9","--peer-frequency-stop-hz","1e9"]):
            self.assertEqual(self.generate(*options,*more,code=3),([],{"RF-GAP":"no_common_frequency"}))
        self.assertEqual(self.generate(*options,"--peer-frequency-stop-hz","1.8e9",code=3),
                         ([],{"RF-GAP":"instrument_resolution"}))

    def test_invalid_peer_settings(self):
        for opts in (["--peer-frequency-step-hz","1","--frequency-step-hz","1"],
                     ["--align-with","b.json","--peer-frequency-step-hz","1"],
                     ["--align-with","b.json","--frequency-step-hz","1","--peer-frequency-start-hz","2"]):
            p = subprocess.run([sys.executable,ROOT/"scripts/retest.py","a.json",*opts,"--out","plan.csv"],
                               cwd=self.base,text=True,capture_output=True)
            self.assertEqual(p.returncode,2)
            self.assertNotIn("No such file",p.stderr)
