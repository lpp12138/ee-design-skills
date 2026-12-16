import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"scripts"))
from sweep import assess, missing_targets
from retest import additions
sys.path.pop(0)


def sweep_row(grid, **rule):
    return dict(spec=dict(sweep=rule), coverage=assess("check", dict(frequency_hz=grid), rule))


class GridPrecisionTests(unittest.TestCase):
    def test_gap_is_inclusive_but_next_float_exceeds_limit(self):
        for start, end in ((.3, .4), (2400000000.2, 2400000000.3)):
            with self.subTest(start=start):
                exact = sweep_row([start, end], max_gap_hz=.1)
                self.assertFalse(exact["coverage"]["incomplete"])
                later = math.nextafter(end, math.inf)
                over = sweep_row([start, later], max_gap_hz=.1)
                self.assertEqual(over["coverage"]["excess_gaps"], [[start, later]])

    def test_closed_tolerance_interval(self):
        self.assertEqual(missing_targets([.3, .8], [.4, .7], .1), [])
        self.assertEqual(missing_targets([math.nextafter(.3, 0), math.nextafter(.8, 1)],
                                         [.4, .7], .1), [.4, .7])

    def test_sub_hertz_requests_at_rf_replay_once(self):
        start, end = 2400000000, 2400000000.3
        original = sweep_row([start, end], max_gap_hz=.1)
        requests = list(additions([original]))
        self.assertEqual(requests, [(2400000000.1, "gap"), (2400000000.2, "gap")])
        full = sweep_row([start, *(f for f, _ in requests), end], max_gap_hz=.1)
        self.assertFalse(full["coverage"]["incomplete"])
        self.assertEqual(list(additions([full])), [])

    def test_aligned_decimal_grids_meet_both_rules(self):
        a = sweep_row([.3, .6], max_gap_hz=.2)
        b = sweep_row([.4, .7], max_gap_hz=.1)
        requests = list(additions([a, b]))
        self.assertEqual(requests, [(.3, "align"), (.4, "align"), (.5, "gap"),
                                    (.6, "align"), (.7, "align")])
        for row in (a, b):
            merged = sorted(set(row["coverage"]["hz"]) | {f for f, _ in requests})
            full = sweep_row(merged, **row["spec"]["sweep"])
            self.assertFalse(full["coverage"]["incomplete"])
            self.assertEqual(list(additions([full])), [])

    def test_unrepresentable_midpoint_reports_resolution(self):
        start = 2.4e9
        end = math.nextafter(start, math.inf)
        original = sweep_row([start, end], max_gap_hz=1e-8)
        self.assertEqual(list(additions([original])), [(None, "frequency_resolution")])
