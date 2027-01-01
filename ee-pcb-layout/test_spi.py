import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class SpiTests(unittest.TestCase):
    def capture(self, mode=0, data=(9,29,49,69)):
        def value(t,edges):
            return 2*(sum(t>e for e in edges)%2)
        out = ["time_ns,CS,SCLK,D0,D1"]
        for t in range(0,102,2):
            clk = value(t,range(15,86,10))
            d = value(t,data)
            out.append(f"{t},{2-value(t,[5,95])},{2-clk if mode>=2 else clk},{d},{2-d}")
        return out

    def check(self, lines, code=0, **options):
        cfg = json.loads((ROOT/"assets/spi.json").read_text())
        cfg.update(lanes=["D0","D1"])
        cfg.update(options)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp,"spi.csv").write_text("\n".join(lines)+"\n")
            Path(tmp,"cfg.json").write_text(json.dumps(cfg))
            p = subprocess.run([sys.executable,ROOT/"scripts/spi.py","cfg.json"],cwd=tmp,
                               text=True,capture_output=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
            self.assertNotIn("Traceback",p.stderr)
            if code!=2:
                return json.loads(p.stdout)

    def test_four_modes(self):
        for mode in range(4):
            result = self.check(self.capture(mode),mode=mode)
            self.assertEqual(result["checked"],8)
            self.assertEqual(result["frames"][0]["bits"],{"D0":"1010","D1":"0101"})
            self.assertEqual(result["frames"][0]["checks"][0]["at_ns"],15+10*(mode%2))

    def test_midlevel_and_hold(self):
        result = self.check(self.capture(data=[15,35,55,75]),1)
        self.assertEqual(result["failed"],8)
        self.assertEqual(result["frames"][0]["bits"]["D0"],"????")
        self.assertIsNone(result["worst_hold"])
        result = self.check(self.capture(data=[17,37,57,77]),1)
        self.assertEqual(result["worst_hold"]["hold_margin_ns"],-.5)

    def test_active_window_caps_and_equal_limit(self):
        result = self.check(self.capture(data=[]),setup_ns=10)
        self.assertEqual(result["worst_setup"]["setup_margin_ns"],0)
        result = self.check(self.capture(data=[]),1,mode=1,hold_ns=11)
        self.assertEqual(result["worst_hold"]["hold_margin_ns"],-1)

    def test_bad_clock_or_partial_capture(self):
        lines = self.capture()
        self.assertEqual(self.check(lines,3,mode=2)["issues"][0]["reason"],"idle_polarity")
        self.assertEqual(self.check(lines,3,bits_per_frame=5)["issues"][0]["reason"],"clock_count")
        self.assertEqual(self.check(lines[:-5],3)["issues"][0]["reason"],"capture_boundary")
        self.assertEqual(self.check(lines[:7]+lines[8:],3)["issues"][0]["reason"],"sample_gap")
        lines[5] = "8,0,1,0,2"
        self.assertEqual(self.check(lines,3)["issues"][0]["reason"],"clock_ambiguous")

    def test_second_frame_bad_count_does_not_hide_first_failure(self):
        lines = self.capture(data=[13,29,49,69])
        shifted = [str(int(row.split(",")[0])+102)+","+row.split(",",1)[1]
                   for row in self.capture()[1:]]
        shifted[8] = "118,0,0,2,0"
        for k in range(9,13):
            shifted[k] = shifted[k].replace(",0,2,",",0,0,",1)
        result = self.check(lines+shifted,1)
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["issues"][0]["frame"],1)
        self.assertEqual(result["failed"],2)

    def test_bad_settings(self):
        for args in (dict(mode=4),dict(lanes=["CS"]),dict(max_gap_ns=0),dict(bits_per_frame=True)):
            self.check(self.capture(),2,**args)

    def test_report(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/spi.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr)
            text = Path(tmp,"report.md").read_text()
            self.assertIn("MOSI 第 1 帧第 1 位",text)
            self.assertIn("建立裕量 -1.5 ns",text)
