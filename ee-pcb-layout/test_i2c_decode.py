import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
VERIFY = ROOT.parent / "ee-sim-verify"
COMBINED = [[(0xA0, True), (0x12, True)], [(0xA1, True), (0x5A, False)]]


def trace(transactions, missing=()):
    # Units of 100 ns, 200 ns ramps with a measured midpoint.
    clock = data = 1
    rows = ["time_s,scl_v,sda_v"]
    tick = 0

    def emit(count, c=None, d=None):
        nonlocal tick, clock, data
        for _ in range(count):
            if tick not in missing:
                rows.append(f"{tick*100}e-9,{clock*3.3:g},{data*3.3:g}")
            if c is not None:
                clock += max(-0.5, min(0.5, c-clock))
            if d is not None:
                data += max(-0.5, min(0.5, d-data))
            tick += 1

    for transfer in transactions:
        emit(20)
        for i, segment in enumerate(transfer):
            if i:
                emit(10, d=1)
                emit(10, c=1)
            emit(10, d=0)
            emit(7, c=0)
            for value, ack in segment:
                bits = [int(x) for x in f"{value:08b}"]
                if ack is not None:
                    bits.append(int(not ack))
                for bit in bits:
                    emit(10, d=bit)
                    emit(10, c=1)
                    emit(7, c=0)
        emit(10, d=0)
        emit(10, c=1)
        emit(10, d=1)
    return "\n".join(rows)+"\n"


class DecodeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_trace(self, text, code=0, gap=True):
        (self.tmp/"data.csv").write_text(text)
        args = [ASSETS/"i2c.json", "--scope", "data.csv", "--vdd", "3.3", "--decode"]
        if gap:
            args += ["--max-gap-ns", "100"]
        p = subprocess.run([sys.executable, ROOT/"scripts/i2c.py", *args], cwd=self.tmp,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[-1200:])
        if code != 2:
            return json.loads(p.stdout)["decode"]

    def test_combined(self):
        text = trace([COMBINED])
        self.assertEqual(text, (ASSETS/"i2c-read.csv").read_text())
        row = self.run_trace(text)
        self.assertEqual(len(row["transactions"]), 1)
        a, b = row["transactions"][0]["segments"]
        self.assertEqual((a["address"], a["direction"], a["address_ack"]), (0x50,"write",True))
        self.assertEqual((b["address"], b["direction"], b["address_ack"]), (0x50,"read",True))
        self.assertEqual(a["end_s"], b["start_s"])
        self.assertEqual([x["value"] for x in a["data"]], [0x12])
        self.assertEqual([x["value"] for x in b["data"]], [0x5A])
        self.assertFalse(b["data"][0]["ack"])
        self.assertEqual((row["address_nacks"],row["write_nacks"],row["read_nacks"]), (0,0,1))

    def test_nack_classification(self):
        row = self.run_trace(trace([[[(0xA1, False)]], [[(0xA0,True), (0,False)]], COMBINED]))
        self.assertEqual(len(row["transactions"]),3)
        self.assertEqual((row["address_nacks"],row["write_nacks"],row["read_nacks"]), (1,1,1))

    def test_resync_after_gap(self):
        row = self.run_trace(trace([COMBINED, COMBINED], missing=[800]), 3)
        self.assertEqual(len(row["transactions"]),1)
        self.assertGreater(row["transactions"][0]["start_s"], 100e-6)
        self.assertEqual(row["issues"][0]["reason"], "sampling_gap")
        self.assertEqual(row["read_nacks"],1)

    def test_invalid_frames(self):
        for segment, reason in [([(0xF0, True)], "reserved_or_extended_address"),
                                ([(0xA0, None)], "partial_byte"),
                                ([(0xA0, False), (1, True)], "data_after_nack")]:
            row = self.run_trace(trace([[segment]]), 3)
            self.assertEqual(row["issues"][0]["reason"],reason)
            self.assertEqual(row["transactions"],[])
        text = trace([COMBINED])
        row = self.run_trace("\n".join(text.splitlines()[:-12]), 3)
        self.assertEqual(row["issues"][-1]["reason"],"missing_stop")
        self.run_trace(text, 2, gap=False)

    def test_project(self):
        plan = json.loads((VERIFY/"assets/i2c-read.json").read_text())
        item = plan["checks"][0]
        item["args"][0] = str(ASSETS/"i2c.json")
        item["args"][2] = "capture.csv"
        (self.tmp/"plan.json").write_text(json.dumps(plan))
        for ack in (False, True):
            read = [[(0xA0,True), (0x12,True)], [(0xA1,True), (0x5A,ack)]]
            (self.tmp/"capture.csv").write_text(trace([read]))
            p = subprocess.run([sys.executable, VERIFY/"scripts/project.py", "plan.json",
                                "--out", "review"], cwd=self.tmp, capture_output=True, text=True)
            self.assertEqual(p.returncode, int(ack), p.stderr or p.stdout)
            self.assertIn("0x50 写 1 B → 0x50 读 1 B", (self.tmp/"review.md").read_text())
