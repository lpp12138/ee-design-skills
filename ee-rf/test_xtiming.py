import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class SwitchingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"xtiming.json").read_text())
        self.cfg["network"] = str(ASSETS/self.cfg["network"])

    def simulate(self, code=1):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        p = subprocess.run(["uv","run",ROOT/"scripts/xtiming.py","cfg.json","--csv","data/phase.csv"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout[:250])
        self.assertNotIn("Traceback", p.stderr)
        if code != 2:
            return json.loads(p.stdout)

    def test_phase_and_budgets(self):
        d = self.simulate()
        self.assertAlmostEqual(d["earliest"]["shift_ps"], -10.11852093)
        self.assertAlmostEqual(d["latest"]["shift_ps"], 9.96964367)
        self.assertEqual(d["violations"], 33)
        self.cfg.update(max_advance_ps=11, max_delay_ps=11)
        self.assertFalse(self.simulate(0)["incomplete"])
        self.cfg["max_delta_ps"] = .1
        self.assertTrue(self.simulate(3)["incomplete"])
        self.cfg["max_delay_ps"] = 3
        self.assertEqual(self.simulate()["worst"]["phase_ps"], 250)

    def test_missing_and_repeated_edges(self):
        self.cfg["threshold_mv"] = 1187
        d = self.simulate()
        self.assertTrue(d["incomplete"])
        self.assertTrue(any(len(row["crossings_ps"]["rise"]) > 1 for row in d["phases"]))
        self.cfg["threshold_mv"] = 1250
        self.assertIsNone(self.simulate(3)["worst"])
        with (self.tmp/"data/phase.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 80)
        self.assertTrue(all(not row["rise_shift_ps"] for row in rows))

    def test_isolated(self):
        path = self.tmp/"isolated.s4p"
        matrix = "".join(" ".join("1 0" if j == (i^1) else "0 0" for j in range(4))+"\n" for i in range(4))
        path.write_text("# MHz S RI R 50\n"+"".join(f"{250*i} "+matrix for i in range(21)))
        self.cfg.update(network=path.name, max_advance_ps=0, max_delay_ps=0)
        self.assertEqual(self.simulate(0)["worst"]["shift_ps"], 0)
        self.cfg.update(ports=[1,2,3,3])
        self.simulate(2)

    def test_against_independent_spice(self):
        network = self.tmp/"wide.s4p"
        network.write_bytes(subprocess.check_output([sys.executable, ROOT/"scripts/modal_line.py",
            "--even","55","80","--odd","45","76","--steps","200","--stop-hz","50e9"]))
        self.cfg.update(network=network.name, phase_steps=400)
        data = self.simulate()
        subprocess.run(["ngspice","-n","-b", ASSETS/"xtiming.cir"], cwd=self.tmp,
                       capture_output=True, check=True)
        rows = [list(map(float,line.split())) for line in (self.tmp/"xtiming.dat").read_text().splitlines()]
        for column, phase in enumerate([None, 290, 2270], 1):
            predicted = data["baseline_ps"] if phase is None else data["phases"][phase//10]["crossings_ps"]
            crossings = [(a[0]+(.6-a[column])/(b[column]-a[column])*(b[0]-a[0]))*1e12-16000
                         for a,b in zip(rows,rows[1:]) if (a[column]<.6) != (b[column]<.6)]
            self.assertEqual(len(crossings), 2)
            for t, edge in zip(crossings, ("rise","fall")):
                self.assertAlmostEqual(t, predicted[edge][0], delta=.02)
