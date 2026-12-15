import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SWEEP = str(ROOT.parent / "ee-power-emi/assets/loop.csv")


class TimeoutProcessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                        MARKERS=str(self.root), TMPDIR=str(self.scratch))

    def execute(self, checks, *args, prefix="board", code=2):
        (self.root / "plan.json").write_text(json.dumps(dict(checks=checks)))
        proc = subprocess.run([sys.executable, ROOT / "scripts/project.py", "plan.json",
                               "--out", prefix, *args], env=self.env, cwd=self.root,
                              timeout=15, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return proc

    def valid(self, key):
        return dict(id=key, tool="loop", args=[SWEEP, "--min-pm-deg", "5"])

    @unittest.skipUnless(os.name == "posix", "POSIX simulator process groups")
    def test_deadlines_terminate_simulators_and_allow_rerun(self):
        fake = self.root / "ngspice"
        fake.write_text("""#!/usr/bin/env python3
import os, signal, sys, time
from pathlib import Path
marker = Path(os.environ["MARKERS"]) / (Path(sys.argv[-1]).stem + ".marker")
def stop(*args):
    marker.write_text("stopped")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
marker.write_text("running")
time.sleep(20)
""")
        fake.chmod(0o755)
        checks = [dict(id="custom", tool="loop", args=["custom.cir"], timeout_s=2.5),
                  dict(id="default", tool="loop", args=["default.cir"]),
                  self.valid("independent")]
        proc = self.execute(checks, "--timeout", "2", "-j", "2", "--progress")
        finished = {e["id"]: e for e in map(json.loads, proc.stderr.splitlines()) if e["state"] != "started"}
        self.assertEqual(set(finished), {"custom", "default", "independent"})
        self.assertNotIn("timed_out", finished["independent"])
        for key in ("custom", "default"):
            self.assertTrue(finished[key]["timed_out"])
            self.assertGreaterEqual(finished[key]["elapsed_s"], finished[key]["timeout_s"])
        self.assertEqual(json.loads(proc.stdout), {"error": 2, "within": 1})
        prior = self.root / "board.json"
        rows = json.loads(prior.read_text())["results"]
        for row, limit in zip(rows[:2], (2.5, 2)):
            marker = self.root / (row["spec"]["id"] + ".marker")
            self.assertEqual(marker.read_text(), "stopped")
            self.assertEqual(row["status"], "error")
            self.assertIs(row["timed_out"], True)
            self.assertEqual(row["timeout_s"], limit)
            self.assertIn("timed out", row["error"].lower())
        self.assertEqual(rows[2]["status"], "within")
        self.assertIn("timed out", (self.root / "board.md").read_text().lower())

        self.execute([self.valid(item["id"]) for item in checks], "--rerun-from", prior,
                     prefix="retry", code=0)
        retry = json.loads((self.root / "retry.json").read_text())
        self.assertEqual(retry["counts"], {"within": 2})
        self.assertEqual(retry["scope"]["omitted"], ["independent"])
        self.assertTrue(all(not r.get("timed_out") for r in retry["results"]))

    def test_invalid_cli_timeout(self):
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value):
                proc = self.execute([self.valid("ok")], "--timeout", value)
                self.assertIn("timeout", proc.stderr.lower())
                self.assertFalse((self.root / "board.json").exists())
