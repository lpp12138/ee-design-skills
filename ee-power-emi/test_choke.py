import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class ChokeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"choke.json").read_text())
        for key in ("baseline", "network"):
            self.cfg[key] = str(ASSETS/self.cfg[key])

    def solve(self, code=1, *args):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        proc = subprocess.run(["uv", "run", ROOT/"scripts/choke.py", "cfg.json", *args],
                              cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout[:200])
        self.assertNotIn("Traceback", proc.stderr)
        if code != 2:
            return json.loads(proc.stdout)

    def test_coupled_spice(self):
        report = self.solve()
        self.assertEqual(report["violations"], 2)
        self.assertEqual(report["worst"]["line"], "plus")
        subprocess.run(["ngspice", "-n", "-b", ASSETS/"choke.cir"], check=True,
                       cwd=self.tmp, capture_output=True)
        lines = (self.tmp/"choke.dat").read_text().splitlines()
        with (ASSETS/"choke.csv").open() as f:
            inputs = list(csv.DictReader(f))
        for row, line, base in zip(report["tones"], lines, inputs, strict=True):
            values = list(map(float, line.split()))
            self.assertAlmostEqual(row["hz"], values[0])
            pp, pn, np, nn = (complex(*values[j:j+2]) for j in range(1, 9, 2))
            a, b = (complex(float(base[k+"_re_v"]), float(base[k+"_im_v"])) for k in ("v1","v2"))
            for k, expected in [("plus", pp*a+np*b), ("minus", pn*a+nn*b)]:
                v = complex(row[k+"_re_v"], row[k+"_im_v"])
                self.assertLess(abs(v/expected-1), 1e-7)

    def test_replay_modes(self):
        subprocess.run(["uv", "run", ROOT/"scripts/modes.py", ASSETS/"modes.csv", "--window", "rect",
                        "--lo", "800000", "--hi", "2400000", "--csv", "out.csv"],
                       cwd=self.tmp, check=True, capture_output=True)
        report = self.solve(1, "--capture", "out.csv")
        self.assertEqual(report["samples"], 17)
        self.assertAlmostEqual(report["tones"][0]["cm_from_dm_dbuv"], 22.44825548)
        self.assertAlmostEqual(report["worst"]["dm_from_cm_dbuv"], 35.23190661)

    def test_mapping_and_complex_termination(self):
        self.cfg.update(ports=[1,3,2,4], network="through.s4p")
        with (self.tmp/"through.s4p").open("w") as f:
            print("# Hz S RI R 50", file=f)
            for hz in [800000,1600000,2400000]:
                for i in range(4):
                    print(hz if not i else "", *("1 0" if i^1 == j else "0 0" for j in range(4)), file=f)
        self.cfg.update(source_dm=[6, -13], load_minus=[24, 20])
        report = self.solve()
        self.assertAlmostEqual(report["worst"]["peak_dbuv"], 60)
        self.assertAlmostEqual(report["tones"][1]["minus_im_v"], -.0001)
        self.assertLess(report["tones"][0]["cm_dbuv"], -180)
        self.cfg["ports"] = [1,2,2,4]
        self.solve(2)

    def test_coverage_and_override(self):
        header, first, *_ = (ASSETS/"choke.csv").read_text().splitlines()
        path = self.tmp/"partial.csv"
        path.write_text(header+",load_plus_re,load_plus_im\n"+first+",30,-5\n")
        result = self.solve(0, "--capture", path)
        self.assertNotAlmostEqual(result["worst"]["plus_dbuv"], 45.67211705)
        with path.open("a") as f:
            print("900000,uncalibrated", file=f)
            print("950000,ok", file=f)
        report = self.solve(3, "--capture", path)
        self.assertEqual([r["reason"] for r in report["skipped"]], ["uncalibrated","no_network_sample"])
        self.cfg["limit_dbuv"] = 40
        self.assertTrue(self.solve(1, "--capture", path)["incomplete"])
        path.write_text(header+"\n800000,uncalibrated\n")
        self.assertIsNone(self.solve(3, "--capture", path)["worst"])

    def test_load_sweep_spice(self):
        report = self.solve()
        self.assertEqual(report["envelope_worst"]["case"], "reversed")
        subprocess.run(["ngspice", "-n", "-b", ASSETS/"choke_load.cir"], check=True,
                       cwd=self.tmp, capture_output=True)
        lines = (self.tmp/"choke_load.dat").read_text().splitlines()
        with (ASSETS/"choke.csv").open() as f:
            inputs = list(csv.DictReader(f))
        for n, key in enumerate(("balanced", "reversed")):
            rows = report["load_cases"][key]["tones"]
            for row, line, base in zip(rows, lines, inputs, strict=True):
                values = list(map(float, line.split()))
                self.assertEqual(len(values), 33)
                self.assertAlmostEqual(row["hz"], values[0])
                a, b = (complex(float(base[k+"_re_v"]), float(base[k+"_im_v"])) for k in ("v1","v2"))
                for j, suffix in enumerate(("_through", "")):
                    start = 1 + n*16 + j*8
                    pp, pn, np, nn = (complex(*values[i:i+2]) for i in range(start, start+8, 2))
                    for k, expected in [("plus", pp*a+np*b), ("minus", pn*a+nn*b)]:
                        v = complex(row[k+suffix+"_re_v"], row[k+suffix+"_im_v"])
                        self.assertLess(abs(v/expected-1), 1e-7)

    def test_sensitivity_not_inserted_loss(self):
        self.cfg["limit_dbuv"] = 56
        result = self.solve(0)
        self.assertEqual(result["load_cases"]["reversed"]["sampled_status"], "over")
        row = result["envelope_worst"]
        self.assertAlmostEqual(row["plus_change_db"], 1.33574831)
        self.assertAlmostEqual(row["plus_insertion_db"], .68633163)
        self.assertAlmostEqual(row["minus_change_db"], -1.77269078)
        self.assertAlmostEqual(row["minus_insertion_db"], -.73917056)
        self.cfg.pop("load_cases")
        original = self.solve(0)
        self.assertEqual(original["envelope_worst"], result["worst"])
        self.assertEqual(original["load_cases"], {})

    def test_complex_load_overrides_and_floor(self):
        header, first, *_ = (ASSETS/"choke.csv").read_text().splitlines()
        path = self.tmp/"loads.csv"
        path.write_text(header+",trial_load_minus_re,trial_load_minus_im\n"+first+",30,-12\n")
        self.cfg["load_cases"] = {"trial": {"load_minus": [50,0]}}
        trial = self.solve(0, "--capture", path)["load_cases"]["trial"]["worst"]
        p, n = (complex(trial[k+"_through_re_v"], trial[k+"_through_im_v"]) for k in ("plus","minus"))
        self.assertAlmostEqual(abs((.01+1/45)*p+.095*(p-n) - (.01+1/45+.19)*(-.0002j)), 0, places=13)
        self.assertAlmostEqual(abs((.01+1/(30-12j))*n+.095*(n-p) - (.01+1/55+.19)*.0002j), 0, places=13)
        path.write_text(header+"\n800000,ok,0,0,0,0\n")
        trial = self.solve(0, "--capture", path)["load_cases"]["trial"]["worst"]
        self.assertIsNone(trial["plus_insertion_db"])
        self.assertIsNone(trial["minus_change_db"])
        self.cfg["load_cases"] = {"trial": {"source_dm": [1,0]}}
        self.solve(2)
