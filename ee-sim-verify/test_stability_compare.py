import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class StabilityComparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = (ROOT.parent/"ee-rf/assets/amplifier.s2p").read_text().splitlines()

    def execute(self, tool, args, name, code):
        p = subprocess.run([sys.executable,ROOT/f"scripts/{tool}.py",*args,"--out",name],
                           cwd=self.base,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        return json.loads((self.base/f"{name}.json").read_text())["results"][0]

    def run_pair(self, b, code, args=(), old=None, new_code=None):
        plan = dict(title="Synthetic",checks=[dict(id="amp",name="amp",tool="stability",
                    args=["amp.s2p","--source-max","1","--load-max","1",*args],
                    source="same limits",evidence="fixture",
                    metrics=[dict(path="violations",label="violations",max=0)])])
        (self.base/"plan.json").write_text(json.dumps(plan))
        for name,lines,rc in (("a",old or self.source,1),("b",b,code if new_code is None else new_code)):
            (self.base/"amp.s2p").write_text("\n".join(lines)+"\n")
            self.execute("project",["plan.json"],name,rc)
        return self.execute("compare",["a.json","b.json"],"comparison",code)

    def test_missed_failure(self):
        row = self.run_pair(self.source[:2]+self.source[3:],3,new_code=0)
        self.assertEqual(row["change"],"changed")
        self.assertIn("frequency_grid",row["changes"])
        audit = row["stability"]
        self.assertEqual(audit["removed_hz"],[1e8])
        self.assertFalse(audit["comparable"])
        for key in ("overall","bounded","unconditional"):
            self.assertEqual(audit["criteria"][key],{"unmeasured_hz":[1e8]})
        self.assertIn("旧失败点未复测",(self.base/"comparison.md").read_text())

    def test_migrating_failure_unchanged_count(self):
        lines = self.source.copy()
        lines[2] = self.source[3].replace("900 ","100 ",1)
        lines[3] = self.source[2].replace("100 ","900 ",1)
        row = self.run_pair(lines,1)
        self.assertEqual(row["change"],"persistent")
        self.assertEqual(row["metrics"][0]["value_delta"],0)
        for key in ("overall","bounded","unconditional"):
            result = row["stability"]["criteria"][key]
            self.assertEqual(result["regressed_hz"],[9e8])
            self.assertEqual(result["resolved_hz"],[1e8])
            self.assertEqual(result["persistent_hz"],[])

    def test_mu_reason_change_keeps_primary_failure(self):
        lines = self.source.copy()
        lines[2] = lines[3].replace("900 ","100 ",1)
        row = self.run_pair(lines,1,["--min-mu","2"])
        groups = row["stability"]["criteria"]
        self.assertIn(1e8,groups["overall"]["persistent_hz"])
        self.assertIn(1e8,groups["mu_floor"]["regressed_hz"])
        self.assertIn(1e8,groups["unconditional"]["resolved_hz"])

    def test_incomplete_suppresses_transitions(self):
        row = self.run_pair(self.source,1,["--max-gap-hz","1e8"])
        self.assertEqual(row["change"],"unknown")
        self.assertFalse(row["stability"]["comparable"])
        self.assertNotIn("persistent_hz",row["stability"]["criteria"]["overall"])
