import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("i2c_edges", Path(__file__).parent / "scripts/i2c_edges.py")
edges = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edges)


class EdgeTests(unittest.TestCase):
    def measure(self, rows, rise=80, fall=90):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d, "trace.csv")
            source.write_text("time_s,scl_v,sda_v\n" + "\n".join(
                f"{t}e-9,{clock},{data}" for t, clock, data in rows))
            return edges.analyze(source, 10, rise, fall)

    def test_interpolated_rise_and_fall(self):
        result = self.measure([(0, 0, 10), (100, 5, 5), (200, 10, 0), (300, 5, 0), (500, 0, 0)])
        up, down = result["scl"]["rise"], result["scl"]["fall"]
        self.assertAlmostEqual(up["worst_ns"], 80)
        self.assertAlmostEqual(up["at_s"] * 1e9, 60)
        self.assertEqual(up["status"], "within")
        self.assertAlmostEqual(down["worst_ns"], 120)
        self.assertAlmostEqual(down["max_gap_ns"], 200)
        self.assertEqual(down["status"], "over")
        self.assertEqual(result["sda"]["fall"]["status"], "within")
        self.assertEqual(result["sda"]["rise"]["status"], "unconfirmed")

    def test_coarse_and_clipped(self):
        rows = [(0, 0, 5), (100, 10, 10), (200, 5, 5)]
        result = self.measure(rows)
        self.assertEqual(result["scl"]["rise"]["coarse_count"], 1)
        self.assertIsNone(result["scl"]["rise"]["worst_ns"])
        self.assertEqual(result["sda"]["rise"]["incomplete_count"], 1)
        for channel in result.values():
            self.assertEqual(channel["fall"]["incomplete_count"], 1)
            self.assertTrue(all(v["status"] == "unconfirmed" for v in channel.values()))

    def test_rearm_and_keep_worst(self):
        rows = [(i * 100, v, 0) for i, v in enumerate([0, 4, 0, 5, 10, 0, 3, 5, 7])]
        up = self.measure(rows)["scl"]["rise"]
        self.assertEqual(up["incomplete_count"], 1)
        self.assertEqual(up["count"], 2)
        self.assertAlmostEqual(up["worst_ns"], 200)
        self.assertAlmostEqual(up["at_s"] * 1e9, 600)
        self.assertEqual(up["status"], "over")
        self.assertEqual(self.measure(rows, rise=250)["scl"]["rise"]["status"], "unconfirmed")

    def test_bad_scope_data(self):
        for row in [(0, 0, 0), (-1, 1, 3), (1, "nan", 3), (1, 2, "inf")]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.measure([(0, 0, 0), row])
        with self.assertRaises(ValueError):
            self.measure([(0, 0, 0)])
