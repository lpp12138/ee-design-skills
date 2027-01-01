import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class LeakageTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / 'assets/i2c-leakage.json').read_text())
        self.line = self.cfg['sda']
        self.currents = self.line['leakage']

    def result(self, code=1):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'config.json')
            path.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT / 'scripts/i2c.py', path],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
            if code == 2:
                self.assertNotIn('Traceback', proc.stderr)
                return
            return json.loads(proc.stdout)['design']['sda']

    def test_spice_envelopes(self):
        out = subprocess.check_output(['ngspice', '-b', ROOT / 'assets/i2c-leakage.cir'], text=True)
        row = self.result()
        for key, name, scale in [('rise_max_ns', 'slow_s', 1e9),
                                 ('rise_min_ns', 'fast_s', 1e9), ('high_min_v', 'high_v', 1)]:
            value = float(re.search(name + r'\s*=\s*(\S+)', out)[1])
            self.assertAlmostEqual(value * scale, row[key], delta=0.002 if scale > 1 else 1e-5)
        self.assertEqual(row['violations'], ['rise_max'])
        self.assertAlmostEqual(row['sink_at_vol_ma'], 3065/2232.5 + 0.025)

    def test_bounds_and_replacement(self):
        row = self.result()
        self.assertTrue(row['feasible'])
        for key, step, reason in [('nominal_min_ohm', -1, 'sink'), ('nominal_max_ohm', 1, 'rise_max')]:
            self.line['pullups_ohm'] = [row[key]+step]
            self.assertIn(reason, self.result()['violations'])
            self.line['pullups_ohm'] = [row[key]-step]
            self.result(0)
        self.line['pullups_ohm'] = [4400, 4400]
        self.assertLess(self.result(0)['rise_max_ns'], 300)

    def test_zero_leakage_matches_ideal(self):
        self.currents.update(into_bus_ua=0, out_of_bus_ua=0)
        row = self.result(0)
        del self.line['leakage']
        ideal = self.result(0)
        for key in ('rise_min_ns', 'rise_max_ns', 'nominal_min_ohm', 'nominal_max_ohm'):
            self.assertAlmostEqual(row[key], ideal[key])

    def test_unreachable_and_no_sink_budget(self):
        self.currents.update(into_bus_ua=3000, out_of_bus_ua=400)
        row = self.result()
        self.assertIsNone(row['rise_max_ns'])
        self.assertIsNone(row['nominal_min_ohm'])
        self.assertFalse(row['feasible'])
        self.assertLess(row['high_margin_v'], 0)
        self.assertEqual(set(row['violations']), {'sink', 'high', 'rise_max'})

    def test_injection_can_preclude_minimum_rise(self):
        self.line['cb_pf'] = [5, 100]
        self.currents['into_bus_ua'] = 400
        row = self.result()
        self.assertEqual(row['violations'], ['rise_min'])
        self.assertIsNone(row['nominal_min_ohm'])
        self.assertFalse(row['feasible'])

    def test_bad_limits(self):
        for bad in (True, -1, '10', None):
            self.currents['into_bus_ua'] = bad
            self.result(2)
        self.currents['into_bus_ua'] = 25
        for bad in (3.5, 0.3, None):
            self.cfg['vdd_min_v'] = bad
            self.result(2)
        del self.cfg['vdd_min_v']
        self.result(2)
        self.cfg['vdd_min_v'] = 3.135
        self.cfg['leakage'] = self.line.pop('leakage')
        self.result(2)
