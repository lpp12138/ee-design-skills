import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class SequenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.cfg = json.loads((ROOT/"assets/sequence.json").read_text())
        self.rows = (ROOT/"assets/sequence.csv").read_text().splitlines()

    def solve(self, code):
        (self.base/self.cfg["csv"]).write_text("\n".join(self.rows)+"\n")
        plan = self.base/"example.json"
        plan.write_text(json.dumps(self.cfg))
        run = subprocess.run([sys.executable, ROOT/"scripts/sequence.py",plan], text=True,
                             capture_output=True, cwd=ROOT)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def relax_shutdown(self):
        self.cfg["delays"][1]["limits_s"] = [.0004,.0012]

    def test_reverse_shutdown(self):
        r = self.solve(1)
        self.assertEqual(r["delays"][0]["delay_s"], [.00059,.00081])
        self.assertEqual(r["delays"][1]["delay_s"], [.00049,.00071])
        self.assertEqual(r["violations"], 1)
        self.assertFalse(r["incomplete"])

    def test_inclusive_margin(self):
        self.relax_shutdown()
        self.cfg["delays"][0]["limits_s"] = [.00059,.00081]
        self.assertEqual(self.solve(0)["delays"][0]["margin_s"], 0)
        self.cfg["delays"][0]["limits_s"] = [.0006,.00081]
        self.assertTrue(self.solve(3)["incomplete"])

    def test_voltage_uncertainty(self):
        self.relax_shutdown()
        self.cfg["events"]["core_rise"]["error_v"] = .16
        r = self.solve(3)
        self.assertIsNone(r["delays"][0]["delay_s"])
        self.assertEqual(r["events"]["core_rise"]["reasons"], ["no_confirmed_crossing"])

    def test_gap_and_missing_end(self):
        self.relax_shutdown()
        self.rows.pop(7)
        self.assertIn("sample_gap", self.solve(3)["events"]["core_rise"]["reasons"])
        self.rows.pop()
        self.assertIn("missing_window_edge", self.solve(3)["events"]["core_fall"]["reasons"])

    def test_recrossed_and_uncertain_hold(self):
        self.relax_shutdown()
        self.rows[8] = "7e-4,0.8,0"
        self.assertEqual(self.solve(1)["events"]["core_rise"]["reasons"], ["recrossed"])
        self.rows[8] = "7e-4,0.9,0"
        self.assertEqual(self.solve(3)["events"]["core_rise"]["reasons"], ["hold_uncertain"])

    def test_negative_delay(self):
        self.relax_shutdown()
        self.cfg["delays"][0] = {"from":"io_rise","to":"core_rise","limits_s":[-.001,0]}
        self.assertEqual(self.solve(0)["delays"][0]["delay_s"], [-.00081,-.00059])

    def test_malformed(self):
        self.rows[1] = self.rows[2]
        self.solve(2)
        self.rows[1] = "0,NaN,0"
        self.solve(2)
        self.rows[1] = "0,0,0"
        self.cfg["events"]["core_rise"]["error_v"] = -1
        self.solve(2)

    def test_ngspice_rc_ramps(self):
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/sequence.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        for i, line in enumerate((self.base/"rails.dat").read_text().splitlines()):
            t, core, io = map(float, line.split())
            self.assertAlmostEqual(t, i*1e-5, places=12)
            self.rows.append(f"{i}e-5,{core},{io}")
        self.assertEqual(len(self.rows), 302)
        self.cfg["max_gap_s"] = 1e-5
        r = self.solve(1)
        for row, expected in zip(r["delays"], [.0007,.0006], strict=True):
            self.assertLessEqual(row["delay_s"][0], expected)
            self.assertGreaterEqual(row["delay_s"][1], expected)
            self.assertLess(row["delay_s"][1]-row["delay_s"][0], .00009)

    def track(self):
        self.cfg = json.loads((ROOT/"assets/sequence-tracking.json").read_text())
        return self.cfg["tracking"][0]

    def test_tracking_threshold_and_channel_errors(self):
        rule = self.track()
        t = self.solve(1)["tracking"][0]
        self.assertEqual(t["effective_errors_v"], [.0225,.0325])
        self.assertEqual(t["violations"], 7)
        self.assertEqual(t["first_violation_s"], .0006)
        self.assertEqual(t["range_v"], [-1.205,1.405])
        rule["limits_v"] = [-1.205,1.405]
        self.assertEqual(self.solve(0)["tracking"][0]["margin_v"], 0)
        rule["limits_v"] = [-1.205,1.404]
        self.assertIn("possible_violation", self.solve(3)["tracking"][0]["reasons"])

    def test_signed_tracking(self):
        rule = self.track()
        rule["positive"], rule["negative"] = rule["negative"], rule["positive"]
        rule["limits_v"] = [-.9,1.3]
        t = self.solve(1)["tracking"][0]
        self.assertEqual(t["range_v"], [-1.405,1.205])
        self.assertEqual(t["violations"], 7)

    def test_intersample_peak_away_from_midpoint(self):
        rule = self.track()
        self.rows = [self.rows[0], "0,0,0", "0.0001,0.2,0"]
        rule["window_s"] = [0,.0001]
        for key, slew in [("positive",4000),("negative",0)]:
            rule[key].update(error_v=0,timing_error_s=0,max_slew_v_s=slew)
        # A possible 0.3 V peak at 75 us is missed by endpoints and midpoint.
        rule["limits_v"] = [-.2,.25]
        t = self.solve(3)["tracking"][0]
        self.assertEqual(t["range_v"], [-.1,.3])
        self.assertEqual(t["violations"], 0)

    def test_inconsistent_slew_across_many_samples(self):
        rule = self.track()
        rule["positive"].update(error_v=.15,timing_error_s=0,max_slew_v_s=0)
        t = self.solve(3)["tracking"][0]
        self.assertIn("inconsistent_slew:core_v", t["reasons"])
        self.assertIsNone(t["range_v"])

    def test_tracking_missing_evidence_and_failure(self):
        self.track()
        self.rows.pop(3)
        self.rows.pop()
        r = self.solve(1)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["tracking"][0]["reasons"], ["missing_window_edge","sample_gap"])

    def test_tracking_and_order(self):
        rule = json.loads((ROOT/"assets/sequence-tracking.json").read_text())["tracking"][0]
        self.cfg["tracking"] = [rule]
        self.relax_shutdown()
        r = self.solve(1)
        self.assertTrue(all(t["status"] == "within" for t in r["delays"]))
        self.assertEqual(r["tracking"][0]["status"], "over")

    def test_tracking_bad_channels(self):
        rule = self.track()
        rule["positive"]["column"] = "io_v"
        self.solve(2)
        rule["positive"].update(column="core_v",max_slew_v_s=-1)
        self.solve(2)
        rule["positive"].update(max_slew_v_s=1,error_v=None)
        self.solve(2)

    def test_sparse_capture_bounds_dense_ngspice(self):
        self.track()
        self.cfg["tracking"][0]["limits_v"] = [-5,5]
        for key, slew in [("positive",10000), ("negative",18000)]:
            self.cfg["tracking"][0][key].update(max_slew_v_s=slew,error_v=0,timing_error_s=0)
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/sequence.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        values = []
        for i,line in enumerate((self.base/"rails.dat").read_text().splitlines()):
            t,core,io = map(float,line.split())
            values.append(core-io)
            if i % 10 == 0:
                self.rows.append(f"{i}e-5,{core},{io}")
        low,high = self.solve(0)["tracking"][0]["range_v"]
        self.assertEqual(len(values),301)
        self.assertLessEqual(low,min(values))
        self.assertGreaterEqual(high,max(values))

    def ramp_case(self):
        self.cfg = json.loads((ROOT/"assets/ramp.json").read_text())
        self.rows = (ROOT/"assets/ramp.csv").read_text().splitlines()
        return self.cfg["ramps"][0]

    def test_cumulative_reversal_with_good_timing(self):
        self.ramp_case()
        r = self.solve(1)
        self.assertEqual(r["delays"][0]["status"], "within")
        core, io = r["ramps"]
        self.assertEqual(core["reverse_range_v"], [.09,.26])
        self.assertEqual(core["confirmed_pair_s"], [.0002,.0004])
        self.assertEqual(io["status"], "within")

    def test_falling_rebound(self):
        rule = self.ramp_case()
        self.cfg = dict(csv="ramp.csv", max_gap_s=.0001, ramps=[dict(rule,edge="fall")])
        self.rows = ["time_s,core_v"] + [f"{i}e-4,{x}" for i,x in enumerate(
            [1,.8,.6,.65,.7,.5,.3,.1,0])]
        self.assertEqual(self.solve(1)["ramps"][0]["reverse_range_v"], [.09,.26])

    def test_unresolved_between_samples(self):
        rule = self.ramp_case()
        self.cfg = dict(csv="ramp.csv", max_gap_s=.0001, ramps=[rule])
        rule.update(window_s=[0,.0001], error_v=0, max_reverse_v=.049)
        self.rows = ["time_s,core_v","0,0","1e-4,0.1"]
        r = self.solve(3)["ramps"][0]
        self.assertEqual(r["reverse_range_v"], [0,.05])
        rule["max_reverse_v"] = .05
        self.assertEqual(self.solve(0)["ramps"][0]["margin_v"], 0)

    def test_no_slew_means_no_reversal(self):
        rule = self.ramp_case()
        self.cfg = dict(csv="ramp.csv", max_gap_s=.0001, ramps=[rule])
        rule.update(window_s=[0,.0002], max_slew_v_s=0, max_reverse_v=0)
        self.rows = ["time_s,core_v","0,1","1e-4,1","2e-4,1"]
        self.assertEqual(self.solve(0)["ramps"][0]["reverse_range_v"], [0,0])

    def test_slew_inconsistent(self):
        rule = self.ramp_case()
        rule["max_slew_v_s"] = 100
        self.assertEqual(self.solve(3)["ramps"][0]["reasons"], ["inconsistent_slew:core_v"])

    def test_gap_retains_proven_reversal(self):
        self.ramp_case()
        self.rows.pop(4)
        r = self.solve(1)
        self.assertTrue(r["incomplete"])
        self.assertEqual(r["ramps"][0]["reasons"], ["sample_gap"])

    def test_invalid_ramp(self):
        for opts in [dict(edge="both"),dict(max_reverse_v=-1),dict(timing_error_s=-1),
                     dict(window_s=[1,1]),dict(column="time_s")]:
            self.ramp_case().update(opts)
            self.solve(2)

    def test_every_bounded_five_step_walk(self):
        import itertools
        from fractions import Fraction
        from scripts.sequence import ramp
        for edge in ("rise", "fall"):
            sign = 1 if edge == "rise" else -1
            for steps in itertools.product((-1,0,1), repeat=5):
                line = list(itertools.accumulate(steps, initial=0))
                trace = [(Fraction(i), {"v":Fraction(line[i])}) for i in (0,2,5)]
                spec = dict(column="v", edge=edge, window_s=[0,5], max_reverse_v=1,
                            max_slew_v_s=1, error_v=0, timing_error_s=0)
                exact = max(sign*(line[i]-line[j]) for j in range(6) for i in range(j+1))
                lo,hi = ramp(trace, spec, Fraction(3))["reverse_range_v"]
                self.assertLessEqual(lo, exact)
                self.assertGreaterEqual(hi, exact)

    def transition_case(self):
        self.cfg = json.loads((ROOT/"assets/transitions.json").read_text())
        return self.cfg["transitions"]

    def test_transition_directions_and_timebase(self):
        self.transition_case()
        up,down = self.solve(3)["transitions"]
        self.assertEqual(up["status"], "within")
        self.assertEqual(down["status"], "unconfirmed")
        self.assertEqual(down["start"]["threshold_v"], 1.62)
        self.assertEqual(down["stop"]["threshold_v"], .18)
        self.assertEqual(up["duration_s"], [.0001899905,.0004100205])
        self.assertEqual(down["duration_s"], up["duration_s"])
        self.assertAlmostEqual(up["avg_slew_abs_v_s"][0], .8/.0004100205)
        self.assertAlmostEqual(down["avg_slew_abs_v_s"][1], 1.44/.0001899905)

    def test_transition_coincident_brackets(self):
        up, _ = self.transition_case()
        self.cfg["transitions"] = [up]
        up.update(levels_v=[.1,.2], timing_error_s=0, timebase_ppm=0, limits_s=[0,.0001])
        r = self.solve(0)["transitions"][0]
        self.assertEqual(r["duration_s"], [0,.0001])
        self.assertEqual(r["avg_slew_abs_v_s"], [1000,None])
        up["limits_s"] = [.00011,.0002]
        self.assertEqual(self.solve(1)["transitions"][0]["status"], "over")

    def test_transition_unresolved_capture(self):
        up,_ = self.transition_case()
        self.cfg["transitions"] = [up]
        self.rows[8] = "7e-4,0.8,0"
        tr = self.solve(3)["transitions"][0]
        self.assertIn("recrossed", tr["reasons"])
        self.assertIsNone(tr["duration_s"])
        self.rows.pop(8)
        self.assertIn("sample_gap", self.solve(3)["transitions"][0]["reasons"])
        up["levels_v"] = [.1,1.2]
        self.assertIn("no_confirmed_crossing", self.solve(3)["transitions"][0]["reasons"])

    def test_transition_invalid(self):
        for opts in (dict(levels_v=[.9,.1]), dict(levels_v=[.2,.2]), dict(timebase_ppm=-1),
                     dict(timebase_ppm=1e6), dict(edge="x"), dict(limits_s=[-1,0])):
            self.transition_case()[0].update(opts)
            self.solve(2)

    def test_ngspice_transition_durations(self):
        import math
        transitions = self.transition_case()
        for rule in transitions:
            rule.update(error_v=0, timing_error_s=0, timebase_ppm=0, limits_s=[.0002,.00024])
        self.cfg["max_gap_s"] = 1e-5
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/sequence.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        for i,line in enumerate((self.base/"rails.dat").read_text().splitlines()):
            t,core,io = map(float,line.split())
            self.rows.append(f"{i}e-5,{core},{io}")
        for r in self.solve(0)["transitions"]:
            lo,hi = r["duration_s"]
            self.assertLessEqual(lo, math.log(9)*100e-6)
            self.assertGreaterEqual(hi, math.log(9)*100e-6)
            self.assertAlmostEqual(hi-lo, 20e-6)

    def restart(self):
        self.cfg = json.loads((ROOT/"assets/restart.json").read_text())
        self.rows = (ROOT/"assets/restart.csv").read_text().splitlines()
        return self.cfg["power_cycles"][0]

    def test_shared_low_time(self):
        cycle = self.restart()
        common = self.solve(1)["power_cycles"][0]
        self.assertEqual(common["duration_s"], [.00156,.00164])
        self.assertEqual(common["guaranteed_window_s"], [.00172,.00328])
        for rail in cycle["rails"]:
            cycle["rails"] = [rail]
            self.assertEqual(self.solve(0)["power_cycles"][0]["duration_s"], [.00256,.00264])

    def test_rebound_breaks_dwell(self):
        cycle = self.restart()
        cycle["min_off_s"] = .001
        self.rows[6] = "0.0025,0.5,0"
        r = self.solve(1)["power_cycles"][0]
        self.assertLess(r["duration_s"][1], .001)
        self.assertLessEqual(r["possible_window_s"][1], .0025)

    def test_touching_limit_is_not_strictly_low(self):
        cycle = self.restart()
        cycle["min_off_s"] = .001
        for rail in cycle["rails"]:
            rail.update(error_v=0,timing_error_s=0)
        self.rows[6] = "0.0025,0.3,0"
        r = self.solve(1)["power_cycles"][0]
        self.assertEqual(r["duration_s"][1], .0008)

    def test_cycle_timebase(self):
        cycle = self.restart()
        cycle.update(min_off_s=.00156)
        self.assertEqual(self.solve(0)["power_cycles"][0]["margin_s"], 0)
        cycle["timebase_ppm"] = 100
        r = self.solve(3)["power_cycles"][0]
        self.assertEqual(r["duration_s"], [.001559844,.001640164])

    def test_incomplete_cycle(self):
        self.restart()
        self.rows.pop(6)
        self.assertIn("sample_gap", self.solve(3)["power_cycles"][0]["reasons"])
        cycle = self.restart()
        cycle["window_s"] = [.001,.005]
        r = self.solve(3)["power_cycles"][0]
        self.assertIn("cycle_not_bracketed:core_v", r["reasons"])
        self.assertIsNone(r["duration_s"])

    def test_cycle_input_errors(self):
        for opts in [dict(min_off_s=0),dict(rails=[]),dict(timebase_ppm=-1)]:
            self.restart().update(opts)
            self.solve(2)
        cycle = self.restart()
        cycle["rails"][0]["column"] = "io_v"
        self.solve(2)

    def test_cycle_constant_high(self):
        cycle = self.restart()
        self.rows = [self.rows[0]]+[f"{i*5}e-4,1,1" for i in range(11)]
        for rail in cycle["rails"]:
            rail["max_slew_v_s"] = 0
        r = self.solve(1)["power_cycles"][0]
        self.assertEqual(r["duration_s"], [0,0])
        self.assertIsNone(r["possible_window_s"])

    def test_dwell_bounds_cover_piecewise_linear_walks(self):
        import itertools
        from fractions import Fraction
        from scripts.sequence import power_cycle
        rule = dict(window_s=[0,6], min_off_s=1,
                    rails=[dict(column="v",below_v=1,error_v=0,timing_error_s=0,max_slew_v_s=1)])
        for middle in itertools.product((0,1,2), repeat=5):
            volts = (2, *middle, 2)
            if any(abs(x-y)>1 for x,y in zip(volts,volts[1:])):
                continue
            samples = [(Fraction(i),dict(v=Fraction(volts[i]))) for i in (0,2,4,6)]
            low, high = power_cycle(samples, rule, Fraction(2))["duration_s"]
            # Adjacent values differ by at most one: a run of k zero samples
            # is bounded on each side by 1 V and spans k+1 seconds.
            exact = max((len(list(g))+1 for v,g in itertools.groupby(volts) if v==0),default=0)
            self.assertLessEqual(low, exact)
            self.assertGreaterEqual(high, exact)

    def enable_case(self):
        self.cfg = json.loads((ROOT/"assets/restart-enable.json").read_text())
        self.rows = (ROOT/"assets/restart-enable.csv").read_text().splitlines()
        return self.cfg["power_cycles"][0]

    def test_enable_excludes_earlier_discharge(self):
        cycle = self.enable_case()
        r = self.solve(1)["power_cycles"][0]
        self.assertEqual(r["duration_s"], [.00027,.00083])
        self.assertEqual(r["crossing_s"], [.00349,.00401])
        self.assertEqual(r["guaranteed_window_s"], [.00322,.00349])
        del cycle["before_event"]
        self.assertEqual(self.solve(0)["power_cycles"][0]["duration_s"], [.00206,.00214])

    def test_active_low_reenable(self):
        cycle = self.enable_case()
        self.cfg["events"]["enable"]["edge"] = "fall"
        self.rows[1:] = [line[:-1]+str(1-int(line[-1])) for line in self.rows[1:]]
        cycle["min_off_s"] = .0005
        self.assertEqual(self.solve(3)["power_cycles"][0]["duration_s"], [.00027,.00083])
        cycle["min_off_s"] = .00027
        self.assertEqual(self.solve(0)["power_cycles"][0]["margin_s"], 0)

    def test_enable_is_missing_or_bounces(self):
        self.enable_case()
        self.rows[9:] = [line[:-1]+"0" for line in self.rows[9:]]
        cycle = self.solve(3)["power_cycles"][0]
        self.assertEqual(cycle["reasons"], ["unconfirmed_control_edge"])
        self.assertIsNone(cycle["duration_s"])
        self.enable_case()
        self.rows[10] = "0.0045,0.5,0"
        r = self.solve(1)
        self.assertEqual(r["events"]["enable"]["reasons"], ["recrossed"])
        self.assertTrue(r["incomplete"])
        self.assertIsNone(r["power_cycles"][0]["duration_s"])

    def test_enable_outside_or_invalid(self):
        cycle = self.enable_case()
        cycle["window_s"] = [0,.003]
        self.assertIn("edge_outside_cycle",self.solve(3)["power_cycles"][0]["reasons"])
        cycle["before_event"] = "unknown"
        self.solve(2)
        self.enable_case()
        self.cfg["events"]["enable"]["column"] = "core_v"
        self.solve(2)

    def test_enable_boundary_and_disconnected_runs(self):
        from scripts.sequence_off import before_edge
        runs = [(1,4),(4,6),(8,10)]
        self.assertEqual(before_edge(runs,runs,(4,4)), (3,[1,4],3,[1,4]))
        self.assertEqual(before_edge(runs,runs,(3,5)), (0,None,3,[1,4]))
        self.assertEqual(before_edge(runs,runs,(7,8)), (0,None,0,None))
        self.assertEqual(before_edge(runs,runs,(8,9)), (0,None,1,[8,9]))

    def test_enable_bounds_against_brute_force(self):
        from scripts.sequence_off import before_edge
        from fractions import Fraction
        import itertools
        for bits in itertools.product([0,1], repeat=5):
            runs = [(i,i+1) for i,v in enumerate(bits) if v]
            for left in range(5):
                for right in range(left+1,6):
                    lo,_,hi,_ = before_edge(runs,runs,(left,right))
                    for t in (Fraction(k,4) for k in range(left*4,right*4+1)):
                        duration = max((t-a for a,b in runs if a<t<=b),default=0)
                        self.assertLessEqual(lo,duration)
                        self.assertGreaterEqual(hi,duration)

    def reset_case(self):
        self.cfg = json.loads((ROOT/"assets/reset-release.json").read_text())
        self.rows = (ROOT/"assets/reset-release.csv").read_text().splitlines()
        return self.cfg["valid_before"][0]

    def test_reset_over_and_undervoltage(self):
        self.reset_case()
        for v in ("1.95","1.65"):
            self.rows[13] = "12e-4,1,"+v+",0"
            r = self.solve(1)["valid_before"][0]
            self.assertGreater(r["rails"][0]["duration_s"][0], .0006)
            self.assertEqual(r["rails"][1]["duration_s"], r["duration_s"])
            self.assertAlmostEqual(r["duration_s"][0], .0002533333333)
            self.assertAlmostEqual(r["duration_s"][1], .00038)

    def test_reset_recovery_and_limited_record(self):
        hold = self.reset_case()
        self.rows[13] = "12e-4,1,1.8,0"
        hold["window_s"] = [.0006,.002]
        r = self.solve(0)["valid_before"][0]
        self.assertTrue(r["clipped_at_start"])
        self.assertEqual(r["duration_s"], [.000895,.001005])
        hold["window_s"] = [.001,.002]
        r = self.solve(3)["valid_before"][0]
        self.assertIn("insufficient_pretrigger", r["reasons"])
        self.assertIsNone(r["duration_s"])

    def test_reset_ambiguous_and_missing(self):
        hold = self.reset_case()
        hold["min_valid_s"] = .0003
        self.assertIn("valid_time_uncertain",self.solve(3)["valid_before"][0]["reasons"])
        self.rows = [line.replace(",3",",0") for line in self.rows]
        self.assertIn("unconfirmed_control_edge",self.solve(3)["valid_before"][0]["reasons"])

    def test_reset_inclusive_limits(self):
        hold = self.reset_case()
        hold["window_s"] = [.0005,.002]
        for rail in hold["rails"]:
            rail.update(max_slew_v_s=0, error_v=0, timing_error_s=0)
        for i in range(5,21):
            self.rows[i+1] = f"{i}e-4,0.9,1.9,{3 if i>=16 else 0}"
        self.assertEqual(self.solve(0)["valid_before"][0]["duration_s"], [.000995,.001105])

    def test_reset_touches_upper_limit_between_samples(self):
        hold = self.reset_case()
        self.rows[13] = "12e-4,1,1.8,0"
        for rail in hold["rails"]:
            rail.update(max_slew_v_s=2000,error_v=0,timing_error_s=0)
        self.assertEqual(self.solve(0)["valid_before"][0]["status"], "within")
        hold["rails"][0]["max_slew_v_s"] = 2001
        self.assertEqual(self.solve(3)["valid_before"][0]["duration_s"][0], 0)

    def test_reset_bad_setup(self):
        for update in (dict(rails=[]),dict(before_event="bad"),dict(min_valid_s=0)):
            self.reset_case().update(update)
            self.solve(2)
        self.reset_case()["rails"][0]["limits_v"] = [1,1]
        self.solve(2)
        self.reset_case()["rails"][0]["column"] = "reset_v"
        self.solve(2)

    def test_reset_spice_pulse_recovery(self):
        import math
        hold = self.reset_case()
        self.cfg["max_gap_s"] = .00001
        self.cfg["events"]["reset_n"].update(error_v=0,timing_error_s=0)
        for rail in hold["rails"]:
            rail.update(max_slew_v_s=2000,error_v=0,timing_error_s=0)
        subprocess.run(["ngspice","-n","-b",ROOT/"assets/reset-release.cir"],cwd=self.base,
                       check=True,capture_output=True)
        self.rows = self.rows[:1]
        for i,line in enumerate((self.base/"release.dat").read_text().splitlines()):
            t,core,io,rst = map(float,line.split())
            self.assertAlmostEqual(t, i*1e-5, places=12)
            self.rows.append(f"{i}e-5,{core},{io},{rst}")
        r = self.solve(1)["valid_before"][0]
        # Exact RC response after a trapezoid with 1 us ramps and 300 us flat top.
        peak = .2*100*(-math.expm1(-.01))*(-math.expm1(-3.01))
        recovery_us = 1202 + 100*math.log(peak/.1)
        duration = (1500.5-recovery_us)*1e-6
        self.assertLessEqual(r["duration_s"][0], duration)
        self.assertGreaterEqual(r["duration_s"][1], duration)
        self.assertLess(r["duration_s"][1]-r["duration_s"][0], .00005)
