import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class TIATests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/tia.json").read_text())

    def run_case(self, code=1):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"cfg.json"
            path.write_text(json.dumps(self.cfg))
            p = subprocess.run([sys.executable,ROOT/"scripts/tia.py",path],cwd=tmp,
                               text=True,capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            if code!=2:
                return json.loads(p.stdout)
            self.assertNotIn("Traceback",p.stderr)

    def test_selection_and_distinct_corners(self):
        data = self.run_case()
        self.assertEqual(data["installed"]["failed"],["phase_deg","peak_db"])
        self.assertEqual(data["recommended"]["cap_pf"],2.2)
        self.cfg["installed_pf"] = 2.2
        installed = self.run_case(0)["installed"]
        self.assertEqual(len(installed["cases"]),6)
        self.assertEqual(installed["worst"]["phase_deg"]["case_index"],4)
        self.assertEqual(installed["worst"]["bandwidth_hz"]["case_index"],1)
        self.cfg["max_noise_uv"] = 40
        self.assertIsNone(self.run_case()["recommended"])

    def test_independent_spice(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/tia.cir"],cwd=tmp,text=True)
            rows = [list(map(float,r.split())) for r in Path(tmp,"ac.dat").read_text().splitlines()]
        case = self.run_case()["recommended"]["cases"][4]
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[2]>=0>b[2])
        k = a[2]/(a[2]-b[2])
        self.assertAlmostEqual(case["phase_deg"],a[3]+k*(b[3]-a[3]),delta=.001)
        self.assertAlmostEqual(case["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=3)
        dc = 100000*100000/100001
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[1]>=dc/math.sqrt(2)>b[1])
        self.assertAlmostEqual(case["bandwidth_hz"],a[0]+(b[0]-a[0])*(a[1]-dc/math.sqrt(2))/(a[1]-b[1]),delta=3)
        peak = 20*math.log10(max(r[1] for r in rows)/dc)
        self.assertAlmostEqual(case["peak_db"],peak,delta=.00001)
        measured = float(re.search(r"onoise_total\s*=\s*(\S+)",out)[1])*1e6
        self.assertAlmostEqual(case["noise_uv"],measured,delta=.01)

    def test_shot_noise_scales_as_sqrt_current(self):
        self.cfg.update(dark_na=0,photo_ua=1)
        a = self.run_case()["installed"]["cases"][0]["contributions_uv"]
        self.cfg["photo_ua"] = 4
        b = self.run_case()["installed"]["cases"][0]["contributions_uv"]
        self.assertAlmostEqual(b.pop("shot"),2*a.pop("shot"))
        self.assertEqual(a,b)

    def test_high_q_full_band_thermal(self):
        self.cfg.update(installed_pf=0,feedback_stray_pf=[0,0],candidates_pf=[],diode_pf=[40],
                        photo_ua=0,dark_na=0,en_nv_sqrt_hz=0,in_pa_sqrt_hz=0,band_hz=[1e-6,1e14])
        case = self.run_case()["installed"]["cases"][0]
        # Integral of a unit DC gain second-order low pass over all Hz is 1/(4*b).
        b = (1e5/(2*math.pi*20e6)+1e5*45e-12)/100001
        rms = 1e6*(1e5/100001)*math.sqrt(4*1.380649e-23*300*1e5/(4*b))
        self.assertAlmostEqual(case["noise_uv"],rms,delta=.0001)

    def test_low_band_density(self):
        self.cfg.update(band_hz=[1,2],photo_ua=0,dark_na=0)
        r = self.run_case()["installed"]["cases"][0]
        self.assertAlmostEqual(r["contributions_uv"]["voltage"],.005*1e5/100001,delta=1e-9)
        self.assertEqual(r["contributions_uv"]["shot"],0)

    def test_bounds(self):
        for key,value in [("band_hz",[10,1]),("feedback_stray_pf",[2,1]),("tolerance_pct",100),
                          ("diode_pf",[]),("dc_gain",1)]:
            orig = self.cfg[key]
            self.cfg[key] = value
            self.run_case(2)
            self.cfg[key] = orig

    def test_paired_shunt_spice(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        installed = self.run_case(0)["installed"]
        self.assertEqual(len(installed["cases"]),4)
        self.assertEqual(installed["worst"]["bandwidth_hz"]["sensor"],"high_bias")
        self.assertEqual(installed["worst"]["noise_uv"]["sensor"],"low_bias")
        case = installed["cases"][0]
        with tempfile.TemporaryDirectory() as tmp:
            out = subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/tia-shunt.cir"],cwd=tmp,text=True)
            rows = [list(map(float,r.split())) for r in Path(tmp,"ac.dat").read_text().splitlines()]
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[2]>=0>b[2])
        k = a[2]/(a[2]-b[2])
        self.assertAlmostEqual(case["phase_deg"],a[3]+k*(b[3]-a[3]),delta=.001)
        self.assertAlmostEqual(case["crossover_hz"],a[0]+k*(b[0]-a[0]),delta=3)
        dc = 1e10/100002
        half = dc/math.sqrt(2)
        a,b = next((a,b) for a,b in zip(rows,rows[1:]) if a[1]>=half>b[1])
        self.assertAlmostEqual(case["bandwidth_hz"],a[0]+(b[0]-a[0])*(a[1]-half)/(a[1]-b[1]),delta=3)
        self.assertAlmostEqual(case["peak_db"],20*math.log10(max(r[1] for r in rows)/dc),delta=.00001)
        measured = float(re.search(r"onoise_total\s*=\s*(\S+)",out)[1])*1e6
        self.assertAlmostEqual(case["noise_uv"],measured,delta=.01)

    def test_shunt_and_voltage_noise(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        self.cfg["band_hz"] = [1,2]
        for row in self.run_case(0)["installed"]["cases"]:
            shunt = row["sensor"]["shunt_ohm"]
            gain = 1+1e5/shunt
            self.assertAlmostEqual(row["dc_noise_gain"],gain)
            contrib = row["contributions_uv"]
            self.assertAlmostEqual(contrib["shunt"]/contrib["feedback"], math.sqrt(1e5/shunt))
            self.assertAlmostEqual(contrib["voltage"],.005*gain*1e5/(1e5+gain),delta=1e-9)

    def test_shunt_limits_and_invalid_models(self):
        self.cfg = json.loads((ROOT/"assets/tia-shunt.json").read_text())
        self.cfg["max_noise_uv"] = 65
        self.assertIn("noise_uv", self.run_case()["installed"]["failed"])
        for key,value in (("dark_na",1),("diode_pf",[1]),("shunt_ohm",1e6)):
            self.cfg[key] = value
            self.run_case(2)
            del self.cfg[key]
        for bad in (0,False,1):
            self.cfg["diode_cases"]["low_bias"]["shunt_ohm"] = bad
            self.run_case(2)

    def test_shunt_project(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/tia-shunt.json",
                                "--out","check"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr or p.stdout)
            text = Path(tmp,"check.md").read_text()
            self.assertIn("最高噪声工况 low_bias",text)
            self.assertIn("最小带宽工况 high_bias",text)

    def test_pulse_window_rejects_ac_pass(self):
        self.cfg = json.loads((ROOT/"assets/tia-pulse.json").read_text())
        result = self.run_case()
        self.assertEqual(result["installed"]["failed"], ["capture_pct","recovery_pct"])
        self.assertEqual(result["recommended"]["cap_pf"], 2.4)
        self.cfg["installed_pf"] = 2.4
        self.run_case(0)

    def test_pulse_matches_transient_interior_extrema(self):
        self.cfg = json.loads((ROOT/"assets/tia-pulse.json").read_text())
        case = self.run_case()["installed"]["cases"][0]
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice","-n","-b",ROOT/"assets/tia-pulse.cir"],
                           cwd=tmp, capture_output=True, check=True)
            data = [list(map(float,line.split())) for line in Path(tmp,"pulse.dat").read_text().splitlines()]
        for key,start,target in [("capture",100,case["target_mv"]),("recovery",1600,0)]:
            err, at = max(((v*1000-target,t*1e9-start) for t,v in data if 750<=t*1e9-start<=1400),
                          key=lambda item: abs(item[0]))
            self.assertAlmostEqual(case[key]["error_mv"],err,delta=.001)
            self.assertAlmostEqual(case[key]["at_ns"],at,delta=.4)

    def test_short_pulse_recovery_includes_post_edge_peak(self):
        self.cfg = json.loads((ROOT/"assets/tia-pulse.json").read_text())
        self.cfg["pulse"].update(width_ns=50,capture_ns=[50,50],recovery_ns=[0,2000])
        for case in self.run_case()["installed"]["cases"]:
            self.assertGreater(case["recovery"]["at_ns"],0)
            self.assertGreater(case["recovery_pct"],100-case["capture_pct"])

    def test_pulse_invalid_inputs(self):
        for key,value in [("width_ns",0),("capture_ns",[0,1501]),("recovery_ns",[2,1]),
                          ("capture_ns",[]),("max_capture_pct",-1),("delta_ua",True)]:
            self.cfg = json.loads((ROOT/"assets/tia-pulse.json").read_text())
            self.cfg["pulse"][key] = value
            self.run_case(2)

    def test_critical_damping_and_neighbors(self):
        sys.path.insert(0,str(ROOT/"scripts"))
        try:
            from tia_pulse import pulse_result
        finally:
            sys.path.pop(0)
        spec = dict(delta_ua=1,width_ns=1,capture_ns=[1,1],recovery_ns=[0,8])
        for d in (2-1e-10,2.,2+1e-10):
            result = pulse_result(spec,1e-9,d,1000)
            self.assertAlmostEqual(result["capture_pct"],200/math.e)
            self.assertAlmostEqual(result["recovery"]["at_ns"],1/(math.e-1))

    def test_pulse_project_reports_both_time_origins(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/tia-pulse.json",
                                "--out","check"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"check.md").read_text()
            self.assertIn("上升沿后采样最差误差 8.4179%",text)
            self.assertIn("下降沿后恢复最差误差 8.3605%",text)

    def test_periodic_ngspice_and_first_pulse(self):
        self.cfg = json.loads((ROOT/"assets/tia-periodic.json").read_text())
        result = self.run_case()
        self.assertEqual(result["installed"]["failed"],["capture_pct","recovery_pct"])
        self.assertEqual(result["recommended"]["cap_pf"],2.4)
        case = result["installed"]["cases"][0]
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice","-n","-b",ROOT/"assets/tia-periodic.cir"],
                           cwd=tmp,capture_output=True,check=True)
            data = [list(map(float,line.split())) for line in Path(tmp,"periodic.dat").read_text().splitlines()]
        before = min(data,key=lambda tv:abs(tv[0]*1e9-30500))
        self.assertAlmostEqual(case["pre_edge_mv"],1000*before[1],delta=.002)
        for key,start,target in [("capture",30500,case["target_mv"]),("recovery",31300,0)]:
            err, at = max(((v*1000-target,t*1e9-start) for t,v in data if 700<=t*1e9-start<=800),
                          key=lambda item:abs(item[0]))
            self.assertAlmostEqual(case[key]["error_mv"],err,delta=.001)
            self.assertAlmostEqual(case[key]["at_ns"],at,delta=.4)
            self.assertLess(case["first"][key]["abs_pct"],9.15)
        del self.cfg["pulse"]["period_ns"]
        self.run_case(0)

    def test_periodic_fixed_point_unequal_intervals(self):
        sys.path.insert(0,str(ROOT/"scripts"))
        try:
            from tia_pulse import periodic_start, evolve
        finally:
            sys.path.pop(0)
        for damping in (.15, .999999, 1., 1.000001, 5.):
            for on,off in ((.3,2.),(3.,.5),(1.,8.)):
                x,v = periodic_start(damping,on,off)
                high,speed = evolve(x,v,damping,on)
                low,end = evolve(high+1,speed,damping,off)
                self.assertAlmostEqual(low-1,x,places=11)
                self.assertAlmostEqual(end,v,places=11)
            x,v = periodic_start(damping,1e-12,3e-12)
            self.assertAlmostEqual(x,-.75,places=10)
            self.assertAlmostEqual(v,0.,places=10)

    def test_period_must_fit_both_windows(self):
        self.cfg = json.loads((ROOT/"assets/tia-periodic.json").read_text())
        for period in (True,0,800,1599):
            self.cfg["pulse"]["period_ns"] = period
            self.run_case(2)

    def test_periodic_report(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/tia-periodic.json",
                                "--out","check"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"check.md").read_text()
            self.assertIn("周期稳态判定，周期 1600 ns",text)
            self.assertIn("同工况首拍 8.4179%",text)

    def test_startup_second_cycle_ngspice(self):
        self.cfg = json.loads((ROOT/"assets/tia-startup.json").read_text())
        result = self.run_case()
        installed = result["installed"]
        self.assertEqual(installed["failed"],["capture_pct"])
        self.assertTrue(installed["tail_confirmed"])
        self.assertEqual(result["recommended"]["cap_pf"],2.4)
        case = installed["cases"][0]
        self.assertLess(case["first"]["capture"]["abs_pct"],8.165)
        self.assertLess(case["steady"]["capture"]["abs_pct"],8.165)
        self.assertEqual(case["capture"]["cycle"],2)
        peaks = [0.]*8
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice","-n","-b",ROOT/"assets/tia-startup.cir"],
                           cwd=tmp,capture_output=True,check=True)
            with Path(tmp,"startup.dat").open() as data:
                for line in data:
                    t,v = map(float,line.split())
                    n, offset = divmod(t*1e9-100,1350)
                    if 0<=n<8 and 830<=offset<=850:
                        peaks[int(n)] = max(peaks[int(n)],100*abs(v*1000/case["target_mv"]-1))
        self.assertTrue(all(peaks))
        self.assertEqual(peaks.index(max(peaks)),1)
        self.assertAlmostEqual(max(peaks),case["capture_pct"],delta=.001)
        del self.cfg["pulse"]["startup_cycles"]
        self.run_case(0)

    def test_startup_tail_covers_later_cycles(self):
        self.cfg = json.loads((ROOT/"assets/tia-startup.json").read_text())
        self.cfg["pulse"]["startup_cycles"] = 1
        short = self.run_case(3)["installed"]
        self.assertFalse(short["tail_confirmed"])
        self.cfg["pulse"]["startup_cycles"] = 40
        long = self.run_case()["installed"]
        for early, late in zip(short["cases"],long["cases"]):
            for key in ("capture","recovery"):
                self.assertLessEqual(late[key+"_pct"],max(early[key+"_pct"],early["tail_upper_pct"][key])+1e-10)

    def test_bad_startup_count(self):
        self.cfg = json.loads((ROOT/"assets/tia-startup.json").read_text())
        for count in (0,True,None,1.5,10001):
            self.cfg["pulse"]["startup_cycles"] = count
            self.run_case(2)
        self.cfg["pulse"]["startup_cycles"] = 2
        del self.cfg["pulse"]["period_ns"]
        self.run_case(2)

    def test_startup_report(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/tia-startup.json",
                                "--out","check"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,1,p.stderr or p.stdout)
            text = Path(tmp,"check.md").read_text()
            self.assertIn("最差在第 2 拍",text)
            self.assertIn("后续采样、恢复上界",text)

    def test_unconfirmed_tail_never_recommended(self):
        self.cfg = json.loads((ROOT/"assets/tia-startup.json").read_text())
        self.cfg["pulse"]["startup_cycles"] = 1
        result = self.run_case(3)
        self.assertEqual(result["sampled_status"],"unconfirmed")
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["installed"]["tail_unconfirmed"],["capture"])
        self.assertEqual(result["recommended"]["cap_pf"],2.4)
        self.cfg["candidates_pf"] = []
        self.assertIsNone(self.run_case(3)["recommended"])
        self.cfg["pulse"]["max_capture_pct"] = 8
        result = self.run_case(1)
        self.assertEqual(result["sampled_status"],"over")
        self.assertTrue(result["incomplete"])

    def test_project_tail_checks_tool_and_project_budgets(self):
        verify = ROOT.parent/"ee-sim-verify"
        cfg = json.loads((ROOT/"assets/tia-startup.json").read_text())
        cfg["pulse"]["startup_cycles"] = 1
        project = json.loads((verify/"assets/tia-startup.json").read_text())
        check = project["checks"][0]
        check["args"] = ["input.json"]
        metric = check["metrics"][-2]
        with tempfile.TemporaryDirectory() as tmp:
            for tool,limit,status,code in [(8.165,9,"incomplete",3),(9,8.165,"incomplete",3),
                                           (9,8,"outside",1),(9,9,"within",0)]:
                cfg["pulse"]["max_capture_pct"] = tool
                metric["max"] = limit
                if limit == 8.165:
                    metric["path"] = metric["path"].split(".")
                Path(tmp,"input.json").write_text(json.dumps(cfg))
                Path(tmp,"project.json").write_text(json.dumps(project))
                p = subprocess.run([sys.executable,verify/"scripts/project.py","project.json",
                                    "--out","check"],cwd=tmp,capture_output=True,text=True)
                self.assertEqual(p.returncode,code,p.stderr or p.stdout)
                row = json.loads(Path(tmp,"check.json").read_text())["results"][0]
                self.assertEqual(row["status"],status)
                self.assertEqual(row["incomplete"],code!=0)
                self.assertEqual("未确认，请增加逐拍数" in Path(tmp,"check.md").read_text(),code!=0)
