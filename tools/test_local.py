import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import regression
import local_check
import openems_check


class LocalTests(unittest.TestCase):
    def test_local_commands(self):
        default = dict(local_check.jobs(None))
        self.assertEqual(set(default), {"host", "openems", "kicad"})
        vm = dict(local_check.jobs("field"))
        self.assertEqual(vm["kicad"], default["kicad"])
        self.assertEqual(vm["linux"][-2:], ["make", "test"])
        self.assertEqual(vm["openems"][:5], ["limactl", "shell", "--workdir", "/repo", "field"])

    def test_missing_and_failure(self):
        for script in ("kicad_check.py", "openems_check.py"):
            with tempfile.TemporaryDirectory() as tmp:
                env = dict(os.environ, PATH=tmp, KICAD_CLI="missing-kicad")
                proc = subprocess.run([sys.executable, "-B", Path(__file__).with_name(script)],
                                      env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 3, proc.stderr)
                self.assertEqual(json.loads(proc.stdout)["status"], "missing")
        bad = local_check.execute("openems", [sys.executable, "-c", "print('not a report')"])
        self.assertEqual(bad["status"], "failed")

    def test_independent_suites(self):
        with tempfile.TemporaryDirectory() as tmp:
            folders = {}
            for name, body in (("broken", "self.fail('example')"), ("empty", None),
                               ("skipped", "self.skipTest('example')"), ("last", "print('hello')")):
                folder = Path(tmp)/name
                folder.mkdir()
                folders[name] = folder
                if body:
                    (folder/"test_same.py").write_text(
                        f"import unittest\nclass Example(unittest.TestCase):\n    def test_case(self): {body}\n")
            with tempfile.TemporaryFile(mode="w+") as log:
                result = regression.run(folders, log)
                log.seek(0)
                self.assertIn("AssertionError: example", log.read())
            self.assertEqual(result["failed_suites"], ["broken", "empty"])
            self.assertEqual(result["tests"], 3)
            self.assertEqual(result["skipped"], 1)
            self.assertEqual(result["suites"]["broken"]["failures"], ["test_same.Example.test_case"])
            self.assertEqual(result["suites"]["last"]["status"], "passed")

    def test_parallel_suites(self):
        with tempfile.TemporaryDirectory() as tmp:
            folders = {}
            for name, peer in (("first", "second"), ("second", "first")):
                folder = Path(tmp)/name
                folder.mkdir()
                folders[name] = folder
                (folder/"test_pair.py").write_text(f"""import unittest
import time
from pathlib import Path

class Pair(unittest.TestCase):
    def test_overlap(self):
        root = Path(__file__).resolve().parents[1]
        (root/'{name}.ready').touch()
        for _ in range(200):
            if (root/'{peer}.ready').exists():
                break
            time.sleep(.01)
        else:
            self.fail('peer did not start')
        if '{name}' == 'first':
            self.fail('intentional')
""")
            with tempfile.TemporaryFile(mode="w+") as log:
                result = regression.run(folders, log, jobs=10)
                log.seek(0)
                self.assertIn("AssertionError: intentional", log.read())
            self.assertEqual(list(result["suites"]), list(folders))
            self.assertEqual(result["jobs"], 2)
            self.assertGreater(result["wall_seconds"], 0)
            self.assertEqual(result["failed_suites"], ["first"])
            self.assertEqual(result["tests"], 2)

    def test_job_settings(self):
        with patch.dict(os.environ, TEST_JOBS="3"):
            commands = dict(local_check.jobs("field"))
            self.assertEqual(commands["linux"][-4:], ["env", "TEST_JOBS=3", "make", "test"])
            self.assertNotIn("TEST_JOBS=3", commands["openems"])
        for args in (["--jobs", "0"], ["--suite", "unknown"], []):
            proc = subprocess.run([sys.executable, "-B", regression.__file__, *args],
                                  env=dict(os.environ, TEST_JOBS="invalid"),
                                  text=True, capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")

    def test_mesh_shift_and_readback(self):
        row = dict(far_field=dict(peak_directivity_dbi=2, radiation_efficiency=1),
                   samples=241, minimum_hz=2e9, minimum_db=-15, maximum_db=-1, at_edge=False)
        pattern = dict(mean_directivity=1, peak_theta_deg=90, axial_suppression_db=20, inferred_peak_dbi=2)
        reader = dict(samples=241, minimum=-15, minimum_at=2e9)
        rows, patterns = {3: row, 4: row.copy()}, {3: pattern, 4: pattern.copy()}
        self.assertEqual(openems_check.verify(rows, patterns, reader), (0, []))
        rows[4]["minimum_hz"] *= 1.2
        reader["samples"] -= 1
        patterns[3]["peak_theta_deg"] = 0
        errors = openems_check.verify(rows, patterns, reader)[1]
        self.assertEqual(len(errors), 3)
