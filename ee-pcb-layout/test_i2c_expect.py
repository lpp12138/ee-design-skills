import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_i2c_decode import ASSETS, COMBINED, ROOT, VERIFY, trace


class ExpectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.plan = json.loads((ASSETS/"i2c-expect.json").read_text())

    def check_plan(self, code, data=None):
        (self.tmp/"plan.json").write_text(json.dumps(self.plan))
        (self.tmp/"trace.csv").write_text(data or trace([COMBINED]))
        p = subprocess.run([sys.executable, ROOT/"scripts/i2c.py", ASSETS/"i2c.json", "--vdd", "3.3",
                            "--scope", "trace.csv", "--max-gap-ns", "100", "--expect", "plan.json"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[-900:])
        if code == 2:
            self.assertNotIn("Traceback", p.stderr)
            return
        return json.loads(p.stdout)["expectation"]

    def test_read_mask(self):
        self.assertEqual(self.check_plan(0)["compared_count"], 1)
        read = self.plan[0][1]
        read.update(read=[0x51], masks=[0xF0])
        self.check_plan(0)
        read["masks"] = [0x0F]
        issue = self.check_plan(1)["issues"][0]
        self.assertEqual((issue["segment"], issue["byte"], issue["raw"]), (2,1,90))
        self.assertEqual((issue["expected"], issue["actual"]), (1,10))
        self.assertGreater(issue["at_s"], 78e-6)

    def test_structure_and_ack(self):
        self.plan[0][0] = dict(address=81, write=[19,20])
        self.plan[0][1] = dict(address=80, write=[90])
        self.assertEqual([i["field"] for i in self.check_plan(1)["issues"]],
                         ["address", "length", "value", "direction", "ack"])
        self.plan = [[dict(address=80, write=[], address_ack=False)]]
        self.check_plan(0,trace([[[(0xA0,False)]]]))
        self.assertEqual(self.check_plan(1)["issues"][0]["field"], "segments")
        self.assertEqual(self.check_plan(1)["issues"][1]["field"], "address_ack")

    def test_alignment_and_gaps(self):
        self.plan *= 2
        self.assertTrue(self.check_plan(3)["incomplete"])
        bad = [[(0xA0, True), (0x13, True)], COMBINED[1]]
        row = self.check_plan(3, trace([COMBINED,bad], missing=[800]))
        self.assertEqual((row["compared_count"], row["mismatches"]), (0,0))
        row = self.check_plan(1, trace([bad,COMBINED], missing=[1800]))
        self.assertEqual((row["compared_count"], row["mismatches"]), (1,1))
        self.assertTrue(row["incomplete"])
        row = self.check_plan(1, trace([COMBINED]*3))
        self.assertEqual(row["issues"][0]["field"], "transactions")

    def test_duplicate_key(self):
        from importlib.util import module_from_spec, spec_from_file_location
        spec = spec_from_file_location("i2c_expect", ROOT/"scripts/i2c_expect.py")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        path = self.tmp/"plan.json"
        path.write_text('[[{"address":80,"read":[1],"read":[2]}]]')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            module.load_plan(path)

    def test_invalid_plan(self):
        for bad in (dict(address=True, read=[]),dict(address=80, read=[1], masks=[]),
                    dict(address=80, write=[0], masks=[0]),dict(address=80, read=[256]),
                    dict(address=80, read=[1], address_ack=False),dict(address=80, write=[], read=[]),
                    dict(address=80, read=[1], mask=[0]),dict(address=80, read=[1], last_ack=1)):
            self.plan = [[bad]]
            self.check_plan(2)

    def test_changed_criteria_same_path(self):
        spec = json.loads((VERIFY/"assets/i2c-expect.json").read_text())
        args = spec["checks"][0]["args"]
        args[0], args[2], args[-1] = str(ASSETS/"i2c.json"), str(ASSETS/"i2c-read.csv"), "plan.json"
        (self.tmp/"project.json").write_text(json.dumps(spec))
        for name, mask, code in (("before",255,1), ("after",240,0)):
            self.plan[0][1].update(read=[0x51], masks=[mask])
            (self.tmp/"plan.json").write_text(json.dumps(self.plan))
            p = subprocess.run([sys.executable, VERIFY/"scripts/project.py", "project.json", "--out", name],
                               cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        self.assertIn("原值 0x5A，掩码 0xFF", (self.tmp/"before.md").read_text())
        p = subprocess.run([sys.executable, VERIFY/"scripts/compare.py", "before.json","after.json",
                            "--out","diff"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(json.loads(p.stdout)["changed"], 1, p.stderr)
