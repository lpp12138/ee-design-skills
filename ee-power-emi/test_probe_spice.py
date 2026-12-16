import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class ProbeSpiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        subprocess.run(["ngspice", "-n", "-b", ROOT/"assets/probe_delay.cir"],
                       cwd=cls.base, check=True, stdout=subprocess.PIPE)
        with (cls.base/"probe_delay.dat").open() as source, (cls.base/"sim.csv").open("w", newline="") as out:
            next(source)
            writer = csv.writer(out)
            writer.writerow(["time_s", "direct", "delayed"])
            writer.writerows(line.split() for line in source if line.strip())

    def check_delay(self, voltage, current, fixture, expected):
        cfg = json.loads((ROOT/"assets/probe_delay.json").read_text())
        cfg.update(file="sim.csv", v_col=voltage, i_col=current,
                   fixture_lag_ns=fixture, max_residual_ns=.001)
        path = self.base/"sim.json"
        path.write_text(json.dumps(cfg))
        proc = subprocess.run([sys.executable, ROOT/"scripts/probe_delay.py", path],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        result = json.loads(proc.stdout)
        self.assertAlmostEqual(result["current_lag_ns"], expected, delta=.001)
        self.assertEqual([edge["voltage"] for edge in result["edges"]], ["rise", "fall"])
        for edge in result["edges"]:
            self.assertEqual(len(edge["lag_ns"]), 3)
            for lag in edge["lag_ns"]:
                self.assertAlmostEqual(lag, expected, delta=.001)

    def test_transmission_line_delay(self):
        self.check_delay("direct", "delayed", 0, .7)

    def test_fixture_compensation(self):
        self.check_delay("direct", "delayed", .1, .6)

    def test_swapped_channels_reverse_both_delays(self):
        self.check_delay("delayed", "direct", -.1, -.6)
