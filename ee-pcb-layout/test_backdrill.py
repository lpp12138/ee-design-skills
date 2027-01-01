import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT/"assets/stubs.kicad_pcb").read_text()


class DepthTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((ROOT/"assets/backdrill.json").read_text())
        self.group = self.plan["groups"][0]
        self.target = self.group["targets"][0]

    def check(self, code=0, board=BOARD, radial=None, notch=None, sections=None, samples=(), record=None, **stack):
        with tempfile.TemporaryDirectory() as tmp:
            src, plan = Path(tmp, "board.kicad_pcb"), Path(tmp, "plan.json")
            src.write_text(board)
            plan.write_text(json.dumps(self.plan))
            extra = []
            if radial is not None:
                spec = Path(tmp, "radial.json")
                spec.write_text(json.dumps(radial))
                extra = ["--radial", spec]
            if notch is not None:
                extra.extend(["--notch-extra-mm", str(notch)])
            if record is not None:
                run = Path(tmp, "run.json")
                run.write_text(json.dumps(record))
                extra.extend(["--run-record", run])
            if sections is not None:
                csv_path = Path(tmp, "section.csv")
                csv_path.write_text(sections)
                extra.extend(["--sections", csv_path])
            for sample in samples:
                extra.extend(["--sample", sample])
            config = Path(tmp, "stack.json")
            config.write_text(json.dumps(dict(json.loads((ROOT/"assets/stubs.json").read_text()), **stack)))
            p = subprocess.run(["uv", "run", ROOT/"scripts/backdrill.py", src,
                                config, plan, *extra], cwd=tmp, text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            self.assertEqual(src.read_text(), board)
            if code != 2:
                return json.loads(p.stdout)

    def test_retains_baseline(self):
        data = self.check()
        self.assertEqual(data["baseline_status"], "over")
        g = data["groups"][0]
        self.assertEqual((g["grid_count"], g["candidate_mm"], g["margin_mm"]), (5, 1.2, .025))
        self.assertEqual(g["targets"][0]["residual_range_mm"], [.125, .275])

    def test_closed_boundary_and_grid_failure(self):
        self.plan.update(max_residual_mm=.25, step_mm=.005)
        g = self.check()["groups"][0]
        self.assertEqual((g["grid_count"], g["candidate_mm"], g["margin_mm"]), (1, 1.225, 0))
        self.plan.update(step_mm=.01)
        self.assertEqual(self.check(1)["groups"][0]["reason"], "off_grid")
        self.plan.update(max_residual_mm=.249999)
        self.assertEqual(self.check(1)["groups"][0]["reason"], "empty_window")

    def test_top_and_tie(self):
        self.group["side"] = "top"
        self.target["at_mm"] = [17, 10]
        self.plan.update(layer_tolerance_mm=.01, drill_tolerance_mm=.01,
                         min_residual_mm=.05, max_residual_mm=.14)
        self.assertEqual(self.check()["groups"][0]["candidate_mm"], .1)

    def test_shared_depth(self):
        board = BOARD.replace('(layer "B.Cu") (net 2)', '(layer "In2.Cu") (net 2)')
        self.group["targets"].append(dict(net="DM", at_mm=[14, 16], must_not_cut="In2.Cu"))
        self.plan.update(layer_tolerance_mm=.005, drill_tolerance_mm=.005)
        self.assertIsNone(self.check(1, board)["groups"][0]["candidate_mm"])
        self.plan.update(max_residual_mm=1.34)
        g = self.check(0, board)["groups"][0]
        self.assertEqual(g["candidate_mm"], .08)
        self.assertEqual([r["residual_range_mm"] for r in g["targets"]], [[1.31, 1.33], [.11, .13]])

    def test_reject_stale_or_ambiguous_selection(self):
        for patch in (dict(net="DM"), dict(at_mm=[17, 10]), dict(must_not_cut="In2.Cu")):
            self.group["targets"] = [dict(self.target, **patch)]
            self.check(2)
        self.group["targets"] = [self.target, self.target]
        self.check(2)
        self.group["targets"].pop()
        self.check(2, BOARD.replace('(layers "F.Cu" "B.Cu") (net 1)', '(layers "F.Cu" "In2.Cu") (net 1)'))

    def test_invalid_limits(self):
        for step in (0, -1, True, 1e-7, "0.01"):
            self.plan.update(step_mm=step)
            self.check(2)

    def radial(self, code=0, extra="", **kwargs):
        spec = json.loads((ROOT/"assets/backdrill-radial.json").read_text())
        return self.check(code, BOARD.rstrip()[:-1]+extra+")", dict(spec, **kwargs))

    def test_barrel_and_keepout_are_independent(self):
        data = self.radial()
        self.assertEqual(data["removal_margin_mm"], .03)
        self.assertEqual(data["keepout_radius_mm"], .41)
        r = data["groups"][0]["targets"][0]["radial"]
        self.assertEqual(r["layers"], ["B.Cu", "In2.Cu"])
        self.assertEqual(r["nearest"]["kind"], "via")
        self.assertAlmostEqual(r["nearest"]["margin_mm"], 1.24)
        self.assertEqual(self.radial(barrel_offset_mm=.07)["removal_margin_mm"], 0)
        self.assertEqual(self.radial(1, barrel_offset_mm=.070001)["radial_failures"], 1)
        self.radial(2, barrel_outer_max_mm=.29)
        self.radial(2, diameter_tolerance_mm=-.001)

    def test_same_net_and_unreached_layer(self):
        line = '(segment (start 14 10.51) (end 16 10.51) (width .2) (layer "In2.Cu") (net 1))'
        self.radial(extra=line)
        close = line.replace("10.51", "10.509999")
        r = self.radial(1, close)["groups"][0]["targets"][0]["radial"]
        self.assertAlmostEqual(r["conflicts"][0]["margin_mm"], -.000001)
        self.radial(extra=close.replace("In2", "In1"))

    def test_missing_fill_and_known_failure(self):
        zone = '(zone (net 2) (layer "In2.Cu"))'
        self.assertTrue(self.radial(3, zone)["incomplete"])
        self.assertTrue(self.radial(1, zone, tool_diameter_mm=.4)["incomplete"])
        fill = zone[:-1]+' (filled_polygon (pts (xy 14 9) (xy 16 9) (xy 15 11))))'
        r = self.radial(1, fill)["groups"][0]["targets"][0]["radial"]
        self.assertEqual(r["conflicts"][0]["kind"], "zone")
        self.assertFalse(r["unresolved"])

    def test_pad_rotation_and_unmodelled_copper(self):
        pad = ('(footprint "test" (layer "B.Cu") (at 15.7 10) '
               '(pad "1" smd rect (at 0 0 90) (size 1 .2) (layers "B.Cu") (net 2 "DM")))')
        self.radial(extra=pad)
        self.radial(1, pad.replace("0 0 90", "0 0 0"))
        self.radial(3, pad.replace("rect", "custom"))
        self.radial(3, '(gr_line (start 0 0) (end 1 1) (layer "B.Cu"))')

    def test_arc_and_cross_net_coincidence(self):
        arc = '(arc (start 14 11.4) (mid 15 10.4) (end 16 11.4) (layer "B.Cu") (width .2) (net 2))'
        r = self.radial(1, arc)["groups"][0]["targets"][0]["radial"]
        self.assertEqual(r["nearest"]["kind"], "arc")
        self.radial(2, '(via (at 15 10) (size .7) (drill .3) (layers "F.Cu" "B.Cu") (net 2))')

    def catalog(self, code=0, extra="", **patch):
        spec = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        return self.check(code, BOARD.rstrip()[:-1]+extra+")", dict(spec, **patch))

    def test_catalog_shared_margin_and_order(self):
        data = self.catalog()
        self.assertEqual(data["recommended_tool"], "T3")
        self.assertEqual(data["radial_options"], 3)
        self.assertEqual(data["worst_radial_margin_mm"], .03)
        self.assertEqual(data["tools"][0]["failures"], ["barrel"])
        self.assertEqual(data["limiting_copper"]["target_at_mm"], [15, 10])
        # Put another via in a separate group, with only 0.39 mm to copper.
        self.plan.update(min_residual_mm=.02, layer_tolerance_mm=.005, drill_tolerance_mm=.005)
        self.plan["groups"].append(dict(side="top", targets=[
            dict(net="DP", at_mm=[17, 10], must_not_cut="In1.Cu")]))
        line = '(segment (start 16 10.49) (end 18 10.49) (width .2) (layer "F.Cu") (net 2))'
        data = self.catalog(extra=line)
        self.assertEqual(data["recommended_tool"], "T2")
        self.assertEqual(data["radial_options"], 1)
        self.assertEqual(data["tools"][2]["failures"], ["copper"])
        self.assertEqual(data["limiting_copper"]["target_at_mm"], [17, 10])
        self.assertEqual(data["groups"][1]["targets"][0]["radial"]["conflicts"], [])

    def test_catalog_ties_and_invalid_inputs(self):
        a = dict(id="A", tool_diameter_mm=.5, diameter_tolerance_mm=.02)
        b = dict(a, id="B", tool_diameter_mm=.55, diameter_tolerance_mm=.07)
        for options in ([b, a], [a, b], [dict(a, id="Z"), a]):
            self.assertEqual(self.catalog(tools=options)["recommended_tool"], "A")
        for options in ([], [a, a], [dict(a, id=" ")], [dict(a, diameter_tolerance_mm=.5)], [None]):
            self.catalog(2, tools=options)
        self.catalog(2, tool_diameter_mm=.4)

    def test_no_recommendation_when_incomplete_or_infeasible(self):
        zone = '(zone (net 2) (layer "B.Cu"))'
        data = self.catalog(3, zone)
        self.assertIsNone(data["recommended_tool"])
        self.assertEqual(data["radial_options"], 0)
        line = '(segment (start 14 10.3) (end 16 10.3) (width .2) (layer "B.Cu") (net 2))'
        data = self.catalog(1, line + zone)
        self.assertIsNone(data["recommended_tool"])
        self.assertTrue(data["incomplete"])
        self.assertEqual(data["tools"][0]["failures"], ["barrel", "copper"])
        self.assertEqual(data["radial_failures"], 1)
        self.plan.update(max_residual_mm=.20)
        data = self.catalog(1)
        self.assertIsNone(data["recommended_tool"])
        self.assertEqual(data["radial_options"], 3)

    def test_tool_process_joint_selection(self):
        spec = json.loads((ROOT/"assets/backdrill-process.json").read_text())
        data = self.check(radial=spec)
        self.assertEqual((data["radial_options"], data["joint_options"]), (3, 1))
        self.assertEqual(data["recommended_tool"], "C")
        self.assertEqual([t["depth_windows"][0].get("reason") for t in data["tools"]],
                         ["empty_window", "off_grid", None])
        self.assertEqual(data["combined_tolerance_mm"], .055)
        self.assertEqual(data["removal_margin_mm"], .025)
        self.assertEqual(data["keepout_radius_mm"], .405)
        g = data["groups"][0]
        self.assertEqual(g["candidate_mm"], 1.19)
        self.assertEqual(g["targets"][0]["residual_range_mm"], [.155, .265])
        # Default process has no depth solution. A qualified alternative can recover.
        self.plan["drill_tolerance_mm"] = .1
        data = self.check(radial=spec)
        self.assertNotIn("reason", data["groups"][0])
        self.assertEqual(data["infeasible_groups"], 0)
        self.assertEqual(data["sampled_status"], "within")

    def test_tool_process_no_joint_solution(self):
        spec = json.loads((ROOT/"assets/backdrill-process.json").read_text())
        spec["tools"][2]["barrel_offset_mm"] = .08
        data = self.check(1, radial=spec)
        self.assertEqual(data["joint_options"], 0)
        self.assertEqual(data["radial_options"], 2)
        self.assertIsNone(data["recommended_tool"])
        self.assertEqual(data["sampled_status"], "over")
        self.assertNotIn("margin_mm", data["groups"][0])
        self.assertNotIn("residual_range_mm", data["groups"][0]["targets"][0])
        self.assertEqual(data["tools"][2]["failures"], ["barrel"])

    def test_tool_process_invalid_override(self):
        tool = dict(id="D", tool_diameter_mm=.50, diameter_tolerance_mm=.02)
        for bad in (dict(step_mm=0), dict(drill_tolerance_mm=-.1), dict(copper_offset_mm=False),
                    dict(barrel_offset_mm=-.01), dict(layer_tolerance_mm=.01)):
            self.catalog(2, tools=[dict(tool, **bad)])

    def test_notch_projection_and_untouched_end(self):
        spec = json.loads((ROOT/"assets/backdrill-process.json").read_text())
        data = self.check(radial=spec, notch=.05)
        report = data["notch"]
        self.assertAlmostEqual(report["before_ghz"], 24.613502299)
        self.assertAlmostEqual(report["after_ghz"], 113.300248677)
        self.assertEqual([e["modified"] for e in report["ends"]], [True, False])
        self.assertEqual(report["ends"][1]["after_ghz"], report["ends"][1]["before_ghz"])
        self.assertEqual(data["baseline_status"], "over")
        self.assertEqual(data["process_status"], "within")

    def test_notch_replans_depth_before_tool_choice(self):
        spec = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        spec["tools"][1].update(drill_tolerance_mm=.02)
        data = self.check(radial=spec, notch=.05, min_notch_ghz=130)
        self.assertEqual(data["recommended_tool"], "T2")
        self.assertEqual(data["joint_options"], 1)
        self.assertGreater(data["groups"][0]["candidate_mm"], 1.2)
        self.assertGreaterEqual(data["notch"]["after_ghz"], 130)
        self.assertLessEqual(data["notch"]["residual_limit_mm"]+.05, 299.792458/(4*130*2.1))
        data = self.check(1, radial=spec, notch=.4, min_notch_ghz=130)
        self.assertIsNone(data["recommended_tool"])
        self.assertEqual(data["notch"]["status"], "not_evaluated")
        self.assertIsNone(data["notch"]["after_ghz"])

    def test_opposite_end_controls_and_missing_via(self):
        board = BOARD.replace('(layer "F.Cu") (net 2)', '(layer "In1.Cu") (net 2)').replace(
            '(layer "B.Cu") (net 2)', '(layer "In2.Cu") (net 2)')
        self.group["side"] = "top"
        self.target.update(net="DM", at_mm=[14, 16])
        self.plan.update(min_residual_mm=.02, max_residual_mm=.15, drill_tolerance_mm=.01,
                         layer_tolerance_mm=.005)
        spec = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        data = self.check(1, board, spec, 0, nets=["DM", "absent"], min_notch_ghz=150)
        self.assertEqual(data["process_status"], "within")
        self.assertIsNone(data["recommended_tool"])
        self.assertTrue(data["incomplete"])
        report = data["notch"]
        self.assertEqual(report["violating_ends"], 1)
        self.assertEqual(report["ends"][0]["side"], "bottom")
        self.assertFalse(report["ends"][0]["modified"])
        data = self.check(3, board, spec, 0, nets=["DM", "absent"])
        self.assertEqual(data["notch"]["missing_vias"], ["absent"])
        self.assertIsNone(data["recommended_tool"])

    def test_notch_rejects_invalid_allowances(self):
        for allowance in (-.01, "nan", "foo", "1e-7"):
            self.check(2, notch=allowance)

    def test_section_coverage_and_model(self):
        src = (ROOT/"assets/backdrill-sections.csv").read_text()
        spec = json.loads((ROOT/"assets/backdrill-process.json").read_text())
        data = self.check(radial=spec, sections=src, samples=["A02", "A01"])
        report = data["sections"]
        self.assertEqual(report["measured"], 2)
        self.assertEqual(report["rows"][0]["line"], 3)
        self.assertEqual(report["rows"][1]["interval_mm"], [.194, .21])
        data = self.check(3, radial=spec, sections=src, samples=["A01", "A02", "A03"])
        self.assertEqual(data["sections"]["missing"], 1)
        self.assertIsNone(data["recommended_tool"])
        data = self.check(3, radial=spec, sections=src.replace(".240", ".285"), samples=["A01", "A02"])
        self.assertEqual(data["sections"]["model_deviations"], 1)
        self.assertEqual(data["sections"]["status"], "within")
        self.assertEqual(data["design_status"], "within")
        self.assertIsNone(data["recommended_tool"])

    def test_section_uncertainty_and_limits(self):
        header = (ROOT/"assets/backdrill-sections.csv").read_text().splitlines()[0]
        observations = [(".09", "uncertain"), (".089999", "short"), (".11", "within"),
                        (".31", "uncertain"), (".310001", "long"), (".29", "within")]
        samples = [str(i) for i in range(len(observations))]
        src = header+"\n"+"".join(f"{i},DP,15,10,bottom,In1.Cu,{v},.01\n"
                                 for i, (v, _) in enumerate(observations))
        data = self.check(1, sections=src, samples=samples)
        report = data["sections"]
        self.assertTrue(data["incomplete"])
        self.assertEqual((report["pending"], report["violations"]), (2, 2))
        self.assertEqual([row["status"] for row in report["rows"]], [v for _, v in observations])
        data = self.check(3, sections=header+"\n", samples=["A"])
        self.assertEqual(data["sections"]["missing"], 1)

    def test_section_notch_limit_and_missing_end(self):
        src = (ROOT/"assets/backdrill-sections.csv").read_text()
        self.plan.update(drill_tolerance_mm=.02)
        data = self.check(1, notch=.05, min_notch_ghz=130, sections=src, samples=["A01", "A02"])
        self.assertEqual(data["design_status"], "within")
        self.assertEqual(data["sections"]["rows"][1]["status"], "long")
        self.assertEqual(data["sections"]["limits_mm"][1], data["notch"]["residual_limit_mm"])
        self.plan.update(min_residual_mm=.02, drill_tolerance_mm=.005, layer_tolerance_mm=.005)
        self.plan["groups"].append(dict(side="top", targets=[
            dict(net="DP", at_mm=[17, 10], must_not_cut="In1.Cu")]))
        report = self.check(3, sections=src, samples=["A01", "A02"])["sections"]
        self.assertEqual((report["expected"], report["missing"]), (4, 2))

    def test_section_identity_and_format(self):
        src = (ROOT/"assets/backdrill-sections.csv").read_text()
        for bad in [src.replace("bottom", "top"), src.replace("In1", "In2"), src.replace("15,", "15.000001,"),
                    src.replace("A02", "A01"), src.replace("A02", "A03"), src.replace(".010", "-.010"),
                    src.replace("net,", "sample,"), src.replace(".008", "nan"), src.replace(".008", ".008,")]:
            self.check(2, sections=bad, samples=["A01", "A02"])
        self.check(2, sections=src)
        self.check(2, sections=src, samples=["A01", "A02", "A02"])

    def test_run_recomputes_notch_and_section_predictions(self):
        record = json.loads((ROOT/"assets/backdrill-run.json").read_text())
        tools = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        src = (ROOT/"assets/backdrill-sections.csv").read_text()
        data = self.check(record=record, radial=tools, notch=.05, sections=src, samples=["A02", "A01"])
        self.assertEqual((data["planned_tool"], data["evaluated_tool"]), ("T3", "T2"))
        self.assertIsNone(data["recommended_tool"])
        self.assertAlmostEqual(data["notch"]["after_ghz"], 117.015010929)
        self.assertEqual(data["groups"][0]["candidate_mm"], 1.2)
        self.assertEqual(data["groups"][0]["recorded"]["depth_mm"], 1.22)
        self.assertEqual(data["sections"]["rows"][0]["predicted_range_mm"], [.105, .255])
        self.assertEqual(data["removal_margin_mm"], .005)

    def test_run_rejects_off_grid_or_bad_tool_despite_valid_alternatives(self):
        record = json.loads((ROOT/"assets/backdrill-run.json").read_text())
        tools = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        for d, failure in [(1.215, "off_grid"), (1.23, "too_deep"), (1.17, "too_shallow")]:
            record["groups"][0]["depth_mm"] = d
            data = self.check(1, record=record, radial=tools, notch=.05)
            self.assertEqual(data["groups"][0]["recorded"]["failures"], [failure])
            self.assertEqual(data["notch"]["status"], "not_evaluated")
            self.assertEqual(data["recorded_group_failures"], 1)
        record["groups"][0]["depth_mm"] = 1.20
        record["tool"] = "T1"
        data = self.check(1, record=record, radial=tools)
        self.assertEqual(data["radial_failures"], 1)
        self.assertEqual(data["recorded_group_failures"], 0)

    def test_run_group_identity_and_order(self):
        record = json.loads((ROOT/"assets/backdrill-run.json").read_text())
        tools = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        top = dict(side="top", targets=[dict(net="DP", at_mm=[17, 10], must_not_cut="In1.Cu")])
        self.plan.update(min_residual_mm=.02, drill_tolerance_mm=.005, layer_tolerance_mm=.005)
        self.plan["groups"].append(top)
        record["groups"].insert(0, dict(top, depth_mm=.1))
        data = self.check(record=record, radial=tools)
        self.assertEqual([g["recorded"]["depth_mm"] for g in data["groups"]], [1.22, .1])
        record["groups"][0] = record["groups"][1]
        self.check(2, record=record, radial=tools)

    def test_run_invalid_input_and_wrong_batch(self):
        record = json.loads((ROOT/"assets/backdrill-run.json").read_text())
        tools = json.loads((ROOT/"assets/backdrill-tools.json").read_text())
        for bad in [dict(tool="unknown"), dict(samples=["A01", "A01"]), dict(groups=[]),
                    dict(groups=[dict(record["groups"][0], side="top")])]:
            self.check(2, radial=tools, record=dict(record, **bad))
        self.check(2, record=record)
        self.check(2, radial=tools, record=record, samples=["A01"],
                   sections=(ROOT/"assets/backdrill-sections.csv").read_text())

    def pair_fixture(self):
        self.plan = json.loads((ROOT/"assets/backdrill-pair.json").read_text())
        self.group = self.plan["groups"][0]
        return dict(board=(ROOT/"assets/backdrill-pair.kicad_pcb").read_text(),
                    radial=json.loads((ROOT/"assets/backdrill-process.json").read_text()),
                    sections=(ROOT/"assets/backdrill-pair.csv").read_text(), samples=["A01"])

    def test_pair_depth_filters_and_boundary(self):
        args = self.pair_fixture()
        self.group["max_pair_delta_mm"] = .11
        data = self.check(**args)
        self.assertEqual(data["recommended_tool"], "C")
        self.assertEqual(data["groups"][0]["pair_margin_mm"], 0)
        self.assertEqual(data["sections"]["pairs"][0]["delta_interval_mm"], [.06, .08])
        self.group["max_pair_delta_mm"] = .109999
        data = self.check(1, **args)
        self.assertIsNone(data["recommended_tool"])
        self.assertEqual(data["evaluated_tool"], "A")
        self.assertEqual(data["groups"][0]["reason"], "empty_window")
        self.assertLess(data["groups"][0]["pair_margin_mm"], 0)
        self.assertEqual(data["tools"][2]["depth_windows"][0]["reason"], "pair_delta")
        self.assertEqual(data["joint_options"], 0)
        self.assertEqual(data["sections"]["status"], "within")

    def test_pair_tool_substitution_and_run(self):
        args = self.pair_fixture()
        tool = args["radial"]["tools"][0]
        tool["drill_tolerance_mm"] = .05
        data = self.check(**args)
        self.assertEqual(data["recommended_tool"], "C")
        self.assertEqual(data["tools"][0]["depth_windows"][0]["reason"], "pair_delta")
        record = dict(tool="A", samples=["A01"], groups=[dict(side="bottom", depth_mm=1.2,
                                                             targets=self.group["targets"])])
        data = self.check(1, record=record, **args)
        self.assertEqual(data["groups"][0]["recorded"]["failures"], ["pair_delta"])

    def test_pair_sample_interval_and_identity(self):
        args = self.pair_fixture()
        src = args["sections"].replace("0.170", "0.150")
        for upper, code, status in [("0.260", 0, "within"), ("0.280", 3, "uncertain"),
                                    ("0.280001", 1, "over")]:
            args["sections"] = src.replace("0.240", upper)
            data = self.check(code, **args)
            self.assertEqual(data["sections"]["violations"], 0)
            self.assertEqual(data["sections"]["pairs"][0]["status"], status)
            self.assertEqual(data["sections"]["pair_violations"], int(code == 1))
        args.update(sections=src.replace("A01,DM", "A02,DM"), samples=["A01", "A02"])
        data = self.check(3, **args)
        self.assertEqual(data["sections"]["pair_pending"], 2)
        self.assertEqual([p["status"] for p in data["sections"]["pairs"]], ["missing", "missing"])

    def test_pair_config_rejects_bad_groups(self):
        args = self.pair_fixture()
        self.group["max_pair_delta_mm"] = -1
        self.check(2, **args)
        self.group["max_pair_delta_mm"] = .1
        self.group["targets"].pop()
        self.check(2, **args)
