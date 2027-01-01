import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
BOARD = (ROOT / "assets/split.kicad_pcb").read_text()


class CoverageTests(unittest.TestCase):
    def check(self, text=BOARD, names=("DP", "DM"), code=1, extra=0, drc=None, detour=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "test.kicad_pcb")
            path.write_text(text)
            cmd = ["uv", "run", ROOT / "scripts/return_path.py", path, "--layer", "F.Cu",
                   "--reference-layer", "B.Cu", "--reference-net", "GND", "--extra-mm", str(extra)]
            if detour:
                cmd.extend(["--detour","--svg",Path(tmp,"view.svg")])
            if drc:
                report = Path(tmp, "drc.json")
                report.write_text(json.dumps(drc))
                cmd.extend(["--drc", report])
            for name in names:
                cmd += ["--net", name]
            result = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(path.read_text(), text)
            if detour:
                self.svg = Path(tmp,"view.svg").read_text()
            return json.loads(result.stdout)

    def test_island_prevents_coverage_claim(self):
        report = dict(source="test.kicad_pcb", violations=[
            dict(type="isolated_copper", items=[dict(uuid="c3a899bf-4c6f-46db-84da-e0bf6ef54a3c")])])
        result = self.check(names=["DM"], code=3, drc=report)
        self.assertEqual(result["nets"]["DM"]["status"], "unconfirmed")

    def test_split(self):
        nets = self.check()["nets"]
        self.assertEqual(nets["DM"]["status"], "within")
        self.assertEqual(nets["DP"]["gaps"][0]["start_mm"], [14, 10])
        self.assertEqual(nets["DP"]["gaps"][0]["end_mm"], [16, 10])
        self.assertAlmostEqual(nets["DP"]["uncovered_area_mm2"], .4)

    def test_coverage_not_just_center(self):
        report = self.check(names=["DM"], extra=1.95)
        self.assertEqual(report["nets"]["DM"]["uncovered_mm"], 0)
        self.assertGreater(report["nets"]["DM"]["uncovered_area_mm2"], 0)

    def test_missing_fills(self):
        report = self.check(BOARD.replace("(filled_polygon", "(polygon"), code=3)
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["missing_zone_fills"], 1)
        report = self.check(names=["DP", "absent"])
        self.assertTrue(report["incomplete"])
        self.assertEqual(report["sampled_status"], "over")

    def test_arc_directions(self):
        for mid, expected in [(5, 1), (15, 0)]:
            arc = f"(arc (start 10 10) (mid 15 {mid}) (end 20 10)"
            text = BOARD.replace("(segment (start 10 10) (end 20 10)", arc)
            row = self.check(text, names=["DP"], code=expected)["nets"]["DP"]
            self.assertAlmostEqual(row["length_mm"], math.pi*5, delta=.002)

    def test_bridged_hole(self):
        fill = """(filled_polygon (layer "B.Cu") (pts
          (xy 8 8) (xy 13 9) (xy 13 11) (xy 17 11) (xy 17 9) (xy 13 9)
          (xy 8 8) (xy 22 8) (xy 22 18) (xy 8 18)))))"""
        text = BOARD.split("(filled_polygon")[0] + fill
        nets = self.check(text)["nets"]
        self.assertEqual(nets["DP"]["uncovered_mm"], 4)
        self.assertEqual(nets["DM"]["uncovered_mm"], 0)

    def test_detour_not_clearance(self):
        nets = self.check(detour=True)["nets"]
        self.assertEqual(nets["DP"]["status"],"over")
        route = nets["DP"]["gaps"][0]["detour"]
        self.assertEqual(route["path_mm"],[[14,10],[14,13],[16,13],[16,10]])
        self.assertEqual(route["length_mm"],8)
        self.assertEqual(nets["DP"]["max_extra_mm"],6)
        self.assertIn("DP geometric detour 8 mm",self.svg)
        self.assertIsNone(nets["DM"]["max_extra_mm"])
        self.assertNotIn("detour",self.check()["nets"]["DP"]["gaps"][0])

    def test_no_path_through_separate_fills(self):
        text = BOARD.split("(filled_polygon")[0]+"""(filled_polygon (layer "B.Cu")
          (pts (xy 8 8) (xy 14 8) (xy 14 18) (xy 8 18)))
          (filled_polygon (layer "B.Cu")
          (pts (xy 16 8) (xy 22 8) (xy 22 18) (xy 16 18)))))"""
        dp = self.check(text,detour=True)["nets"]["DP"]
        self.assertEqual(dp["unrouted_gaps"],1)
        self.assertEqual(dp["gaps"][0]["detour"]["status"],"separate_fills")
        self.assertIsNone(dp["max_extra_mm"])
        self.assertNotIn("<polyline",self.svg)

    def test_unanchored_segment_not_snapped(self):
        dp = self.check(BOARD.replace("(start 10 10)","(start 15 10)"),detour=True)["nets"]["DP"]
        self.assertEqual(dp["gaps"][0]["detour"]["status"],"unanchored")

    def test_hole_prefers_shorter_side(self):
        text = BOARD.split("(filled_polygon")[0]+"""(filled_polygon (layer "B.Cu") (pts
          (xy 8 8) (xy 13 9) (xy 13 13) (xy 17 13) (xy 17 9) (xy 13 9)
          (xy 8 8) (xy 22 8) (xy 22 18) (xy 8 18)))))"""
        route = self.check(text,detour=True)["nets"]["DP"]["gaps"][0]["detour"]
        self.assertEqual(route["path_mm"],[[13,10],[13,9],[17,9],[17,10]])

    def test_large_fill_keeps_certified_local_path(self):
        points = " ".join(f"(xy {8+i/50} {18-.01*(i%2)})" for i in range(259,0,-1))
        dp = self.check(BOARD.replace("(xy 8 18)",points+" (xy 8 18)"),detour=True)["nets"]["DP"]
        route = dp["gaps"][0]["detour"]
        self.assertEqual(route["status"],"routed")
        self.assertEqual(route["length_mm"],8)
        self.assertGreater(route["omitted_lower_mm"],route["length_mm"])
        self.assertEqual(route["vertices"],267)
        self.assertEqual(route["searched_vertices"],256)

    def test_vertex_limit_near_gap_cannot_certify(self):
        points = " ".join(f"(xy {14-.001*(i%2)} {9+i/200})" for i in range(1,300))
        text = BOARD.replace("(xy 14 13)", points+" (xy 14 13)")
        dp = self.check(text,detour=True)["nets"]["DP"]
        route = dp["gaps"][0]["detour"]
        self.assertEqual(route["status"],"vertex_limit")
        self.assertLess(route["omitted_lower_mm"],8)
        self.assertNotIn("length_mm",route)
        self.assertIsNone(dp["max_extra_mm"])
        self.assertNotIn("<polyline",self.svg)

    def test_distant_detail_preserves_hole_and_reversed_path(self):
        points = " ".join(f"(xy {8+i/100} {18-.01*(i%2)})" for i in range(1200,0,-1))
        fill = """(filled_polygon (layer "B.Cu") (pts
          (xy 8 8) (xy 13 9) (xy 13 13) (xy 17 13) (xy 17 9) (xy 13 9)
          (xy 8 8) (xy 22 8) (xy 22 18) (xy 8 18)))))"""
        board = BOARD.split("(filled_polygon")[0]+fill
        small = self.check(board,detour=True)["nets"]["DP"]["gaps"][0]["detour"]
        full = board.replace("(xy 8 18)",points+" (xy 8 18)").replace(
            "(start 10 10) (end 20 10)","(start 20 10) (end 10 10)")
        large = self.check(full,detour=True)["nets"]["DP"]["gaps"][0]["detour"]
        self.assertGreater(large["vertices"],1200)
        self.assertEqual(large["path_mm"],small["path_mm"][::-1])
        self.assertEqual(large["length_mm"],6)
        self.assertEqual(large["extra_mm"],2)

    def segmented(self, paths):
        original = next(line for line in BOARD.splitlines() if line.startswith("  (segment (start 10 10)"))
        tracks = []
        for i, coords in enumerate(paths):
            kind = "arc" if len(coords)==3 else "segment"
            fields = ("start","mid","end") if kind=="arc" else ("start","end")
            body = " ".join(f"({key} {x} {y})" for key,(x,y) in zip(fields,coords))
            tracks.append(f'({kind} {body} (width 0.2) (layer "F.Cu") (net 1) (tstamp track-{i}))')
        return BOARD.replace(original,"\n".join(tracks))

    def test_reversed_multi_segment_join(self):
        board = self.segmented([[(14.5,10),(15.5,10)],[(14.5,10),(10,10)],[(20,10),(15.5,10)]])
        dp = self.check(board,detour=True)["nets"]["DP"]
        self.assertEqual(dp["unrouted_gaps"],0)
        self.assertEqual(len(dp["gaps"]),1)
        gap = dp["gaps"][0]
        self.assertEqual([p["track"] for p in gap["fragments"]],["track-1","track-0","track-2"])
        self.assertEqual(gap["length_mm"],2)
        self.assertEqual(gap["detour"]["length_mm"],8)
        self.assertEqual(dp["uncovered_mm"],2)
        self.assertEqual(len(self.check(board)["nets"]["DP"]["gaps"]),3)

    def test_arc_join_retains_curved_length(self):
        board = self.segmented([[(10,10),(14.5,10)],[(15.5,10),(20,10)],
                                [(14.5,10),(15,10.5),(15.5,10)]])
        dp = self.check(board,detour=True)["nets"]["DP"]
        self.assertEqual(len(dp["gaps"]),1)
        self.assertAlmostEqual(dp["uncovered_mm"],1+math.pi/2,delta=.002)
        self.assertEqual(dp["gaps"][0]["detour"]["chord_mm"],2)

    def test_branch_or_near_miss_does_not_join(self):
        paths = [[(10,10),(15,10)],[(15,10),(20,10)]]
        for case in (paths+[[(15,10),(15,11)]],paths+[[(15,9),(15,11)]],
                     [paths[0],[(15.000001,10),(20,10)]]):
            dp = self.check(self.segmented(case),detour=True)["nets"]["DP"]
            self.assertEqual(dp["unrouted_gaps"],len(case))
            self.assertTrue(all("fragments" not in g for g in dp["gaps"]))

    def test_closed_loop_inside_gap(self):
        pts = [(14.5,10),(15.5,10),(15,11),(14.5,10)]
        dp = self.check(self.segmented(list(zip(pts,pts[1:]))),detour=True)["nets"]["DP"]
        self.assertEqual(dp["unrouted_gaps"],1)
        self.assertEqual(dp["gaps"][0]["detour"]["status"],"unanchored")

    def junction(self, contact):
        board = self.segmented([[(10,10),(15,10)],[(15,10),(20,10)]])
        board = board.replace('(31 "B.Cu" signal)','(1 "In1.Cu" signal) (31 "B.Cu" signal)')
        return self.check(board.rstrip()[:-1]+contact+")",detour=True)["nets"]["DP"]

    def test_signal_via_span_and_network(self):
        via = '(via (at 15.2 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1) (tstamp v1))'
        dp = self.junction(via)
        self.assertEqual(dp["unrouted_gaps"],2)
        self.assertEqual(dp["blocked_joins"][0]["at_mm"],[15,10])
        self.assertEqual(dp["blocked_joins"][0]["contacts"][0]["id"],"v1")
        for other in (via.replace('(net 1)','(net 2)'),via.replace('F.Cu','In1.Cu'),
                      via.replace('15.2','15.4')):
            row = self.junction(other)
            self.assertEqual(row["blocked_joins"],[])
            self.assertEqual(row["max_extra_mm"],6)

    def test_rotated_pad_and_layer_selection(self):
        pad = """(footprint "Fixture:Contact" (layer "F.Cu") (at 14 11 90)
          (property "Reference" "J8")
          (pad "2" smd rect (at 1 1 90) (size 0.5 1) (layers "F.Cu") (net 1 "DP")))"""
        dp = self.junction(pad)
        self.assertEqual(dp["unrouted_gaps"],2)
        hit = dp["blocked_joins"][0]["contacts"][0]
        self.assertEqual(hit["center_mm"],[15,10])
        self.assertEqual((hit["reference"],hit["number"]),("J8","2"))
        self.assertEqual(self.junction(pad.replace("F.Cu","B.Cu"))["max_extra_mm"],6)
        through = pad.replace('smd rect','thru_hole circle').replace('(layers "F.Cu")','(layers "*.Cu")')
        self.assertEqual(self.junction(through)["unrouted_gaps"],2)

    def pad_at(self, shape, x, y, angle=0, options="", size="2 1"):
        return self.junction(f"""(footprint "Fixture:Contact" (layer "F.Cu") (at {x} {y} 90)
          (property "Reference" "U1")
          (pad "1" smd {shape} (at 0 0 {angle}) (size {size}) (layers "F.Cu")
            {options} (net 1 "DP")))""")

    def test_rectangle_uses_absolute_angle_once(self):
        self.assertEqual(self.pad_at("rect",15,9.2)["max_extra_mm"],6)
        hit = self.pad_at("rect",15,9.2,90)["blocked_joins"][0]["contacts"][0]
        self.assertEqual(hit["model"],"outline")
        self.assertEqual(self.pad_at("rect",14.4,10.6,45)["unrouted_gaps"],2)
        self.assertEqual(self.pad_at("rect",14.4,10.6,-45)["max_extra_mm"],6)

    def test_rounded_corner_boundary_and_capsule(self):
        for shape,options in [("oval",""),("roundrect","(roundrect_rratio 0.5)")]:
            self.assertEqual(self.pad_at(shape,14.2,9.6,options=options)["unrouted_gaps"],2)
            self.assertEqual(self.pad_at(shape,14.2,9.599,options=options)["max_extra_mm"],6)
        self.assertEqual(self.pad_at("rect",14.05,9.55)["unrouted_gaps"],2)
        self.assertEqual(self.pad_at("roundrect",14.05,9.55,
                                     options="(roundrect_rratio 0.25)")["max_extra_mm"],6)
        self.assertEqual(self.pad_at("circle",14.6,9.6,size="1 1")["max_extra_mm"],6)

    def test_unknown_copper_keeps_envelope(self):
        for shape,option in [("custom",""),("roundrect",""),("rect","(padstack (mode custom))"),
                             ("rect","(drill 0.3 (offset 0.1 0))")]:
            hit = self.pad_at(shape,15,9.2,options=option)["blocked_joins"][0]["contacts"][0]
            self.assertEqual(hit["model"],"envelope")
