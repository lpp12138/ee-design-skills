import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "scripts/compare.py"


def report(ids, omitted=None, status="within"):
    data = dict(title="revision", results=[
        dict(spec=dict(id=key), status=status, metrics=[], incomplete=False) for key in ids])
    if omitted is not None:
        data["scope"] = dict(requested=ids, dependencies=[], omitted=omitted,
                             total=len(ids) + len(omitted))
    return data


class CompareScopeTests(unittest.TestCase):
    def diff(self, before, after, code=3):
        with tempfile.TemporaryDirectory() as tmp:
            for path, data in (("a.json", before), ("b.json", after)):
                Path(tmp, path).write_text(json.dumps(data))
            proc = subprocess.run([sys.executable, SCRIPT, "a.json", "b.json", "--out", "diff"],
                                  cwd=tmp, capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
            if not proc.stdout:
                self.assertIn("omitted check IDs", proc.stderr)
                return
            result = json.loads(Path(tmp, "diff.json").read_text())
            self.assertEqual(result["exit_code"], code)
            self.assertEqual(result["counts"], json.loads(proc.stdout))
            if "not_run" in result["counts"]:
                self.assertIn("本次未对比", Path(tmp, "diff.md").read_text())
            return result

    def test_matching_subsets(self):
        subset = report(["A"], ["B"])
        for other in (subset, report(["A", "B"])):
            for first, second in ((subset, other), (other, subset)):
                result = self.diff(first, second)
                self.assertEqual(result["counts"], dict(stable=1, not_run=1))
                skipped = result["results"][1]
                self.assertEqual(skipped["id"], "B")
                self.assertEqual(skipped["metrics"], [])
                self.assertNotIn("observations", skipped)

    def test_true_addition_and_removal(self):
        result = self.diff(report(["A", "B", "old"], ["C"]),
                           report(["A", "C", "new"], ["B"]))
        self.assertEqual(result["counts"], dict(stable=1, removed=1, added=1, not_run=2))

    def test_status_precedence(self):
        for status, code in (("outside", 1), ("error", 2)):
            result = self.diff(report(["A"], ["B"]), report(["B"], ["A"], status), code)
            self.assertEqual(result["counts"], dict(not_run=2))

    def test_no_omissions(self):
        self.assertEqual(self.diff(report(["A"]), report(["A"], []), 0)["counts"], dict(stable=1))

    def test_contradictory_omissions(self):
        self.assertIsNone(self.diff(report(["A"]), report(["A"], ["A"]), 2))
