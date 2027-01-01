import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.harmonics import screen
from scripts.harmonic_readback import read_sweeps, review

ROOT = Path(__file__).resolve().parent
OBS = ROOT/"assets/harmonics-retest.csv"
SWEEP = ROOT/"assets/harmonics-sweep.csv"


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"draft.csv"
        self.report = screen(OBS, 10, mix_order=3, padding=1000)
        self.sweep = read_sweeps(SWEEP, self.report["states"])

    def check(self):
        result = review(self.report, self.sweep, 250, 35, 500)
        return {p["track"]: p for p in result["proposals"]}

    def test_roundtrip(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, SWEEP,
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(json.loads(proc.stdout)["windows"]), 4)
        keys = ["Sum", "Beat", "IM3"]
        fitted = screen(self.path, 10, mix_order=3, joint_mix=keys, padding=1000)
        self.assertEqual(fitted["joint"]["status"], "unique")
        self.assertEqual(fitted["retest"]["windows"], [])
        reference = screen(ROOT/"assets/harmonics-mix.csv", 10, mix_order=3)
        self.assertEqual(fitted["tracks"], reference["tracks"])
        saved = self.path.read_bytes()
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual(saved, self.path.read_bytes())

    def test_missing_alternate_span_blocks_proposal(self):
        f, y = self.sweep["C"]
        self.sweep["C"] = (f[13:], y[13:])
        p = self.check()["IM3"]
        self.assertEqual(p["status"], "review")
        self.assertIn("missing_span", p["issues"])
        self.assertEqual(len(p["matches"]), 1)

    def test_gap(self):
        f, y = self.sweep["C"]
        idx = f.index(29750)
        f.pop(idx)
        y.pop(idx)
        self.assertIn("coarse_step", self.check()["IM3"]["issues"])

    def test_multiple_and_flat(self):
        f, y = self.sweep["C"]
        y[f.index(20000)] = 35
        self.assertIn("multiple_peaks", self.check()["IM3"]["issues"])
        y[f.index(20250)] = 35
        self.assertIn("flat_peak", self.check()["IM3"]["issues"])

    def test_shared_peak_and_unresolved(self):
        targets = self.report["retest"]["windows"][1]["targets"]
        targets.append(dict(targets[0], track="other"))
        self.report["retest"]["unresolved"].append(dict(track="unknown", state="C"))
        p = self.check()
        self.assertEqual(p["other"]["issues"], ["shared_peak"])
        self.assertEqual(p["IM3"]["issues"], ["shared_peak"])
        self.assertEqual(p["unknown"]["issues"], ["no_candidate"])

    def test_edges_and_missing(self):
        f, y = self.sweep["C"]
        y[f.index(18500)] = 36
        self.assertIn("unbracketed", self.check()["IM3"]["issues"])
        y[f.index(18500)] = 20
        for i in range(len(y)):
            y[i] = 20
        self.assertEqual(self.check()["IM3"]["issues"], ["no_peak"])

    def test_invalid_sweeps(self):
        for rows in ("", "D,1,2", "C,2,3\nC,2,4", "C,2,3\nC,1,4", "C,-1,4", "C,1,inf"):
            self.path.write_text("state,hz,level_dbuv\n"+rows)
            with self.assertRaises(ValueError):
                read_sweeps(self.path, ["C"])

    def test_background_draft(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, SWEEP,
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--background", ROOT/"assets/harmonics-off.csv", "--background-radius-hz", "500",
               "--min-contrast-db", "6", "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        bg = result["windows"][1]["peaks"][0]["background"]
        self.assertEqual((bg["worst_hz"], bg["contrast_db"], bg["margin_db"]), (30250, 3, -3))
        self.assertEqual(result["proposals"][1]["issues"], ["background_overlap"])
        rows = screen(self.path, 10, mix_order=3)["tracks"]
        self.assertEqual({r["id"]: r["missing_states"] for r in rows},
                         {"Beat": [], "IM3": ["C"], "Sum": []})
        cmd[cmd.index("--background")+1] = SWEEP
        proc = subprocess.run(cmd[:-2], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("distinct off-state", proc.stderr)

    def test_background_missing_and_gap(self):
        off = read_sweeps(ROOT/"assets/harmonics-off.csv", self.report["states"])
        f, y = off["C"]
        idx = f.index(30250)
        f.pop(idx)
        y.pop(idx)
        for bg, issue in [(off, "background_gap"), ({}, "background_missing")]:
            result = review(self.report, self.sweep, 250, 35, 500, bg, 500, 6)
            self.assertIn(issue, result["proposals"][1]["issues"])

    def test_background_brackets_and_exact_bin(self):
        from scripts.harmonic_readback import check_background
        sweep = ([1, 3, 5, 7], [20, 45, 30, 10])
        check = check_background(sweep, 5, 51, 2, 1, 6)
        self.assertEqual(check["sampled_hz"], [3, 7])
        self.assertEqual(check["margin_db"], 0)
        self.assertIsNone(check["issue"])
        self.assertEqual(check_background(sweep, 5, 51, 2, 0, 6)["contrast_db"], 21)
        self.assertEqual(check_background(sweep, 4, 51, 2, 0, 6)["issue"], "background_no_sample")
        self.assertEqual(check_background(sweep, 3, 44, 2, 0, 6)["contrast_db"], -1)

    def test_background_arguments(self):
        for args in ((None, 1, 2), ({}, None, 2), ({}, 1, None), ({}, -1, 2), ({}, 1, 0)):
            with self.assertRaises(ValueError):
                review(self.report, self.sweep, 250, 35, 500, *args)

    def test_paired_background_cli(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, SWEEP,
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--background", ROOT/"assets/harmonics-before.csv", "--background-radius-hz", "500",
               "--min-contrast-db", "6", "--background-after", ROOT/"assets/harmonics-after.csv",
               "--max-background-drift-db", "3", "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        pair = result["windows"][2]["peaks"][0]["background_pair"]
        self.assertEqual(pair["peak_change_db"], 0)
        self.assertEqual(pair["drift"]["change_db"], 12)
        self.assertEqual(pair["drift"]["margin_db"], -9)
        self.assertEqual(pair["issues"], ["background_drift"])
        self.assertEqual(result["proposals"][1]["issues"], ["background_drift", "background_overlap"])
        rows = screen(self.path, 10, mix_order=3)["tracks"]
        self.assertEqual({r["id"]: r["missing_states"] for r in rows},
                         {"Beat": ["C"], "IM3": ["C"], "Sum": []})
        for reused in (SWEEP, ROOT/"assets/harmonics-before.csv"):
            cmd[cmd.index("--background-after")+1] = reused
            proc = subprocess.run(cmd[:-2], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("distinct before", proc.stderr)

    def test_background_drift_boundary(self):
        from scripts.harmonic_readback import paired_background
        before = ([1, 2, 3], [21, 25, 20])
        after = ([1, 2, 3], [21, 22, 20])
        result = paired_background(before, after, 2, 31, 1, 1, 6, 3)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["drift"]["change_db"], -3)
        self.assertEqual(result["drift"]["margin_db"], 0)
        failed = paired_background(after, before, 2, 30, 1, 1, 6, 2)
        self.assertEqual(failed["issues"], ["background_drift", "background_overlap"])
        self.assertEqual(failed["after"]["issue"], "background_overlap")

    def test_background_drift_coverage(self):
        from scripts.harmonic_readback import paired_background
        before = ([1, 2, 3], [21, 25, 20])
        for after, issue in [(([], []), "background_missing"),
                             (([1, 3], [21, 20]), "background_gap"),
                             (([1, 1.5, 2, 3], [21, 22, 25, 20]), "background_grid_mismatch")]:
            result = paired_background(before, after, 2, 31, 1, 1, 6, 3)
            self.assertEqual(result["issues"], [issue])
            self.assertNotIn("drift", result)

    def test_paired_arguments(self):
        for before, after, limit in [({}, {}, None), ({}, None, 3), (None, {}, 3), ({}, {}, -1)]:
            with self.assertRaises(ValueError):
                review(self.report, self.sweep, 250, 35, 500, before, 500, 6, after, limit)

    def test_level_bounds_draft(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, SWEEP,
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--background", ROOT/"assets/harmonics-before.csv", "--background-radius-hz", "500",
               "--min-contrast-db", "15", "--background-after", ROOT/"assets/harmonics-after.csv",
               "--max-background-drift-db", "13"]
        nominal = json.loads(subprocess.run(cmd, text=True, capture_output=True).stdout)
        self.assertEqual(nominal["proposals"][0]["status"], "proposed")
        proc = subprocess.run(cmd+["--level-bounds-db", "1", "1", "0.5", "--draft", self.path],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["background"]["level_bounds_db"], {"on": 1, "before": 1, "after": .5})
        pair = report["windows"][2]["peaks"][0]["background_pair"]
        self.assertEqual(pair["before"]["contrast_range_db"], [14, 18])
        self.assertEqual(pair["after"]["contrast_range_db"], [14.5, 17.5])
        self.assertEqual(pair["drift"]["max_abs_range_db"], [10.5, 13.5])
        self.assertEqual(pair["drift"]["minimum_margin_db"], -.5)
        self.assertEqual(report["proposals"][0]["issues"],
                         ["background_contrast_uncertain", "background_drift_uncertain"])
        self.assertEqual(report["proposals"][1]["issues"], ["background_drift", "background_overlap"])
        self.assertEqual([t["id"] for t in screen(self.path, 10)["tracks"] if not t["missing_states"]], ["Sum"])

    def test_contrast_exact_boundary(self):
        from scripts.harmonic_readback import check_background
        for level, issue in [(17, None), (15, "background_contrast_uncertain"), (14, "background_overlap")]:
            check = check_background(([1], [10]), 1, level, 1, 0, 6, 1)
            self.assertEqual(check["issue"], issue)
            self.assertEqual(check["minimum_margin_db"], level-17)

    def test_paired_bounds_at_zero_and_boundary(self):
        from scripts.harmonic_readback import paired_background
        for change, expected, issues in [(0, [0, 2], []), (-1, [0, 3], []),
                                         (5, [3, 7], ["background_drift_uncertain"]),
                                         (-6, [4, 8], ["background_drift"])]:
            result = paired_background(([1], [10]), ([1], [10+change]), 1, 50, 1, 0, 6, 3, [5, 1, 1])
            self.assertEqual(result["drift"]["max_abs_range_db"], expected)
            self.assertEqual(result["issues"], issues)

    def test_level_bound_validation(self):
        off = read_sweeps(ROOT/"assets/harmonics-off.csv", self.report["states"])
        for values in ([1], [-1, 2], [1, 2, 3]):
            with self.assertRaises(ValueError):
                review(self.report, self.sweep, 250, 35, 500, off, 500, 6, bounds=values)
        with self.assertRaises(ValueError):
            review(self.report, self.sweep, 250, 35, 500, bounds=[1, 1])
        result = review(self.report, self.sweep, 250, 35, 500, off, 500, 6, bounds=[1, 2])
        self.assertEqual(result["proposals"][1]["issues"], ["background_contrast_uncertain"])

    def test_marginal_peaks_draft(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, ROOT/"assets/harmonics-marginal.csv",
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500"]
        nominal = subprocess.run(cmd, text=True, capture_output=True)
        self.assertEqual(nominal.returncode, 0, nominal.stderr)
        proc = subprocess.run(cmd+["--level-bounds-db", "1", "--draft", self.path],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["on_level_bound_db"], 1)
        self.assertEqual(result["windows"][0]["possible_peaks"][0]["range_dbuv"], [33, 35])
        self.assertFalse(result["windows"][0]["possible_peaks"][0]["nominal_peak"])
        self.assertEqual(result["windows"][2]["possible_peaks"][0]["minimum_gap_db"], 0)
        self.assertEqual({p["track"]: p["issues"] for p in result["proposals"]},
                         {"Beat": ["peak_position_uncertain"], "IM3": ["peak_threshold_uncertain"], "Sum": []})
        self.assertEqual([t["id"] for t in screen(self.path, 10)["tracks"] if not t["missing_states"]], ["Sum"])

    def test_possible_peaks_against_all_error_corners(self):
        from itertools import product
        from scripts.harmonic_readback import peak_bounds
        for levels in product(range(31, 39), repeat=3):
            for bound in (0, 1, 2):
                hits = []
                for a, b, c in product((-bound, bound), repeat=3):
                    hits.append(levels[1]+b >= 35 and levels[1]+b > max(levels[0]+a, levels[2]+c))
                possible = peak_bounds(([1, 2, 3], levels), (2, 2), 1, 35, bound)
                self.assertEqual(2 in possible, any(hits))
                if possible:
                    self.assertEqual(not possible[2]["issues"], all(hits))

    def test_unrelated_weak_peak_in_padding(self):
        freq, y = self.sweep["C"]
        y[freq.index(31250)] = 34
        result = review(self.report, self.sweep, 250, 35, 500, bounds=[1])
        self.assertEqual(result["proposals"][1]["status"], "proposed")
        self.assertEqual(len(result["windows"][1]["possible_peaks"]), 2)

    def test_weak_boundary_without_neighbor(self):
        from scripts.harmonic_readback import peak_bounds
        sweep = ([0, 1, 4], [20, 34, 50])
        result = peak_bounds(sweep, (1, 1), 1, 35, 1)
        self.assertIn("unbracketed", result[1]["issues"])

    def test_gain_split_preserves_threshold_but_changes_position(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, ROOT/"assets/harmonics-marginal.csv",
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--level-bounds-db", "0.25", "--sweep-gain-db", "0.5", "--shared-gain-db", "0.25"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["on_level_bound_db"], 1)
        self.assertEqual(result["gain_budget"]["sweep_db"], {"on": .5})
        self.assertEqual(result["windows"][2]["possible_peaks"][0]["minimum_gap_db"], 1.5)
        self.assertEqual([p["issues"] for p in result["proposals"]], [[], ["peak_threshold_uncertain"], []])

    def test_shared_gain_cancels_between_sweeps(self):
        before = read_sweeps(ROOT/"assets/harmonics-before.csv", self.report["states"])
        after = read_sweeps(ROOT/"assets/harmonics-after.csv", self.report["states"])
        result = review(self.report, self.sweep, 250, 35, 500, before, 500, 15, after, 13,
                        bounds=[0, 0, 0], gains=[.25, .5, .25], shared=4)
        pair = result["windows"][2]["peaks"][0]["background_pair"]
        self.assertEqual(pair["before"]["contrast_range_db"], [15.25, 16.75])
        self.assertEqual(pair["after"]["contrast_range_db"], [15.5, 16.5])
        self.assertEqual(pair["drift"]["max_abs_range_db"], [12, 12.75])
        self.assertEqual(pair["issues"], [])
        self.assertEqual(result["background"]["minimum_contrast_db"], 15)

    def test_drift_common_gain_extremes(self):
        from scripts.harmonic_readback import drift_range
        self.assertEqual(drift_range([0, 0], [-5, 8], 1, 3), (5.5, 12))
        self.assertEqual(drift_range([0, 0], [3, 8], 1, 2), (5, 11))
        self.assertEqual(drift_range([10], [9], 1, 3), (0, 5))

    def test_gain_validation(self):
        for settings in (dict(gains=[1]), dict(shared=1), dict(shared=-1, bounds=[1]),
                         dict(gains=[-1], bounds=[1]), dict(gains=[1, 2], bounds=[1])):
            with self.assertRaises(ValueError):
                review(self.report, self.sweep, 250, 35, 500, **settings)

    def test_frequency_correction_cli(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", OBS, ROOT/"assets/harmonics-marginal.csv",
               "--max-order", "10", "--mix-order", "3", "--retest-padding-hz", "1000",
               "--max-step-hz", "250", "--threshold-dbuv", "35", "--error-hz", "500",
               "--background", ROOT/"assets/harmonics-before.csv", "--background-radius-hz", "500",
               "--min-contrast-db", "6", "--background-after", ROOT/"assets/harmonics-after.csv",
               "--max-background-drift-db", "15", "--corrections", ROOT/"assets/harmonics-corrections.csv",
               "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertIn("multiple_peaks", result["proposals"][1]["issues"])
        peak = result["windows"][2]["peaks"][0]
        self.assertEqual((peak["hz"], peak["raw_dbuv"], peak["correction_db"], peak["level_dbuv"]),
                         (490250, 46, 3, 49))
        pair = peak["background_pair"]
        self.assertEqual(pair["before"]["contrast_db"], 18)
        self.assertEqual(pair["after"]["contrast_db"], 16)
        self.assertEqual(pair["before"]["worst_sample"]["correction_db"], -1)
        self.assertEqual(pair["drift"]["change_db"], 14)
        self.assertEqual(pair["drift"]["after_sample"]["raw_dbuv"], 32)
        self.assertIn("peak,Beat,C,490250,500", self.path.read_text())
        self.assertNotIn("peak,IM3,C", self.path.read_text())

    def test_exact_correction_and_unchanged_input(self):
        from scripts.harmonic_readback import calibrate
        from fractions import Fraction as F
        self.path.write_text("trace,hz,correction_db\non,0.1,-0.1\non,0.4,0.1\n")
        freq = [F("0.1"), F("0.2"), F("0.4")]
        sweep = {"on": {"A": (freq, [1, 1, 1])}}
        edited, _ = calibrate(self.path, sweep)
        self.assertEqual(edited["on"]["A"][1], [F("0.9"), F(29, 30), F("1.1")])
        self.assertEqual(sweep["on"]["A"][1], [1, 1, 1])

    def test_invalid_correction_coverage(self):
        from scripts.harmonic_readback import calibrate
        for rows in ("on,19000,0\non,2000000,0", "on,0,0\non,500000,0",
                     "on,0,0\non,0,1", "on,1,2\non,0,1", "on,0,NaN",
                     "before,0,0", "on,0,0\non,2000000,0\nafter,0,0"):
            self.path.write_text("trace,hz,correction_db\n"+rows)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                calibrate(self.path, {"on": self.sweep})

    def test_correction_single_background_and_bounds(self):
        from scripts.harmonic_readback import calibrate, annotate
        self.path.write_text("trace,hz,correction_db\non,0,2\non,2000000,2\nbefore,0,-2\nbefore,2000000,-2\n")
        off = read_sweeps(ROOT/"assets/harmonics-off.csv", self.report["states"])
        sweeps, evidence = calibrate(self.path, {"on": self.sweep, "before": off})
        result = review(self.report, sweeps["on"], 250, 35, 500, sweeps["before"], 500, 6, bounds=[1, 1])
        annotate(result, evidence)
        w = result["windows"][1]
        self.assertEqual(w["possible_peaks"][0]["range_dbuv"], [49, 51])
        bg = w["peaks"][0]["background"]
        self.assertEqual(bg["worst_sample"]["raw_dbuv"], 45)
        self.assertEqual(bg["contrast_range_db"], [5, 9])

    def test_state_corrections_draft(self):
        cmd = [sys.executable, ROOT/"scripts/harmonic_readback.py", ROOT/"assets/harmonics-states.csv",
               ROOT/"assets/harmonics-states-sweep.csv", "--max-order", "4", "--retest-padding-hz", "300",
               "--max-step-hz", "200", "--threshold-dbuv", "35", "--error-hz", "100",
               "--corrections", ROOT/"assets/harmonics-states-cal.csv", "--draft", self.path]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        report = json.loads(proc.stdout)
        a, b = report["windows"]
        self.assertEqual(a["peaks"][0]["correction_state"], "C")
        self.assertEqual(a["peaks"][0]["correction_nodes_hz"], [1019600, 1020400])
        self.assertEqual(a["highest_sample"]["threshold_margin_db"], 1)
        self.assertEqual(b["peaks"], [])
        self.assertEqual(b["highest_sample"]["correction_state"], "D")
        self.assertEqual(b["highest_sample"]["level_dbuv"], 32)
        self.assertEqual(b["highest_sample"]["threshold_margin_db"], -3)
        self.assertEqual(screen(self.path, 4)["tracks"][0]["missing_states"], ["D"])

    def test_per_state_corrections_all_roles(self):
        from scripts.harmonic_readback import calibrate
        roles = ("on", "before", "after")
        traces = {r: {s: ([10, 15, 20], [40, 40, 40]) for s in "CD"} for r in roles}
        rows = [f"{r},{s},{f},{i*10+j+f}" for f in (10, 20)
                for i, r in enumerate(roles) for j, s in enumerate("CD")]
        self.path.write_text("trace,state,hz,correction_db\n"+"\n".join(rows))
        adjusted, evidence = calibrate(self.path, traces)
        for i, r in enumerate(roles):
            for j, s in enumerate("CD"):
                self.assertEqual(adjusted[r][s][1][1], 55+i*10+j)
                self.assertEqual(evidence[r][s][10]["correction_nodes_hz"], [10, 10])
                self.assertEqual(evidence[r][s][15]["correction_trace"], r)

    def test_state_correction_rejects_gaps_and_unknown_states(self):
        from scripts.harmonic_readback import calibrate
        traces = {"on": {s: ([10, 15, 20], [40, 40, 40]) for s in "CD"}}
        for extra in ("", "on,,10,0", "on,X,10,0", "on,D,20,1", "on,D,10,1\non,D,10,2",
                      "on,10,0", "on,D,10,1\non,D,20,1\nbefore,D,10,1"):
            self.path.write_text("trace,state,hz,correction_db\non,C,10,1\non,C,20,2\n"+extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                calibrate(self.path, traces)

    def test_shared_curve_still_applies_to_all_states(self):
        from scripts.harmonic_readback import calibrate
        traces = {"on": {s: ([10, 15, 20], [40, 40, 40]) for s in "CD"}}
        self.path.write_text("trace,hz,correction_db\non,10,1\non,20,3\n")
        adjusted, evidence = calibrate(self.path, traces)
        for s in "CD":
            self.assertEqual(adjusted["on"][s][1], [41, 42, 43])
            self.assertIsNone(evidence["on"][s][15]["correction_state"])
