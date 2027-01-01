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
        cfg.pop("expected_frames")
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

    def test_select_edge_reference(self):
        for mode in range(4):
            lines = self.capture(mode)
            key = "cs_setup" if mode%2 else "cs_hold"
            result = self.check(lines,1,mode=mode,min_ns={key:15})
            self.assertEqual(result["failed"],0)
            self.assertEqual(result["timing_failed"],1)
            self.assertEqual(result["timing"][key]["worst"]["margin_ns"],-5)
            result = self.check(lines,mode=mode,min_ns={key:15},**{key+"_edge":"sample"})
            self.assertEqual(result["timing"][key]["worst"]["margin_ns"],5)

    def test_inactive_requires_adjacent_frames(self):
        lines = self.capture()
        result = self.check(lines,3,min_ns={"cs_inactive":12})
        self.assertEqual(result["issues"],[dict(reason="no_interval",metric="cs_inactive")])
        shifted = [str(int(row.split(",")[0])+102)+","+row.split(",",1)[1] for row in lines[1:]]
        frames = lines+shifted
        result = self.check(frames,min_ns={"cs_inactive":12,"period":20})
        self.assertEqual(result["timing"]["period"]["checked"],6)
        result = self.check(frames,1,min_ns={"cs_inactive":13})
        self.assertEqual(result["timing"]["cs_inactive"]["worst"],
                         dict(frame=1,start_ns=95,end_ns=107,duration_ns=12,margin_ns=-1))

    def test_narrow_pulse_and_short_period(self):
        for mode in range(4):
            lines = self.capture(mode,data=[])
            lines[18] = f"34,0,{0 if mode>=2 else 2},0,2"
            result = self.check(lines,1,mode=mode)
            timing = result["timing"]
            key = "clock_high" if mode>=2 else "clock_low"
            self.assertEqual(timing[key]["worst"]["duration_ns"],8)
            self.assertEqual(timing[key]["failed"],1)
            self.assertEqual(timing["period"]["failed"],1-mode%2)
            self.assertEqual(result["failed"],0)

    def test_one_bit_missing_period_keeps_violation(self):
        lines = self.capture(data=[])
        for i in range(19,len(lines)):
            lines[i] = f"{2*(i-1)},{2 if i>=49 else 0},0,0,2"
        result = self.check(lines,1,bits_per_frame=1,min_ns={"period":10,"cs_setup":11})
        self.assertTrue(result["incomplete"])
        self.assertIsNone(result["timing"]["period"]["worst"])
        self.assertEqual(result["timing_failed"],1)

    def test_legacy_and_invalid_limits(self):
        result = self.check(self.capture(),min_ns={})
        self.assertEqual(result["timing"],{})
        for args in (dict(min_ns=[]),dict(min_ns={"clock":1}),dict(min_ns={"period":-1}),
                     dict(min_ns={"cs_hold":True}),dict(cs_setup_edge="first"),dict(cs_v=True),
                     dict(min_ns={},cs_hold_edge="sample"),dict(hold_ns="2")):
            self.check(self.capture(),2,**args)

    def test_masked_sequence_and_pure_data_failure(self):
        lines = self.capture()
        lines.extend(str(int(row.split(",")[0])+102)+","+row.split(",",1)[1]
                     for row in self.capture(data=[])[1:])
        plan = [{"D0":"1x10","D1":"01xx"},{"D1":"1111"}]
        result = self.check(lines,expected_frames=plan)
        self.assertEqual(result["expectation"]["status"],"match")
        self.assertEqual(result["expectation"]["checked"],9)
        plan[1]["D1"] = "1010"
        result = self.check(lines,1,expected_frames=plan)
        self.assertEqual(result["failed"]+result["timing_failed"],0)
        self.assertFalse(result["incomplete"])
        audit = result["expectation"]
        self.assertEqual(audit["status"],"bit_mismatch")
        self.assertEqual(len(audit["mismatches"]),2)
        self.assertEqual(audit["mismatches"][0],dict(frame=1,lane="D1",index=1,at_ns=137,
                                                     expected="0",observed="1"))

    def test_count_disagreement_does_not_guess_alignment(self):
        lines = self.capture()
        plan = [{"D0":"0101"}]
        shifted = [str(int(row.split(",")[0])+102)+","+row.split(",",1)[1] for row in lines[1:]]
        for capture,expected in ((lines,plan*2),(lines+shifted,plan)):
            audit = self.check(capture,1,expected_frames=expected)["expectation"]
            self.assertEqual(audit["status"],"count_mismatch")
            self.assertEqual(audit["checked"],0)
            self.assertEqual(audit["mismatches"],[])
        audit = self.check(lines[:-5],3,expected_frames=plan*2)["expectation"]
        self.assertIsNone(audit["observed_frames"])
        self.assertEqual(audit["status"],"unconfirmed")

    def test_undecodable_bits_and_wildcards(self):
        lines = self.capture(data=[15,35,55,75])
        result = self.check(lines,1,expected_frames=[{"D0":"10xx"}])
        self.assertEqual(result["expectation"]["status"],"unconfirmed")
        self.assertEqual(result["issues"],[dict(reason="unresolved_bits",count=2)])
        result = self.check(lines,1,expected_frames=[{"D0":"xxxx"}])
        self.assertEqual(result["failed"],8)
        self.assertEqual(result["expectation"]["required"],0)
        result = self.check(self.capture(),3,mode=2,expected_frames=[{"D0":"1010"}])
        self.assertEqual(result["expectation"]["status"],"unconfirmed")
        self.assertIsNone(self.check(self.capture())["expectation"])

    def test_invalid_plans(self):
        for plan in (None,[],{},[{}],[False],[{"MOSI":"1010"}],[{"D0":"101"}],
                     [{"D0":"100?"}],[{"D0":1010}]):
            self.check(self.capture(),2,expected_frames=plan)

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
            self.assertIn("序列符合预期，预期 1 帧，实测 1 帧，核对 4/4 位",text)
            self.assertIn("片选建立超限 0/1，最差裕量 2 ns",text)
            self.assertIn("采样周期超限 0/3，最差裕量 0 ns",text)

    def test_project_rejects_wrong_content_with_good_timing(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            cfg = json.loads((ROOT/"assets/spi.json").read_text())
            cfg.update(lanes=["D0"],expected_frames=[{"D0":"1000"}])
            Path(tmp,"spi.csv").write_text("\n".join(self.capture())+"\n")
            Path(tmp,"cfg.json").write_text(json.dumps(cfg))
            project = json.loads((verify/"assets/spi.json").read_text())
            project["checks"][0]["args"] = ["cfg.json"]
            Path(tmp,"project.json").write_text(json.dumps(project))
            p = subprocess.run([sys.executable,verify/"scripts/project.py","project.json",
                                "--out","report"],cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,1,p.stderr)
            text = Path(tmp,"report.md").read_text()
            self.assertIn("超限 0 位",text)
            self.assertIn("序列数据不符",text)
            self.assertIn("首处差异在 D0 第 1 帧第 3 位，55 ns，预期 0，实测 1",text)

    def plot(self, lines, code, args=(), **options):
        from xml.etree import ElementTree
        cfg = json.loads((ROOT/"assets/spi.json").read_text())
        cfg.pop("expected_frames")
        cfg.update(lanes=["D0","D1"])
        cfg.update(options)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp,"spi.csv").write_text("\n".join(lines)+"\n")
            config = Path(tmp,"cfg.json")
            original = json.dumps(cfg)
            config.write_text(original)
            output = Path(tmp,"trace.svg")
            p = subprocess.run([sys.executable,ROOT/"scripts/spi.py",config,"--svg",output,*args],
                               cwd=tmp,text=True,capture_output=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
            self.assertNotIn("Traceback",p.stderr)
            self.assertEqual(config.read_text(),original)
            if code==2:
                self.assertFalse(output.exists())
                return
            return ElementTree.parse(output).getroot(),json.loads(p.stdout)

    def test_svg_auto_select_and_override(self):
        lines = self.capture()
        lines.extend(str(int(row.split(",")[0])+102)+","+row.split(",",1)[1]
                     for row in self.capture()[1:])
        plan = [{"D0":"1010"},{"D0":"0010"}]
        svg,report = self.plot(lines,1,expected_frames=plan)
        self.assertEqual(report,self.check(lines,1,expected_frames=plan))
        self.assertIn("第 2 / 2 帧","".join(svg.itertext()))
        self.assertIn("实测 1   预期 0","".join(svg.itertext()))
        self.assertEqual(len(svg.findall("{*}circle")),8)
        first,_ = self.plot(lines,1,["--frame","1"],expected_frames=plan)
        self.assertIn("第 1 / 2 帧","".join(first.itertext()))
        self.assertIn("整段记录   超限","".join(first.itertext()))
        self.assertNotIn("实测 1   预期 0","".join(first.itertext()))

    def test_svg_gap_and_missing_samples(self):
        lines = self.capture()
        svg,_ = self.plot(lines[:9]+lines[10:],3)
        self.assertIn("sample_gap","".join(svg.itertext()))
        self.assertFalse(svg.findall("{*}circle"))
        self.assertEqual([p.get("d").count("M") for p in svg.findall("{*}path")],[2]*4)

    def test_svg_margin_escaping_and_protection(self):
        lines = self.capture(data=[13,29,49,69])
        lines[0] = lines[0].replace("D0","D&<0>")
        svg,_ = self.plot(lines,1,lanes=["D&<0>"],min_ns={"period":22})
        text = "".join(svg.itertext())
        self.assertIn("建立 -1.5 ns（D&<0> 第 1 位）",text)
        self.assertIn("period",text)
        self.assertIn("-2 ns",text)
        for args in (["--frame","0"],["--frame","2"],["--svg","cfg.json"]):
            self.plot(self.capture(),2,args)

    def sequence(self, *captures):
        lines = [captures[0][0]]
        for n,rows in enumerate(captures):
            lines.extend(str(int(row.split(",")[0])+n*102)+","+row.split(",",1)[1]
                         for row in rows[1:])
        return lines

    def test_partial_head_and_tail_preserve_middle_violation(self):
        good = self.capture()
        bad = self.capture(data=[13,29,49,69])
        lines = self.sequence(good,bad,good)
        result = self.check([lines[0]]+lines[15:-15],1,expected_frames=[{"D0":"0000"}])
        self.assertEqual([i["side"] for i in result["issues"]],["start","end"])
        self.assertFalse(result["capture_complete"])
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["checked"],8)
        self.assertEqual(result["failed"],2)
        self.assertEqual(result["worst_setup"]["at_ns"],117)
        self.assertEqual(result["expectation"]["status"],"unconfirmed")
        self.assertIsNone(result["expectation"]["observed_frames"])
        self.assertEqual(result["expectation"]["checked"],0)

    def test_gap_never_bridges_inactive_or_skips_later_evidence(self):
        good = self.capture()
        lines = self.sequence(good,good,good,good)
        del lines[63]
        result = self.check(lines,3,min_ns={"cs_inactive":12})
        self.assertEqual([f["segment"] for f in result["frames"]],[0,1,1])
        self.assertEqual([f["index"] for f in result["frames"]],[0,1,2])
        self.assertEqual(result["timing"]["cs_inactive"]["checked"],1)
        self.assertEqual(result["timing"]["cs_inactive"]["worst"]["start_ns"],299)
        self.assertEqual(result["checked"],24)
        self.assertFalse(result["capture_complete"])
        self.assertEqual(result["issues"][0]["reason"],"sample_gap")

    def test_gap_in_idle_cannot_prove_sequence_or_duration(self):
        lines = self.sequence(self.capture(),self.capture())
        del lines[51]
        result = self.check(lines,3,min_ns={"cs_inactive":13},expected_frames=[{"D0":"1111"}])
        self.assertEqual(result["checked"],16)
        self.assertEqual(result["timing"]["cs_inactive"]["checked"],0)
        self.assertEqual(result["timing_failed"],0)
        self.assertEqual(result["expectation"]["status"],"unconfirmed")

    def test_ambiguous_middle_and_exact_single_crossing(self):
        good = self.capture()
        for col in (1,2):
            broken = good.copy()
            fields = broken[10].split(",")
            fields[col] = "1"
            broken[10] = ",".join(fields)
            result = self.check(self.sequence(good,broken,good),3)
            self.assertEqual(result["checked"],16)
            self.assertEqual(result["issues"][0]["at_ns"],120)
            self.assertEqual(result["frames"][1]["start_ns"],209)
        lines = good.copy()
        lines.insert(9,"15,0,1,2,0")
        lines.insert(4,"5,1,0,0,2")
        result = self.check(lines)
        self.assertTrue(result["capture_complete"])
        self.assertEqual(result["frames"][0]["checks"][0]["at_ns"],15)

    def test_svg_keeps_failing_frame_after_break(self):
        lines = self.sequence(self.capture(),self.capture(data=[13,29,49,69]))
        del lines[12]
        svg,result = self.plot(lines,1)
        self.assertIn("sample_gap","".join(svg.itertext()))
        self.assertIn("117 ns","".join(svg.itertext()))
        self.assertTrue(result["incomplete"])
        self.assertEqual(len(svg.findall("{*}circle")),8)
