import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class PairModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.path = self.tmp/"sections.json"
        self.out = self.tmp/"pair.s4p"
        source = subprocess.check_output(["uv", "run", ROOT/"scripts/backdrill.py",
            ASSETS/"backdrill-pair.kicad_pcb", ASSETS/"stubs.json", ASSETS/"backdrill-pair.json",
            "--radial", ASSETS/"backdrill-process.json", "--sections", ASSETS/"backdrill-pair.csv",
            "--sample", "A01"], cwd=self.tmp, text=True)
        self.report = json.loads(source)

    def model(self, *args, code=0):
        self.path.write_text(json.dumps(self.report))
        proc = subprocess.run([sys.executable, ROOT/"scripts/stub_pair.py", self.path, "--sample", "A01",
                               "--nets", "DP", "DM", "--er", "4.41", "--stub-ohm", "50",
                               "--start-hz", "1e9", "--stop-hz", "30e9", "--points", "291",
                               "--max-scd-db", "-30", *args], cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_ngspice_complex_sweep(self):
        report = self.model("--touchstone", self.out)
        self.assertEqual(report["worst_case"], "low_high")
        subprocess.run(["ngspice", "-n", "-b", ASSETS/"stub-pair.cir"], cwd=self.tmp,
                       check=True, capture_output=True)
        sweep = (self.tmp/"stub-pair.dat").read_text().splitlines()
        data = self.out.read_text().splitlines()[2:]
        self.assertEqual(len(sweep), 291)
        self.assertEqual(len(data), 4*291)
        for i, line in enumerate(sweep):
            f, cr, ci, dr, di = map(float, line.split())
            vals = list(map(float, " ".join(data[4*i:4*i+4]).split()))
            self.assertAlmostEqual(vals[0], f, delta=.01)
            s = [complex(r, j) for r, j in zip(vals[1::2], vals[2::2])]
            self.assertLess(abs((s[8]-s[13])/2-complex(cr, ci)), 1e-8)
            self.assertLess(abs((s[8]+s[13])/2-complex(dr, di)), 1e-8)
            for k in range(4):
                self.assertAlmostEqual(sum(abs(x)**2 for x in s[k::4]), 1, places=12)
                self.assertEqual(s[k::4], s[4*k:4*k+4])

    def test_export_skew_and_threshold(self):
        report = self.model("--touchstone", self.out, "--export-case", "low_high",
                            "--max-scd-db", "-32", code=1)
        self.assertLess(report["cases"]["center"]["max_scd_db"], -32)
        self.assertGreater(report["max_scd_db"], -32)
        data = json.loads(subprocess.check_output(["uv", "run", ROOT.parent/"ee-sim-verify/scripts/skew.py",
            self.out, "--ports", "1", "2", "3", "4", "--bound-ps", "10", "--max-scd-db", "-30"],
            cwd=self.tmp, text=True))
        self.assertAlmostEqual(data["max_scd_db"], report["max_scd_db"])
        self.assertAlmostEqual(data["min_sdd21_db"], report["cases"]["low_high"]["min_sdd21_db"])
        original = self.out.read_bytes()
        self.model("--touchstone", self.out, code=2)
        self.assertEqual(self.out.read_bytes(), original)

    def test_equal_legs_and_source_status(self):
        for row in self.report["sections"]["rows"]:
            row.update(residual_mm=.2, uncertainty_mm=0)
        self.assertEqual(self.model()["max_scd_db"], -300)
        self.report["sampled_status"] = "unconfirmed"
        self.model(code=3)
        self.report["sampled_status"] = "over"
        self.model(code=1)

    def test_invalid_sweep_and_identity(self):
        for args in [("--nets", "DP", "DP"), ("--sample", "absent"), ("--er", "nan"),
                     ("--points", "1"), ("--stub-ohm", "0"), ("--stop-hz", "1e8")]:
            self.model(*args, code=2)
        self.report["sections"]["pairs"] *= 2
        self.model(code=2)
