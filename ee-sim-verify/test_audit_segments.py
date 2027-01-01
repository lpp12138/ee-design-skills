import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        with (self.base/"requests.csv").open("w",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow("check_id report stage file hz reason source_path".split())
            for report in ("a","b"):
                for hz in ("1200000000","1500000000","2100000000"):
                    writer.writerow(["RF",report,"input","amp.s2p",hz,"gap",report+"/amp.s2p"])
        self.segment("requests.csv","plan.csv")
        self.observed = (ROOT/"assets/segment-readback.csv").read_text()

    def segment(self,requests,output):
        p = subprocess.run([sys.executable,ROOT/"scripts/segments.py",requests,"--out",output,
                            "--max-segments","16","--max-points","201"],cwd=self.base,
                           text=True,capture_output=True)
        self.assertEqual(p.returncode,0,p.stderr)
        return json.loads(p.stdout)

    def verify(self,raw,code,*args):
        (self.base/"capture.csv").write_text(raw)
        p = subprocess.run([sys.executable,ROOT/"scripts/audit_segments.py","plan.csv","capture.csv",*args],
                           cwd=self.base,text=True,capture_output=True)
        self.assertEqual(p.returncode,code,p.stdout or p.stderr)
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_replay_missing_and_repair(self):
        result = self.verify(self.observed,3,"--tolerance-hz","0.1","--retry","retry.csv")
        self.assertEqual(result["matched"],5)
        self.assertEqual(result["missing"],[dict(batch=2,segment=1,hz="1500000000")])
        self.assertEqual(result["batches"][0]["worst"]["delta_hz"],"0.1")
        self.assertEqual(self.segment("retry.csv","next.csv")["spots"],1)
        with (self.base/"next.csv").open() as stream:
            row, = csv.DictReader(stream)
            self.assertEqual((row["report"],row["source_path"],row["start_hz"]),("b","b/amp.s2p","1500000000"))
        fixed = self.observed.replace("2,2,","2,1,1500000000\n2,2,")
        self.assertEqual(self.verify(fixed,0,"--tolerance-hz","0.1")["matched"],6)

    def test_duplicate_out_of_order_extra_and_wrong_batch(self):
        result = self.verify("batch,hz\n1,1500000000\n1,1200000000\n1,1500000000\n1,1700000000\n3,10\n",1)
        self.assertEqual({r["reason"] for r in result["issues"]},
                         {"out_of_order","duplicate","unexpected","unknown_batch"})
        self.assertEqual(result["matched"],2)

    def test_wrong_source_and_segment(self):
        raw = ("batch,segment,hz,report\n1,1,1200000000,b\n1,2,1500000000,a\n"
               "2,3,2100000000,b\n2,1,1200000000,b\n")
        result = self.verify(raw,1)
        self.assertEqual({r["reason"] for r in result["issues"]},
                         {"wrong_source","wrong_segment","unknown_segment"})
        self.assertEqual(result["matched"],1)
        self.assertEqual(len(result["missing"]),5)

    def test_strict_tolerance_and_invalid_input(self):
        self.assertEqual(self.verify(self.observed,1)["matched"],4)
        for tol in ("150000000","nan","-1"):
            self.verify(self.observed,2,"--tolerance-hz",tol)
        for raw in ("batch,hz,hz\n","batch,hz\n1,inf\n","batch,hz\n1\n"):
            self.verify(raw,2)
        self.assertEqual(len(self.verify("batch,hz\n",3)["missing"]),6)

    def test_invalid_segment_and_no_clobber(self):
        plan = self.base/"plan.csv"
        text = plan.read_text()
        self.verify(self.observed,2,"--retry","plan.csv")
        self.assertEqual(plan.read_text(),text)
        plan.write_text(text.replace("300000000","300000001"))
        self.verify(self.observed,2,"--retry","retry.csv")
        self.assertFalse((self.base/"retry.csv").exists())

    def test_automatic_recovery_preserves_original_identity(self):
        self.verify(self.observed,3,"--tolerance-hz","0.1","--retry","retry.csv")
        self.segment("retry.csv","next.csv")
        extra = ROOT/"assets/segment-supplement.csv"
        args = ("--tolerance-hz","0.1","--supplement","next.csv",extra)
        result = self.verify(self.observed,0,*args)
        self.assertEqual((result["matched"],result["missing"]),(6,[]))
        hit, = result["supplements"][0]["restored"]
        self.assertEqual((hit["batch"],hit["retry_batch"],hit["delta_hz"]),(2,1,"-0.05"))
        self.assertEqual(result["batches"][1]["worst"],hit)
        self.assertEqual(result["batches"][1]["matched"],3)
        self.verify(self.observed,2,*args,"--supplement","next.csv",extra)
        p = self.base/"next.csv"
        p.write_text(p.read_text().replace("b/amp.s2p","a/amp.s2p"))
        self.verify(self.observed,2,*args,"--retry","invalid.csv")
        self.assertFalse((self.base/"invalid.csv").exists())

    def test_partial_rounds_and_segment_renumbering(self):
        capture = self.observed.replace("2,2,2100000000\n","")
        opts = ["--tolerance-hz","0.1"]
        self.verify(capture,3,*opts,"--retry","missing.csv")
        self.segment("missing.csv","first.csv")
        (self.base/"partial.csv").write_text("batch,segment,hz\n1,1,2100000000\n")
        opts += ["--supplement","first.csv","partial.csv"]
        report = self.verify(capture,3,*opts,"--retry","remaining.csv")
        self.assertEqual(report["missing"],[dict(batch=2,segment=1,hz="1500000000")])
        self.assertEqual(report["supplements"][0]["restored"][0]["segment"],2)
        self.segment("remaining.csv","second.csv")
        result = self.verify(capture,0,*opts,"--supplement","second.csv",ROOT/"assets/segment-supplement.csv")
        self.assertEqual([s["missing"] for s in result["supplements"]],[1,0])

    def test_issues_survive_supplement(self):
        raw = self.observed+"3,1,2100000000\n"
        self.verify(raw,1,"--tolerance-hz","0.1","--retry","missing.csv")
        self.segment("missing.csv","next.csv")
        (self.base/"dup.csv").write_text("batch,hz\n1,1500000000\n1,1500000000\n")
        result = self.verify(raw,1,"--tolerance-hz","0.1","--supplement","next.csv","dup.csv")
        self.assertEqual(result["matched"],6)
        self.assertEqual([i["reason"] for i in result["issues"]],["unknown_batch","duplicate"])
        self.assertEqual(result["issues"][1]["supplement"],1)
