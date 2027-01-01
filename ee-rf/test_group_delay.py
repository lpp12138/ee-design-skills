import math
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / "assets/delay.s2p"


RESCAN = ROOT / "assets/delay-rescan.s2p"


class DelayTests(unittest.TestCase):
    def check_trace(self, *args, data=None, code=0, dense=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = DEMO
            if data:
                path = Path(tmp) / "trace.s2p"
                path.write_text(data)
            if dense is not None:
                scan = Path(tmp) / "dense.s2p"
                scan.write_text(dense)
                args = (*args, "--rescan", scan)
            run = subprocess.run(["uv", "run", ROOT / "scripts/group_delay.py", path,
                                  "--floor-db", "-50", "--phase-error-deg", "1",
                                  "--bound-ns", "20", *args], cwd=tmp, capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr or run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        if code != 2:
            return json.loads(run.stdout)

    def test_wrap_and_uncertainty(self):
        r = self.check_trace("--max-ripple-ns", "5", code=1)
        self.assertEqual(r["status"], "uncertain")
        self.assertAlmostEqual(r["ripple_ns"], 4)
        self.assertAlmostEqual(r["ripple_range_ns"][1], 4 + 10/9)
        self.assertEqual(r["max_delay"]["center_hz"], 1015e6)
        self.assertAlmostEqual(r["windows"][0]["delay_ns"], 10)

    def test_reverse(self):
        r = self.check_trace("--trace", "S12", "--max-ripple-ns", "2")
        self.assertEqual(r["status"], "within")
        self.assertAlmostEqual(r["min_delay"]["delay_ns"], 5)

    def test_over(self):
        self.assertEqual(self.check_trace("--max-ripple-ns", "2", code=1)["status"], "over")

    def test_aperture_exceeds_half_cycle(self):
        r = self.check_trace("--intervals", "3", "--bound-ns", "40",
                             data=DEMO.read_text().replace("0.8 -150", "0.8 30")
                             .replace("0.8 174", "0.8 -78").replace("0.8 130.8", "0.8 174")
                             .replace("0.8 102", "0.8 66").replace("0.8 66 0.5 -72", "0.8 -42 0.5 -72"))
        self.assertAlmostEqual(r["windows"][0]["delay_ns"], 30)
        self.assertAlmostEqual(r["windows"][0]["error_ns"], 5/27)

    def test_dropouts_break_windows(self):
        for mag in ("0", "0.001"):
            r = self.check_trace("--intervals", "2", code=1,
                                 data=DEMO.read_text().replace("0.8 130.8", mag + " 130.8"))
            self.assertEqual(r["windows"], [])
            self.assertEqual(len(r["rejected_steps"]), 2)
            self.assertEqual(r["rejected_steps"][0]["reason"], "low_magnitude")

    def test_ambiguous_despite_small_apparent_angle(self):
        r = self.check_trace("--bound-ns", "50", "--phase-error-deg", "0", code=1)
        self.assertEqual(r["windows"], [])
        self.assertEqual(r["rejected_steps"][0]["reason"], "ambiguous_step")

    def test_inconsistent(self):
        r = self.check_trace("--bound-ns", "11", code=1)
        self.assertEqual(r["rejected_steps"][0]["reason"], "inconsistent_bound")
        self.assertIsNone(r["ripple_ns"])
        self.assertEqual(len(r["windows"]), 3)

    def test_irregular(self):
        r = self.check_trace(data=DEMO.read_text().replace("1040", "1045"), code=1)
        self.assertEqual(r["status"], "mixed_aperture")
        self.assertEqual(r["windows"][-1]["aperture_hz"], 15e6)
        self.assertIsNone(r["ripple_ns"])

    def test_single_window(self):
        self.assertIsNone(self.check_trace("--intervals", "4", code=1)["ripple_ns"])

    def test_invalid(self):
        for option, value in [("--intervals", "5"), ("--bound-ns", "nan"),
                              ("--phase-error-deg", "-1"), ("--max-ripple-ns", "inf")]:
            self.check_trace(option, value, code=2)

    def test_rescan_recovers_turns(self):
        r = self.check_trace("--rescan", RESCAN, "--bound-ns", "120")
        self.assertEqual(r["delay_source"], "rescan_at_original_aperture")
        for step, window, ns in zip(r["rescan_steps"], r["windows"], [110, 112, 108, 110], strict=True):
            self.assertEqual(step["extra_phase_turns"], -1)
            self.assertEqual(step["original_issue"], "ambiguous_step")
            self.assertAlmostEqual(window["delay_ns"], ns)
            self.assertEqual(window["aperture_hz"], 10e6)
            self.assertAlmostEqual(window["error_ns"], 5/9)

    def test_rescan_reverse_wide(self):
        r = self.check_trace("--rescan", RESCAN, "--trace", "S12", "--intervals", "2")
        self.assertEqual(len(r["windows"]), 3)
        self.assertTrue(all(step["extra_phase_turns"] == 0 for step in r["rescan_steps"]))
        self.assertAlmostEqual(r["windows"][0]["delay_ns"], 5)

    def test_rescan_rejects_insufficient_density(self):
        r = self.check_trace("--rescan", RESCAN, "--bound-ns", "250", code=1)
        self.assertEqual(r["rescan_steps"][0]["reason"], "ambiguous_step")
        self.assertEqual(r["windows"], [])

    def test_rescan_rejects_wrong_bound(self):
        r = self.check_trace("--rescan", RESCAN, code=1)
        self.assertEqual(r["rescan_steps"][0]["reason"], "inconsistent_bound")

    def test_rescan_drift_modulo(self):
        scan = RESCAN.read_text()
        r = self.check_trace("--bound-ns", "120", dense=scan.replace("174.0 ", "-185.0 "))
        self.assertAlmostEqual(r["rescan_steps"][0]["max_endpoint_drift_deg"], 1)
        r = self.check_trace("--bound-ns", "120", dense=scan.replace("174.0 ", "-183.0 "), code=1)
        self.assertEqual([x["reason"] for x in r["rejected_steps"]], ["phase_drift"]*2)
        self.assertIsNone(r["ripple_ns"])

    def test_rescan_internal_null(self):
        scan = RESCAN.read_text().replace("1004 0 0 0.8", "1004 0 0 0")
        r = self.check_trace("--bound-ns", "120", dense=scan, code=1)
        self.assertEqual(r["rescan_steps"][0]["reason"], "low_magnitude")
        self.assertEqual(r["rescan_steps"][0]["failed_hi_hz"], 1004e6)
        self.assertEqual(len(r["windows"]), 3)

    def test_rescan_must_be_nested(self):
        scan = RESCAN.read_text()
        for data in [DEMO.read_text(), scan.replace("1010 ", "1011 "), scan.replace("R 50", "R 75")]:
            self.check_trace(dense=data, code=2)
        self.check_trace("--rescan", RESCAN, "--phase-error-deg", "45", code=2)

    def test_passband_excludes_stopband_only(self):
        trace = DEMO.read_text().replace("0.8 -150", "0 -150").replace("0.8 66", "0 66")
        r = self.check_trace("--band-hz", "1010e6", "1030e6", "--delay-range-ns", "7", "13",
                             "--max-ripple-ns", "6", data=trace)
        self.assertEqual(r["status"], "within")
        self.assertEqual(r["band"]["excluded_above"], 1)
        self.assertEqual(r["band"]["excluded_below"], 1)
        self.assertEqual(len(r["windows"]), 2)
        self.assertAlmostEqual(r["worst_delay_window"]["margin_ns"], 4/9)
        bad = self.check_trace("--band-hz", "1000e6", "1030e6", data=trace, code=1)
        self.assertEqual(bad["status"], "incomplete")

    def test_rescan_band_only_and_offset(self):
        dense = "\n".join(line for line in RESCAN.read_text().splitlines()
                          if line.startswith(("!", "#")) or 1010 <= float(line.split()[0]) <= 1030)
        r = self.check_trace("--bound-ns", "120", "--band-hz", "1010e6", "1030e6",
                             "--delay-range-ns", "7", "13", "--max-ripple-ns", "6",
                             dense=dense, code=1)
        self.assertEqual(r["status"], "over")
        self.assertEqual(r["ripple_status"], "within")
        self.assertEqual(r["delay_status"], "over")
        self.assertEqual(r["worst_delay_window"]["center_hz"], 1015e6)

    def test_uncertain_lower_limit(self):
        r = self.check_trace("--delay-range-ns", "8", "15", code=1)
        self.assertEqual(r["status"], "uncertain")
        self.assertEqual(r["worst_delay_window"]["center_hz"], 1025e6)
        self.assertAlmostEqual(r["worst_delay_window"]["margin_ns"], -5/9)

    def test_lower_violation_beats_ripple_uncertainty(self):
        r = self.check_trace("--delay-range-ns", "9", "15", "--max-ripple-ns", "5", code=1)
        self.assertEqual(r["ripple_status"], "uncertain")
        self.assertEqual(r["status"], "over")

    def test_signed_negative_range(self):
        trace = DEMO.read_text()
        for phase in ("18", "36", "54", "72"):
            trace = trace.replace("0.5 -" + phase, "0.5 " + phase)
        r = self.check_trace("--trace", "S12", "--delay-range-ns", "-6", "-4", data=trace)
        self.assertEqual(r["delay_status"], "within")
        self.assertAlmostEqual(r["max_delay"]["delay_ns"], -5)

    def test_bad_bands_and_limits(self):
        for pair in [("1001e6", "1040e6"), ("1000e6", "1050e6"), ("1010e6", "1000e6"),
                     ("-1", "1040e6"), ("nan", "1040e6"), ("1000e6", "1000e6")]:
            self.check_trace("--band-hz", *pair, code=2)
        for pair in [("2", "1"), ("1", "inf"), ("nan", "3")]:
            self.check_trace("--delay-range-ns", *pair, code=2)

    def test_band_cannot_borrow_outside_samples(self):
        r = self.check_trace("--band-hz", "1010e6", "1030e6", "--intervals", "2",
                             "--delay-range-ns", "7", "13", code=1)
        self.assertEqual(r["status"], "incomplete")
        self.assertEqual(len(r["windows"]), 1)

    def test_loaded_line_against_ngspice(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["ngspice", "-n", "-b", ROOT / "assets/delay-line.cir"],
                           cwd=tmp, check=True, capture_output=True)
            rows = ["# Hz S RI R 50"]
            for line in (Path(tmp) / "resp.dat").read_text().splitlines():
                f, ar, ai, _, br, bi, _, cr, ci, _, dr, di = map(float, line.split())
                rows.append(f"{f} {ar-1} {ai} {br} {bi} {cr} {ci} {dr-1} {di}")
        # Matched source and load give the capacitor a 25 ohm Thevenin resistance.
        def lag(hz):
            return math.atan(math.tau * hz * 25 * 100e-12)

        for trace in ("S21", "S12"):
            r = self.check_trace("--trace", trace, "--band-hz", "10e6", "80e6",
                                 "--phase-error-deg", "0.001", "--delay-range-ns", "10", "13",
                                 "--max-ripple-ns", "2", data="\n".join(rows))
            self.assertEqual(r["status"], "within")
            self.assertEqual(len(r["windows"]), 70)
            for w in r["windows"]:
                delta = lag(w["hi_hz"]) - lag(w["lo_hz"])
                expected = 10 + delta * 1e9 / (math.tau * w["aperture_hz"])
                self.assertAlmostEqual(w["delay_ns"], expected, places=6)

    def test_rescan_interpolated_interior_is_not_phase_evidence(self):
        marker = "! ee-design-skills interpolated_hz "
        r = self.check_trace("--bound-ns", "120", code=1,
                             dense=marker+"1004000000\n"+RESCAN.read_text())
        self.assertEqual(r["interpolated_hz"], [1004e6])
        self.assertEqual(r["rescan_steps"][0]["reason"], "interpolated")
        self.assertEqual(len(r["windows"]), 3)
        self.check_trace(data=marker+"1004000000\n"+DEMO.read_text(), code=2)

    def test_out_of_band_interpolation_excluded(self):
        r = self.check_trace("--band-hz", "1010e6", "1040e6",
                             data="! ee-design-skills interpolated_hz 1000000000\n"+DEMO.read_text())
        self.assertEqual(r["interpolated_hz"], [])
        self.assertEqual(r["status"], "measured")
