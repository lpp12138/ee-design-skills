import csv
import json
import math
import struct
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
RF = ROOT.parent/"ee-rf/assets"


class IQRetestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.plan = json.loads((RF/"iq-sweep.json").read_text())
        for item in [self.plan["calibration"], *self.plan["targets"]]:
            for field in ("capture","config"):
                if field in item:
                    item[field] = str(RF/item[field])
        self.project = json.loads((ROOT/"assets/iq-sweep.json").read_text())
        self.spec = self.project["checks"][0]
        self.spec["args"] = ["sweep.json"]

    def run_project(self, code):
        (self.base/"sweep.json").write_text(json.dumps(self.plan))
        (self.base/"plan.json").write_text(json.dumps(self.project))
        p = subprocess.run([sys.executable,ROOT/"scripts/project.py","plan.json","--out","review"],
                           cwd=self.base,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        return json.loads((self.base/"review.json").read_text())

    def export(self, code=0, iq=True):
        args = ["--iq"] if iq else []
        p = subprocess.run([sys.executable,ROOT/"scripts/retest.py","review.json",*args,"--out","list.csv"],
                           cwd=self.base,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout)
        if code != 2:
            with (self.base/"list.csv").open(newline="") as stream:
                return json.loads(p.stdout), list(csv.DictReader(stream))

    def test_missing_and_failed_without_live_plan(self):
        result = self.run_project(1)
        (self.base/"sweep.json").unlink()
        summary,rows = self.export()
        self.assertEqual(summary["requests"],2)
        missing,failed = rows
        self.assertEqual((missing["offset_hz"],missing["reason"],missing["source_path"]),
                         ("126250","missing_capture",""))
        self.assertEqual((failed["reason"],failed["source_path"]),("outside_limit",str(RF/"iq-edge.csv")))
        self.assertEqual(failed["calibration_sha256"],result["results"][0]["data"]["criteria"]["calibration_sha256"])
        self.assertEqual(failed["samples"],"253")
        self.export(2)

    def test_calibration_not_repeated(self):
        self.plan["max_condition"] = 1.01
        self.run_project(3)
        summary,rows = self.export(3)
        self.assertEqual(summary["unresolved"]["IQ-SWEEP"],"invalid_iq_calibration")
        self.assertEqual([(r["stage"],r["offset_hz"]) for r in rows],
                         [("calibration","73125"),("verification","126250")])

    def test_uncertainty_and_negative_offset(self):
        self.plan["verification"]["ratio_error_pct"] = 1
        self.run_project(1)
        _,rows = self.export()
        self.assertEqual((rows[0]["reason"],rows[0]["offset_hz"]),("uncertainty","-126250"))
        self.assertEqual(len(rows),3)

    def test_gap_across_dc(self):
        self.plan["targets"] = self.plan["targets"][:2]
        self.spec["sweep"] = dict(max_gap_hz=130000)
        result = self.run_project(3)
        _,rows = self.export()
        hz = sorted(result["results"][0]["coverage"]["hz"]+[float(r["hz"]) for r in rows])
        self.assertNotIn(2400000000,hz)
        self.assertTrue(all(0 < b-a <= 130000 for a,b in zip(hz,hz[1:])))
        self.assertEqual(sum(r["reason"]=="gap" for r in rows),2)

    def test_sigmf_calibration_and_channel_provenance(self):
        meta = self.base/"radio.sigmf-meta"
        meta.write_text(json.dumps({"global":{"core:version":"1.2.0","core:datatype":"ci16_le",
                             "core:num_channels":2,"core:sample_rate":1e6},
                             "captures":[{"core:sample_start":0,"core:frequency":2400000000}]}))
        with meta.with_suffix(".sigmf-data").open("wb") as stream:
            for n in range(260):
                t = 2*math.pi*(-126250)*n/1e6
                stream.write(struct.pack("<hhhh",0,0,32767 if n==10 else round(10000*math.cos(t)),
                                         round(10400*math.sin(t+.035))))
        self.plan["targets"][0].update(capture=meta.name,
            sigmf=dict(start=8,count=250,channel=1,volts_per_unit=1e-5))
        self.run_project(1)
        _,rows = self.export()
        first = rows[0]
        self.assertEqual(first["reason"],"rail_samples+residual")
        self.assertEqual((first["dataset"],first["channel"],first["capture"],first["first_index"],
                          first["samples"]),("radio.sigmf-data","1","0","8","250"))

    def test_impossible_and_generic(self):
        self.spec["sweep"] = dict(required_hz=[2400000000,2400500000])
        self.run_project(1)
        summary,rows = self.export(3)
        self.assertEqual(summary["unresolved"]["IQ-SWEEP"],"invalid_tone_frequency")
        self.assertEqual(len(rows),2)
        summary,rows = self.export(3,False)
        self.assertEqual(summary["unresolved"]["IQ-SWEEP"],"use_iq_mode")
        self.assertFalse(rows)
