import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.harmonics import screen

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
