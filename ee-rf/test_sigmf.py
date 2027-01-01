import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
VERIFY = ROOT.parent/"ee-sim-verify"


class SigMFTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.meta = self.folder/"capture.sigmf-meta"
        self.data = self.meta.with_suffix(".sigmf-data")
        self.profile = self.folder/"config.json"
        self.cfg = dict(impedance_ohm=50, voltage="rms", window="rect", segment_samples=8,
                        overlap_samples=0, sigmf=dict(volts_per_unit=.01))
        self.g = {"core:version": "1.2.0", "core:datatype": "ci16_be", "core:sample_rate": 8000}
        self.captures = [{"core:sample_start": 0, "core:frequency": 100000}]
        self.payload = b"".join(struct.pack(">hh", i, q)
                                for i,q in [(100,0),(0,100),(-100,0),(0,-100)]*2)
        self.data.write_bytes(self.payload)

    def save(self):
        self.meta.write_text(json.dumps({"global":self.g, "captures": self.captures, "annotations":[]}))
        self.profile.write_text(json.dumps(self.cfg))

    def check(self, code=0, extra=()):
        self.save()
        p = subprocess.run(["uv", "run", ROOT/"scripts/iq.py", self.meta, self.profile, *extra],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr)
        if code == 2:
            self.assertFalse(p.stdout)
            self.assertNotIn("Traceback", p.stderr)
            return
        return json.loads(p.stdout)

    def test_selection_and_endian(self):
        self.g["core:num_channels"] = 2
        self.captures.append({"core:sample_start": 8, "core:frequency": 200000})
        self.data.write_bytes(bytes(16*8)+b"".join(bytes(4)+self.payload[i:i+4] for i in range(0,32,4)))
        self.check(2)
        self.cfg["sigmf"].update(capture=1, channel=1, start=8, count=8)
        result = self.check()
        self.assertEqual(result["first_index"], 16)
        self.assertEqual(result["peak_hz"], 202000)
        self.assertAlmostEqual(result["weighted_power_mw"], 20)
        self.cfg["sigmf"].update(capture=0, start=1)
        self.check(2)

    def test_unsigned_and_floating(self):
        self.g["core:datatype"] = "cu8"
        self.data.write_bytes(bytes([128,228]*8))
        self.check(2)
        self.cfg["sigmf"]["zero_code"] = 128
        self.assertAlmostEqual(self.check()["weighted_power_mw"], 20)
        self.g["core:datatype"] = "cf32_le"
        self.data.write_bytes(struct.pack("<ff",0.25,0)*8)
        self.cfg["sigmf"] = {"volts_per_unit": 1}
        self.assertAlmostEqual(self.check()["weighted_power_mw"], 1.25)

    def test_corruption_and_protection(self):
        self.check(2, ["--csv", self.data])
        self.assertEqual(self.data.read_bytes(), self.payload)
        self.data.write_bytes(self.payload[:-1])
        self.check(2)
        self.data.write_bytes(self.payload)
        self.cfg["center_hz"] = 200000
        self.check(2)
        del self.cfg["center_hz"]
        self.g["core:sha512"] = "0"*128
        self.check(2)
        del self.g["core:sha512"]
        self.g["core:datatype"] = "ri16_be"
        self.check(2)

    def test_rail_warning_reaches_consumer(self):
        self.data.write_bytes(struct.pack(">h",32767)+self.payload[2:])
        self.assertEqual(self.check(3)["sigmf"]["rail_samples"], 1)
        checks = [{"id":"source", "tool":"iq", "args":[self.meta.name, self.profile.name]},
                  {"id":"tx", "tool":"spectrum", "input_from":"source", "args":["bands.json"]}]
        (self.folder/"bands.json").write_text(json.dumps(dict(main_hz=[96000,104000],
            span_hz=[96000,104000], max_bin_hz=1000, max_obw_hz=8000)))
        (self.folder/"plan.json").write_text(json.dumps({"checks":checks}))
        p = subprocess.run([sys.executable, VERIFY/"scripts/project.py", "plan.json", "--out", "report"],
                           cwd=self.folder, text=True, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertEqual(json.loads(p.stdout), {"incomplete": 2})
        self.assertIn("上游采样待复核", (self.folder/"report.md").read_text())

    def test_roundtrip(self):
        out = self.folder/"demo"
        subprocess.run([sys.executable, ROOT/"scripts/iq_example.py", out], check=True)
        p = subprocess.run(["uv", "run", ROOT/"scripts/iq.py", out/"tx.sigmf-meta",
                            ROOT/"assets/iq-sigmf.json"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        row = json.loads(p.stdout)
        self.assertTrue(row["sigmf"]["sha512_verified"])
        self.assertEqual(row["peak_hz"], 2400200000)
        self.assertAlmostEqual(row["power_dbm"], 10*math.log10(1.0011), delta=.001)
