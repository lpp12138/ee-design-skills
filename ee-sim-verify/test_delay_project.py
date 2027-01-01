import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
RF = ROOT.parent / "ee-rf/assets"


class DelayProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_plan(self, plan, code, name="report"):
        p = subprocess.run([sys.executable, ROOT/"scripts/project.py", plan, "--out", name],
                           cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        self.markdown = (self.tmp/f"{name}.md").read_text()
        return json.loads((self.tmp/f"{name}.json").read_text())["results"]

    def check(self, *args, code=3, trace=None, sweep=None, name="report"):
        source = self.tmp/"primary.s2p"
        source.write_text(trace or (RF/"delay.s2p").read_text())
        spec = dict(id="GD", name="filter", tool="group_delay",
                    args=[str(source), "--bound-ns", "20", "--floor-db", "-50",
                          "--phase-error-deg", "1", *args],
                    metrics=[dict(path="ripple_range_ns.1", unit="ns"),
                             dict(path="worst_delay_window.delay_ns", unit="ns")])
        if sweep:
            spec["sweep"] = sweep
        plan = self.tmp/"plan.json"
        plan.write_text(json.dumps(dict(checks=[spec])))
        return self.run_plan(plan, code, name)[0]

    def test_example(self):
        a, b = self.run_plan(ROOT/"assets/delay-project.json", 1)
        self.assertEqual(a["status"], "incomplete")
        self.assertEqual(b["status"], "outside")
        self.assertFalse(b["incomplete"])
        self.assertEqual(b["coverage"]["direct_count"], 21)
        self.assertEqual(len(b["coverage"]["original_hz"]), 5)
        self.assertIn("误差跨限", self.markdown)
        self.assertIn("4 段检出整圈差异", self.markdown)
        self.assertIn("112 ± 0.555556 ns", self.markdown)

    def test_unrated_and_rated(self):
        self.assertEqual(self.check()["status"], "unrated")
        self.assertEqual(self.check("--max-ripple-ns", "6", code=0)["status"], "within")
        self.assertEqual(self.check("--max-ripple-ns", "5")["status"], "incomplete")

    def test_coverage_does_not_count_centers(self):
        row = self.check("--max-ripple-ns", "6", sweep={"required_hz": [1015e6]})
        self.assertEqual(row["coverage"]["missing_hz"], [1015e6])
        self.assertTrue(row["incomplete"])

    def test_dropouts_do_not_hide_other_violations(self):
        source = (RF/"delay.s2p").read_text().replace("0.8 -150", "0 -150")
        row = self.check("--delay-range-ns", "7", "11", trace=source, code=1)
        self.assertEqual(row["status"], "outside")
        self.assertTrue(row["incomplete"])
        self.assertIsNone(row["metrics"][0]["value"])
        self.assertIn("low_magnitude", self.markdown)

    def test_inconsistent_aperture(self):
        source = (RF/"delay.s2p").read_text().replace("1040", "1045")
        row = self.check("--max-ripple-ns", "6", trace=source)
        self.assertEqual(row["status"], "incomplete")
        self.assertIn("孔径不一致", self.markdown)

    def test_uncertain_ripple_with_delay_failure(self):
        row = self.check("--max-ripple-ns", "5", "--delay-range-ns", "0", "10", code=1)
        self.assertEqual(row["status"], "outside")
        self.assertTrue(row["incomplete"])

    def test_changed_aperture_grid_with_identical_rescan(self):
        args = ["--bound-ns", "120", "--rescan", str(RF/"delay-rescan.s2p"), "--max-ripple-ns", "10"]
        lines = (RF/"delay.s2p").read_text().splitlines()
        sparse = "\n".join(lines[:2]+lines[2::2])
        self.check(*args, code=0, name="a")
        self.check(*args, code=0, trace=sparse, name="b")
        p = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "a.json", "b.json", "--out", "diff"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        row = json.loads((self.tmp/"diff.json").read_text())["results"][0]
        self.assertEqual(row["changes"], ["frequency_grid"])
        self.assertEqual(row["change"], "changed")
        self.assertNotIn("value_delta", row["metrics"][0])

    def test_network_producers_and_selected_rerun(self):
        plan = ROOT/"assets/network-delay.json"
        chain, dut, first, second = self.run_plan(plan, 1)
        self.assertAlmostEqual(chain["data"]["ripple_ns"], .2857091, places=6)
        self.assertEqual(chain["status"], "outside")
        self.assertAlmostEqual(dut["data"]["ripple_ns"], 0)
        self.assertEqual(dut["status"], "within")
        for parent in (first, second):
            self.assertTrue(parent["export_s2p"].startswith("# Hz S RI R 50"))
            self.assertEqual(parent["status"], "within")
        subprocess.run([sys.executable, ROOT/"scripts/project.py", plan, "--out", "part",
                        "--only", "DUT-GD", "--jobs", "2"], cwd=self.tmp, check=True, capture_output=True)
        report = json.loads((self.tmp/"part.json").read_text())
        self.assertEqual([r["spec"]["id"] for r in report["results"]], ["DUT-GD", "DUT"])

    def linked(self, extra=(), sweep=None, code=3, trace=None):
        path = self.tmp/"other.s2p"
        path.write_text(trace or (RF/"delay.s2p").read_text())
        src = dict(id="A", name="chain", tool="cascade",
                   args=[str(RF/"delay.s2p"), str(path), "--interpolate", *extra])
        if sweep:
            src["sweep"] = sweep
        gd = dict(id="B", name="delay", tool="group_delay", input_from="A",
                  args=["--bound-ns", "40", "--phase-error-deg", "0", "--floor-db", "-30",
                        "--max-ripple-ns", "9"], sweep={"required_hz": [1020e6]})
        plan = self.tmp/"linked.json"
        plan.write_text(json.dumps(dict(checks=[src, gd])))
        return self.run_plan(plan, code)

    def test_interpolation_not_a_measured_point(self):
        source = "\n".join(line for line in (RF/"delay.s2p").read_text().splitlines()
                           if not line.startswith("1020 "))
        a, b = self.linked(trace=source)
        self.assertIn("! ee-design-skills interpolated_hz 1020000000.0", a["export_s2p"])
        self.assertEqual(b["coverage"]["missing_hz"], [1020e6])
        self.assertEqual(b["coverage"]["direct_count"], 4)
        self.assertEqual([s["reason"] for s in b["data"]["rejected_steps"]], ["interpolated"]*2)
        self.assertEqual(b["status"], "incomplete")
        # A second export must preserve the annotation even on identical grids.
        c, d = self.linked(trace=a["export_s2p"], code=3)
        self.assertEqual(c["coverage"]["direct_count"], 4)
        self.assertEqual(d["coverage"]["missing_hz"], [1020e6])

    def test_upstream_coverage_vs_independent_loss_limit(self):
        a, b = self.linked(sweep={"required_hz": [1001e6]})
        self.assertEqual(b["incomplete_from"], "A")
        self.assertEqual(b["status"], "incomplete")
        a, b = self.linked(extra=["--max-il-db", "1"], code=1)
        self.assertEqual(a["status"], "outside")
        self.assertEqual(b["status"], "within")

    def test_ambiguous_export_rejected(self):
        path = self.tmp/"unwanted.s2p"
        a, b = self.linked(extra=["--export", str(path)], code=2)
        self.assertFalse(path.exists())
        self.assertEqual(a["status"], "error")
        self.assertEqual(b["status"], "error")
