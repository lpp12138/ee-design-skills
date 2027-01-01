import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
EXAMPLE = (ROOT/"assets/crosstalk.kicad_pcb").read_text()


def segment(net, start, end, width=.2, layer="F.Cu"):
    return f'(segment (start {start}) (end {end}) (width {width}) (layer "{layer}") (net "{net}"))'


def board(*tracks):
    return "(kicad_pcb "+" ".join(tracks)+")"


class CrosstalkTests(unittest.TestCase):
    def solve(self, text, code=0, gap=.5, limit=8, nets=("CLK",), options=()):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"test.kicad_pcb"
            source.write_text(text)
            cmd = ["uv", "run", ROOT/"scripts/crosstalk.py", source, "--victim", "SENSE",
                   "--gap-below-mm", str(gap), "--max-parallel-mm", str(limit)]
            for name in nets:
                cmd.extend(["--aggressor", name])
            cmd.extend(options)
            proc = subprocess.run(cmd, cwd=tmp, text=True, capture_output=True)
            self.assertEqual(source.read_text(), text)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            if code != 2:
                return json.loads(proc.stdout)

    def test_segmented_and_opposite(self):
        result = self.solve(EXAMPLE, 1)
        self.assertEqual(result["violations"], 1)
        run, = result["runs"]
        self.assertAlmostEqual(run["length_mm"], 13.2)
        self.assertAlmostEqual(run["min_gap_mm"], .4)
        self.assertEqual(run["victim_mm"], [[13.4, 10.6], [26.6, 10.6]])
        self.assertEqual(self.solve(EXAMPLE, gap=.4)["runs"], [])
        self.assertEqual(self.solve(EXAMPLE, limit=13.2)["violations"], 0)

    def test_diagonal_and_vertical(self):
        data = board(segment("SENSE", "-2 -2", "8 8"), segment("CLK", "6 6.6", "0 .6"),
                     segment("SENSE", "20 0", "20 12"), segment("B", "20.55 11", "20.55 1"))
        vertical, diag = self.solve(data, 1, nets=("B","CLK"))["runs"]
        self.assertAlmostEqual(vertical["length_mm"], 10)
        self.assertAlmostEqual(diag["length_mm"], 6*math.sqrt(2))
        self.assertAlmostEqual(diag["min_gap_mm"], .6/math.sqrt(2)-.2)
        self.assertEqual(diag["victim_mm"][0], [.3,.3])

    def test_breaks_and_duplicate_copper(self):
        source = segment("CLK", "0 0", "5 0")
        base = [source, source, segment("SENSE", "0 .65", "14 .65"),
                segment("CLK", "7 0", "14 0")]
        runs = self.solve(board(*base))["runs"]
        self.assertEqual([r["length_mm"] for r in runs], [7,5])
        narrow = segment("CLK", "5 0", "7 0", .1)
        self.assertEqual(self.solve(board(*base,narrow))["runs"], runs)
        wide = segment("CLK", "5 0", "7 0", .3)
        merged, = self.solve(board(*base,wide), 1)["runs"]
        self.assertAlmostEqual(merged["min_gap_mm"], .4)
        self.assertEqual(merged["length_mm"], 14)

    def test_layer_net_and_offset_boundaries(self):
        data = board(segment("SENSE", "0 0", "20 0"), segment("CLK", "0 .55", "5 .55"),
                     segment("CLK", "5 .6", "10 .6"), segment("B", "10 .6", "15 .6"),
                     segment("B", "0 .6", "20 .6", layer="B.Cu"), segment("B", "2 -3", "2 3"),
                     segment("CLK", "20 .6", "30 .6"))
        self.assertEqual([r["length_mm"] for r in self.solve(data, nets=("B","CLK"))["runs"]], [5]*3)

    def test_partial_and_invalid(self):
        arc = '(arc (start 1 1) (mid 2 2) (end 3 1) (net "CLK") (layer "F.Cu"))'
        data = board(arc, segment("SENSE", "0 0", "10 0"), segment("CLK", "0 .5", "10 .5"))
        self.assertTrue(self.solve(data, 1)["incomplete"])
        self.assertEqual(len(self.solve(data, 3, limit=11)["skipped_arcs"]), 1)
        self.assertEqual(self.solve(EXAMPLE, 3, nets=("absent",))["missing_straight_nets"], ["absent"])
        self.solve(EXAMPLE, 2, nets=("SENSE",))
        self.solve(EXAMPLE, 2, limit=-1)

    def test_exposure_limits_and_exact_boundaries(self):
        sample = (ROOT/"assets/crosstalk-multi.kicad_pcb").read_text()
        result = self.solve(sample, 1, limit=10, nets=("DATA", "CLK"),
                            options=["--max-multi-mm", "3", "--max-exposed-mm", "15"])
        self.assertEqual(result["violations"], 2)
        self.assertEqual(result["exposed_mm"], 16)
        self.assertEqual(result["max_neighbors"], 2)
        self.assertEqual(result["multi_runs"][0]["victim_mm"], [[18, 15], [22, 15]])
        self.assertEqual([s["length_mm"] for s in result["sections"]], [6, 4, 6])
        self.assertFalse(any(r["over"] for r in result["runs"]))
        self.solve(sample, limit=10, nets=("CLK", "DATA"),
                   options=["--max-multi-mm", "4", "--max-exposed-mm", "16"])

    def test_same_net_branches_and_duplicate_tracks(self):
        sense = segment("SENSE", "0 0", "10 0")
        top = segment("CLK", "0 .5", "8 .5")
        bottom = segment("CLK", "10 -.5", "2 -.5")
        data = self.solve(board(sense, sense, top, top, bottom), options=["--max-multi-mm", "0"])
        self.assertEqual(data["exposed_mm"], 10)
        self.assertEqual(data["max_neighbors"], 1)
        self.assertEqual(len(data["sections"]), 1)
        self.assertFalse(data["multi_runs"])

    def test_net_handoff_and_vertical_break(self):
        data = board(segment("SENSE", "0 0", "0 10"), segment("A", ".5 0", ".5 10"),
                     segment("B", "-.5 0", "-.5 4"), segment("C", "-.6 4", "-.6 7"),
                     segment("C", "-.6 8", "-.6 10"))
        result = self.solve(data, 1, limit=10, nets=("A","B","C"), options=["--max-multi-mm", "6"])
        self.assertEqual([r["length_mm"] for r in result["multi_runs"]], [7, 2])
        self.assertEqual(result["violations"], 1)
        self.assertEqual(result["max_neighbors"], 2)

    def test_distinct_layers_and_diagonals(self):
        data = board(*(segment(net, start, end, layer=layer)
                       for layer in ("F.Cu", "B.Cu")
                       for net, start, end in (("SENSE","0 0","4 4"), ("A","0 .5","4 4.5"),
                                               ("B","0 -.5","4 3.5"))))
        result = self.solve(data, nets=("A","B"))
        self.assertAlmostEqual(result["exposed_mm"], 8*math.sqrt(2))
        self.assertAlmostEqual(result["longest_multi_mm"], 3.5*math.sqrt(2))
        self.assertEqual(len(result["multi_runs"]), 2)
        self.solve(data, 2, options=["--max-multi-mm", "-1"])
        self.solve(data, 2, options=["--max-exposed-mm", "nan"])

    def test_export_multi(self):
        import csv
        from xml.etree import ElementTree
        with tempfile.TemporaryDirectory() as tmp:
            svg, table = Path(tmp)/"map.svg", Path(tmp)/"map.csv"
            text = (ROOT/"assets/crosstalk-multi.kicad_pcb").read_text()
            data = self.solve(text, 1, limit=10, nets=("CLK", "DATA"), options=[
                "--max-multi-mm", "3", "--max-exposed-mm", "15", "--svg", svg, "--csv", table])
            self.assertEqual(svg.read_text(), (ROOT/"assets/crosstalk-multi.svg").read_text())
            labels = [e.text for e in ElementTree.parse(svg).findall(".//{*}text")]
            self.assertEqual(labels.count("S2"), 2)
            with table.open() as stream:
                entries = list(csv.DictReader(stream))
            self.assertEqual(sum(float(r["length_mm"]) for r in entries if r["kind"] == "section"),
                             data["exposed_mm"])
            self.assertEqual(json.loads(entries[1]["neighbors_json"]), ["CLK", "DATA"])
            self.assertEqual([r["id"] for r in entries if r["over"] == "True"], ["M1", "ALL"])
            self.assertAlmostEqual(float(entries[3]["neighbor_y1_mm"]), 14.4)

    def test_export_layers_and_empty(self):
        from xml.etree import ElementTree
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp)/"map.svg"
            data = board(segment("SENSE", "0 1", "0 9"), segment("A&B<1", ".5 2", ".5 6"),
                         segment("SENSE", "1 0", "5 0", layer="B.Cu"))
            self.solve(data, nets=("A&B<1",), options=["--svg", svg])
            labels = [e.text for e in ElementTree.parse(svg).findall(".//{*}text")]
            self.assertTrue({"B.Cu", "F.Cu", "A&B<1", "No selected parallel sections on this layer."} <= set(labels))
            self.solve(board(), 3, options=["--svg", svg])
            self.assertIn("INCOMPLETE", svg.read_text())
            ElementTree.parse(svg)

    def test_export_never_overwrites_board_or_partial_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            table = Path(tmp)/"map.csv"
            table.write_text("previous")
            self.solve(EXAMPLE, 2, options=["--csv", table, "--svg", "wrong.txt"])
            self.assertEqual(table.read_text(), "previous")
            self.solve(EXAMPLE, 2, options=["--svg", "test.kicad_pcb"])
            self.solve(EXAMPLE, 2, options=["--csv", "no-dir/x.csv"])

    def test_angular_clip_and_foot_coordinates(self):
        text = (ROOT/"assets/crosstalk-angle.kicad_pcb").read_text()
        self.assertFalse(self.solve(text)["runs"])
        self.assertFalse(self.solve(text, options=["--max-angle-deg", "2"])["runs"])
        result = self.solve(text, 1, limit=10, nets=("DATA", "CLK"),
                            options=["--max-angle-deg", "3", "--max-multi-mm", "3"])
        self.assertAlmostEqual(result["longest_multi_mm"], 3.98)
        clk = next(row for row in result["runs"] if row["aggressor"] == "CLK")
        start = 12+(.9-.7*math.hypot(1, .04))/.04
        self.assertAlmostEqual(clk["length_mm"], 21.98-start)
        self.assertAlmostEqual(clk["angle_deg"], math.degrees(math.atan(.04)))
        self.assertAlmostEqual(clk["victim_mm"][0][0], start)
        for (x, y), (a, b) in zip(clk["victim_mm"], clk["aggressor_mm"]):
            self.assertAlmostEqual((x-a)+.04*(y-b), 0)
            self.assertAlmostEqual(b, 14.1+.04*(a-12))
        self.assertEqual(clk["aggressor_mm"][1], [22, 14.5])
        self.assertAlmostEqual(result["exposed_mm"], 28-start)

    def test_angular_resegmentation_and_rotation(self):
        options = ["--max-angle-deg", "4"]
        original = board(segment("CLK", "0 .8", "20 .2"), segment("SENSE", "0 0", "20 0"))
        split = board(segment("CLK", "20 .2", "10 .5"), segment("CLK", "0 .8", "10 .5"),
                      segment("SENSE", "12 0", "0 0"), segment("SENSE", "12 0", "20 0"))
        ref = self.solve(original, 1, options=options)
        self.assertEqual(ref, self.solve(split, 1, options=options))
        vertical = board(segment("SENSE", "0 20", "0 0"), segment("CLK", ".2 20", ".8 0"))
        turn = self.solve(vertical, 1, options=options)
        self.assertAlmostEqual(turn["exposed_mm"], ref["exposed_mm"])
        self.assertAlmostEqual(turn["min_gap_mm"], ref["min_gap_mm"])
        self.assertEqual(turn["runs"][0]["aggressor_mm"][0], ref["runs"][0]["aggressor_mm"][0][::-1])

    def test_angular_crossing_and_invalid_angles(self):
        data = board(segment("SENSE", "-20 0", "20 0"), segment("CLK", "-20 -2", "20 2"),
                     segment("CLK", "0 -4", "0 4"), segment("CLK", "-20 .4", "20 .5", layer="B.Cu"))
        result = self.solve(data, 1, options=["--max-angle-deg", "6"])
        self.assertEqual(len(result["runs"]), 1)
        self.assertAlmostEqual(result["longest_mm"], 14*math.hypot(1, .1))
        self.assertAlmostEqual(result["min_gap_mm"], -.2)
        for bad in ("-1", "90", "nan", "inf"):
            self.solve(data, 2, options=["--max-angle-deg", bad])

    def test_endcap_only_and_exact_tangency(self):
        victim = segment("SENSE", "0 0", "10 0")
        clk = segment("CLK", "5 .5", "5 5")
        result = self.solve(board(victim, clk), code=1, options=["--max-near-mm", ".9"])
        self.assertEqual(result["exposed_mm"], 0)
        near = result["proximity"]
        self.assertAlmostEqual(near["length_mm"], 2*math.sqrt(.7**2-.5**2))
        self.assertEqual(result["violations"], 1)
        for ends in (("5 .7", "5 3"), ("0 .7", "10 .7"), ("10.7 0", "12 0")):
            tangent = self.solve(board(victim, segment("CLK", *ends)), options=["--max-near-mm", "0"])
            self.assertFalse(tangent["proximity"]["sections"])
        self.solve(EXAMPLE, 2, options=["--max-near-mm", "-1"])

    def test_proximity_all_angles_and_round_ends(self):
        victim = segment("SENSE", "10 0", "0 0")
        vertical = segment("CLK", "4 -2", "4 2")
        diagonal = segment("CLK", "5 -2", "9 2")
        other = segment("CLK", "0 .1", "10 .1", layer="B.Cu")
        result = self.solve(board(victim, vertical, diagonal, other), options=["--max-near-mm", "4"])
        self.assertEqual(result["runs"], [])
        self.assertAlmostEqual(result["proximity"]["length_mm"], 1.4+1.4*math.sqrt(2))
        self.assertEqual(len(result["proximity"]["sections"]), 2)
        split = board(victim, segment("CLK", "4 2", "4 0"), segment("CLK", "4 -2", "4 0"),
                      segment("CLK", "9 2", "7 0"), segment("CLK", "7 0", "5 -2"), diagonal)
        self.assertEqual(self.solve(split, options=["--max-near-mm", "4"])["proximity"], result["proximity"])

    def test_cap_overlap_with_parallel_and_exports(self):
        import csv
        text = (ROOT/"assets/crosstalk-angle.kicad_pcb").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            svg, path = Path(tmp)/"near.svg", Path(tmp)/"near.csv"
            report = self.solve(text, 1, limit=10, nets=("CLK", "DATA"),
                                options=["--max-angle-deg", "3", "--max-near-mm", "11.2",
                                         "--csv", path, "--svg", svg])
            self.assertIn("Purple underlay", svg.read_text())
            near = report["proximity"]
            self.assertAlmostEqual(near["length_mm"], report["exposed_mm"]+math.sqrt(.7**2-.6**2))
            middle = near["sections"][1]
            self.assertEqual(middle["aggressors"], ["CLK", "DATA"])
            self.assertAlmostEqual(middle["victim_mm"][1][0], 22+math.sqrt(.7**2-.5**2))
            with path.open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertAlmostEqual(sum(float(r["length_mm"]) for r in rows if r["kind"] == "near"),
                                   near["length_mm"])
            self.assertEqual([r["id"] for r in rows if r["over"] == "True"], ["NEAR"])


class ViaProximityTests(unittest.TestCase):
    solve = CrosstalkTests.solve
    stack = '(layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal))'
    via = '(via blind (at 5 0) (size 0.8) (drill 0.3) (layers "In1.Cu" "F.Cu") (net "CLK"))'
    trace = segment("SENSE", "0 0", "10 0")
    flags = ["--max-near-mm", "2", "--include-vias"]

    def test_blind_via_only_source(self):
        pcb = board(self.stack, self.trace, self.via, self.via.replace("CLK", "SENSE"),
                    segment("SENSE", "0 0", "10 0", layer="In1.Cu"),
                    segment("SENSE", "0 0", "10 0", layer="In2.Cu"))
        self.solve(pcb, 3, options=self.flags[:-1])
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp)/"plot.svg"
            result = self.solve(pcb, 1, options=self.flags+["--svg", svg])
            self.assertEqual(svg.read_text().count("<title>Via / CLK"), 2)
        self.assertEqual(result["missing_straight_nets"], ["CLK"])
        self.assertFalse(result["incomplete"])
        self.assertEqual(result["exposed_mm"], 0)
        near = result["proximity"]
        self.assertEqual(near["length_mm"], 4)
        self.assertEqual([s["layer"] for s in near["sections"]], ["F.Cu", "In1.Cu"])
        self.assertEqual(near["vias"][0]["exclusive_mm"], 4)
        self.assertEqual([h["id"] for h in near["vias"][0]["hits"]], ["V1.1", "V1.2"])
        self.assertEqual(near["vias"][0]["layers"], ["F.Cu", "In1.Cu"])
        self.assertEqual(near["sections"][0]["victim_mm"], [[4, 0], [6, 0]])

    def test_via_union_and_tangency(self):
        crossing = segment("CLK", "5 -1", "5 1")
        pcb = board(self.stack, self.trace, self.via, self.via, crossing)
        result = self.solve(pcb, options=self.flags)
        self.assertEqual(result["proximity"]["length_mm"], 2)
        tangent = board(self.stack, self.trace, self.via.replace("5 0", "5 1"))
        self.assertEqual(self.solve(tangent, options=self.flags)["proximity"]["length_mm"], 0)
        self.solve(tangent, 3, nets=("CLK", "ABSENT"), options=self.flags)

    def test_invalid_via_inputs(self):
        self.solve(board(self.stack, self.trace, self.via), 2, options=["--include-vias"])
        for invalid in ('(size 0)', '(size 0.8) (padstack (mode custom))'):
            self.solve(board(self.stack, self.trace, self.via.replace("(size 0.8)", invalid)), 2,
                       options=self.flags)
        self.solve(board(self.stack, self.trace, self.via.replace("In1", "In9")), 2, options=self.flags)


class PadProximityTests(unittest.TestCase):
    solve = CrosstalkTests.solve
    stack = ViaProximityTests.stack
    trace = ViaProximityTests.trace
    flags = ["--max-near-mm", "10", "--include-pads"]

    @staticmethod
    def footprint(shape="rect", size="2 1", angle=0, y=0, layers="F.Cu", extra=""):
        return (f'(footprint "Test" (layer "B.Cu") (at 5 {y+1} 90) (property "Reference" "X&1") '
                f'(pad "A" smd {shape} (at 1 0 {angle}) (size {size}) (layers "{layers}") '
                f'{extra} (net "CLK")))')

    def test_rotated_pad_and_back_layer(self):
        pcb = board(self.stack, self.trace, segment("SENSE", "0 0", "10 0", layer="B.Cu"),
                    self.footprint(angle=90, layers="B.Cu"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"pads.svg"
            result = self.solve(pcb, options=self.flags+["--svg", path])
            self.assertIn('rotate(-90 ', path.read_text())
            self.assertIn('Pad / X&amp;1.A / CLK', path.read_text())
        near = result["proximity"]
        self.assertEqual(near["pads"][0]["center_mm"], [5, 0])
        hit, = near["sections"]
        self.assertEqual(hit["layer"], "B.Cu")
        self.assertEqual(hit["victim_mm"], [[3.9, 0], [6.1, 0]])
        self.assertEqual(result["missing_straight_nets"], ["CLK"])
        self.assertFalse(result["incomplete"])

    def test_corner_disks_tangent_and_diagonal(self):
        cases = [
            (self.footprint(y=1.1), 0),
            (self.footprint(y=.8), 2+2*math.sqrt(.6**2-.3**2)),
            (self.footprint("roundrect", y=.8, extra="(roundrect_rratio .25)"),
             1.5+2*math.sqrt(.85**2-.55**2)),
            (self.footprint("circle", "1 1", y=.6), 2*math.sqrt(1.1**2-.6**2)),
            (self.footprint("oval", y=.6), 1+2*math.sqrt(1.1**2-.6**2)),
            (self.footprint(angle=45, size="4 1"), 2.2*math.sqrt(2)),
        ]
        for fp, expected in cases:
            with self.subTest(fp=fp):
                actual = self.solve(board(self.stack, self.trace, fp), options=self.flags)
                self.assertAlmostEqual(actual["proximity"]["length_mm"], expected)

    def test_pad_via_track_union_and_layer_mask(self):
        for mask, count in (("*.Cu", 3), ("F&B.Cu", 2)):
            pcb = board(self.stack, self.trace, self.footprint(layers=mask),
                        segment("SENSE", "0 0", "10 0", layer="In2.Cu"),
                        segment("SENSE", "0 0", "10 0", layer="B.Cu"),
                        ViaProximityTests.via, segment("CLK", "5 -1", "5 1"))
            near = self.solve(pcb, options=self.flags+["--include-vias"])["proximity"]
            self.assertAlmostEqual(near["length_mm"], 3.2*count)

    def test_oblique_victim(self):
        trace = segment("SENSE", "2 -4", "8 4")
        pcb = board(self.stack, trace, self.footprint("oval", "4 1", angle=-53.130102354156))
        hit, = self.solve(pcb, options=self.flags)["proximity"]["sections"]
        self.assertAlmostEqual(hit["length_mm"], 5.2)
        for actual, expected in zip(hit["victim_mm"], [(3.44, -2.08), (6.56, 2.08)]):
            for coordinate, value in zip(actual, expected):
                self.assertAlmostEqual(coordinate, value)

    def test_invalid_pads(self):
        self.solve(board(self.stack, self.trace, self.footprint()), 2, options=["--include-pads"])
        for pad in [self.footprint("custom"), self.footprint("roundrect"),
                    self.footprint(extra="(padstack (mode custom))"), self.footprint(size="-1 2"),
                    self.footprint(layers="In9.Cu")]:
            self.solve(board(self.stack, self.trace, pad), 2, options=self.flags)

    def test_placement_attribution_map(self):
        text = (ROOT/"assets/placement.kicad_pcb").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp)/"map.svg"
            proc = subprocess.run(["uv", "run", ROOT/"scripts/crosstalk.py", ROOT/"assets/placement.kicad_pcb",
                                   "--victim", "TX", "--aggressor", "RX", "--gap-below-mm", "2",
                                   "--max-parallel-mm", "1", "--max-near-mm", ".5", "--include-pads",
                                   "--include-vias", "--svg", svg], cwd=tmp, text=True, capture_output=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(svg.read_text(), (ROOT/"assets/crosstalk-lands.svg").read_text())
            self.assertEqual((ROOT/"assets/placement.kicad_pcb").read_text(), text)
            near = json.loads(proc.stdout)["proximity"]
            self.assertEqual(near["pads"][0]["exclusive_mm"], .4)
            self.assertEqual(near["vias"][0]["hits"], [])

    def test_site_attribution_exports(self):
        import csv
        from xml.etree import ElementTree
        pcb = board(self.stack, self.trace, self.footprint().replace("X&1", "=A1"),
                    ViaProximityTests.via.replace("5 0", "6 0"),
                    segment("CLK", "4 -1", "4 1"))
        with tempfile.TemporaryDirectory() as tmp:
            path, svg = Path(tmp)/"details.csv", Path(tmp)/"layout.svg"
            result = self.solve(pcb, options=self.flags+["--include-vias", "--csv", path, "--svg", svg])
            with path.open() as stream:
                rows = list(csv.DictReader(stream))
            labels = [e.text for e in ElementTree.parse(svg).findall(".//{*}text")]
            self.assertTrue({"D1.1", "V1.1", "Exclusive"} <= set(labels))
        near = result["proximity"]
        # Track [3.3,4.7], pad [3.4,6.6], via [5,7].
        self.assertAlmostEqual(near["length_mm"], 3.7)
        pad, via = near["pads"][0], near["vias"][0]
        self.assertAlmostEqual(pad["exclusive_mm"], .3)
        self.assertAlmostEqual(via["exclusive_mm"], .4)
        self.assertAlmostEqual(pad["length_mm"], 3.2)
        self.assertEqual(via["length_mm"], 2)
        self.assertEqual(rows[1]["site_name"], "'=A1.A")
        self.assertEqual(rows[2]["site_id"], "V1")
        self.assertAlmostEqual(float(rows[2]["exclusive_mm"]), .4)
        self.assertEqual([r["kind"] for r in rows], ["near", "pad_hit", "via_hit", "near_union", "union"])

    def test_shared_and_remote_sites(self):
        via = ViaProximityTests.via
        pcb = board(self.stack, self.trace, segment("SENSE", "3 0", "5 0"),
                    via, via.replace("CLK", "DATA"), self.footprint(y=8))
        near = self.solve(pcb, nets=("CLK", "DATA"), options=self.flags+["--include-vias"])["proximity"]
        self.assertEqual(near["length_mm"], 2)
        self.assertEqual(near["pads"][0]["hits"], [])
        for site in near["vias"]:
            self.assertEqual(len(site["hits"]), 1)
            self.assertEqual(site["length_mm"], 2)
            self.assertEqual(site["exclusive_mm"], 0)
