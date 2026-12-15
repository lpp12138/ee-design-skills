import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MODEL = ROOT/"assets/modal.s4p"


class EdgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def solve(self, path=MODEL, *, ports="1234", ohm=(50,50,50,50), rise=800, delta=2,
              limit=25, frequency=250e6, extra=(), code=0):
        cmd = ["uv","run",ROOT/"scripts/edge.py",path,"--ports",*ports,"--ohm",*map(str,ohm),
               "--volts","2","--rise-ps",str(rise),"--fundamental-hz",str(frequency),
               "--max-mv",str(limit),"--max-delta-mv",str(delta),*extra]
        result = subprocess.run(cmd, cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        if code != 2:
            return json.loads(result.stdout)

    def test_status_and_peaks(self):
        d = self.solve()
        self.assertAlmostEqual(d["worst_mv"], 10.018721916)
        far = d["signals"]["far"]
        self.assertAlmostEqual(far["min_mv"], -2.732106377)
        self.assertAlmostEqual(far["max_ps"]-far["min_ps"], 2000)
        self.assertTrue(self.solve(delta=1,code=3)["incomplete"])
        self.assertTrue(self.solve(delta=1,limit=10,code=1)["incomplete"])
        self.assertEqual(self.solve(frequency=500e6,delta=100)["harmonics"],10)

    def test_ideal_through_and_ports(self):
        path = self.tmp/"thru.s4p"
        # Physical lines 1-3 and 2-4 with exact isolation.
        rows = "".join(" ".join("1 0" if abs(i-j)==2 else "0 0" for j in range(4))+"\n" for i in range(4))
        path.write_text("# MHz S RI R 50\n"+"".join(f"{250*i} "+rows for i in range(21)))
        d = self.solve(path, ports="1324",ohm=(25,75,80,90),extra=["--csv","data.csv","--duty",".3"])
        self.assertEqual(d["worst_mv"],0)
        with (self.tmp/"data.csv").open() as stream:
            samples = list(csv.DictReader(stream))
        self.assertAlmostEqual(sum(float(x["source_mv"]) for x in samples)/len(samples),600)
        for row in samples:
            self.assertAlmostEqual(float(row["through_mv"]), .75*float(row["source_mv"]))
            self.assertAlmostEqual(float(row["drive_mv"]),float(row["through_mv"]))

    def test_bad_waveform_and_missing_harmonics(self):
        self.solve(ports="1134",code=2)
        self.solve(ohm=(50,50,-2,50),code=2)
        self.solve(rise=2001,code=2)
        self.solve(frequency=300e6,code=2)
        broken = self.tmp/"broken.s4p"
        rows = MODEL.read_text().splitlines(keepends=True)
        for chunk in (rows[:2]+rows[6:], rows[:10]+rows[14:]):
            broken.write_text("".join(chunk))
            self.solve(broken,code=2)

    def test_transient_against_ngspice(self):
        path = self.tmp/"wide.s4p"
        path.write_bytes(subprocess.check_output([sys.executable,ROOT/"scripts/modal_line.py",
            "--even","55","80","--odd","45","76","--steps","800","--stop-hz","200e9"]))
        d = self.solve(path,ohm=(35,75,35,75),rise=100,limit=50,code=3,extra=["--csv","edge.csv"])
        self.assertAlmostEqual(d["signals"]["near"]["peak_mv"],48.728,places=3)
        self.assertAlmostEqual(d["signals"]["far"]["peak_mv"],28.662,places=3)
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/edge.cir"],cwd=self.tmp)
        with (self.tmp/"edge.csv").open() as stream:
            rows = list(csv.reader(stream))[1:]
        # Interpolate Fourier samples onto the third SPICE period.
        step = d["step_ps"]
        refs = (self.tmp/"transient.dat").read_text().splitlines()
        self.assertGreater(len(refs),15000)
        squares = [0.0]*4
        for line in refs:
            t,*voltages = map(float,line.split())
            index = (t*1e12-8000)/step
            j = math.floor(index)
            for k,v in enumerate(voltages):
                start = float(rows[j%len(rows)][k+2])
                stop = float(rows[(j+1)%len(rows)][k+2])
                error = start+(index-j)*(stop-start)-v*1000
                squares[k] += error**2
        for total in squares:
            self.assertLess(math.sqrt(total/len(refs)), .2)

    def test_sample_and_duration(self):
        d = self.solve(limit=8,code=1,extra=["--sample-ps","750"])
        near,far = (d["signals"][key] for key in ("near","far"))
        self.assertAlmostEqual(near["sample_mv"],near["max_mv"])
        self.assertAlmostEqual(near["above_ps"],703.453,places=3)
        self.assertAlmostEqual(near["below_ps"],near["above_ps"])
        self.assertEqual(far["above_ps"],0)
        self.assertAlmostEqual(far["sample_mv"],-2.639125065)
        self.solve(extra=["--sample-ps","4000"],code=2)

    def test_window_across_period_and_subsample(self):
        opts = ["--receiver","near","--levels-mv","100","140","850","900"]
        wrapped = self.solve(extra=[*opts,"--window-ps","3750","750"])["receiver"]
        self.assertEqual(wrapped["width_ps"], 1000)
        self.assertAlmostEqual(wrapped["low_peak_mv"], 110.018721916)
        self.assertEqual(wrapped["high_violation_ps"], 0)
        tiny = self.solve(extra=[*opts,"--window-ps","101.01","101.02","--sample-ps","101.01"])
        value = tiny["signals"]["near"]["sample_mv"]
        window = tiny["receiver"]
        self.assertTrue(any(abs(x-value) < 1e-9 for x in (window["low_peak_mv"]-100, window["high_min_mv"]-900)))
        low = self.solve(extra=["--receiver","near","--levels-mv","150","140","850","900",
                                "--window-ps","3900","100"],code=1)["receiver"]
        self.assertAlmostEqual(low["low_violation_ps"], 200)
        self.assertEqual(low["worst_state"], "low")
        self.solve(extra=[*opts,"--window-ps","100","100"],code=2)
        self.solve(extra=["--receiver","far"],code=2)
        self.solve(extra=["--pf","0","1","2","-1"],code=2)

    def test_probe_hides_violation_against_spice(self):
        path = self.tmp/"wide.s4p"
        path.write_bytes(subprocess.check_output([sys.executable,ROOT/"scripts/modal_line.py",
            "--even","55","80","--odd","45","76","--steps","200","--stop-hz","50e9"]))
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/receiver_margin.cir"],cwd=self.tmp,
                       check=True,capture_output=True)
        for pf, name, code in [(3,"pins",1),(8,"probe",0)]:
            d = self.solve(path,ohm=(35,75,35,10000),limit=50,code=code,
                           extra=["--csv","rc.csv","--pf","1","3","1",str(pf),"--receiver","far",
                                  "--levels-mv","290","300","800","810","--window-ps","100","1200"])
            with (self.tmp/"rc.csv").open() as f:
                wave = list(csv.reader(f))[1:]
            lines = (self.tmp/(name+".dat")).read_text().splitlines()
            self.assertGreater(len(lines),3500)
            squares = [0.]*4
            values = []
            for line in lines:
                t,*voltages = map(float,line.split())
                ps = t*1e12-16000
                if 100 <= ps <= 1200:
                    values.append(voltages[3]*1000)
                index = ps/d["step_ps"]
                j = math.floor(index)
                for k,v in enumerate(voltages):
                    a = float(wave[j%len(wave)][k+2])
                    b = float(wave[(j+1)%len(wave)][k+2])
                    squares[k] += (a+(b-a)*(index-j)-v*1000)**2
            for total in squares:
                self.assertLess(math.sqrt(total/len(lines)),.05)
            logic = d["receiver"]
            self.assertAlmostEqual(logic["high_margin_mv"],10+min(values),delta=.03)
            self.assertAlmostEqual(logic["low_margin_mv"],10-max(values),delta=.05)
            self.assertGreater(d["margin_mv"],0)
            self.assertEqual(logic["high_violation_ps"]>0, bool(code))
