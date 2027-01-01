import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
SHARED = ["--shared", "antenna", "--shared", "cable", "--shared", "amplifier", "--shared", "pad"]


class ChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"prescan-budget.json").read_text())
        self.before = (ASSETS/"prescan.csv").read_text()
        self.after = (ASSETS/"prescan-revision.csv").read_text()

    def compare(self, args=SHARED, code=1, target=0, same=False):
        a, b, c = [self.tmp/k for k in ("before.csv", "after.csv", "profile.json")]
        a.write_text(self.before)
        b.write_text(self.after)
        c.write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable, ROOT/"scripts/emi_change.py", a, a if same else b, c,
                            "--reserve-db", "3", "--min-reduction-db", str(target), *args],
                           text=True, capture_output=True, cwd=self.tmp)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[:200])
        self.assertNotIn("Traceback", p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_nominal_and_absolute_are_separate(self):
        report = self.compare()
        self.assertEqual(report["failed_hz"], [90e6])
        self.assertEqual(report["uncertain_hz"], [30e6, 75e6])
        self.assertTrue(report["incomplete"])
        row = report["rows"][2]
        self.assertEqual(row["reduction_db"], 7)
        self.assertEqual(row["before_reserve"], "over")
        self.assertEqual(row["after_reserve"], "uncertain")
        self.assertAlmostEqual(row["expanded_db"], math.sqrt(2)*.8)
        self.assertEqual(row["status"], "within")
        self.assertEqual(report["worst"]["hz"], 90e6)
        self.assertEqual(self.compare(target=-5, code=0)["compared"], 7)

    def test_correlation_blocks(self):
        self.cfg = json.loads((ASSETS/"prescan-correlation-table.json").read_text())
        before = self.compare(["--independent"], code=3)
        self.assertAlmostEqual(before["rows"][2]["expanded_db"], math.sqrt(2*(.94-.176))*2)
        self.compare(code=2)
        partial = self.compare(["--shared", "amplifier", "--shared", "cable"], code=3)
        self.assertAlmostEqual(partial["rows"][2]["expanded_db"], math.sqrt(2*(.16+.64+.01-.128))*2)
        self.cfg["uncertainty"].pop("correlation_table")
        for item in self.cfg["uncertainty"]["components"]:
            item["group"] = "common"
        self.compare(code=2)

    def test_frequency_union_and_missing_budget(self):
        self.before = self.before.replace("90,29\n", "")
        self.after = self.after.replace("30,31\n", "")
        self.cfg["uncertainty"]["components"][1]["standard_db"][1][0] = 110e6
        report = self.compare(code=3)
        first, second, third = report["issues"]
        self.assertEqual((first["hz"], first["after"]), (30e6, "absent"))
        self.assertEqual((second["hz"], second["before"]), (90e6, "absent"))
        self.assertIn("missing_budget", third["before"])
        self.assertEqual(report["compared"], 4)

    def test_receiver_dwell(self):
        self.cfg = json.loads((ASSETS/"receiver.json").read_text())
        self.cfg["uncertainty"] = dict(k=2, components=[dict(id="rx", source="reading", standard_db=.4)])
        self.before = (ASSETS/"receiver.csv").read_text()
        self.after = self.before.replace("150000,43,PK,9000,12", "150000,36,PK,9000,13")
        data = self.compare(["--independent"], code=3)
        self.assertEqual(data["issues"][0]["reason"], "settings")
        self.assertEqual(data["frequency_hz"], [166000, 174000])

    def test_invalid_inputs(self):
        for args in ([], ["--shared", "unknown"], SHARED+SHARED, SHARED+["--independent"]):
            self.compare(args, code=2)
        self.compare(code=2, same=True)
        del self.cfg["uncertainty"]
        self.compare(code=2)

    def retest(self, args, target, required, expected):
        verify = ROOT.parent/"ee-sim-verify"
        plan = json.loads((verify/"assets/emi-change-project.json").read_text())
        check = plan["checks"][0]
        check["args"] = ["before.csv", "after.csv", "profile.json", "--min-reduction-db", str(target), *args]
        check["sweep"] = {"required_hz": required}
        (self.tmp/"plan.json").write_text(json.dumps(plan))
        def run(tool, source, dest, code):
            result = subprocess.run([sys.executable, verify/"scripts"/tool, source, "--out", dest],
                                    text=True, capture_output=True, cwd=self.tmp)
            self.assertEqual(result.returncode, code, result.stderr or result.stdout)
            return json.loads(result.stdout)
        run("project.py", "plan.json", "report", 3)
        summary = run("retest.py", "report.json", "requests.csv", expected)
        with (self.tmp/"requests.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        return summary, [(float(r["hz"]), r["stage"], r["reason"], r["file"]) for r in rows]

    def test_one_sided_and_two_sided_retest(self):
        self.before = self.before.replace("90,29\n", "")
        self.after = self.after.replace("30,31\n", "")
        self.compare(target=-5, code=3)
        summary, rows = self.retest(SHARED, -5, [60e6, 65e6], 0)
        self.assertEqual(summary["requests"], 4)
        self.assertEqual(rows, [(30e6, "after", "align", "after.csv"),
                                (65e6, "before", "required", "before.csv"),
                                (65e6, "after", "required", "after.csv"),
                                (90e6, "before", "align", "before.csv")])

    def test_budget_gap_needs_review_only(self):
        self.cfg["uncertainty"]["components"][1]["standard_db"][1][0] = 110e6
        self.compare(target=-5, code=3)
        summary, rows = self.retest(SHARED, -5, [120e6], 3)
        self.assertFalse(rows)
        issue = summary["change_issues"]["EMI-CHANGE"][0]["issues"][0]
        self.assertIn("missing_budget", issue["after"])

    def test_mismatch_and_invalid_receiver(self):
        self.cfg = json.loads((ASSETS/"receiver.json").read_text())
        self.cfg["uncertainty"] = dict(k=2, components=[dict(id="rx", source="reading", standard_db=.4)])
        self.before = (ASSETS/"receiver.csv").read_text()
        self.after = self.before.replace("150000,43,PK,9000,12", "150000,36,PK,9000,13")
        self.compare(["--independent"], code=3)
        summary, rows = self.retest(["--independent"], 0, [150000], 3)
        self.assertEqual(summary["change_issues"]["EMI-CHANGE"][0]["issues"][0]["reason"], "settings")
        self.assertNotIn(150000, {r[0] for r in rows})
        self.assertIn((154000, "after", "receiver_settings", "after.csv"), rows)

    def test_export_order_and_render(self):
        from xml.etree import ElementTree
        args = SHARED + ["--csv", "delta.csv", "--svg", "delta.svg"]
        report = self.compare(args)
        svg = self.tmp/"delta.svg"
        self.assertEqual(svg.read_text(), (ASSETS/"emi-change.svg").read_text())
        self.assertEqual(len(ElementTree.parse(svg).findall(".//{*}circle")), 7)
        with (self.tmp/"delta.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([float(r["hz"]) for r in rows], report["frequency_hz"])
        self.assertEqual(rows[2]["after_reserve"], "uncertain")
        self.assertEqual(rows[2]["status"], "within")
        self.assertEqual(json.loads(rows[2]["shared"]), report["shared"])
        self.assertEqual(float(rows[4]["lower_db"]), report["worst"]["lower_db"])

    def test_export_disjoint_acquisitions(self):
        self.before = self.before.replace("90,29\n", "")
        self.after = "\n".join(self.after.splitlines()[:2]+["90,32"])
        self.compare(SHARED+["--csv", "delta.csv", "--svg", "delta.svg"], code=3)
        self.assertIn("No comparable", (self.tmp/"delta.svg").read_text())
        with (self.tmp/"delta.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 7)
        self.assertTrue(all(r["status"] == "unpaired" and not r["lower_db"] for r in rows))
        self.assertEqual(json.loads(rows[4]["issue"])["before"], "absent")

    def test_export_limit_and_collisions(self):
        self.before = self.after = "\n".join(self.before.splitlines()[:2]+[f"{i},32" for i in range(30, 60)])
        self.compare(SHARED+["--csv", "delta.csv", "--svg", "delta.svg"], code=3)
        self.assertEqual((self.tmp/"delta.svg").read_text().count("<circle "), 25)
        self.assertEqual(len((self.tmp/"delta.csv").read_text().splitlines()), 31)
        for args in (["--csv", "before.csv"], ["--svg", "bad.csv"], ["--csv", "alias.csv"]):
            (self.tmp/"alias.csv").unlink(missing_ok=True)
            (self.tmp/"alias.csv").symlink_to("after.csv")
            self.compare(SHARED+args, code=2)
            self.assertEqual((self.tmp/"before.csv").read_text(), self.before)
            self.assertEqual((self.tmp/"after.csv").read_text(), self.after)

    def cross(self, pairs, code=1):
        (self.tmp/"cross.json").write_text(json.dumps(pairs))
        return self.compare(["--cross-correlations", "cross.json"], code=code)

    def test_partial_reuse(self):
        path = ASSETS/"emi-cross.json"
        report = self.compare(["--cross-correlations", path, "--csv", "result.csv"])
        row = report["rows"][2]
        self.assertAlmostEqual(row["expanded_db"], 2*math.sqrt(2*(.16+.64*.2+.04*.25+.09*.5)))
        self.assertEqual(report["uncertain_hz"], [30e6, 75e6, 120e6])
        with (self.tmp/"result.csv").open() as stream:
            self.assertEqual(json.loads(next(csv.DictReader(stream))["cross_correlations"]),
                             json.loads(path.read_text()))
        full = self.cross([[c["id"], c["id"], 1] for c in self.cfg["uncertainty"]["components"]])
        self.assertEqual([r["expanded_db"] for r in full["rows"]], [0]*7)

    def test_direction_and_gain_sign(self):
        one = self.cross([["receiver", "amplifier", .5]], code=3)
        both = self.cross([["receiver", "amplifier", .5], ["amplifier", "receiver", .5]], code=3)
        self.assertAlmostEqual(one["rows"][2]["expanded_db"], 2*math.sqrt(2*.94+.12))
        self.assertAlmostEqual(both["rows"][2]["expanded_db"], 2*math.sqrt(2*.94+.24))
        anti = self.cross([["antenna", "antenna", -1]], code=3)
        self.assertAlmostEqual(anti["rows"][2]["expanded_db"], 2*math.sqrt(2*.94+2*.64))

    def test_joint_psd(self):
        a = ["receiver", "antenna", .8]
        for invalid in ([], [a, a], [a, ["receiver", "cable", .8]], [["bad", "antenna", 1]],
                        [["receiver", "cable", True]], [["receiver", "receiver", 1.01]], [a[:2]]):
            self.cross(invalid, code=2)
        for c in self.cfg["uncertainty"]["components"][:2]:
            c["group"] = "tracking"
        self.cross([a], code=2)
        self.cross([[i, j, .8] for i in ("antenna", "receiver") for j in ("antenna", "receiver")])

    def test_joint_table_every_knot(self):
        self.cfg = json.loads((ASSETS/"prescan-correlation-table.json").read_text())
        self.cross([["cable", "cable", .5]], code=2)
        report = self.cross([["cable", "cable", .25]], code=3)
        self.assertAlmostEqual(report["rows"][2]["expanded_db"], 2*math.sqrt(2*(.94-.176-.04*.25)))

    def test_frequency_cross_table_and_export(self):
        args = ["--cross-correlations", ASSETS/"emi-cross-table.json", "--csv", "table.csv"]
        report = self.compare(args)
        point = report["rows"][4]
        self.assertEqual(point["cross_table"]["bounds_hz"], [60e6, 120e6])
        self.assertEqual(point["cross_table"]["weight"], .5)
        self.assertEqual(point["cross_table"]["pairs"][0], ["antenna", "antenna", .6])
        self.assertAlmostEqual(point["expanded_db"], 2*math.sqrt(2*(.16+.4+.04*.25+.09*.5)))
        with (self.tmp/"table.csv").open() as stream:
            csvrow = list(csv.DictReader(stream))[4]
        self.assertEqual(json.loads(csvrow["cross_bounds_hz"]), [60e6, 120e6])
        self.assertEqual(json.loads(csvrow["cross_correlations"]), point["cross_table"]["pairs"])
        self.assertEqual(float(csvrow["cross_weight"]), .5)

    def test_cross_coverage_retest(self):
        table = json.loads((ASSETS/"emi-cross-table.json").read_text())
        table["max_gap_hz"] = 30e6
        table["knots"][0]["hz"] = 45e6
        (self.tmp/"cross.json").write_text(json.dumps(table))
        args = ["--cross-correlations", "cross.json"]
        report = self.compare(args, target=-5, code=3)
        self.assertEqual(report["frequency_hz"], [45e6, 60e6, 120e6])
        self.assertEqual(report["issues"][0]["cross_table"]["reason"], "outside_table")
        self.assertEqual(report["issues"][1]["cross_table"], dict(reason="gap", bounds_hz=[60e6, 120e6]))
        summary, requests = self.retest(args, -5, [30e6, 75e6], 3)
        self.assertEqual(requests, [])
        self.assertEqual(summary["change_issues"]["EMI-CHANGE"][0]["issues"], report["issues"])

        self.after = self.after.replace("30,31\n", "")
        self.compare(args, target=-5, code=3)
        summary, requests = self.retest(args, -5, [30e6], 3)
        self.assertEqual(requests, [(30e6, "after", "align", "after.csv")])
        issue = summary["change_issues"]["EMI-CHANGE"][0]["issues"][0]
        self.assertEqual(issue["cross_table"]["reason"], "outside_table")
        self.assertEqual(issue["after"], "absent")

    def test_offset_knot_grids_and_unsampled_invalid_joint(self):
        self.cfg = json.loads((ASSETS/"prescan-correlation-table.json").read_text())
        table = dict(max_gap_hz=90e6, knots=[
            dict(hz=f, pairs=[["cable", "cable", .25]]) for f in (30e6, 48e6, 120e6)])
        report = self.cross(table, code=3)
        self.assertAlmostEqual(report["rows"][2]["expanded_db"], 2*math.sqrt(2*(.94-.176-.04*.25)))
        # At 48 MHz, within-sweep rho is .56. A .7 cross term exceeds 1-.56².
        table["knots"][1]["pairs"][0][2] = .7
        self.cross(table, code=2)
        table["knots"].pop(1)
        within = self.cfg["uncertainty"]["correlation_table"]["knots"]
        within[0]["pairs"][0][2] = .1
        within[1]["hz"] = 72e6
        within[1]["pairs"][0][2] = .95
        self.cross(table, code=2)

    def test_reject_cross_table_malformed(self):
        for bad in ([], None, [["cable", "antenna", .1]], [["antenna", "cable", 1.1]]):
            table = dict(max_gap_hz=90e6, knots=[
                dict(hz=30e6, pairs=[["antenna", "cable", .1]]), dict(hz=120e6, pairs=bad)])
            self.cross(table, code=2)

    def test_separate_calibration_and_budget(self):
        args = ["--after-profile", ASSETS/"prescan-recalibrated.json"]
        report = self.compare(args+["--independent", "--csv", "recal.csv"])
        point = report["rows"][2]
        self.assertEqual((point["before_level"], point["after_level"]), (47, 42))
        self.assertEqual(point["reduction_db"], 5)
        self.assertAlmostEqual(point["expanded_db"], 2*math.sqrt(.94+1.10))
        with (self.tmp/"recal.csv").open() as stream:
            record = list(csv.DictReader(stream))[2]
        self.assertEqual(float(record["after_raw"])+float(record["after_correction_db"]), 42)
        self.assertEqual(report["rows"][0]["reduction_db"], -1)
        self.compare(args+SHARED, code=2)
        file = self.tmp/"cross.json"
        file.write_text(json.dumps([["amplifier", "amp_b", 1]]))
        full = self.compare(args+["--cross-correlations", file])
        self.assertAlmostEqual(full["rows"][2]["expanded_db"], 2*math.sqrt(.94+1.10-2*.3*.5))
        file.write_text(json.dumps([["amp_b", "amplifier", 1]]))
        self.compare(args+["--cross-correlations", file], code=2)

    def test_profile_compatibility_and_output_protection(self):
        file = self.tmp/"new.csv"
        args = ["--after-profile", file, "--independent"]
        for change in (dict(setup="other"), dict(limits=[]), dict(unit="dBuV"),
                       dict(uncertainty=dict(self.cfg["uncertainty"], k=3)),
                       dict(receiver=json.loads((ASSETS/"receiver.json").read_text())["receiver"])):
            file.write_text(json.dumps(dict(self.cfg, **change)))
            self.compare(args, code=2)
        file.write_text(json.dumps(self.cfg))
        self.compare(args+["--csv", file], code=2)
        self.assertEqual(json.loads(file.read_text()), self.cfg)

    def test_asymmetric_joint_grids(self):
        other = json.loads((ASSETS/"prescan-correlation-table.json").read_text())
        file = self.tmp/"other.json"
        file.write_text(json.dumps(other))
        args = ["--after-profile", file, "--cross-correlations", "pairs.json"]
        pairs = self.tmp/"pairs.json"
        pairs.write_text(json.dumps([["cable", "cable", .5]]))
        # With correlation .8 on only the revised side the bound is sqrt(1-.8²) = .6.
        report = self.compare(args, code=3)
        self.assertAlmostEqual(report["rows"][2]["expanded_db"], 2*math.sqrt(.94+.94-.176-.04))
        pairs.write_text(json.dumps([["cable", "cable", .61]]))
        self.compare(args, code=2)
        other["uncertainty"]["correlation_table"]["max_gap_hz"] = 0
        file.write_text(json.dumps(other))
        result = self.compare(["--after-profile", file, "--independent"], code=3)
        self.assertEqual(result["frequency_hz"], [30e6, 75e6, 120e6])
        self.assertIsNone(result["issues"][0]["before"])
        self.assertIn("missing_budget", result["issues"][0]["after"])

    def test_peak_bounds_against_all_pairs(self):
        args = SHARED+["--peak-band", "30e6", "120e6", "15e6", "3", "--svg", "p.svg"]
        result = self.compare(args, target=-5, code=0)
        band = result["peak_bands"][0]
        self.assertEqual(band["after"]["possible_hz"], [60e6, 75e6, 120e6])
        self.assertIn("Hz peak", (self.tmp/"p.svg").read_text())
        def uncertainty(f):
            return 2*math.sqrt(.16+(.6+(f-30e6)/150e6)**2+.04+.01+.09)
        for sign, key in ((-1, "lower_db"), (1, "upper_db")):
            expected = max(min(a["before_level"]-b["after_level"]+sign*(
                a["expanded_db"] if a == b else uncertainty(a["hz"])+uncertainty(b["hz"]))
                for b in result["rows"]) for a in result["rows"])
            self.assertAlmostEqual(band[key], expected)

    def test_moving_and_tied_peaks(self):
        self.after = self.after.replace("75,40", "75,50")
        args = SHARED+["--peak-band", "30e6", "120e6", "15e6", "4"]
        result = self.compare(args, target=-15)
        self.assertFalse(result["failed_hz"])
        band = result["peak_bands"][0]
        self.assertEqual(band["nominal_shift_hz"], 15e6)
        self.assertEqual(band["reduction_db"], -1.5)
        self.assertEqual(band["status"], "over")
        self.after = self.after.replace("75,50", "75,41.5")
        band = self.compare(args, target=-15, code=3)["peak_bands"][0]
        self.assertIsNone(band["nominal_shift_hz"])
        self.assertEqual(band["after"]["hz"], [60e6, 75e6])

    def test_local_peak_retest(self):
        args = SHARED+["--peak-band", "45e6", "75e6", "8e6", "2",
                       "--peak-band", "52.5e6", "60e6", "4e6", "1"]
        report = self.compare(args, target=-5, code=3)
        self.assertIsNone(report["peak_bands"][0]["lower_db"])
        self.assertEqual(report["peak_bands"][1]["missing_edges_hz"], [52.5e6])
        summary, rows = self.retest(args, -5, [30e6], 0)
        self.assertEqual(summary["requests"], 6)
        self.assertEqual([r[0] for r in rows], [52.5e6]*2+[56.25e6]*2+[67.5e6]*2)
        self.assertEqual(rows[0][2], "band_edge")

    def test_peak_gap_and_invalid_band(self):
        self.after = self.after.replace("60,43\n", "")
        args = SHARED+["--peak-band", "30e6", "120e6", "45e6", "2"]
        result = self.compare(args, target=-5, code=3)
        self.assertEqual(result["peak_bands"][0]["blocked_hz"], [60e6])
        self.compare(SHARED+["--peak-band", "1", "1", "1", "0"], code=2)
        self.compare(SHARED+["--peak-band", "1", "2", "0", "0"], code=2)

    def test_peak_and_worst_margin_separate(self):
        self.after = (ASSETS/"prescan-margin.csv").read_text()
        args = SHARED+["--peak-band", "30e6", "120e6", "15e6", "3",
                       "--margin-band", "30e6", "120e6", "15e6", "3",
                       "--csv", "margin.csv", "--svg", "margin.svg"]
        result = self.compare(args, target=-8, code=3)
        band = result["margin_bands"][0]
        self.assertEqual(result["peak_bands"][0]["after"]["hz"], [45e6])
        self.assertEqual(result["peak_bands"][0]["status"], "uncertain")
        self.assertEqual(band["after"]["hz"], [60e6])
        self.assertEqual(band["after"]["reserve_status"], "uncertain")
        self.assertEqual(band["status"], "within")
        self.assertEqual(band["gain_db"], 7)
        self.assertAlmostEqual(band["after"]["lower_db"], 4-2*math.sqrt(.94))
        self.assertIn("Hz margin gain", (self.tmp/"margin.svg").read_text())
        with (self.tmp/"margin.csv").open() as stream:
            row = list(csv.DictReader(stream))[2]
        self.assertEqual(float(row["limit"]), 44)
        self.assertEqual(float(row["before_margin_db"]), -3)
        self.assertEqual(float(row["after_margin_db"]), 4)

    def test_constant_limit_margin_equivalence(self):
        self.cfg["limits"] = [[30e6, 120e6, 55, 55, "linear"]]
        self.after = (ASSETS/"prescan-shift.csv").read_text()
        rule = ["30e6", "120e6", "15e6", "4"]
        result = self.compare(SHARED+["--margin-band", *rule, "--peak-band", *rule], target=-15)
        self.assertEqual(result["violations"], 2)
        margin, peak = result["margin_bands"][0], result["peak_bands"][0]
        self.assertEqual(margin["gain_db"], peak["reduction_db"])
        for key in ("lower_db", "upper_db", "nominal_shift_hz"):
            self.assertAlmostEqual(margin[key], peak[key])
        self.assertEqual(margin["after"]["reserve_status"], "within")

    def test_uncertain_margin_and_local_retest(self):
        args = SHARED+["--margin-band", "30e6", "120e6", "15e6", "7"]
        self.compare(args, target=-5, code=3)
        summary, rows = self.retest(args, -5, [30e6], 3)
        self.assertFalse(rows)
        self.assertEqual(summary["change_issues"]["EMI-CHANGE"][0]["uncertain_margins"][0]["gain_db"], 7)
        args = SHARED+["--margin-band", "45e6", "60e6", "8e6", "2"]
        result = self.compare(args, target=-5, code=3)
        self.assertIsNone(result["margin_bands"][0]["gain_db"])
        summary, rows = self.retest(args, -5, [30e6], 0)
        self.assertEqual([r[0] for r in rows], [52.5e6, 52.5e6])

    def test_required_reserve_is_independent_of_reduction(self):
        self.after = (ASSETS/"prescan-improved.csv").read_text()
        baseline = self.compare(code=0)
        self.assertFalse(baseline["after_reserve_check"]["required"])
        report = self.compare(SHARED+["--require-after-reserve", "--svg", "reserve.svg"])
        self.assertFalse(report["failed_hz"])
        self.assertEqual(report["violations"], 1)
        self.assertFalse(report["incomplete"])
        check = report["after_reserve_check"]
        self.assertEqual(check["failed_hz"], [60e6])
        self.assertEqual(check["worst"]["after_margin_db"], 0)
        self.assertAlmostEqual(check["worst"]["after_remaining_upper_db"], -3+2*math.sqrt(.94))
        self.assertIn("Required after reserve", (self.tmp/"reserve.svg").read_text())
        self.after = self.after.replace("60,47", "60,40")
        passed = self.compare(SHARED+["--require-after-reserve"], code=0)
        self.assertEqual(passed["after_reserve_check"]["status"], "within")

    def test_revised_failure_even_without_baseline(self):
        self.before = self.before.replace("60,50\n", "")
        self.after = self.after.replace("60,43", "60,52").replace("30,31\n", "")
        report = self.compare(SHARED+["--require-after-reserve", "--csv", "reserve.csv"], target=-5)
        self.assertTrue(report["incomplete"])
        check = report["after_reserve_check"]
        self.assertEqual(check["failed_hz"], [60e6])
        self.assertEqual(check["unavailable_hz"], [30e6])
        with (self.tmp/"reserve.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[0]["after_reserve"], "")
        self.assertEqual(rows[2]["status"], "unpaired")
        self.assertEqual(rows[2]["after_reserve"], "over")
        self.assertEqual(float(rows[2]["after_margin_db"]), -5)
        self.assertEqual(rows[2]["reduction_db"], "")

    def test_reserve_only_retest_review(self):
        args = SHARED+["--require-after-reserve", "--reserve-db", "3"]
        report = self.compare(args, target=-5, code=3)
        self.assertEqual(report["after_reserve_check"]["uncertain_hz"], [60e6, 120e6])
        summary, requests = self.retest(args, -5, [60e6], 3)
        self.assertFalse(requests)
        review = summary["change_issues"]["EMI-CHANGE"][0]
        self.assertEqual(review["after_reserve_uncertain_hz"], [60e6, 120e6])
        self.assertFalse(review["uncertain_hz"])

    def test_reserve_failure_survives_missing_cross_calibration(self):
        self.after = (ASSETS/"prescan-improved.csv").read_text()
        table = dict(max_gap_hz=0, knots=[dict(hz=30e6, pairs=[["antenna", "antenna", .9]])])
        (self.tmp/"cross.json").write_text(json.dumps(table))
        report = self.compare(["--cross-correlations", "cross.json", "--require-after-reserve"])
        self.assertEqual(report["compared"], 1)
        self.assertEqual(report["after_reserve_check"]["evaluated"], 7)
        self.assertEqual(report["after_reserve_check"]["failed_hz"], [60e6])
        self.assertTrue(report["incomplete"])

    def background_args(self):
        self.after = (ASSETS/"prescan-improved.csv").read_text()
        for side in ("before", "after"):
            (self.tmp/f"{side}-off.csv").write_text((ASSETS/f"prescan-{side}-off.csv").read_text())
        return SHARED+["--ambient-pair", "before-off.csv", "after-off.csv", "--min-on-off-db", "6"]

    def test_background_changes_and_retest(self):
        args = self.background_args()
        data = self.compare(args+["--csv", "bg.csv", "--svg", "bg.svg",
                                  "--peak-band", "30e6", "120e6", "15e6", "-10"], code=3)
        self.assertEqual(data["background"]["affected_hz"], [60e6, 120e6])
        self.assertEqual(data["peak_bands"][0]["background_review_hz"], [60e6, 120e6])
        self.assertEqual(data["rows"][2]["reduction_db"], 3)
        self.assertTrue(data["rows"][2]["background_review"])
        with (self.tmp/"bg.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(float(rows[2]["after_off_delta_db"]), 2)
        self.assertEqual(rows[-1]["after_off_issue"], "ambient_missing")
        self.assertIn("On/off contrast", (self.tmp/"bg.svg").read_text())
        summary, requests = self.retest(args, 0, [30e6], 0)
        self.assertEqual(summary["requests"], 3)
        self.assertEqual(requests, [(60e6, "after", "ambient_contrast", "after.csv"),
                                    (60e6, "after_off", "ambient_contrast", "after-off.csv"),
                                    (120e6, "after_off", "ambient_missing", "after-off.csv")])

    def test_background_keeps_absolute_failure(self):
        args = self.background_args()
        data = self.compare(args+["--require-after-reserve"])
        self.assertEqual(data["after_reserve_check"]["failed_hz"], [60e6])
        self.assertTrue(data["incomplete"])
        off = self.tmp/"after-off.csv"
        off.write_text(off.read_text().replace("60,45", "60,41")+"120,20\n")
        self.assertEqual(self.compare(args, code=0)["background"]["affected_hz"], [])

    def test_background_receiver_and_aliases(self):
        args = self.background_args()
        for options in (args[:-2], SHARED+args[-2:], args[:-1]+["-1"],
                        args+["--csv", "after-off.csv"]):
            self.compare(options, code=2)
        for name in ("before-off.csv", "after.csv"):
            self.compare(SHARED+["--ambient-pair", "before-off.csv", name, "--min-on-off-db", "6"], code=2)
        self.cfg = json.loads((ASSETS/"receiver.json").read_text())
        self.cfg["uncertainty"] = dict(k=2, components=[dict(id="rx", source="reading", standard_db=.4)])
        self.before = self.after = "Hz,dBuV,Detector,RBW_Hz,Dwell_ms\n150000,43,PK,9000,12\n"
        (self.tmp/"before-off.csv").write_text(self.before.replace(",43,", ",20,"))
        (self.tmp/"after-off.csv").write_text(self.before.replace(",43,", ",20,").replace(",12", ",13"))
        result = self.compare(["--independent"]+args[-5:], code=3, target=-2)
        issue = result["background"]["stages"]["after_off"]["issues"][0]
        self.assertEqual(issue["fields"], ["dwell_ms"])
        self.assertEqual(issue["reason"], "ambient_settings")

    def test_background_gap_planning_keeps_existing_off(self):
        args = self.background_args()
        path = self.tmp/"before-off.csv"
        path.write_text(path.read_text().replace("45,18", "40,19\n45,18"))
        self.compare(args, code=3)
        _, requests = self.retest(args, 0, [40e6], 0)
        self.assertEqual([r[1] for r in requests if r[0] == 40e6], ["before", "after", "after_off"])

    def test_background_drift_without_contrast_warning(self):
        args = self.background_args()
        (self.tmp/"after-off.csv").write_text((ASSETS/"prescan-drift-off.csv").read_text())
        self.compare(args, code=0)
        args += ["--max-off-drift-db", "3"]
        report = self.compare(args+["--csv", "check.csv", "--svg", "check.svg"], code=3)
        bg = report["background"]
        self.assertFalse(bg["contrast_hz"])
        self.assertEqual(bg["affected_hz"], [60e6])
        self.assertEqual(bg["drift"]["worst"]["delta_db"], 6)
        self.assertEqual(bg["drift"]["rows"][1]["delta_db"], -3)
        self.assertTrue(report["rows"][2]["background_review"])
        self.assertIn("Background drift", (self.tmp/"check.svg").read_text())
        with (self.tmp/"check.csv").open() as stream:
            row = list(csv.DictReader(stream))[2]
        self.assertEqual(row["off_drift_issue"], "ambient_drift")
        self.assertEqual(float(row["after_off_level"])-float(row["before_off_level"]), 6)
        summary, requests = self.retest(args, 0, [60e6], 0)
        self.assertEqual(summary["requests"], 4)
        self.assertEqual({r[1] for r in requests}, {"before", "after", "before_off", "after_off"})
        self.assertTrue(all(r[0] == 60e6 and r[2] == "ambient_drift" for r in requests))

    def test_drift_correction_and_direction(self):
        args = self.background_args()
        (self.tmp/"after-off.csv").write_text((ASSETS/"prescan-drift-off.csv").read_text())
        args = ["--independent", "--after-profile", ASSETS/"prescan-recalibrated.json",
                *args[-5:], "--max-off-drift-db", "2"]
        bg = self.compare(args, target=-10, code=3)["background"]
        self.assertEqual(bg["drift"]["rows"][1]["delta_db"], -1)
        self.assertEqual(bg["drift"]["worst"]["delta_db"], 8)
        self.assertEqual(bg["affected_hz"], [60e6])

    def test_drift_missing_and_overlapping_requests(self):
        args = self.background_args()+["--max-off-drift-db", "3"]
        report = self.compare(args, code=3)
        self.assertEqual(report["background"]["drift"]["unavailable"], [dict(hz=120e6, reason="missing_pair")])
        _, requests = self.retest(args, 0, [30e6], 0)
        self.assertEqual(len(requests), 5)
        self.assertEqual([r[1] for r in requests if r[0] == 120e6], ["after_off"])
        self.assertEqual(len({(r[0], r[1]) for r in requests}), 5)
        self.compare(args[:-1]+["-1"], code=2)
        self.compare(SHARED+["--max-off-drift-db", "1"], code=2)

    def test_drift_cross_acquisition_dwell_mismatch(self):
        args = self.background_args()
        self.cfg = json.loads((ASSETS/"receiver.json").read_text())
        self.cfg["uncertainty"] = dict(k=2, components=[dict(id="rx", source="reading", standard_db=.4)])
        self.before = "Hz,dBuV,Detector,RBW_Hz,Dwell_ms\n150000,43,PK,9000,12\n"
        self.after = self.before.replace(",12", ",13")
        (self.tmp/"before-off.csv").write_text(self.before.replace(",43,", ",20,"))
        (self.tmp/"after-off.csv").write_text(self.after.replace(",43,", ",30,"))
        report = self.compare(["--independent", *args[-5:], "--max-off-drift-db", "2"], code=3)
        drift = report["background"]["drift"]
        self.assertFalse(drift["changed_hz"])
        self.assertIsNone(drift["worst"])
        self.assertEqual(drift["unavailable"], [dict(hz=150000, reason="settings")])

    def budget_args(self):
        args = self.background_args()
        (self.tmp/"after-off.csv").write_text((ASSETS/"prescan-drift-off.csv").read_text())
        self.budget = json.loads((ASSETS/"off-budget.json").read_text())
        self.off_path = self.tmp/"budget.json"
        self.off_path.write_text(json.dumps(self.budget))
        return args+["--max-off-drift-db", "3", "--off-budget", "budget.json"]

    def test_off_budget_interpolation_and_review(self):
        args = self.budget_args()
        report = self.compare(args+["--svg", "audit.svg", "--csv", "audit.csv"], code=3)
        drift = report["background"]["drift"]
        self.assertEqual(drift["uncertain_hz"], [45e6])
        self.assertEqual(drift["changed_hz"], [60e6])
        self.assertEqual(drift["worst_bound"]["hz"], 60e6)
        self.assertEqual(drift["rows"][0]["absolute_lower_db"], 0)
        width = 2*math.sqrt((.16+.25)/2)
        self.assertAlmostEqual(drift["rows"][1]["budget"]["expanded_db"], width)
        self.assertAlmostEqual(drift["rows"][1]["absolute_lower_db"], 3-width)
        self.assertAlmostEqual(drift["rows"][1]["absolute_upper_db"], 3+width)
        with (self.tmp/"audit.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(rows[1]["off_drift_issue"], "uncertain")
        self.assertAlmostEqual(float(rows[1]["off_drift_expanded_db"]), width)
        self.assertIn("1 uncertain", (self.tmp/"audit.svg").read_text())
        summary, requests = self.retest(args, 0, [30e6], 3)
        self.assertEqual(len(requests), 4)
        self.assertEqual({r[0] for r in requests}, {60e6})
        self.assertEqual(summary["change_issues"]["EMI-CHANGE"][0]["issues"],
                         [dict(hz=45e6, reason="uncertain_drift")])

    def test_off_budget_gaps_preserve_nominal(self):
        args = self.budget_args()
        self.budget["knots"][0]["hz"] = 40e6
        self.budget["max_gap_hz"] = 0
        self.off_path.write_text(json.dumps(self.budget))
        drift = self.compare(args, code=3)["background"]["drift"]
        self.assertEqual(drift["missing_budget"][0]["reason"], "outside_table")
        self.assertEqual(drift["missing_budget"][1]["reason"], "gap")
        self.assertEqual(drift["rows"][1]["delta_db"], -3)
        self.assertEqual(drift["rows"][1]["status"], "missing_budget")
        summary, requests = self.retest(args, 0, [30e6], 3)
        self.assertEqual(len(requests), 4)
        self.assertEqual(len(summary["change_issues"]["EMI-CHANGE"][0]["issues"]), 5)

    def test_off_budget_full_correlation_and_boundaries(self):
        args = self.budget_args()
        for knot in self.budget["knots"]:
            knot.update(before_db=.5, after_db=.5, rho=1)
        self.budget["knots"][-1].update(before_db=2, after_db=2, rho=-1)
        self.off_path.write_text(json.dumps(self.budget))
        drift = self.compare(args, code=3)["background"]["drift"]
        self.assertEqual(drift["rows"][1]["status"], "within")
        self.assertEqual(drift["rows"][1]["budget"]["expanded_db"], 0)
        self.assertEqual(drift["worst"]["hz"], 60e6)
        self.assertEqual(drift["worst_bound"]["hz"], 120e6)
        self.assertEqual(drift["worst_bound"]["absolute_upper_db"], 8)

    def test_invalid_off_budget(self):
        args = self.budget_args()
        self.compare(args[:-4]+args[-2:], code=2)
        for bad in (dict(rho=-1.1), dict(before_db=-1), dict(hz=60e6), dict(after_db=True), dict(extra=1)):
            table = json.loads(json.dumps(self.budget))
            table["knots"][0].update(bad)
            self.off_path.write_text(json.dumps(table))
            self.compare(args, code=2)
        self.off_path.write_text(json.dumps(self.budget))
        alias = self.tmp/"alias.csv"
        alias.symlink_to(self.off_path)
        self.compare(args+["--csv", alias], code=2)

    def contrast_args(self):
        args = self.background_args()
        (self.tmp/"after-off.csv").write_text((ASSETS/"prescan-drift-off.csv").read_text())
        self.contrast = json.loads((ASSETS/"contrast-budget.json").read_text())
        self.contrast_path = self.tmp/"contrast.json"
        self.contrast_path.write_text(json.dumps(self.contrast))
        return args+["--contrast-budgets", str(ASSETS/"contrast-budget.json"), str(self.contrast_path)]

    def test_contrast_interval_crossing_and_bound(self):
        args = self.contrast_args()
        result = self.compare(args+["--csv", "interval.csv", "--svg", "interval.svg"], code=3)
        bg = result["background"]
        self.assertEqual(bg["affected_hz"], [90e6])
        stage = bg["stages"]["after_off"]
        self.assertEqual(stage["worst_bound"]["lower_db"], 5)
        self.assertEqual(stage["worst_bound"]["upper_db"], 7)
        self.assertEqual(stage["rows"][5]["status"], "within")
        with (self.tmp/"interval.csv").open() as stream:
            row = list(csv.DictReader(stream))[4]
        self.assertEqual(row["after_off_issue"], "uncertain_contrast")
        self.assertEqual(float(row["after_off_expanded_db"]), 1)
        self.assertIn("On/off contrast interval", (self.tmp/"interval.svg").read_text())
        summary, requests = self.retest(args, 0, [90e6], 3)
        self.assertFalse(requests)
        review = summary["change_issues"]["EMI-CHANGE"][0]["issues"][0]
        self.assertEqual((review["stage"], review["hz"]), ("after_off", 90e6))
        for knot in self.contrast["knots"]:
            knot["rho"] = 1
        self.contrast_path.write_text(json.dumps(self.contrast))
        result = self.compare(args, code=0)
        self.assertEqual(result["background"]["stages"]["before_off"]["worst_bound"]["lower_db"], 10)

    def test_contrast_gap_and_drift_are_independent(self):
        args = self.contrast_args()+["--max-off-drift-db", "3"]
        self.contrast["max_gap_hz"] = 0
        self.contrast_path.write_text(json.dumps(self.contrast))
        result = self.compare(args, code=3)
        stage = result["background"]["stages"]["after_off"]
        self.assertEqual(stage["issues"][0]["reason"], "missing_contrast_budget")
        self.assertEqual(stage["rows"][2]["on_minus_off_db"], 21)
        self.assertEqual(result["background"]["drift"]["changed_hz"], [60e6])
        summary, requests = self.retest(args, 0, [90e6], 3)
        self.assertEqual(len(summary["change_issues"]["EMI-CHANGE"][0]["issues"]), 5)
        self.assertEqual(len(requests), 4)
        self.assertEqual({r[0] for r in requests}, {60e6})

    def test_contrast_definite_miss_and_invalid_inputs(self):
        args = self.contrast_args()
        off = self.tmp/"after-off.csv"
        off.write_text(off.read_text().replace("90,18", "90,20"))
        self.compare(args, code=3)
        _, requests = self.retest(args, 0, [90e6], 0)
        self.assertEqual([r[1] for r in requests], ["after", "after_off"])
        self.compare(SHARED+args[-3:], code=2)
        self.compare(args[:-1]+[ASSETS/"off-budget.json"], code=2)
        alias = self.tmp/"alias.csv"
        alias.symlink_to(self.contrast_path)
        self.compare(args+["--csv", alias], code=2)
