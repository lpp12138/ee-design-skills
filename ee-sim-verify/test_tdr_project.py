import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
RF = ROOT.parent/"ee-rf/assets"


class TdrProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_checks(self, plan, code, *extra):
        if isinstance(plan, list):
            checks = plan
            plan = self.tmp/"plan.json"
            plan.write_text(json.dumps(dict(checks=checks)))
        p = subprocess.run([sys.executable, ROOT/"scripts/project.py", plan, "--out", "report",
                            "--jobs", "2", *extra], cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        self.report = (self.tmp/"report.md").read_text()
        return {r["spec"]["id"]: r for r in json.loads((self.tmp/"report.json").read_text())["results"]}

    def test_fixture_direction_and_round_trip(self):
        rows = self.run_checks(ROOT/"assets/tdr-fixture.json", 1)
        shift = rows["RAW1"]["data"]["minimum"]["ns"] - rows["BOARD1"]["data"]["minimum"]["ns"]
        self.assertAlmostEqual(shift, .2, delta=.001)
        self.assertEqual(rows["BOARD1"]["data"]["file"], "FIX")
        for field in ("ns", "ohm"):
            self.assertAlmostEqual(rows["RAW2"]["data"]["minimum"][field],
                                   rows["BOARD2"]["data"]["minimum"][field])
        self.assertEqual(rows["BOARD2"]["coverage"]["direct_count"], 161)
        self.assertLess(rows["FIX"]["data"]["max_residual"], 1e-10)

    def test_select_one_port(self):
        rows = self.run_checks(ROOT/"assets/tdr-fixture.json", 1, "--only", "BOARD2")
        self.assertEqual(set(rows), {"FIX", "BOARD2"})

    def test_shared_network_for_tdr_and_delay(self):
        line = str(RF/"fixture-100ps.s2p")
        checks = [dict(id="T", tool="tdr", input_from="A", args=["--start-ns","0","--stop-ns","1",
                      "--tolerance-ohm","1"], metrics=[dict(path="minimum.ohm")]),
                  dict(id="G", tool="group_delay", input_from="A",
                       args=["--phase-error-deg","0","--bound-ns","1","--floor-db","-40",
                             "--delay-range-ns","0.19","0.21"]),
                  dict(id="A", tool="cascade", args=[line, line, "--max-il-db","1"])]
        rows = self.run_checks(checks, 0)
        self.assertAlmostEqual(rows["G"]["data"]["min_delay"]["delay_ns"], .2)
        self.assertAlmostEqual(rows["T"]["data"]["minimum"]["ohm"], 50)
        missing = self.tmp/"missing.s2p"
        missing.write_text("\n".join(x for x in Path(line).read_text().splitlines()
                                     if not x.startswith("125 ")))
        checks[2]["args"] = [line, str(missing), "--interpolate", "--max-il-db","1"]
        rows = self.run_checks(checks, 3)
        for key in ("T", "G"):
            self.assertEqual(rows[key]["status"], "incomplete")
            self.assertEqual(rows[key]["coverage"]["direct_count"], 160)
        self.assertIn("未计算时域阻抗", self.report)
        self.assertIsNone(rows["T"]["metrics"][0]["value"])

    def test_extrapolated_dc_not_covered(self):
        path = self.tmp/"nodc.s1p"
        path.write_text("# MHz S RI R 50\n"+"".join(f"{i*100} 0 0\n" for i in range(1, 33)))
        checks = [dict(id="T", tool="tdr", args=[str(path),"--start-ns","0","--stop-ns","2",
                       "--extrapolate","--tolerance-ohm","1"], sweep={"required_hz":[0]})]
        rows = self.run_checks(checks, 3)
        self.assertEqual(rows["T"]["coverage"]["missing_hz"], [0])

    def test_dc_range_partial_acceptance(self):
        checks = [dict(id="DC", tool="tdr", args=[str(RF/"dc-gap.s1p"), "--start-ns","0",
                       "--stop-ns","4", "--dc-range","-.1",".1", "--tolerance-ohm","5"],
                       metrics=[dict(path="dc_sensitivity.maximum_ohm", unit="Ω")])]
        row = self.run_checks(checks, 3)["DC"]
        self.assertEqual(row["status"], "incomplete")
        self.assertIn("全窗满足的直流范围", self.report)
        self.assertNotIn(0, row["coverage"]["hz"])
        checks[0]["args"][-4:-2] = [".1", ".2"]
        row = self.run_checks(checks, 1)["DC"]
        self.assertEqual(row["status"], "outside")
        self.assertIn("无直流取值可使全窗满足", self.report)

    def test_changed_path_under_same_name(self):
        path = self.tmp/"board.csv"
        original = (RF/"tdr-path.csv").read_text()
        path.write_text(original)
        checks = [dict(id="LINE", tool="tdr", args=[str(RF/"step.s1p"), "--start-ns","0",
                       "--stop-ns","4", "--path-csv", str(path), "--zero-error-ps", "20",
                       "--tolerance-ohm", "40"], metrics=[dict(path="worst.mm",unit="mm")])]
        self.run_checks(checks, 0)
        self.assertIn("候选段 inner", self.report)
        (self.tmp/"report.json").rename(self.tmp/"old.json")
        path.write_text(original.replace("90,0.58", "80,0.58"))
        self.run_checks(checks, 0)
        p = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "old.json", "report.json",
                            "--out", "diff"], cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        row = json.loads((self.tmp/"diff.json").read_text())["results"][0]
        self.assertEqual(row["changes"], ["distance_model"])
        self.assertNotIn("value_delta", row["metrics"][0])

    def test_reference_direction_in_report(self):
        checks = [dict(id="T", tool="tdr", args=[str(RF/"step.s1p"), "--start-ns","0",
                       "--stop-ns","4","--path-csv",str(RF/"tdr-path.csv"),"--reverse-path",
                       "--tolerance-ohm","40","--zero-error-ps","20"])]
        row = self.run_checks(checks, 0)["T"]
        self.assertTrue(row["data"]["distance_model"]["reverse_path"])
        self.assertIn("从路径表起点计 288.562 至 298.812 mm", self.report)
