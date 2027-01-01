import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


def integrate(damped, source=lambda t: 12*min(t,1), duration=300):
    # Independent RK4 solution in microseconds, microhenries and microfarads.
    def slope(t, state):
        i, vc, vd, energy = state
        branch = (vc + .01*i - vd)/.43 if damped else 0
        pin = vc + .01*(i-branch)
        return ((source(t) - .08*i - pin)/2, (i-branch)/10,
                branch/47, .39*branch**2), pin

    def add(x, k, h):
        return tuple(a+h*b for a,b in zip(x,k))

    state = (0.,)*4
    peak = surge = reverse = negative = 0
    dt = .01
    for j in range(round(duration/dt)):
        t = j*dt
        a, pin = slope(t,state)
        peak, surge = max(peak,pin), max(surge,state[0])
        negative, reverse = max(negative,-pin), max(reverse,-state[0])
        b, _ = slope(t+dt/2, add(state,a,dt/2))
        c, _ = slope(t+dt/2, add(state,b,dt/2))
        d, _ = slope(t+dt, add(state,c,dt))
        state = add(state, [x+2*y+2*z+w for x,y,z,w in zip(a,b,c,d)], dt/6)
    return peak, surge, state[3]/1000, negative, reverse


class HotplugTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/"assets/hotplug.json").read_text())

    def run_case(self, code):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"case.json")
            path.write_text(json.dumps(self.cfg))
            p = subprocess.run([sys.executable,ROOT/"scripts/hotplug.py",path],
                               capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
            if code != 2:
                return json.loads(p.stdout)
            self.assertNotIn("Traceback",p.stderr)

    def test_independent_solution(self):
        report = self.run_case(0)
        for name in ("baseline","damped"):
            row = report[name]
            for metric, ref in zip(("pin_v","inrush_a","pulse_mj"),integrate(name=="damped")):
                self.assertAlmostEqual(row[metric],ref,delta=.001)
        self.assertEqual(report["baseline"]["failed"],["pin_v"])
        self.assertGreater(report["damped"]["inrush_a"],report["baseline"]["inrush_a"])

    def test_dip(self):
        def source(t):
            return 12*(min(t,1)-min(1,max(0,t-150))+min(1,max(0,t-200)))
        cfg = json.loads((ROOT/"assets/hotplug-dip.json").read_text())
        cfg["source_trace"]["csv"] = str(ROOT/"assets/hotplug-dip.csv")
        self.cfg = cfg
        row = self.run_case(1)["damped"]
        self.assertEqual(row["failed"],["negative_v","reverse_a"])
        for key, value in zip(("pin_v","inrush_a","pulse_mj","negative_v","reverse_a"),
                              integrate(True,source,500)):
            self.assertAlmostEqual(row[key],value,delta=.002)
        self.assertAlmostEqual(row["negative_at_s"]*1e6,168.94,delta=.05)
        self.assertAlmostEqual(row["reverse_at_s"]*1e6,159.84,delta=.05)
        del cfg["limits"]["negative_v"], cfg["limits"]["reverse_a"]
        legacy = self.run_case(0)["damped"]
        self.assertEqual(legacy["reverse_a"],row["reverse_a"])

    def test_reverse_tail(self):
        self.cfg["limits"].update(negative_v=.3, reverse_a=5)
        self.cfg["stop_us"] = 2
        row = self.run_case(3)["damped"]
        self.assertIn("reverse_a_tail",row["unresolved"])
        self.assertIn("negative_v_tail",row["unresolved"])
        self.assertIsNone(row["reverse_at_s"])
        self.assertIsNone(row["negative_at_s"])

    def test_reverse_corners(self):
        part = self.cfg.pop("damper")
        info = json.loads((ROOT/"assets/hotplug-dip.json").read_text())
        info["source_trace"]["csv"] = str(ROOT/"assets/hotplug-dip.csv")
        self.cfg = dict(candidates=dict(rc=part),cases={},limits=info.pop("limits"),
                        stop_us=info.pop("stop_us"),step_ns=info.pop("step_ns"))
        del info["damper"]
        self.cfg["cases"]["dip"] = info
        result = self.run_case(1)
        self.assertIsNone(result["selected"])
        self.assertEqual(result["candidates"]["rc"]["limiting"],"reverse_a")

    def test_short_window(self):
        self.cfg["stop_us"] = 2
        result = self.run_case(3)
        self.assertTrue(result["incomplete"])
        self.assertIn("pin_v_tail",result["damped"]["unresolved"])
        self.cfg["limits"]["inrush_a"] = 1
        result = self.run_case(1)
        self.assertTrue(result["incomplete"])
        self.assertIn("inrush_a",result["damped"]["failed"])

    def test_energy_and_surge(self):
        self.cfg["limits"].update(pulse_mj=2, inrush_a=25)
        self.assertEqual(self.run_case(1)["damped"]["failed"],["inrush_a","pulse_mj"])

    def test_peak_power_independent_of_energy_limit(self):
        self.cfg["limits"]["peak_w"] = 150
        self.assertEqual(self.run_case(1)["damped"]["failed"], ["peak_w"])

    def test_invalid(self):
        for key,value in (("stop_us",1),("input_uf",0),("source_v",True),("step_ns",.001)):
            saved = self.cfg[key]
            self.cfg[key] = value
            self.run_case(2)
            self.cfg[key] = saved

    def test_project(self):
        verify = ROOT.parent/"ee-sim-verify"
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run([sys.executable,verify/"scripts/project.py",verify/"assets/hotplug.json",
                                "--out","review"],cwd=tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr or p.stdout)
            self.assertIn("阻尼后峰值",Path(tmp,"review.md").read_text())
