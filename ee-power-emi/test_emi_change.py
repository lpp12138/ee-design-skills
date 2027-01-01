import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
SHARED = ["--shared", "antenna", "--shared", "cable", "--shared", "amplifier", "--shared", "pad"]


class ChangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"prescan-budget.json").read_text())
        self.before = (ASSETS/"prescan.csv").read_text()
        self.after = (ASSETS/"prescan-revision.csv").read_text()

    def compare(self, args=SHARED, code=1, target=0, same=False):
        a, b, c = [self.tmp/k for k in ("before.csv", "after.csv", "profile.json")]
        a.write_text(self.before)
        b.write_text(self.after)
        c.write_text(json.dumps(self.cfg))
        p = subprocess.run([sys.executable, ROOT/"scripts/emi_change.py", a, a if same else b, c,
                            "--reserve-db", "3", "--min-reduction-db", str(target), *args],
                           text=True, capture_output=True, cwd=self.tmp)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[:200])
        self.assertNotIn("Traceback", p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_nominal_and_absolute_are_separate(self):
        report = self.compare()
        self.assertEqual(report["failed_hz"], [90e6])
        self.assertEqual(report["uncertain_hz"], [30e6, 75e6])
        self.assertTrue(report["incomplete"])
        row = report["rows"][2]
        self.assertEqual(row["reduction_db"], 7)
        self.assertEqual(row["before_reserve"], "over")
        self.assertEqual(row["after_reserve"], "uncertain")
        self.assertAlmostEqual(row["expanded_db"], math.sqrt(2)*.8)
        self.assertEqual(row["status"], "within")
        self.assertEqual(report["worst"]["hz"], 90e6)
        self.assertEqual(self.compare(target=-5, code=0)["compared"], 7)

    def test_correlation_blocks(self):
        self.cfg = json.loads((ASSETS/"prescan-correlation-table.json").read_text())
        before = self.compare(["--independent"], code=3)
        self.assertAlmostEqual(before["rows"][2]["expanded_db"], math.sqrt(2*(.94-.176))*2)
        self.compare(code=2)
        partial = self.compare(["--shared", "amplifier", "--shared", "cable"], code=3)
        self.assertAlmostEqual(partial["rows"][2]["expanded_db"], math.sqrt(2*(.16+.64+.01-.128))*2)
        self.cfg["uncertainty"].pop("correlation_table")
        for item in self.cfg["uncertainty"]["components"]:
            item["group"] = "common"
        self.compare(code=2)

    def test_frequency_union_and_missing_budget(self):
        self.before = self.before.replace("90,29\n", "")
        self.after = self.after.replace("30,31\n", "")
        self.cfg["uncertainty"]["components"][1]["standard_db"][1][0] = 110e6
        report = self.compare(code=3)
        first, second, third = report["issues"]
        self.assertEqual((first["hz"], first["after"]), (30e6, "absent"))
        self.assertEqual((second["hz"], second["before"]), (90e6, "absent"))
        self.assertIn("missing_budget", third["before"])
        self.assertEqual(report["compared"], 4)

    def test_receiver_dwell(self):
        self.cfg = json.loads((ASSETS/"receiver.json").read_text())
        self.cfg["uncertainty"] = dict(k=2, components=[dict(id="rx", source="reading", standard_db=.4)])
        self.before = (ASSETS/"receiver.csv").read_text()
        self.after = self.before.replace("150000,43,PK,9000,12", "150000,36,PK,9000,13")
        data = self.compare(["--independent"], code=3)
        self.assertEqual(data["issues"][0]["reason"], "settings")
        self.assertEqual(data["frequency_hz"], [166000, 174000])

    def test_invalid_inputs(self):
        for args in ([], ["--shared", "unknown"], SHARED+SHARED, SHARED+["--independent"]):
            self.compare(args, code=2)
        self.compare(code=2, same=True)
        del self.cfg["uncertainty"]
        self.compare(code=2)
