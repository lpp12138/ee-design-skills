import unittest

import test_osl


class RemateTests(unittest.TestCase):
    # Reuse synthetic error-box and CLI fixtures without inheriting the OSL tests.
    setUp = test_osl.OnePortTests.setUp
    trace = test_osl.OnePortTests.trace
    pair = test_osl.OnePortTests.pair
    solve = test_osl.OnePortTests.solve

    def remate(self, *offsets, span=.001, minimum=3):
        check = self.plan["checks"][0]
        check.update(max_span=span, min_connections=minimum, remates=[])
        for n, offset in enumerate(offsets, 2):
            values = self.check.copy()
            values[1] += offset
            check["remates"].append(self.trace(f"mate{n}", values, raw=True))
        return check

    def test_phase_only_span_between_two_remates(self):
        # A +90 and a -90 degree change each preserve the magnitude.
        self.plan["max_error"] = .45
        other = [.1, .3, .2]
        check = self.pair("other", other)
        check.update(remates=[self.trace("left", [.1, .3j, .2], raw=True),
                              self.trace("right", [.1, -.3j, .2], raw=True)],
                     max_span=.5, min_connections=3)
        self.plan["checks"].append(check)
        result = self.solve(1)
        self.assertLess(result["max_check_error"], .45)
        self.assertAlmostEqual(result["max_span"], .6)
        worst = result["worst_pair"]
        self.assertEqual(worst["hz"], 1.5e9)
        self.assertEqual(worst["check"], 2)
        self.assertCountEqual(worst["files"], ["left.s1p", "right.s1p"])
        self.assertAlmostEqual(worst["span"], .6)
        self.assertFalse(self.export.exists())

    def test_complex_scatter_cancels_in_mean_only(self):
        # Three errors 0, +z, -z with |z|=.0005 have sample std=.0005.
        z = .0003+.0004j
        self.remate(z, -z, span=.0011)
        result = self.solve(0)
        stats = result["points"][1]["repeatability"][0]
        self.assertEqual((stats["check"], stats["count"]), (1, 3))
        self.assertAlmostEqual(stats["bias"], 0)
        self.assertAlmostEqual(stats["span"], .001)
        self.assertAlmostEqual(stats["std"], .0005)
        self.assertEqual(stats["connections"][2]["file"], "mate3.s1p")
        self.assertAlmostEqual(stats["connections"][2]["error"], .0005)
        self.assertTrue(self.export.exists())

    def test_constant_bias_fails_despite_perfect_repeatability(self):
        check = self.remate(.002j, .002j)
        check["measured"] = self.trace("biased", [self.check[0], self.check[1]+.002j,
                                                   self.check[2]], raw=True)
        result = self.solve(1)
        stats = result["points"][1]["repeatability"][0]
        self.assertAlmostEqual(stats["bias"], .002)
        self.assertAlmostEqual(stats["std"], 0)
        self.assertAlmostEqual(result["max_span"], 0)
        self.assertFalse(self.export.exists())

    def test_insufficient_records_and_known_failure(self):
        check = self.remate(.0005)
        result = self.solve(3)
        self.assertTrue(result["incomplete"])
        self.assertFalse(self.export.exists())
        check["max_span"] = .0001
        result = self.solve(1)
        self.assertTrue(result["incomplete"])
        self.assertFalse(self.export.exists())

    def test_duplicate_file_or_invalid_count(self):
        check = self.remate(.0001, .0002, minimum=1)
        self.solve(2)
        check["min_connections"] = 3
        check["remates"][1] = check["measured"]
        self.solve(2)

    def test_largest_span_can_have_positive_margin(self):
        self.plan["max_error"] = .2
        self.remate(.002, -.002, span=.003)
        values = [.2, .2, .2]
        check = self.pair("wide", values)
        check.update(remates=[self.trace("extra", [.2, .2, .3], raw=True)],
                     max_span=.15, min_connections=2)
        self.plan["checks"].append(check)
        data = self.solve(1)
        self.assertEqual(data["worst_pair"]["check"], 2)
        self.assertAlmostEqual(data["max_span"], .1)
        pair = data["worst_margin_pair"]
        self.assertEqual(pair["check"], 1)
        self.assertAlmostEqual(pair["margin"], -.001)
        self.assertEqual(pair["hz"], 1.5e9)
        self.assertEqual(pair["files"], ["mate2.s1p", "mate3.s1p"])
