import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"
NS = "{http://www.w3.org/2000/svg}"


class PlotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.plan = json.loads((ASSETS/"iq-sweep.json").read_text())
        for item in [self.plan["calibration"], *self.plan["targets"]]:
            for key in ("capture","config"):
                if key in item:
                    item[key] = str(ASSETS/item[key])
        self.output = self.tmp/"review.svg"

    def plot(self, code):
        plan = self.tmp/"plan.json"
        plan.write_text(json.dumps(self.plan))
        p = subprocess.run(["uv","run",ROOT/"scripts/iq_sweep.py",plan,"--svg",self.output],
                           text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-400:])
        if code == 2:
            self.assertFalse(p.stdout)
            return
        report = json.loads(p.stdout)
        tree = ET.parse(self.output).getroot()
        groups = tree.findall(NS+"g")
        self.assertEqual(len(groups),len(report["criteria"]["offsets_hz"]))
        self.assertFalse(tree.findall(".//"+NS+"polyline"))
        self.assertNotIn(str(self.tmp),self.output.read_text())
        return groups

    def test_fixture_bounds_and_overwrite(self):
        groups = self.plot(1)
        self.assertEqual([g.get("data-state") for g in groups],["within","missing","over"])
        self.assertEqual([len(g.findall(NS+"circle")) for g in groups],[2,0,2])
        self.assertEqual(groups[2].find(NS+"text").text,"2.25%")
        self.assertEqual(groups[0].find(NS+"text").text,"0.162%")
        previous = self.output.read_bytes()
        self.plot(2)
        self.assertEqual(self.output.read_bytes(),previous)

    def test_missing_only_and_crowded(self):
        self.plan["targets"] = [dict(offset_hz=x) for x in [-25000,1000,1001,1002,1003,25000]]
        groups = self.plot(3)
        self.assertFalse(any(g.findall(NS+"circle") for g in groups))
        self.assertFalse(groups[2].findall(NS+"text"))

    def test_uncertain_estimate_vs_invalid_matrix(self):
        self.plan["targets"] = self.plan["targets"][:1]
        self.plan["verification"]["ratio_error_pct"] = 1
        point, = self.plot(3)
        self.assertEqual(point.get("data-state"),"unconfirmed")
        self.assertEqual(len(point.findall(NS+"circle")),2)
        self.assertIn("uncertainty",point.find(NS+"title").text)
        self.output.unlink()
        self.plan["max_condition"] = 1.001
        point, = self.plot(3)
        self.assertEqual(len(point.findall(NS+"circle")),1)
        self.assertIn("ill_conditioned",point.find(NS+"title").text)
