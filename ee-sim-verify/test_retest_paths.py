"""Check input provenance after the plan runner has discarded its temporary files."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
RF = ROOT.parent/"ee-rf/assets"
MISSING = {"required_hz": [2425000000]}


class RetestPathTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.base = self.folder/"plans"
        self.base.mkdir()

    def requests(self, checks, code):
        (self.base/"plan.json").write_text(json.dumps(dict(checks=checks)))
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", "plans/plan.json",
                               "--out", "reports/example"], cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        proc = subprocess.run([sys.executable, ROOT/"scripts/retest.py", "reports/example.json",
                               "--out", "requests.csv"], cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        with (self.folder/"requests.csv").open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual({float(row["hz"]) for row in rows}, {2425000000})
        return rows

    def test_cascade_same_basename(self):
        args = ["a/port.s2p", "b/port.s2p"]
        for path in args:
            (self.base/path).parent.mkdir()
            shutil.copyfile(RF/"feed.s2p", self.base/path)
        rows = self.requests([dict(id="cascade", tool="cascade", args=args, sweep=MISSING)], 3)
        self.assertEqual([(r["stage"], r["file"], r["source_path"]) for r in rows],
                         [("1", "port.s2p", args[0]), ("2", "port.s2p", args[1])])

    def test_match_preserves_calibration_and_fixture_paths(self):
        checks = [row for row in json.loads((ROOT/"assets/project.json").read_text())["checks"]
                  if row["id"] in ("RF-15", "RF-16", "RF-17")]
        for row in checks:
            row["args"][0] = str(Path("lab")/Path(row["args"][0]).relative_to("../../ee-rf/assets"))
            if row["id"] == "RF-16":
                row["sweep"] = MISSING
        lab = self.base/"lab"
        lab.mkdir()
        for name in ("feed.s2p", "match-loss.json"):
            shutil.copyfile(RF/name, lab/name)
        shutil.copytree(RF/"osl", lab/"osl")
        rows = self.requests(checks, 1)
        self.assertEqual(len(rows), 10)
        self.assertEqual({r["check_id"] for r in rows}, {"RF-16"})
        sources = {r["file"]: r["source_path"] for r in rows}
        self.assertEqual(sources.pop("feed.s2p"), "lab/feed.s2p")
        for name in ("open", "short", "load", "verify", "open_raw", "short_raw",
                     "load_raw", "verify_raw", "dut_raw"):
            self.assertEqual(sources[name+".s1p"], f"lab/osl/{name}.s1p")
