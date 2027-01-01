import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class ProjectChain(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.plan = json.loads((ASSETS/"backdrill-project.json").read_text())
        self.section, self.model, self.check = self.plan["checks"]
        self.section["args"] = [str((ASSETS/p).resolve()) if p.startswith("../") else p
                                for p in self.section["args"]]

    def execute(self, code=0):
        src = self.tmp/"plan.json"
        src.write_text(json.dumps(self.plan))
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", src, "--only", "READBACK",
                               "-j", "3", "--out", "report"], cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        report = json.loads((self.tmp/"report.json").read_text())
        self.summary = (self.tmp/"report.md").read_text()
        self.assertEqual(set(report["scope"]["dependencies"]), {"MODEL", "SECTION"})
        return {r["spec"]["id"]: r for r in report["results"]}

    def test_reverse_and_readback(self):
        self.plan["checks"].reverse()
        rows = self.execute()
        self.assertTrue(all(r["status"] == "within" for r in rows.values()))
        self.assertIn("# Hz S RI R 50", rows["MODEL"]["export_s4p"])
        data = rows["READBACK"]["data"]
        self.assertEqual(data["file"], "MODEL")
        self.assertEqual(data["ports"], [1, 2, 3, 4])
        self.assertAlmostEqual(data["readback_delta_db"], 0)
        self.assertIn("导出组合 low_high", self.summary)

    def test_missing_leg_does_not_reuse_previous_export(self):
        self.execute()
        args = self.section["args"]
        i = args.index("--sections")+1
        partial = self.tmp/"partial.csv"
        partial.write_text("\n".join(Path(args[i]).read_text().splitlines()[:2]))
        args[i] = str(partial)
        rows = self.execute(3)
        self.assertTrue(all(r["status"] == "incomplete" for r in rows.values()))
        self.assertNotIn("export_s4p", rows["MODEL"])
        self.assertNotIn("data", rows["READBACK"])
        self.assertIn("缺少配对切片", self.summary)

    def test_port_order_and_output_conflicts(self):
        self.check["args"].extend(["--ports", "1", "3", "2", "4"])
        self.assertIn("requires --ports", self.execute(2)["READBACK"]["error"])
        self.model["args"].append("--touchstone=other.s4p")
        rows = self.execute(2)
        self.assertEqual(rows["READBACK"]["status"], "error")
        self.assertFalse((self.tmp/"other.s4p").exists())

    def test_center_export_has_own_reference_and_partial_band(self):
        self.model["args"][-1] = "center"
        rows = self.execute()
        self.assertAlmostEqual(rows["READBACK"]["data"]["readback_delta_db"], 0)
        self.assertNotEqual(rows["MODEL"]["data"]["max_scd_db"], rows["READBACK"]["data"]["max_scd_db"])
        self.check["args"].extend(["--hi", "15e9"])
        rows = self.execute(3)
        self.assertIsNone(rows["READBACK"]["data"]["readback_delta_db"])

    def test_upstream_error(self):
        self.section["args"][0] = "missing.kicad_pcb"
        rows = self.execute(2)
        self.assertTrue(all(r["status"] == "error" for r in rows.values()))
        self.assertNotIn("export_s4p", rows["MODEL"])

    def test_external_comparison_on_generated_model(self):
        rows = self.execute()
        external = self.tmp/"external.s4p"
        external.write_text(rows["MODEL"]["export_s4p"])
        self.check["args"].extend(["--compare", str(external), "--compare-ports", "1", "2", "3", "4",
                                   "--max-vector-error", ".01"])
        result = self.execute()["READBACK"]["data"]
        self.assertEqual(result["comparison"]["compared"], 291)
        self.assertIn("外部对照 external.s4p，覆盖 291/291 点", self.summary)
        self.check["args"][-6:-2] = ["2", "1", "4", "3"]
        result = self.execute(1)["READBACK"]["data"]
        self.assertGreater(result["comparison"]["violations"], 0)
        self.assertEqual(result["readback_delta_db"], 0)
