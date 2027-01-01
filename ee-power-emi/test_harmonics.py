import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.harmonics import joint_fit, read, screen

ROOT = Path(__file__).resolve().parent
HEADER = "kind,id,state,hz,error_hz\n"
CLOCKS = "source,f,A,100,1\nsource,f,B,110,1\n"


class HarmonicsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"observations.csv"

    def analyze(self, rows, limit=10):
        self.path.write_text(HEADER+rows)
        return screen(self.path, limit)["tracks"][0]

    def test_example(self):
        tracks = screen(ROOT/"assets/harmonics.csv", 20)["tracks"]
        self.assertEqual([t["status"] for t in tracks],
                         ["harmonic_candidate", "harmonic_candidate", "fixed_possible",
                          "ambiguous", "unexplained"])
        self.assertEqual([(t["candidates"][0]["source"], t["candidates"][0]["order"])
                          for t in tracks[:2]], [("buck", 6), ("clock", 3)])
        self.assertEqual(tracks[2]["fixed_hz"], [7248800, 7251000])
        self.assertEqual(tracks[0]["candidates"][0]["evidence"]["B"]["residual_hz"], -200)

    def test_exact_decimal_boundary(self):
        clocks = "source,f,A,0.1,0\nsource,f,B,0.2,0\n"
        track = self.analyze(clocks+"peak,x,A,0.3,0\npeak,x,B,0.6,0\n")
        self.assertEqual(track["candidates"][0]["order"], 3)

    def test_clock_error_scales_with_order(self):
        track = self.analyze(CLOCKS+"peak,x,A,304,1\npeak,x,B,326,1\n")
        evidence = track["candidates"][0]["evidence"]
        self.assertEqual(evidence["A"]["overlap_hz"], [303, 303])
        self.assertEqual(evidence["B"]["required_source_hz"], [109, 109])

    def test_order_cannot_change_between_states(self):
        track = self.analyze(CLOCKS+"peak,x,A,300,0\npeak,x,B,440,0\n")
        self.assertEqual(track["status"], "unexplained")
        self.assertEqual(track["excluded_order_bounds"]["f"], dict(min_order=4, max_order=3))

    def test_multiple_sources_and_orders(self):
        track = self.analyze(CLOCKS+CLOCKS.replace(",f,", ",g,")+"peak,x,A,350,52\npeak,x,B,385,60\n")
        self.assertEqual(track["status"], "ambiguous")
        self.assertEqual([m["order"] for m in track["candidates"]], [3, 4, 3, 4])

    def test_search_limit(self):
        track = self.analyze(CLOCKS+"peak,x,A,300,0\npeak,x,B,330,0\n", 2)
        self.assertEqual(track["status"], "unexplained")

    def test_missing_peak_is_not_a_match(self):
        self.path.write_text(HEADER+CLOCKS+"peak,x,A,300,0\n")
        proc = subprocess.run([sys.executable, ROOT/"scripts/harmonics.py", self.path, "--max-order", "8"],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        track = json.loads(proc.stdout)["tracks"][0]
        self.assertEqual(track["status"], "incomplete")
        self.assertEqual(track["missing_states"], ["B"])

    def test_invalid_input(self):
        peak = "peak,x,A,300,0\n"
        for rows in (CLOCKS, CLOCKS+peak*2, CLOCKS+peak+"source,g,A,10,1\n",
                     CLOCKS+peak.replace(",A,", ",C,"), CLOCKS+peak.replace("300", "NaN"),
                     CLOCKS+peak.replace("300", "0"), CLOCKS+peak.replace("300,0", "10,10"),
                     CLOCKS+peak.replace("300,0", "10,-2"), CLOCKS+peak.replace("peak", "typo")):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.analyze(rows)

    def test_joint_fit_and_conflict(self):
        path = ROOT/"assets/harmonics-joint.csv"
        fit = screen(path, 10, ["P2", "P3"])["joint"]
        self.assertEqual(fit["status"], "unique")
        self.assertEqual(fit["examples"][0]["shared_hz"]["buck"],
                         {"A": [499700, 499800], "B": [520100, 520300]})
        proc = subprocess.run([sys.executable, ROOT/"scripts/harmonics.py", path, "--max-order", "10",
                               "--joint", "P2", "P3", "P5"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        report = json.loads(proc.stdout)
        self.assertTrue(all(t["status"] == "harmonic_candidate" for t in report["tracks"]))
        self.assertEqual(report["joint"]["status"], "inconsistent")
        conflict = report["joint"]["conflicts"][0]
        self.assertEqual((conflict["state"], conflict["gap_hz"]), ("A", 400))

    def test_same_line_not_reused(self):
        self.path.write_text(HEADER+CLOCKS+"peak,x,A,200,0\npeak,x,B,220,0\n"
                             "peak,y,A,200,1\npeak,y,B,220,1\n")
        joint = screen(self.path, 10, ["x", "y"])["joint"]
        self.assertEqual(joint["status"], "inconsistent")
        self.assertEqual(joint["conflicts"][0]["reason"], "reused_line")

    def test_multiple_clocks_and_search_limit(self):
        self.path.write_text(HEADER+CLOCKS+CLOCKS.replace(",f,", ",g,")+
                             "peak,x,A,198,0\npeak,x,B,220,0\npeak,y,A,303,0\npeak,y,B,330,0\n")
        report = screen(self.path, 10, ["x", "y"])
        fit = report["joint"]
        self.assertEqual(fit["status"], "ambiguous")
        self.assertEqual(fit["fits_found"], 2)
        for example in fit["examples"]:
            self.assertNotEqual(example["lines"]["x"]["source"], example["lines"]["y"]["source"])
        _, sources, peaks = read(self.path)
        partial = joint_fit(["x", "y"], report["tracks"], peaks, sources, budget=3)
        self.assertEqual(partial["status"], "search_limit")
        self.assertEqual(partial["fits_found"], 1)
        self.assertNotIn("supported", partial)

    def test_joint_exact_touch_and_sub_float_gap(self):
        self.path.write_text(HEADER+CLOCKS+"peak,x,A,199,1\npeak,x,B,220,0\n"
                             "peak,y,A,301,1\npeak,y,B,330,0\n")
        fit = screen(self.path, 10, ["x", "y"])["joint"]
        self.assertEqual(fit["examples"][0]["shared_hz"]["f"]["A"], [100, 100])
        self.path.write_text(self.path.read_text().replace("301,", "301.000000000000000001,"))
        fit = screen(self.path, 10, ["x", "y"])["joint"]
        self.assertEqual(fit["status"], "inconsistent")
        self.assertGreater(fit["conflicts"][0]["gap_hz"], 0)

    def test_joint_missing_or_invalid_tracks(self):
        self.path.write_text(HEADER+CLOCKS+"peak,x,A,200,0\npeak,x,B,220,0\npeak,y,A,300,1\n")
        fit = screen(self.path, 10, ["x", "y"])["joint"]
        self.assertEqual(fit["status"], "incomplete")
        self.assertEqual(fit["missing_states"], {"y": ["B"]})
        for keys in (["x"], ["x", "x"], ["x", "unknown"]):
            with self.assertRaises(ValueError):
                screen(self.path, 10, keys)

    def test_mix_example(self):
        path = ROOT/"assets/harmonics-mix.csv"
        report = screen(path, 10, mix_order=3)
        self.assertEqual([t["status"] for t in report["tracks"]], ["mix_candidate"]*3)
        lines = [t["mix_candidates"][0] for t in report["tracks"]]
        self.assertEqual([m["coefficients"] for m in lines],
                         [{"buck": 1, "clock": 1}, {"buck": 1, "clock": -1}, {"buck": 2, "clock": -1}])
        im3 = lines[-1]["evidence"]
        self.assertEqual(im3["A"]["signed_hz"], [-20500, -19500])
        self.assertEqual(im3["B"]["signed_hz"], [19500, 20500])
        self.assertEqual(im3["A"]["branches"][0]["sign"], -1)
        self.assertEqual(im3["B"]["branches"][0]["sign"], 1)
        self.assertEqual(screen(path, 10, mix_order=2)["tracks"][2]["status"], "unexplained")
        self.assertNotIn("mix_candidates", screen(path, 10)["tracks"][2])

    def test_difference_straddles_zero(self):
        self.path.write_text(HEADER+CLOCKS+"source,g,A,100,2\nsource,g,B,120,1\n"
                             "peak,x,A,2,1\npeak,x,B,12,0\n")
        line = screen(self.path, 4, mix_order=2)["tracks"][0]["mix_candidates"][0]
        a, b = line["evidence"].values()
        self.assertEqual(a["predicted_hz"], [0, 3])
        self.assertEqual([x["sign"] for x in a["branches"]], [1, -1])
        self.assertEqual(b["branches"], [dict(sign=-1, overlap_hz=[12, 12])])
        self.assertEqual(b["residual_hz"], 2)

    def test_mix_ambiguity_and_missing(self):
        self.path.write_text(HEADER+CLOCKS+"source,g,A,200,0\nsource,g,B,220,0\n"
                             "peak,x,A,300,0\npeak,x,B,330,0\npeak,y,A,100,0\n")
        x, y = screen(self.path, 4, mix_order=2)["tracks"]
        self.assertEqual(x["status"], "ambiguous")
        self.assertEqual(x["candidates"][0]["order"], 3)
        self.assertEqual(len(x["mix_candidates"]), 1)
        self.assertEqual(y["status"], "incomplete")
        self.assertEqual(y["missing_states"], ["B"])

    def test_mix_cannot_swap_coefficients_between_states(self):
        self.path.write_text(HEADER+CLOCKS+"source,g,A,150,0\nsource,g,B,160,0\n"
                             "peak,x,A,350,0\npeak,x,B,430,0\n")
        self.assertFalse(screen(self.path, 5, mix_order=3)["tracks"][0]["mix_candidates"])

    def test_mix_limits_and_joint_model(self):
        path = ROOT/"assets/harmonics-mix.csv"
        for order in (1, 33, 2.5, True):
            with self.assertRaises(ValueError):
                screen(path, 5, mix_order=order)
        with self.assertRaises(ValueError):
            screen(ROOT/"assets/harmonics-joint.csv", 5, mix_order=2)
        fit = screen(path, 10, ["Sum", "Beat"], 3)["joint"]
        self.assertEqual(fit["model"], "harmonics_only")
        self.assertEqual(fit["status"], "inconsistent")

    def test_joint_mix_cli(self):
        path = ROOT/"assets/harmonics-mix.csv"
        proc = subprocess.run([sys.executable, ROOT/"scripts/harmonics.py", path, "--max-order", "10",
                               "--mix-order", "3", "--joint-mix", "Sum", "Beat", "IM3"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        joint = json.loads(proc.stdout)["joint"]
        self.assertEqual(joint["status"], "unique")
        example = joint["examples"][0]
        self.assertEqual(example["lines"]["IM3"], {"buck": 2, "clock": -1})
        self.assertEqual([v["signed_hz"]["IM3"] for v in example["witness"].values()],
                         [-20000, 20000, 30000])

    def test_joint_mix_incompatible_harmonic(self):
        rows = CLOCKS+"source,g,A,155,1\nsource,g,B,175,1\npeak,x,A,198,0\npeak,x,B,220,0\n"
        self.path.write_text(HEADER+rows+"peak,y,A,257,0\npeak,y,B,285,0\n")
        report = screen(self.path, 3, mix_order=2, joint_mix=["x", "y"])
        self.assertEqual([t["status"] for t in report["tracks"]], ["harmonic_candidate", "mix_candidate"])
        self.assertEqual(report["joint"]["status"], "inconsistent")
        self.assertEqual(report["joint"]["conflicts"][0]["state"], "A")
        self.path.write_text(self.path.read_text().replace("257,", "255,"))
        fit = screen(self.path, 3, mix_order=2, joint_mix=["x", "y"])["joint"]
        self.assertEqual(fit["status"], "unique")
        self.assertEqual(fit["examples"][0]["witness"]["A"]["source_hz"], {"f": 99, "g": 156})

    def test_joint_mix_multiple_signs_count_once(self):
        self.path.write_text(HEADER+CLOCKS+"source,g,A,100,1\nsource,g,B,110,1\n"
                             "peak,sum,A,200,0\npeak,sum,B,220,0\npeak,diff,A,2,0\npeak,diff,B,2,0\n")
        fit = screen(self.path, 1, mix_order=2, joint_mix=["sum", "diff"])["joint"]
        self.assertEqual(fit["fits_found"], 1)
        self.assertEqual(abs(fit["examples"][0]["witness"]["A"]["signed_hz"]["diff"]), 2)

    def test_joint_mix_three_sources(self):
        rows = HEADER+CLOCKS+"source,g,A,144,2\nsource,g,B,155,2\nsource,h,A,181,2\nsource,h,B,197,2\n"
        rows += "peak,p,A,244,0\npeak,p,B,265,0\npeak,q,A,325,0\npeak,q,B,352,0\n"
        rows += "peak,r,A,281,0\npeak,r,B,307,0\n"
        self.path.write_text(rows)
        fit = screen(self.path, 1, mix_order=2, joint_mix=list("pqr"))["joint"]
        self.assertEqual(fit["status"], "unique")
        self.assertEqual(fit["examples"][0]["witness"]["A"]["source_hz"], {"f": 100, "g": 144, "h": 181})
        self.path.write_text(rows.replace("281,", "284,"))
        self.assertEqual(screen(self.path, 1, mix_order=2, joint_mix=list("pqr"))["joint"]["status"],
                         "inconsistent")

    def test_joint_mix_search_limits(self):
        from scripts.harmonic_fit import mixed_fit
        path = ROOT/"assets/harmonics-mix.csv"
        report = screen(path, 3, mix_order=3)
        _, sources, peaks = read(path)
        keys = ["Sum", "Beat"]
        limited = mixed_fit(keys, report["tracks"], peaks, sources, budget=2)
        self.assertEqual(limited["status"], "search_limit")
        self.assertNotIn("supported", limited)
        with self.assertRaises(ValueError):
            screen(path, 3, joint_mix=keys)
        with self.assertRaises(ValueError):
            screen(path, 3, joint=keys, mix_order=3, joint_mix=keys)

    def test_retest_holdout_and_csv(self):
        path = ROOT/"assets/harmonics-retest.csv"
        command = [sys.executable, ROOT/"scripts/harmonics.py", path, "--max-order", "10",
                   "--mix-order", "3", "--retest-padding-hz", "1000", "--retest-csv", self.path]
        proc = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        windows = json.loads(proc.stdout)["retest"]["windows"]
        self.assertEqual([w["span_hz"] for w in windows[:2]], [[18500, 21500], [28500, 31500]])
        with self.path.open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 4)
        for row, window in zip(rows, windows):
            self.assertEqual(json.loads(row["targets_json"]), window["targets"])
            self.assertEqual([float(row["start_hz"]), float(row["stop_hz"])], window["span_hz"])
        saved = self.path.read_bytes()
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
        self.assertEqual(saved, self.path.read_bytes())
        complete = screen(ROOT/"assets/harmonics-mix.csv", 10, mix_order=3, padding=1000)
        self.assertFalse(complete["retest"]["windows"])
        for track in complete["tracks"]:
            lo, hi = track["measured_hz"]["C"]
            self.assertTrue(any(w["span_hz"][0] <= lo and hi <= w["span_hz"][1]
                                and any(t["track"] == track["id"] for t in w["targets"])
                                for w in windows))

    def test_retest_merge_by_state(self):
        self.path.write_text(HEADER+CLOCKS+"source,f,C,110,1\npeak,x,A,200,1\npeak,y,A,202,1\n")
        plan = screen(self.path, 4, padding=10)["retest"]
        self.assertEqual([w["state"] for w in plan["windows"]], ["B", "C"])
        for window in plan["windows"]:
            self.assertEqual(window["span_hz"], [189, 232])
            self.assertEqual(len(window["targets"]), 4)

    def test_retest_no_candidate(self):
        self.path.write_text(HEADER+CLOCKS+"source,f,C,110,1\npeak,x,A,135,1\npeak,x,B,190,1\n")
        plan = screen(self.path, 4, padding=0)["retest"]
        self.assertEqual(plan["unresolved"], [dict(track="x", state="C", reason="no_candidate")])
        self.assertFalse(plan["windows"])
        with self.assertRaises(ValueError):
            screen(self.path, 4, padding=-1)

    def test_retest_cross_zero(self):
        self.path.write_text(HEADER+CLOCKS+"source,g,A,130,1\nsource,g,B,110,1\npeak,x,A,30,0\n")
        windows = screen(self.path, 2, mix_order=2, padding=1)["retest"]["windows"]
        self.assertEqual(windows[0]["span_hz"], [0, 3])
        self.assertEqual(windows[0]["targets"][0]["kind"], "mix")
