import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class FluxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"flux.json").read_text())
        self.cfg.update(file=str(ASSETS/"flux.csv"),model=str(ASSETS/"inductor.json"))

    def measure(self, code):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable,ROOT/"scripts/flux.py","cfg.json"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-250:])
        self.assertNotIn("Traceback",p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_spice_and_piecewise_integrals(self):
        d = self.measure(1)
        self.assertEqual(len(d["failures"]),2)
        self.assertFalse(d["incomplete"])
        for row,expected in zip(d["bins"],[1.92,1.785,1.56,1.38]):
            self.assertAlmostEqual(row["expected_uh"],expected)
            self.assertAlmostEqual(row["rise"]["uh"],expected,delta=.0004)
            self.assertAlmostEqual(row["fall"]["uh"],expected,delta=.0004)
            self.assertLess(row["fall"]["flux_uvs"],0)
        self.cfg["min_uh"]=1.3
        self.assertLess(self.measure(0)["max_error_pct"],.03)
        self.cfg["hot_mohm"]=0
        self.assertGreater(self.measure(1)["max_split_pct"],5)

    def test_irregular_grid_and_partial_bins(self):
        # 1 A/us, L=2 uH, DCR=.1 ohm, 0.2 us lag, voltage and current offsets.
        samples = [0,.1,.33,.75,1.35,1.65,2,2.2,2.55,3,3.45,3.7,4,4.2,4.5]
        def amps(t):
            return 1+min(t,4-t)
        with (self.tmp/"linear.csv").open("w") as f:
            f.write("time_s,winding_v,current_a\n")
            for t in samples:
                v = (2 if t<=2 else -2)+amps(t)*.1+.05
                f.write(f"{t}e-6,{v},{amps(t-.2)+.1}\n")
        self.cfg = dict(file="linear.csv",hot_mohm=100,offset_mv=50,offset_ma=100,
                        current_lag_ns=200,max_gap_ns=610,min_uh=1.99,max_split_pct=.01,
                        edges_a=[1.3,1.8,2.4],cycles=[dict(rise_s=[0,1.8e-6],fall_s=[2.3e-6,4e-6])])
        d = self.measure(0)
        self.assertIsNone(d["max_error_pct"])
        self.assertAlmostEqual(d["minimum"]["uh"],2)
        self.assertAlmostEqual(d["bins"][0]["rise"]["start_ns"],300)
        self.assertAlmostEqual(d["bins"][1]["fall"]["end_ns"],3200)
        self.cfg["current_lag_ns"]=0
        # Uncorrected lag biases both slopes by R * lag, invisible in the split.
        biased = self.measure(0)
        self.assertAlmostEqual(biased["minimum"]["uh"],2.02)
        self.assertAlmostEqual(biased["max_split_pct"],0)

    def test_coverage_and_failures(self):
        self.cfg["cycles"].append(dict(rise_s=[-1e-9,3.3e-7],fall_s=[3.6e-7,1.18e-6]))
        d = self.measure(1)
        self.assertTrue(d["incomplete"])
        self.assertEqual(d["missing"][0]["reason"],"outside_trace")
        self.cfg.update(min_uh=1, max_gap_ns=4)
        d = self.measure(3)
        self.assertIsNone(d["minimum"])
        self.assertEqual(d["missing"][0]["reason"],"sampling_gap")
        self.cfg["cycles"].pop()
        self.cfg.update(max_gap_ns=6,edges_a=[2.4,2.8,5.2])
        self.assertTrue(any(r["reason"]=="outside_model" for r in self.measure(3)["missing"]))

    def test_reversal_and_voltage_polarity(self):
        self.cfg["min_uh"]=1
        self.cfg["cycles"][0]["rise_s"][1]=4e-7
        self.assertEqual(self.measure(3)["missing"][0]["reason"],"current_reversal")
        self.cfg["cycles"][0]["rise_s"][1]=3.3e-7
        self.cfg["offset_mv"]=10000
        self.cfg.pop("model")
        self.assertEqual(self.measure(3)["missing"][0]["reason"],"nonpositive_inductance")

    def test_invalid_inputs(self):
        for k,v in [("cycles",[]),("edges_a",[2,2]),("hot_mohm",-1),("i_col","winding_v")]:
            original=self.cfg.get(k)
            self.cfg[k]=v
            self.measure(2)
            self.cfg[k]=original
