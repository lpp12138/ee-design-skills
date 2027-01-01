import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from scripts.coupled_scope import capture, capture_plan, coverage, grid_offsets, offset_sets, repeat_scan
from scripts.coupled_sweep import intersect, valid_centers, window_minimum
from scripts.coupled_wave import envelope, excursions

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/crosstalk.kicad_pcb").read_text()


class CoupledTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.cfg = json.loads((ROOT/"assets/coupled.json").read_text())

    def run_case(self, expected=1, board=BOARD, out=False, sweep=None, probe=None):
        (self.path/"board.kicad_pcb").write_text(board)
        (self.path/"config.json").write_text(json.dumps(self.cfg))
        cmd = ["uv", "run", ROOT/"scripts/coupled.py", "board.kicad_pcb", "config.json"]
        if probe is not None:
            (self.path/"probe.json").write_text(json.dumps(probe))
            cmd.extend(["--probe", "probe.json"])
        if sweep is not None:
            (self.path/"grid.json").write_text(json.dumps(sweep))
            cmd.extend(["--sweep", "grid.json"])
        proc = subprocess.run(cmd+(["--out", "sim"] if out else []), cwd=self.path, text=True, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        if expected != 2:
            return json.loads(proc.stdout)

    def test_closed_form_first_step_and_artifacts(self):
        report = self.run_case(out=True)
        self.assertAlmostEqual(report["run"]["length_mm"], 13.2)
        self.assertAlmostEqual(report["next"]["peak_mv"], 500*(60/110-40/90), places=4)
        self.assertAlmostEqual(report["fext"]["peak_mv"], -27.15, delta=.25)
        self.assertLess(report["fext"]["margin_mv"], 0)
        folder = self.path/"sim"
        self.assertEqual(json.loads((folder/"report.json").read_text()), report)
        self.assertFalse(report["next"]["excursions"])
        event, = report["fext"]["excursions"]
        self.assertAlmostEqual(event["start_ps"], 84.06, delta=.1)
        self.assertAlmostEqual(event["duration_ps"], 56.65, delta=.15)
        self.assertFalse(event["clipped_end"])
        with (folder/"excursions.csv").open() as f:
            exported, = csv.DictReader(f)
        self.assertEqual(exported["port"], "fext")
        self.assertEqual(float(exported["duration_ps"]), event["duration_ps"])
        tree = ElementTree.parse(folder/"wave.svg")
        self.assertEqual(len(tree.findall(".//{*}polyline")), 2)
        self.assertIn("ps over limit", "".join(tree.getroot().itertext()))
        self.assertIn("Teven", (folder/"pair.cir").read_text())
        with (folder/"wave.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertAlmostEqual(float(rows[-1]["time_ps"]), 800)
        self.assertAlmostEqual(min(float(r["fext_mv"]) for r in rows), report["fext"]["peak_mv"])
        # Check delayed reflection trains independent of the controlled-source deck.
        def reflected(t, z, delay):
            gamma = (50-z)/(50+z)
            launch = .5*z/(50+z)
            def ramp(at):
                return min(1, max(0, (t-at)/60))
            near = launch*ramp(0)
            far = 0
            for i in range(6):
                far += launch*gamma**(2*i)*(1+gamma)*ramp((2*i+1)*delay)
                near += launch*gamma**(2*i+1)*(1+gamma)*ramp((2*i+2)*delay)
            return near, far
        errors = []
        for row in rows:
            t = float(row["time_ps"])
            even, odd = reflected(t, 60, 85.8), reflected(t, 40, 79.2)
            for i, key in enumerate(("next_mv", "fext_mv")):
                errors.append(abs(float(row[key])-1000*(even[i]-odd[i])))
        self.assertLess(max(errors), .3)
        self.run_case(2, out=True)

    def test_identical_modes_cancel(self):
        self.cfg.update(even_ohm=52, odd_ohm=52, even_ps_per_mm=6, source_ohm=25,
                        victim_near_ohm=90, victim_far_ohm=100)
        report = self.run_case(0)
        for name in ("next", "fext"):
            self.assertAlmostEqual(report[name]["peak_mv"], 0, places=6)

    def test_delay_only_matched_modes(self):
        self.cfg.update(even_ohm=50, odd_ohm=50)
        report = self.run_case()
        self.assertAlmostEqual(report["next"]["peak_mv"], 0, places=6)
        self.assertAlmostEqual(report["fext"]["peak_mv"], -250*6.6/60, places=5)
        self.cfg.update(even_ps_per_mm=6, odd_ps_per_mm=6.5)
        self.assertAlmostEqual(self.run_case()["fext"]["peak_mv"], 27.5, places=5)

    def test_reverse_drive_and_step_convergence(self):
        self.cfg.update(aggressor_near_mm=[26.6, 10], victim_near_mm=[26.6, 10.6], step_ps=.125)
        report = self.run_case()
        self.assertEqual(report["run"]["victim_far_mm"], [13.4, 10.6])
        self.assertAlmostEqual(report["fext"]["peak_mv"], -27.15, delta=.25)

    def test_model_must_match(self):
        for key, value in [("gap_mm", .41), ("width_mm", .15), ("layer", "B.Cu"),
                           ("victim_near_mm", [26.6, 10.6]), ("observe_ps", 70), ("step_ps", 0),
                           ("model_source", ""), ("even_ohm", "60\n.end")]:
            with self.subTest(key=key):
                old = self.cfg[key]
                self.cfg[key] = value
                self.run_case(2)
                self.cfg[key] = old
        self.run_case(2, BOARD.replace("(width 0.2)", "(width 0.25)", 1))

    def test_sweep_includes_original_and_checks_drive(self):
        spec = json.loads((ROOT/"assets/coupled-sweep.json").read_text())
        spec["rise_ps"].remove(60)
        spec["source_ohm"].remove(50)
        result = self.run_case(out=True, sweep=spec)
        self.assertEqual(result["baseline_case"], "case-005")
        self.assertEqual(len(result["cases"]), 20)
        self.assertIsNone(result["selected_ohm"])
        best = result["candidates"][0]
        self.assertEqual(best["source_ohm"], 65)
        self.assertEqual(best["limiting_check"], "fext")
        self.assertAlmostEqual(best["worst_margin_mv"], -3.58, delta=.1)
        self.assertEqual(result["candidates"][-1]["limiting_check"], "signal")
        with (self.path/"sim/cases.csv").open() as f:
            cases = list(csv.DictReader(f))
        self.assertEqual(len(cases), 20)
        for case in cases:
            details = json.loads((self.path/"sim"/case["id"]/"report.json").read_text())
            self.assertEqual(float(case["fext_peak_mv"]), details["fext"]["peak_mv"])
            self.assertTrue((self.path/"sim"/case["id"]/"wave.svg").is_file())

    def test_sweep_requires_every_rise(self):
        self.cfg.update(rise_ps=80)
        spec = dict(source_ohm=[100, 65], rise_ps=[120], aggressor_sample_ps=220, aggressor_min_v=.4)
        report = self.run_case(0, sweep=spec)
        self.assertEqual(report["selected_ohm"], 65)
        self.assertTrue(any(row["passed"] and row["source_ohm"] == 50 for row in report["cases"]))
        self.assertFalse(next(c for c in report["candidates"] if c["source_ohm"] == 50)["passed"])

    def test_window_rejects_nominal_sample_and_exports(self):
        spec = json.loads((ROOT/"assets/coupled-window.json").read_text())
        result = self.run_case(out=True, sweep=spec)
        case = result["cases"][11]
        self.assertEqual(case["id"], "case-012")
        self.assertGreater(case["aggressor_far_v"], .4)
        self.assertEqual((case["window_start_ps"], case["window_end_ps"]), (185, 240))
        self.assertAlmostEqual(case["window_min_v"], .36704, delta=.0002)
        self.assertEqual(case["limiting_check"], "signal")
        self.assertFalse(case["passed"])
        folder = self.path/"sim/case-012"
        details = json.loads((folder/"report.json").read_text())
        self.assertEqual(details["sampled_status"], "over")
        self.assertEqual(details["signal_window"]["minimum_ps"], 185)
        self.assertEqual(len(ElementTree.parse(folder/"wave.svg").findall(".//{*}polyline")), 3)
        candidate = next(c for c in result["candidates"] if c["source_ohm"] == 65)
        interval, = candidate["common_signal_centers_ps"]
        self.assertAlmostEqual(interval[0], 229.203, delta=.1)
        self.assertEqual(interval[1], 780)
        self.assertFalse(candidate["noise_passed"])
        self.assertIsNone(result["selected_ohm"])

    def test_window_recovery(self):
        self.cfg.update(rise_ps=80)
        spec = dict(source_ohm=[65], rise_ps=[120], aggressor_sample_ps=220, aggressor_min_v=.4,
                    setup_ps=30, hold_ps=15, jitter_peak_ps=5)
        self.assertIsNone(self.run_case(sweep=spec)["selected_ohm"])
        spec["aggressor_sample_ps"] = 235
        self.assertEqual(self.run_case(0, sweep=spec)["selected_ohm"], 65)

    def test_falling_edge_symmetry_and_high_low_checks(self):
        spec = json.loads((ROOT/"assets/coupled-edges.json").read_text())
        report = self.run_case(out=True, sweep=spec)
        self.assertEqual(len(report["cases"]), 8)
        up, _, down, slow = report["cases"][:4]
        self.assertEqual(down["edge"], "fall")
        self.assertIsNone(down["rise_ps"])
        self.assertEqual(down["fall_ps"], 60)
        for port in ("next", "fext"):
            self.assertAlmostEqual(up[port+"_peak_mv"], -down[port+"_peak_mv"], delta=.01)
            self.assertAlmostEqual(up[port+"_total_over_ps"], down[port+"_total_over_ps"], delta=.01)
        self.assertAlmostEqual(up["aggressor_far_v"]+down["aggressor_far_v"], .5, places=5)
        self.assertLess(slow["aggressor_far_v"], .08)
        self.assertAlmostEqual(slow["window_max_v"], .16325, delta=.0002)
        self.assertEqual(slow["limiting_check"], "signal")
        self.assertFalse(slow["passed"])
        folder = self.path/"sim"/slow["id"]
        data = json.loads((folder/"report.json").read_text())
        self.assertEqual(data["signal_window"]["maximum_ps"], 205)
        self.assertNotIn("minimum_ps", data["signal_window"])
        self.assertIn("Required ≤ 0.08 V", "".join(ElementTree.parse(folder/"wave.svg").getroot().itertext()))
        self.assertTrue(all(r["common_signal_centers_ps"][0][0] > 240 for r in report["candidates"]))

    def test_fall_can_disqualify_otherwise_valid_choice(self):
        self.cfg.update(rise_ps=80)
        spec = dict(source_ohm=[65], rise_ps=[80], aggressor_sample_ps=240, aggressor_min_v=.4,
                    setup_ps=30, hold_ps=15, jitter_peak_ps=5)
        self.assertEqual(self.run_case(0, sweep=spec)["selected_ohm"], 65)
        spec.update(fall_ps=[180], aggressor_low_max_v=.08)
        both = self.run_case(sweep=spec)
        self.assertIsNone(both["selected_ohm"])
        spec["aggressor_sample_ps"] = 290
        self.assertEqual(self.run_case(0, sweep=spec)["selected_ohm"], 65)

    def test_asymmetric_resistance_and_initial_condition(self):
        spec = json.loads((ROOT/"assets/coupled-series.json").read_text())
        spec.update(series_ohm=[0], rise_ps=[60], fall_ps=[75])
        report = self.run_case(out=True, sweep=spec)
        self.assertEqual(report["sweep"]["series_ohm"], [0, 30])
        self.assertEqual(len(report["cases"]), 8)
        self.assertEqual(report["baseline_case"], "case-005")
        self.assertEqual(report["selection_axis"], "series_ohm")
        self.assertNotIn("selected_ohm", report)
        self.assertIsNone(report["selected_series_ohm"])
        for item in report["cases"]:
            folder = self.path/"sim"/item["id"]
            deck = (folder/"pair.cir").read_text()
            self.assertIn("Bdrive", deck)
            self.assertEqual("Rseries" in deck, item["series_ohm"] > 0)
            model = json.loads((folder/"report.json").read_text())["model"]
            self.assertNotIn("source_ohm", model)
            self.assertEqual(model["source_high_ohm"], 20+item["actual_series_ohm"])
            self.assertEqual(model["source_low_ohm"], 12+item["actual_series_ohm"])
            if item["edge"] == "fall":
                with (folder/"wave.csv").open() as f:
                    start = next(csv.DictReader(f))
                expected = 50/(50+item["source_high_ohm"])
                self.assertAlmostEqual(float(start["aggressor_far_v"]), expected, places=6)

    def test_resistor_tolerance_can_disqualify_nominal(self):
        self.cfg.update(fext_limit_mv=25)
        spec = json.loads((ROOT/"assets/coupled-series.json").read_text())
        spec.update(series_ohm=[47], tolerance_pct=0, rise_ps=[60], fall_ps=[120])
        nominal = self.run_case(0, sweep=spec)
        self.assertEqual(nominal["selected_series_ohm"], 47)
        spec["tolerance_pct"] = 5
        full = self.run_case(sweep=spec)
        self.assertIsNone(full["selected_series_ohm"])
        worst = full["candidates"][0]["worst_case"]
        item = next(r for r in full["cases"] if r["id"] == worst)
        self.assertEqual(item["limiting_check"], "fext")
        self.assertAlmostEqual(item["actual_series_ohm"], 44.65)

    def test_equal_resistances_reproduce_fixed_source(self):
        common = dict(rise_ps=[60], fall_ps=[75], aggressor_sample_ps=220,
                      aggressor_min_v=.4, aggressor_low_max_v=.08)
        fixed = self.run_case(sweep=dict(common, source_ohm=[50]))
        split = self.run_case(sweep=dict(common, series_ohm=[30], driver_high_ohm=20,
                                         driver_low_ohm=20, tolerance_pct=0))
        for a, b in zip(fixed["cases"], split["cases"], strict=True):
            for key in ("next_peak_mv", "fext_peak_mv", "signal_margin_mv"):
                self.assertAlmostEqual(a[key], b[key], delta=.02)

    def test_feed_placement_keeps_total_and_tracks_pin(self):
        spec = json.loads((ROOT/"assets/coupled-placement.json").read_text())
        spec.update(tolerance_pct=0, rise_ps=[60], fall_ps=[75])
        result = self.run_case(out=True, sweep=spec)
        self.assertEqual(result["sweep"]["feed"]["positions_mm"], [0, 4, 8, 12])
        self.assertEqual(len(result["cases"]), 16)
        self.assertEqual(result["baseline_case"], "case-003")
        self.assertIsNone(result["selected_position_mm"])
        for item in result["cases"]:
            folder = self.path/"sim"/item["id"]
            deck = (folder/"pair.cir").read_text()
            self.assertEqual(item["lead_ps"]+item["post_ps"], 72)
            self.assertEqual("Tlead" in deck, item["position_mm"] != 0)
            self.assertEqual("Tpost" in deck, item["position_mm"] != 12)
            with (folder/"wave.csv").open() as f:
                pin = [float(r["driver_pin_v"]) for r in csv.DictReader(f)]
            self.assertEqual(item["pin_max_v"], max(pin))
            self.assertEqual(item["pin_min_v"], min(pin))
        near, middle = result["cases"][8], result["cases"][10]
        self.assertGreater(abs(middle["fext_peak_mv"])-abs(near["fext_peak_mv"]), 4)
        self.cfg.update(fext_limit_mv=26)
        selected = self.run_case(0, sweep=spec)
        self.assertEqual((selected["selected_series_ohm"], selected["selected_position_mm"]), (47, 0))

    def test_zero_link_position_independent_and_matched_delay(self):
        self.cfg.update(even_ohm=50, odd_ohm=50, even_ps_per_mm=6)
        spec = dict(series_ohm=[0], driver_high_ohm=50, driver_low_ohm=50, tolerance_pct=5,
                    rise_ps=[60], aggressor_sample_ps=181.2, aggressor_min_v=.2,
                    feed=dict(length_mm=12, z0_ohm=50, ps_per_mm=6, installed_mm=4, positions_mm=[0,12]))
        result = self.run_case(0, sweep=spec, out=True)
        self.assertEqual(len(result["cases"]), 3)
        for case in result["cases"]:
            # 72 ps of feed plus 79.2 ps coupled flight, halfway through the 60 ps ramp.
            self.assertAlmostEqual(case["aggressor_far_v"], .25, delta=.0005)
            deck = (self.path/"sim"/case["id"]/"pair.cir").read_text()
            self.assertNotIn("Tlead", deck)
            self.assertNotIn("Rseries", deck)
            self.assertEqual(case["pin_max_v"], result["cases"][0]["pin_max_v"])

    def test_routed_feed_matches_manual_and_clips_inside_segment(self):
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        report = self.run_case(board=board, sweep=spec)
        route = report["routed_feed"]
        self.assertAlmostEqual(route["installed_mm"], 4+8**.5)
        self.assertAlmostEqual(route["post_to_near_mm"], 3.4)
        self.assertAlmostEqual(route["tail_mm"], 3.4)
        self.assertAlmostEqual(route["coupled_mm"], 13.2)
        self.assertEqual(route["installed_series_ohm"], 30)
        self.assertEqual(route["resistor_entry_mm"], [8, 10])
        self.assertEqual(report["baseline_case"], "case-003")
        manual = self.run_case(board=board, sweep=report["sweep"])
        self.assertEqual(report["cases"], manual["cases"])
        split = board.replace("(start 10 10) (end 17 10)",
                              "(start 17 10) (end 13.4 10) (width 0.2) (layer F.Cu) (net 1)) "
                              "(segment (start 10 10) (end 13.4 10)").replace("(layer F.Cu)", '(layer "F.Cu")')
        again = self.run_case(board=split.replace('value "30"', 'value "30R"'), sweep=spec)
        self.assertEqual(again["cases"], report["cases"])

    def test_routed_feed_refuses_wrong_board_or_direction(self):
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        for invalid in [board.replace('value "30"', 'value "33"'),
                        board.replace('value "30"', 'value "DNP"'),
                        board.replace("(start 8 10)", "(start 8.3 10)"),
                        board.replace("(start 2 12) (end 4 10) (width 0.2)",
                                      "(start 2 12) (end 4 10) (width 0.3)"),
                        board.rstrip()[:-1]+'(segment (start 4 10)(end 5 11)(width 0.2)(layer "F.Cu")(net 3)))']:
            self.run_case(2, board=invalid, sweep=spec)
        self.run_case(2, board=board, sweep=dict(spec, feed=dict(spec["feed"], installed_mm=1)))
        self.cfg.update(aggressor_near_mm=[26.6, 10], victim_near_mm=[26.6, 10.6])
        self.run_case(2, board=board, sweep=spec)

    def test_tail_moves_sample_to_receiver(self):
        self.cfg.update(even_ohm=50, odd_ohm=50, even_ps_per_mm=6)
        spec = dict(series_ohm=[0], driver_high_ohm=50, driver_low_ohm=50, tolerance_pct=0,
                    rise_ps=[60], fall_ps=[60], aggressor_sample_ps=193.2,
                    aggressor_min_v=.3, aggressor_low_max_v=.2,
                    feed=dict(length_mm=12, z0_ohm=50, ps_per_mm=6, installed_mm=0, positions_mm=[0]))
        self.assertEqual(self.run_case(0, sweep=spec)["cases"][0]["sample_node"], "af")
        spec["feed"]["tail_mm"] = 4
        report = self.run_case(sweep=spec, out=True)
        up, down = report["cases"]
        # 151.2 ps to the exit, 175.2 ps to the receiver, 60 ps full ramp.
        for item, end, rx in ((up, .35, .15), (down, .15, .35)):
            self.assertEqual(item["sample_node"], "rx")
            self.assertAlmostEqual(item["aggressor_far_v"], end, delta=.0005)
            self.assertAlmostEqual(item["receiver_v"], rx, delta=.0005)
            self.assertAlmostEqual(item["signal_margin_mv"], -150, delta=.5)
            self.assertFalse(item["passed"])
            folder = self.path/"sim"/item["id"]
            self.assertIn("Ttail af 0 rx 0", (folder/"pair.cir").read_text())
            self.assertIn("Rload rx 0", (folder/"pair.cir").read_text())
            with (folder/"wave.csv").open() as f:
                self.assertIn("receiver_v", csv.DictReader(f).fieldnames)
            self.assertEqual(len(ElementTree.parse(folder/"wave.svg").findall(".//{*}polyline")), 4)
        self.assertAlmostEqual(report["candidates"][0]["common_signal_centers_ps"][0][0], 211.2, delta=.02)

    def test_tail_handles_load_reflection(self):
        self.cfg.update(even_ohm=50, odd_ohm=50, even_ps_per_mm=6, aggressor_far_ohm=100)
        spec = dict(series_ohm=[0], driver_high_ohm=50, driver_low_ohm=50, tolerance_pct=0,
                    rise_ps=[60], aggressor_sample_ps=250, aggressor_min_v=.6,
                    feed=dict(length_mm=12, z0_ohm=50, ps_per_mm=6, installed_mm=0,
                              positions_mm=[0], tail_mm=10))
        case, = self.run_case(sweep=spec)["cases"]
        # At 250 ps reflection has reached the receiver but not yet returned to af.
        self.assertAlmostEqual(case["aggressor_far_v"], .5, delta=.0005)
        self.assertAlmostEqual(case["receiver_v"], (250-211.2)/60*2/3, delta=.0005)
        spec["feed"]["tail_mm"] = -1
        self.run_case(2, sweep=spec)

    def test_victim_pads_and_reflection(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-pads.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        report = self.run_case(board=board, sweep=spec, out=True)
        case = report["cases"][2]
        self.assertAlmostEqual(report["run"]["victim_route"]["near_mm"], 3.4*2**.5)
        self.assertAlmostEqual(case["receiver_v"], .49175, delta=.001)
        self.assertAlmostEqual(case["boundary_fext_mv"], -33.31, delta=.25)
        self.assertAlmostEqual(case["fext_peak_mv"], -44.39, delta=.25)
        folder = self.path/"sim"/case["id"]
        with (folder/"wave.csv").open() as f:
            samples = list(csv.DictReader(f))
        for name in ("next", "fext"):
            for prefix in ("", "boundary_"):
                peak = max((float(s[prefix+name+"_mv"]) for s in samples), key=abs)
                self.assertEqual(peak, case[prefix+name+("_mv" if prefix else "_peak_mv")])
        self.assertEqual(len(ElementTree.parse(folder/"wave.svg").findall(".//{*}polyline")), 6)
        self.cfg.update(step_ps=.25)
        finer = self.run_case(board=board, sweep=spec)["cases"][2]
        self.assertAlmostEqual(finer["fext_peak_mv"], case["fext_peak_mv"], delta=.25)

    def test_matched_victim_pads_delay_and_peak_gate(self):
        self.cfg = json.loads((ROOT/"assets/coupled-pads.json").read_text())
        self.cfg.update(fext_limit_mv=30, next_limit_mv=60)
        loaded = self.run_case()
        self.assertLess(abs(loaded["boundary"]["fext"]["peak_mv"]), 30)
        self.assertGreater(abs(loaded["fext"]["peak_mv"]), 30)
        self.cfg.update(victim_far_ohm=50)
        matched = self.run_case(0)
        for port in ("next", "fext"):
            self.assertAlmostEqual(matched[port]["peak_mv"], matched["boundary"][port]["peak_mv"], delta=.1)
            self.assertEqual(matched[port]["excursions"], [])
        self.cfg.update(fext_limit_mv=20)
        hit = self.run_case()
        entry = hit["fext"]["excursions"][0]["start_ps"]
        del self.cfg["victim_route"]
        boundary = self.run_case()
        self.assertAlmostEqual(entry-boundary["fext"]["excursions"][0]["start_ps"], 28.85, delta=.1)

    def test_wrong_victim_pads(self):
        self.cfg = json.loads((ROOT/"assets/coupled-pads.json").read_text())
        for patch in (dict(near=["TP4","1"], far=["TP3","1"]), dict(near=["TP1","1"]),
                      dict(z0_ohm=0), dict(ps_per_mm=-1), dict(far="TP4")):
            old = self.cfg["victim_route"]
            self.cfg["victim_route"] = dict(old, **patch)
            self.run_case(2)
            self.cfg["victim_route"] = old

    def test_probe_can_hide_fext_without_changing_selection(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-probe.json").read_text())
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        self.assertEqual(report["sampled_status"], "over")
        self.assertIsNone(report["selected_series_ohm"])
        comparison = report["probe_comparison"]
        self.assertEqual(comparison["masked"], [c["id"] for c in report["cases"]])
        self.assertEqual(comparison["probed_status"], "within")
        self.assertEqual(comparison["introduced"], [])
        far = comparison["cases"][2]["fext"]
        self.assertAlmostEqual(far["bare_peak_mv"], -41.46, delta=.25)
        self.assertAlmostEqual(far["probed_peak_mv"], -15.68, delta=.25)
        folder = self.path/"sim"
        with (folder/"probe-comparison.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 12)
        self.assertEqual([r["check"] for r in rows if r["changed"] == "True"], ["fext"]*4)
        self.assertNotIn("Cprobe", (folder/"case-003/pair.cir").read_text())
        deck = (folder/"probed/case-003/pair.cir").read_text()
        for component in ("Cin_receiver rx", "Cin_victim_near vn", "Cin_victim_far vf",
                          "Cprobe_victim_far vf", "Rprobe_victim_far vf"):
            self.assertIn(component, deck)

    def test_matched_ramp_rc_and_probe_can_introduce_failure(self):
        self.cfg.update(even_ohm=50, odd_ohm=50, even_ps_per_mm=6, input_pf={"receiver": 2})
        spec = dict(source_ohm=[50], rise_ps=[60], aggressor_sample_ps=139.2, aggressor_min_v=.18)
        report = self.run_case(0, sweep=spec, probe={"receiver": dict(pf=5, ohm=1000000)})
        # Matched source. Delay 79.2 ps, tau = (50 || 50) ohm * 2 pF = 50 ps.
        target = .5*(1-50/60*(1-math.exp(-60/50)))
        self.assertAlmostEqual(report["cases"][0]["receiver_v"], target, delta=.0001)
        self.assertEqual(report["selected_ohm"], 50)
        self.assertEqual(report["probe_comparison"]["introduced"], ["case-001"])
        self.assertTrue(report["probe_comparison"]["cases"][0]["signal"]["changed"])

    def test_single_step_probe_and_invalid_inputs(self):
        probe = {"victim_near": dict(pf=0, ohm=1000)}
        self.assertEqual(self.run_case(probe=probe)["probe_comparison"]["cases"][0]["id"], "step")
        for bad in ({}, {"other": probe["victim_near"]}, {"receiver": dict(pf=1, ohm=0)},
                    {"victim_far": dict(pf=-1, ohm=50)}, {"receiver": dict(pf=True, ohm=50)}):
            self.run_case(2, probe=bad, out=True)
            self.assertFalse((self.path/"sim").exists())
        for invalid in ({"receiver": -1}, {"victim_far": "1p"}, {"unused": 3}):
            self.cfg["input_pf"] = invalid
            self.run_case(2)

    def test_return_lead_separates_pad_and_tip(self):
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-ground.json").read_text())
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        case = report["probe_comparison"]["cases"][2]["fext"]
        self.assertAlmostEqual(case["probed_peak_mv"], -38.03, delta=.25)
        self.assertAlmostEqual(case["tip_peak_mv"], -9.35, delta=.25)
        self.assertTrue(case["disagrees_with_pad"])
        self.assertFalse(case["changed"])
        folder = self.path/"sim/probed/case-003"
        with (folder/"wave.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        for r in rows:
            self.assertAlmostEqual(float(r["victim_far_tip_mv"])+float(r["victim_far_ground_mv"]),
                                   float(r["fext_mv"]), places=9)
        self.assertIn("Tip − ground", (folder/"wave.svg").read_text())
        self.assertIn("Lreturn_victim_far", (folder/"pair.cir").read_text())

    def test_scope_peak_between_knots(self):
        # Unit time constant, triangular input, stationary point on falling ramp.
        scope = dict(bandwidth_ghz=1000/(2*math.pi), sample_gsps=500, phases_ps=[0, 1])
        result = capture([(0, 0), (1, 1), (2, 0)], 1, scope)
        turn = math.log(2-math.exp(-1))
        self.assertAlmostEqual(result["filtered_peak_ps"], 1+turn)
        self.assertAlmostEqual(result["filtered_peak_mv"], 1-turn)
        self.assertAlmostEqual(result["phases"][1]["peak_mv"], math.exp(-1))
        self.assertEqual([r["count"] for r in result["phases"]], [2, 1])

    def test_coverage_wrap_union_and_short_records(self):
        spans = coverage([(9, 12), (11, 14), (21, 23)], 10, 24)
        self.assertEqual(spans["detected_windows_ps"], [[0, 4], [9, 10]])
        self.assertEqual(spans["detected_ps"], 5)
        self.assertEqual(coverage([(3, 15)], 10, 16)["detected_ps"], 10)
        spec = dict(bandwidth_ghz=1, sample_gsps=100, phases_ps=[0])
        for level in (0, 1, 2, -2):
            info = capture([(-5, level), (4, level)], 1, spec, 1)["phase_coverage"]
            self.assertEqual(info["no_sample_ps"], 6)
            self.assertEqual(info["detected_ps"], 4 if abs(level) > 1 else 0)
            self.assertEqual(info["below_or_equal_ps"], 0 if abs(level) > 1 else 4)

    def test_phase_coverage_matches_dense_sampling(self):
        # The peak is inside a ramp, below threshold at both knots.
        spec = dict(bandwidth_ghz=1000/(2*math.pi), sample_gsps=500,
                    phases_ps=[i/5000 for i in range(10000)])
        for sign in (-1, 1):
            result = capture([(0, 0), (1, sign), (2, 0)], 1, spec, .48)
            info = result["phase_coverage"]
            self.assertGreater(info["detected_ps"], 0)
            self.assertAlmostEqual(info["detected_ps"], len(result["over_phases_ps"])/5000,
                                   delta=.00021)

    def test_both_polarities_within_one_step(self):
        spec = dict(bandwidth_ghz=1000/(2*math.pi), sample_gsps=100, phases_ps=[0])
        info = capture([(0, 2), (10, -2)], 1, spec, 1)["phase_coverage"]
        windows = info["detected_windows_ps"]
        self.assertEqual(len(windows), 2)
        for x, expected in ((windows[0][1], 1), (windows[1][0], -1)):
            self.assertAlmostEqual(2-.4*(x-1+math.exp(-x)), expected)

    def test_repeat_coverage_including_short_records(self):
        trials = repeat_scan(coverage([(1, 3)], 10, 4), 3)
        self.assertEqual(trials[1]["no_sample_ps"], 2)
        self.assertEqual(trials[1]["below_or_equal_ps"], 4)
        self.assertEqual(trials[1]["detected_ps"], 4)
        self.assertEqual(trials[2]["no_sample_ps"], 0)
        self.assertAlmostEqual(trials[2]["uncovered_ps"], 4)

    def test_repeat_plan_across_cases(self):
        def case(key, windows):
            scope = dict(repeat_scan=repeat_scan(coverage(windows, 12, 12), 3))
            return dict(id=key, probe_readings={"victim_far": dict(scope=scope)})

        a = case("a", [(0, 3), (4, 7), (8, 11)])
        b = case("b", [(1, 5)])
        c = case("c", [])
        plan = capture_plan([a, b, c])["victim_far"]
        self.assertEqual(plan["no_detectable_window"], ["c"])
        self.assertEqual(plan["recommended"]["offsets_ps"], [0, 4, 8])
        self.assertEqual(plan["recommended"]["worst_uncovered_ps"], 3)
        self.assertEqual(capture_plan([a])["victim_far"]["recommended"]["count"], 2)
        self.assertIsNone(capture_plan([c])["victim_far"]["recommended"])

    def test_repeat_scan_against_shifted_samples(self):
        windows = [(0, 1.3), (3.7, 4.1), (8.7, 10)]
        for trial in repeat_scan(coverage(windows, 10, 10), 7):
            offsets = [i*trial["spacing_ps"] for i in range(trial["count"])]
            hits = sum(any(a <= (phase+offset)%10 < b for offset in offsets for a, b in windows)
                       for phase in ((i+.5)/1000 for i in range(10000)))
            self.assertAlmostEqual(trial["detected_ps"], hits/1000, delta=.01)

    def test_repeat_invalid_budget(self):
        spec = dict(bandwidth_ghz=4, sample_gsps=10, phases_ps=[0])
        for value in (0, -1, True, 33, 1.0):
            with self.assertRaises(ValueError):
                capture([(0, 0), (100, 1)], 1, dict(spec, max_acquisitions=value), .5)
        self.run_case(2, probe={"receiver": dict(pf=1, ohm=1e6, scope=dict(spec, max_acquisitions=2))})

    def test_error_before_phase_folding(self):
        pulses = [(8, 14)]
        scan = repeat_scan(coverage(pulses, 10, 20), 3, 1, pulses)
        self.assertEqual([r["unprotected_ps"] for r in scan], [6, 2, 0])
        # Adjacent phase windows from distinct pulses must not be combined
        # before applying a timing allowance.
        pulses = [(0, 5), (15, 20)]
        trial = repeat_scan(coverage(pulses, 10, 20), 1, 1, pulses)[0]
        self.assertEqual(trial["uncovered_ps"], 0)
        self.assertEqual(trial["unprotected_ps"], 4)

    def test_error_short_record_and_no_viable_window(self):
        spec = dict(bandwidth_ghz=4, sample_gsps=100, phases_ps=[0],
                    max_acquisitions=5, offset_error_ps=1)
        for level in (-2, 2):
            scope = capture([(-1, level), (1, level), (3, level), (4, level)], 1, spec, 1)
            scan = scope["repeat_scan"]
            self.assertEqual(scan[0]["unprotected_ps"], 8)
            self.assertEqual(scan[4]["unprotected_ps"], 0)
        spec["offset_error_ps"] = 2
        scope = capture([(0, 2), (4, 2)], 1, spec, 1)
        case = dict(id="narrow", probe_readings={"victim_near": dict(scope=scope)})
        plan = capture_plan([case])["victim_near"]
        self.assertIsNone(plan["recommended"])
        self.assertEqual(plan["no_protected_window"], ["narrow"])
        wide = capture([(0, 2), (9, 2)], 1, spec, 1)
        other = dict(id="wide", probe_readings={"victim_near": dict(scope=wide)})
        plan = capture_plan([case, other])["victim_near"]
        self.assertEqual(plan["recommended"]["count"], 2)
        self.assertEqual(plan["recommended"]["worst_unprotected_ps"], 10)

    def test_invalid_offset_error(self):
        spec = dict(bandwidth_ghz=4, sample_gsps=100, phases_ps=[0])
        for patch in (dict(offset_error_ps=1), *(dict(offset_error_ps=v, max_acquisitions=3)
                      for v in (True, -1, math.inf, math.nan, "1"))):
            with self.assertRaises(ValueError):
                capture([(0, 2), (10, 2)], 1, dict(spec, **patch), 1)

    def test_repeat_plan_with_offset_error(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-offset.json").read_text())
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        plan = report["probe_comparison"]["capture_plan"]["victim_far"]
        self.assertEqual(plan["recommended"]["count"], 3)
        self.assertEqual(plan["recommended"]["worst_unprotected_ps"], 0)
        self.assertAlmostEqual(plan["options"][1]["worst_unprotected_ps"], 22.57, delta=1)
        with (self.path/"sim/capture-plan.csv").open() as stream:
            options = list(csv.DictReader(stream))
        self.assertEqual([r["count"] for r in options if r["recommended"] == "True"], ["3"]*4)
        self.assertEqual({float(r["offset_error_ps"]) for r in options}, {25})
        self.assertEqual(max(float(r["unprotected_ps"]) for r in options if r["count"] == "2"),
                         plan["options"][1]["worst_unprotected_ps"])

    def test_grid_offsets(self):
        self.assertEqual(grid_offsets(200, 3, 20), [0, 60, 140])
        self.assertEqual(grid_offsets(200, 3, 50), [0, 50, 150])
        self.assertEqual(grid_offsets(200, 4, 60), [0, 60, 120, 180])
        self.assertEqual(grid_offsets(200, 5, 60), [])
        self.assertEqual(grid_offsets(127, 3, 58), [0, 58, 116])
        self.assertEqual(grid_offsets(.1+.2, 4, .1), [])
        self.assertEqual(grid_offsets(10, 2, 2), [0, 6])
        self.assertEqual(grid_offsets(10, 2, 12), [])

    def test_grid_shifted_short_record(self):
        windows = [(1, 3)]
        trials = repeat_scan(coverage(windows, 10, 4), 8, .5, windows, 3)
        self.assertEqual(len(trials), 4)
        for trial in trials:
            offsets = trial["offsets_ps"]
            self.assertEqual(len(set(offsets)), trial["count"])
            detected = guarded = available = 0
            for i in range(1000):
                phases = [((i+.5)/100+x)%10 for x in offsets]
                detected += any(1 < p < 3 for p in phases)
                available += any(p <= 4 for p in phases)
                guarded += any(1.5 < p < 2.5 for p in phases)
            self.assertAlmostEqual(trial["detected_ps"], detected/100)
            self.assertAlmostEqual(trial["below_or_equal_ps"], (available-detected)/100)
            self.assertAlmostEqual(trial["no_sample_ps"], 10-available/100)
            self.assertAlmostEqual(trial["unprotected_ps"], 10-guarded/100)

    def test_grid_invalid_step(self):
        spec = dict(bandwidth_ghz=4, sample_gsps=10, phases_ps=[0])
        for value in (None, True, 0, -1, math.nan, math.inf, "20"):
            with self.assertRaises(ValueError):
                capture([(0, 2), (100, 2)], 1, dict(spec, max_acquisitions=3, offset_step_ps=value), 1)
        with self.assertRaises(ValueError):
            capture([(0, 2), (100, 2)], 1, dict(spec, offset_step_ps=20), 1)

    def test_grid_recommendation(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-grid.json").read_text())
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        plan = report["probe_comparison"]["capture_plan"]["victim_far"]
        self.assertEqual(plan["recommended"]["offsets_ps"], [0, 50, 100, 150])
        self.assertIsNone(plan["options"][2]["spacing_ps"])
        self.assertAlmostEqual(plan["options"][2]["worst_unprotected_ps"], 11.29, delta=1)
        with (self.path/"sim/capture-plan.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        selected = [r for r in rows if r["recommended"] == "True"]
        self.assertEqual(len(selected), 4)
        for row in selected:
            self.assertEqual(list(map(float, row["offsets_ps"].split())), [0, 50, 100, 150])
            self.assertEqual(float(row["unprotected_ps"]), 0)

    def test_exhaustive_grid_normalization_and_limit(self):
        from itertools import combinations
        ticks = range(0, 17, 3)
        expected = {tuple(t-min(combo) for t in combo)
                    for n in range(1, 5) for combo in combinations(ticks, n)}
        options = list(offset_sets(17, 3, 4, True))
        self.assertEqual(len(options), len(expected))
        self.assertEqual(set(map(tuple, options)), expected)
        self.assertEqual(len(list(offset_sets(10, 1, 10, True))), 512)
        with self.assertRaisesRegex(ValueError, "512"):
            list(offset_sets(11, 1, 11, True))
        self.assertEqual(list(offset_sets(1000, .01, 1, True)), [[0]])

    def test_invalid_exhaustive(self):
        spec = dict(bandwidth_ghz=4, sample_gsps=10, phases_ps=[0], max_acquisitions=4)
        for patch in (dict(exhaustive=True), dict(exhaustive=1, offset_step_ps=10),
                      dict(exhaustive="false"), dict(exhaustive=True, offset_step_ps=1)):
            with self.assertRaises(ValueError):
                capture([(0, 2), (100, 2)], 1, dict(spec, **patch), 1)

    def test_exhaustive_plan_uses_common_offsets(self):
        def case(name, windows):
            trials = repeat_scan(coverage(windows, 12, 12), 2, resolution=2, exhaustive=True)
            return dict(id=name, probe_readings={"victim_far": dict(scope=dict(repeat_scan=trials))})
        a = case("a", [(0, 3), (6, 9)])
        b = case("b", [(0, 6)])
        plan = capture_plan([a,b])["victim_far"]
        self.assertEqual(plan["recommended"]["offsets_ps"], [0, 4])
        self.assertEqual(plan["recommended"]["viable_worst_ps"], 2)

    def test_exhaustive_grid_export(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-search.json").read_text())
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        plan = report["probe_comparison"]["capture_plan"]["victim_far"]
        self.assertEqual(plan["candidate_count"], 8)
        self.assertEqual(plan["recommended"]["offsets_ps"], [0, 55, 110])
        self.assertEqual(plan["recommended"]["worst_unprotected_ps"], 0)
        alternate = next(r for r in plan["options"] if r["offsets_ps"] == [0, 55, 165])
        self.assertAlmostEqual(alternate["worst_unprotected_ps"], 11.29, delta=1)
        with (self.path/"sim/capture-plan.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 32)
        selected = [r for r in rows if r["recommended"] == "True"]
        self.assertEqual(len(selected), 4)
        for row in selected:
            self.assertEqual(list(map(float, row["offsets_ps"].split())), [0, 55, 110])

    def test_invalid_scope(self):
        for patch in (dict(bandwidth_ghz=True), dict(sample_gsps=0), dict(phases_ps=[]),
                      dict(phases_ps=[0, 0]), dict(phases_ps=[100]), dict(phases_ps=[-1]),
                      dict(sample_gsps=1e10), dict(bandwidth_ghz=1e308), dict(other=1)):
            spec = dict(bandwidth_ghz=4, sample_gsps=10, phases_ps=[0])
            spec.update(patch)
            with self.assertRaises(ValueError):
                capture([(0, 0), (100, 1)], 1, spec)

    def test_scope_missed_peak(self):
        board = (ROOT/"assets/coupled-route.kicad_pcb").read_text()
        self.cfg = json.loads((ROOT/"assets/coupled-load.json").read_text())
        spec = json.loads((ROOT/"assets/coupled-route.json").read_text())
        probe = json.loads((ROOT/"assets/coupled-scope.json").read_text())
        report = self.run_case(board=board, sweep=spec, probe=probe, out=True)
        case = report["probe_comparison"]["cases"][2]["fext"]
        scope = case["scope"]
        self.assertLess(case["bare_margin_mv"], 0)
        plan = report["probe_comparison"]["capture_plan"]["victim_far"]
        self.assertEqual(plan["recommended"]["offsets_ps"], [0, 100])
        self.assertEqual(plan["recommended"]["worst_uncovered_ps"], 0)
        with (self.path/"sim/capture-plan.csv").open() as f:
            options = list(csv.DictReader(f))
        self.assertEqual(len(options), 16)
        self.assertEqual([r["count"] for r in options if r["recommended"] == "True"], ["2"]*4)
        info = scope["phase_coverage"]
        self.assertAlmostEqual(info["below_or_equal_ps"], 56.88, delta=1)
        with (self.path/"sim/probe-comparison.csv").open() as f:
            exported = next(r for r in csv.DictReader(f)
                            if r["id"] == "case-003" and r["check"] == "fext")
        self.assertEqual(float(exported["detected_ps"]), info["detected_ps"])
        self.assertTrue(scope["filtered_over"])
        self.assertEqual(scope["over_phases_ps"], [0, 80, 120, 160])
        self.assertAlmostEqual(scope["filtered_peak_mv"], -32.5, delta=.3)
        self.assertAlmostEqual(scope["min_abs_peak_mv"], 13.14, delta=.3)
        with (self.path/"sim/probed/case-003/scope.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        for phase in scope["phases"]:
            samples = [r for r in rows if float(r["phase_ps"]) == phase["phase_ps"]]
            self.assertEqual(len(samples), phase["count"])
            self.assertEqual(max((float(r["scope_mv"]) for r in samples), key=abs), phase["peak_mv"])

    def test_multiple_probes_and_resistive_return(self):
        probe = {"victim_far": dict(pf=1, ohm=1e6, ground_nh=5),
                 "receiver": dict(pf=0, ohm=100, ground_ohm=50),
                 "victim_near": dict(pf=1, ohm=1e6)}
        for port in ("receiver", "victim_far"):
            probe[port]["scope"] = dict(bandwidth_ghz=5, sample_gsps=20, phases_ps=[0])
        report = self.run_case(probe=probe, out=True)
        readings = report["probe_comparison"]["cases"][0]["probe_readings"]
        with (self.path/"sim/probed/scope.csv").open() as stream:
            samples = list(csv.DictReader(stream))
        self.assertEqual({r["port"] for r in samples}, {"receiver", "victim_far"})
        for port in ("receiver", "victim_far"):
            peak = max((float(r["scope_mv"]) for r in samples if r["port"] == port), key=abs)
            self.assertEqual(peak, readings[port]["scope"]["phases"][0]["peak_mv"])
            self.assertEqual("phase_coverage" in readings[port]["scope"], port != "receiver")
        with (self.path/"sim/probed/wave.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertGreater(max(abs(float(r["victim_far_ground_mv"])) for r in rows), 1)
        for row in rows:
            self.assertEqual(float(row["victim_near_ground_mv"]), 0)
            self.assertEqual(float(row["victim_near_tip_mv"]), float(row["next_mv"]))
            # 100 ohm / 50 ohm divider on the loaded node at every instant.
            self.assertAlmostEqual(float(row["receiver_tip_mv"]), 2*float(row["receiver_ground_mv"]), places=7)
            self.assertAlmostEqual(float(row["receiver_ground_mv"])*3, 1000*float(row["aggressor_far_v"]), places=7)

    def test_invalid_probe_ground(self):
        for patch in (dict(ground_nh=-1), dict(ground_ohm=True), dict(ground_nh="5n"),
                      dict(ground_ohm=float("nan")), dict(ground_pf=2)):
            self.run_case(2, probe={"receiver": dict(pf=1, ohm=50, **patch)}, out=True)
            self.assertFalse((self.path/"sim").exists())

    def test_invalid_feed_rejected(self):
        spec = json.loads((ROOT/"assets/coupled-placement.json").read_text())
        for patch in [dict(installed_mm=13), dict(positions_mm=[-1]), dict(positions_mm=[0,0]),
                      dict(ps_per_mm=0), dict(z0_ohm=True), dict(ps_per_mm=100)]:
            self.run_case(2, sweep=dict(spec, feed=dict(spec["feed"], **patch)))

    def test_invalid_termination_settings(self):
        spec = json.loads((ROOT/"assets/coupled-series.json").read_text())
        for patch in (dict(tolerance_pct=-1), dict(tolerance_pct=100), dict(driver_high_ohm=51),
                      dict(source_ohm=[50]), dict(series_ohm=[-1]), dict(driver_low_ohm=False),
                      dict(driver_low_ohm="12\n.end")):
            self.run_case(2, sweep=dict(spec, **patch))

    def test_sweep_invalid_and_no_partial_results(self):
        spec = dict(source_ohm=[65], rise_ps=[80], aggressor_sample_ps=220, aggressor_min_v=.4)
        for patch in (dict(rise_ps=[]), dict(source_ohm=[40,40]), dict(aggressor_sample_ps=901),
                      dict(rise_ps=[70, 800]), dict(extra=True), dict(aggressor_min_v=False),
                      dict(setup_ps=220, jitter_peak_ps=1), dict(hold_ps=581), dict(setup_ps=-1),
                      dict(hold_ps=True), dict(jitter_peak_ps=float("nan")),
                      dict(fall_ps=[60]), dict(aggressor_low_max_v=.1),
                      dict(fall_ps=[100], aggressor_low_max_v=.4), dict(fall_ps=[], aggressor_low_max_v=.1)):
            self.run_case(2, out=True, sweep=dict(spec, **patch))
            self.assertFalse((self.path/"sim").exists())


class PulseTests(unittest.TestCase):
    def test_two_polarities_in_one_interval(self):
        result = excursions([(0, 4), (12, -4)], 1, 2)
        first, last = result["excursions"]
        self.assertEqual((first["end_ps"], last["start_ps"]), (3, 9))
        self.assertTrue(first["clipped_start"])
        self.assertTrue(last["clipped_end"])
        self.assertTrue(result["over_at_end"])
        self.assertEqual((first["peak_mv"], last["peak_mv"]), (4, -4))
        self.assertEqual(result["total_over_ps"], 6)
        self.assertEqual(result["longest_over_ps"], 3)

    def test_strict_threshold_and_nonuniform_samples(self):
        result = excursions([(0, 0), (1, 1), (3, -1), (6, 1)], 1, 1)
        self.assertFalse(result["excursions"])
        rows = [(0, 1), (1, 3), (3, 1), (4, 2), (7, 0), (8, 0)]
        result = excursions(rows, 1, 1)
        first, last = result["excursions"]
        self.assertFalse(first["clipped_start"])
        self.assertEqual(first["duration_ps"], 3)
        self.assertEqual(last["duration_ps"], 2.5)
        self.assertEqual(last["peak_ps"], 4)
        self.assertFalse(result["over_at_end"])

    def test_plot_keeps_narrow_spikes(self):
        rows = [(0, 0), (.1, 1), (.2, 5), (.3, -4), (.9, 0), (1, 2)]
        self.assertEqual(list(envelope(rows, 1, lambda t: t)),
                         [(0, 0), (5, .2), (-4, .3), (0, .9), (2, 1)])

class WindowTests(unittest.TestCase):
    def test_ringing_and_window_interpolation(self):
        wave = [(t, 0, v) for t, v in [(-1, 0), (1, 2), (4, 2), (6, 0), (8, 2), (12, 2)]]
        self.assertEqual(valid_centers(wave, 1, 2, 1, 12), [[2, 4], [9, 11]])
        self.assertEqual(window_minimum(wave, 3, 9), (0, 6))
        self.assertEqual(window_minimum(wave, 1.5, 5.25), (.75, 5.25))
        self.assertEqual(window_minimum(wave, 7.25, 7.25), (1.25, 7.25))
        self.assertEqual(intersect([[2, 4], [9, 11]], [[1, 2], [3, 10]]), [[2, 2], [3, 4], [9, 10]])

    def test_exact_threshold_and_empty_window(self):
        wave = [(0, 0, 0), (1, 0, 1), (3, 0, 1), (5, 0, 0)]
        self.assertEqual(valid_centers(wave, 1, 1, 1, 5), [[2, 2]])
        self.assertEqual(valid_centers(wave, 1, 1, 1.01, 5), [])

    def test_low_level_limit_with_overshoot(self):
        wave = [(0, 0, 1), (2, 0, 0), (4, 0, 0), (6, 0, 1), (8, 0, 0), (10, 0, 0)]
        self.assertEqual(valid_centers(wave, -.5, .5, 1, 10, -1), [[1.5, 4], [7.5, 9]])
        self.assertEqual(window_minimum(wave, 2, 9, -1), (-1, 6))
