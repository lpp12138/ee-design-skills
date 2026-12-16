import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT/"assets/project.json"


class CalibrationChainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        checks = {c["id"]: c for c in json.loads(EXAMPLE.read_text())["checks"]}
        self.order = ["RF-16", "RF-15", "RF-17"]
        self.checks = [checks[key] for key in self.order]
        for item in self.checks:
            item["args"][0] = str((EXAMPLE.parent/item["args"][0]).resolve())
        self.osl = checks["RF-17"]

    def run_chain(self, jobs):
        plan = self.folder/"chain.json"
        plan.write_text(json.dumps({"checks": self.checks}))
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", plan, "--only", "RF-16",
                               "--progress", "--jobs", str(jobs), "--out", "board"],
                              cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        events = [json.loads(line) for line in proc.stderr.splitlines()]
        self.assertEqual([e["id"] for e in events], [k for k in reversed(self.order) for _ in range(2)])
        self.assertEqual([e["state"] == "started" for e in events], [True, False]*3)
        data = json.loads((self.folder/"board.json").read_text())
        self.assertEqual(data["scope"]["dependencies"], self.order[1:])
        self.assertEqual([row["spec"]["id"] for row in data["results"]], self.order)
        return data["results"]

    def test_reverse_plan_executes_once_per_stage(self):
        for jobs in (1, 4):
            with self.subTest(jobs=jobs):
                match, feed, calibration = self.run_chain(jobs)
                self.assertEqual(calibration["status"], "within")
                self.assertAlmostEqual(calibration["data"]["worst_corrected_db"],
                                       feed["data"]["worst_input_db"])
                self.assertAlmostEqual(feed["data"]["worst_nominal_db"], 5.76754126)
                self.assertTrue(match["data"]["feed_bounds"])
                self.assertAlmostEqual(match["metrics"][1]["value"], 88.235236378)

    def test_failed_verification_does_not_reuse_previous_output(self):
        self.assertTrue(self.run_chain(1)[1]["export_s1p"])
        source = Path(self.osl["args"][0])
        cfg = json.loads(source.read_text())
        cfg["checks"][0]["ideal"] = cfg["standards"][0]["ideal"]
        for pair in cfg["standards"] + cfg["checks"]:
            for field in ("ideal", "measured"):
                pair[field] = str(source.parent/pair[field])
        cfg["measured"] = str(source.parent/cfg["measured"])
        target = self.folder/"bad.json"
        target.write_text(json.dumps(cfg))
        self.osl["args"][0] = str(target)
        match, feed, calibration = self.run_chain(4)
        self.assertEqual(calibration["status"], "outside")
        self.assertGreater(calibration["data"]["max_check_error"], cfg["max_error"])
        for item in (match, feed):
            self.assertEqual(item["status"], "incomplete")
            self.assertNotIn("export_s1p", item)
            self.assertFalse(item["metrics"])

    def test_missing_calibration_frequency_reaches_match(self):
        self.osl["sweep"]["required_hz"].append(2425000000)
        match, feed, calibration = self.run_chain(4)
        self.assertEqual(calibration["coverage"]["missing_hz"], [2425000000])
        for item in (calibration, feed, match):
            self.assertTrue(item["incomplete"], item["spec"]["id"])

    def test_missing_match_frequency_retests_original_inputs(self):
        self.checks[0]["sweep"] = {"required_hz": [2425000000]}
        match, _, _ = self.run_chain(2)
        self.assertEqual(match["coverage"]["missing_hz"], [2425000000])
        result = subprocess.run([sys.executable, ROOT/"scripts/retest.py", "board.json",
                                 "--out", "points.csv"], cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        with (self.folder/"points.csv").open() as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(rows), 10)
        self.assertEqual({r["file"] for r in rows},
                         {"open.s1p", "short.s1p", "load.s1p", "verify.s1p",
                          "open_raw.s1p", "short_raw.s1p", "load_raw.s1p", "verify_raw.s1p",
                          "dut_raw.s1p", "feed.s2p"})
        self.assertEqual({float(r["hz"]) for r in rows}, {2425000000})

    def test_changed_calibration_detected_two_levels_down(self):
        self.run_chain(1)
        (self.folder/"board.json").rename(self.folder/"original.json")
        self.osl["source"] = "Changed calibration criteria"
        self.run_chain(2)
        proc = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "original.json",
                               "board.json", "--out", "changes"], cwd=self.folder,
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        rows = json.loads((self.folder/"changes.json").read_text())["results"]
        for row in rows[:2]:
            self.assertEqual(row["change"], "changed")
            self.assertIn("upstream", row["changes"])
            for m in row["metrics"]:
                self.assertNotIn("value_delta", m)

    def test_same_plan_path_but_different_standard_model(self):
        self.osl["args"][0] = str(Path(self.osl["args"][0]).with_name("offset.json"))
        self.run_chain(2)
        path = self.folder/"board.json"
        old = json.loads(path.read_text())
        old["results"][2]["data"]["models"]["standard_1_ideal"]["delay_ps"] = 30
        (self.folder/"old.json").write_text(json.dumps(old))
        proc = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "old.json",
                               "board.json", "--out", "changes"], cwd=self.folder,
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        rows = json.loads((self.folder/"changes.json").read_text())["results"]
        self.assertIn("standard_models", rows[2]["changes"])
        self.assertIn("upstream", rows[0]["changes"])

    def test_relaxed_config_does_not_resolve_dut(self):
        source = Path(self.osl["args"][0])
        config = json.loads(source.read_text())
        for pair in config["standards"] + config["checks"]:
            for field in ("ideal", "measured"):
                pair[field] = str(source.parent/pair[field])
        config["measured"] = str(source.parent/config["measured"])
        plan = self.folder/"setup.json"
        self.osl["args"][0] = str(plan)
        self.osl["metrics"] = []
        for limit, status in [(12, "outside"), (10, "within")]:
            config["min_rl_db"] = limit
            plan.write_text(json.dumps(config))
            calibration = self.run_chain(2)[2]
            self.assertEqual(calibration["status"], status)
            (self.folder/"board.json").rename(self.folder/f"{limit}.json")
        proc = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "12.json",
                               "10.json", "--out", "changes"], cwd=self.folder,
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        rows = json.loads((self.folder/"changes.json").read_text())["results"]
        self.assertEqual([r["change"] for r in rows], ["changed"]*3)
        self.assertIn("calibration_criteria", rows[2]["changes"])
        self.assertIn("upstream", rows[0]["changes"])
