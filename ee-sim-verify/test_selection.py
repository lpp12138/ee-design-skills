import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
LOOP = str(ROOT.parent / "ee-power-emi/assets/loop.csv")


class RerunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = self.folder / "plan.json"
        self.prior = self.folder / "prior.json"

    def execute(self, *args, code=0, prefix="board"):
        proc = subprocess.run([sys.executable, ROOT / "scripts/project.py", self.plan,
                               "--out", prefix, *args], cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc

    def test_select_dependencies(self):
        self.plan = ROOT / "assets/project.json"
        proc = self.execute("--only", "EMI-07", "--only", "RF-16", "--only", "EMI-07",
                            "--progress", "-j", "3", code=1)
        report = json.loads((self.folder / "board.json").read_text())
        scope = report["scope"]
        self.assertEqual(scope["requested"], ["RF-16", "EMI-07"])
        self.assertEqual(scope["dependencies"], ["RF-15", "RF-17", "EMI-06"])
        self.assertEqual(len(scope["omitted"]), scope["total"] - 5)
        self.assertEqual([r["spec"]["id"] for r in report["results"]],
                         ["RF-15", "RF-16", "RF-17", "EMI-06", "EMI-07"])
        self.assertNotIn("error", report["counts"])
        events = [json.loads(line) for line in proc.stderr.splitlines()]
        self.assertEqual(len(events), 10)
        self.assertEqual(events[-1]["completed"], 5)
        self.assertIn("局部复跑 · 5/", (self.folder / "board.md").read_text())

    def setup_reports(self, statuses):
        checks = [dict(id=str(i), tool="loop", args=[LOOP, "--min-pm-deg", "5"])
                  for i in range(len(statuses))]
        rows = [dict(spec=dict(id=str(i), tool="loop", args=["stale.csv"]), status=status)
                for i, status in enumerate(statuses)]
        self.plan.write_text(json.dumps(dict(checks=checks)))
        self.prior.write_text(json.dumps(dict(results=rows)))

    def test_new_inputs_and_union(self):
        self.setup_reports(["within", "error", "outside", "incomplete", "unrated", "within"])
        self.execute("--rerun-from", self.prior, "--only", "0", "--only", "2", "-j", "2")
        report = json.loads((self.folder / "board.json").read_text())
        self.assertEqual(report["scope"]["omitted"], ["5"])
        self.assertEqual(report["counts"], {"within": 5})
        self.assertTrue(all(r["spec"]["args"][0] == LOOP for r in report["results"]))

    def test_no_selection_and_invalid_id(self):
        self.setup_reports(["within"])
        self.assertIn("No outstanding", self.execute("--rerun-from", self.prior, code=2).stderr)
        self.assertIn("unknown-id", self.execute("--only", "unknown-id", code=2).stderr)
        self.assertFalse((self.folder / "board.json").exists())

    def test_keep_prior_and_reject_removed_id(self):
        self.setup_reports(["error"])
        old = self.prior.read_bytes()
        self.execute("--rerun-from", self.prior, prefix="prior", code=2)
        self.assertEqual(self.prior.read_bytes(), old)
        self.plan.write_text(json.dumps(dict(checks=[dict(id="other", tool="loop")])))
        proc = self.execute("--rerun-from", self.prior, code=2)
        self.assertIn("Unknown check IDs", proc.stderr)

    def test_bad_input_link_stays_local(self):
        self.plan.write_text(json.dumps(dict(checks=[dict(id="x", tool="loop", input_from="y"),
                                                    dict(id="y", tool="loop")])))
        self.execute("--only", "x", code=2)
        report = json.loads((self.folder / "board.json").read_text())
        self.assertEqual(report["scope"]["omitted"], ["y"])
        self.assertIn("incompatible", report["results"][0]["error"])
