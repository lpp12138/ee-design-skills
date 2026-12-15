import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"scripts"))
import project
sys.path.pop(0)


class ParallelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_bounded_workers_and_plan_order_after_error(self):
        checks = [dict(id=k, tool="loop") for k in ("slow", "bad", "next", "last")]
        lock = threading.Lock()
        pair = threading.Barrier(2, timeout=5)
        continued = threading.Event()
        finished = []
        active = peak = 0

        def worker(item, directory, output=None, inputs=None, previous=None, **kwargs):
            nonlocal active, peak
            key = item["id"]
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                if key in ("slow", "bad"):
                    pair.wait()
                # A third check must run after the error while the first is still active.
                if key == "slow":
                    self.assertTrue(continued.wait(5))
                with lock:
                    finished.append(key)
                if key in ("next", "last"):
                    continued.set()
                return dict(spec=item, status="error" if key == "bad" else "within")
            finally:
                with lock:
                    active -= 1

        with patch.object(project, "run_one", worker):
            rows = project.run_plan(checks, self.tmp, jobs=2)
        self.assertEqual(peak, 2)
        self.assertEqual(finished[0], "bad")
        self.assertEqual([r["spec"] for r in rows], checks)
        self.assertEqual([r["status"] for r in rows], ["within", "error", "within", "within"])

    def test_shared_feed_runs_once_before_both_consumers(self):
        checks = [dict(id="first", tool="match_loss", input_from="source"),
                  dict(id="source", tool="feed"),
                  dict(id="second", tool="match_loss", input_from="source")]
        ready = threading.Event()
        calls = []
        lock = threading.Lock()

        def worker(item, directory, output=None, inputs=None, previous=None, **kwargs):
            with lock:
                calls.append(item["id"])
            if item["tool"] == "feed":
                self.assertEqual(output.suffix, ".s1p")
                output.write_text("fresh sample")
                ready.set()
                return dict(spec=item, status="outside")
            self.assertTrue(ready.is_set())
            self.assertEqual(previous["source"]["status"], "outside")
            self.assertEqual(inputs["source"].read_text(), "fresh sample")
            return dict(spec=item, status="within")

        with patch.object(project, "run_one", worker):
            rows = project.run_plan(checks, self.tmp, jobs=2)
        self.assertEqual(calls[0], "source")
        self.assertCountEqual(calls, ["source", "first", "second"])
        self.assertEqual([r["spec"] for r in rows], checks)
        self.assertEqual([r["status"] for r in rows], ["within", "outside", "within"])

    def test_zero_jobs_rejected(self):
        plan = self.tmp/"plan.json"
        plan.write_text(json.dumps({"checks": [dict(id="one", tool="loop")]}))
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", plan,
                               "--out", "board", "--jobs", "0"],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertRegex(proc.stderr.lower(), r"error: .*?(worker|jobs)")
        self.assertNotIn("unrecognized arguments", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.tmp/"board.json").exists())


class DeadlineTests(unittest.TestCase):
    def test_extraction_and_delay_share_limit(self):
        item = dict(id="trace", tool="delay", routes=dict(board="board.kicad_pcb", config="paths.json"))
        # At t=12 the extraction has finished. No time remains for the second process.
        with patch.object(project, "monotonic", side_effect=[10, 10, 10.5, 12]), \
                patch.object(project.subprocess, "Popen") as spawn:
            process = spawn.return_value.__enter__.return_value
            process.communicate.return_value = ("extracted", "")
            process.returncode = 0
            row = project.run_one(item, ROOT, timeout=2)
        self.assertTrue(row["timed_out"])
        self.assertEqual(row["routes_csv"], "extracted")
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(row["status"], "error")

    def test_invalid_override_is_local(self):
        for value in (None, False, 0, -3, "1", 10**400):
            with self.subTest(value=value):
                item = dict(id="row", tool="loop", timeout_s=value)
                row = project.run_one(item, ROOT, timeout=5)
                self.assertIn("timeout_s", row["error"])
                self.assertNotIn("timed_out", row)

    def test_timed_out_producer_blocks_only_its_consumer(self):
        checks = [dict(id="loss", tool="match_loss", input_from="feed"),
                  dict(id="feed", tool="feed", timeout_s=.001)]
        with patch.object(project, "monotonic", side_effect=[0, 1]):
            child, parent = project.run_plan(checks, ROOT, jobs=2)
        self.assertTrue(parent["timed_out"])
        self.assertNotIn("timed_out", child)
        self.assertIn("Cannot use feed", child["error"])
