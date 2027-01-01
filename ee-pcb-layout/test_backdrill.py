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

    def check(self, code=0, board=BOARD, radial=None):
        with tempfile.TemporaryDirectory() as tmp:
            src, plan = Path(tmp, "board.kicad_pcb"), Path(tmp, "plan.json")
            src.write_text(board)
            plan.write_text(json.dumps(self.plan))
            extra = []
            if radial is not None:
                spec = Path(tmp, "radial.json")
                spec.write_text(json.dumps(radial))
                extra = ["--radial", spec]
            p = subprocess.run(["uv", "run", ROOT/"scripts/backdrill.py", src,
                                ROOT/"assets/stubs.json", plan, *extra], cwd=tmp, text=True, capture_output=True)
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
