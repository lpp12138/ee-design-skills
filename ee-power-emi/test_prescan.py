import csv
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
SAMPLE = (ROOT / "assets/prescan.csv").read_text()


class PreScanTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / "assets/prescan.json").read_text())

    def sweep(self, data=SAMPLE, reserve=3, expected=1):
        with tempfile.TemporaryDirectory() as tmp:
            source, profile, out = [Path(tmp, f) for f in ("raw.csv", "settings.json", "out.csv")]
            source.write_text(data, encoding="utf-8-sig")
            profile.write_text(json.dumps(self.cfg))
            out.write_text("stale result")
            p = subprocess.run([sys.executable, ROOT / "scripts/prescan.py", source, profile,
                                "--reserve-db", str(reserve), "--csv", out],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, expected, p.stderr)
            if not p.stdout:
                self.assertEqual(expected, 2)
                return None
            rows = list(csv.reader(io.StringIO(out.read_text())))
            self.assertEqual(rows[0][0], "Hz")
            self.rows = rows[1:]
            if expected == 1 and data == SAMPLE and reserve == 3:
                other = ROOT.parent / "ee-sim-verify/scripts/check.py"
                q = subprocess.run(["uv", "run", other, "emi", out, "--limit", "-3"],
                                   capture_output=True, text=True)
                self.assertEqual(q.returncode, 1, q.stderr)
                self.assertEqual(json.loads(q.stdout)["margin"], -6)
            return json.loads(p.stdout)

    def test_chain_and_discontinuity(self):
        r = self.sweep()
        self.assertEqual(r["worst"]["level"], 47)
        self.assertEqual(r["worst"]["signed_terms_db"]["preamp_gain"], -20)
        self.assertEqual(r["worst"]["limit"], 44)
        self.assertEqual(r["above_limit"], 1)
        self.assertEqual(r["below_reserve"], 1)
        self.assertAlmostEqual(float(self.rows[1][2]), 50-2*math.log2(1.5))

    def test_retest_order(self):
        r = self.sweep(reserve=6)
        self.assertEqual(r["above_limit"], 1)
        self.assertEqual(r["below_reserve"], 3)
        self.assertEqual([x["samples"] for x in r["retest"]], [2, 1])
        self.assertEqual(r["retest"][0]["peak"]["hz"], 60e6)

    def test_no_extrapolation(self):
        self.cfg["corrections"]["antenna_factor"][0][0] = 60e6
        r = self.sweep(expected=2)
        self.assertEqual(r["sampled_status"], "partial")
        self.assertEqual(len(self.rows), 5)
        self.assertEqual(r["unrated"][0]["missing"], ["antenna_factor"])
        self.cfg["limits"] = []
        self.assertIsNone(self.sweep(expected=2)["worst"])
        self.assertEqual(self.rows, [])

    def test_already_corrected(self):
        self.cfg.update(unit="dBuV", corrections={}, delimiter=";",
                        limits=[[30e6, 120e6, 50, 50, "linear"]])
        r = self.sweep(SAMPLE.replace(",", ";"), reserve=0, expected=0)
        self.assertEqual(r["worst"]["margin_db"], 0)
        self.assertEqual(r["sampled_status"], "within")

    def ambient(self, off, code, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            on, background, cfg = [Path(tmp, name) for name in ("on.csv", "off.csv", "profile.json")]
            on.write_text(SAMPLE)
            background.write_text(off)
            cfg.write_text(json.dumps(self.cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/prescan.py", on, cfg,
                                   "--reserve-db", "3", "--ambient", background,
                                   "--ambient-headroom-db", "6", *extra],
                                  cwd=tmp, text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            self.assertEqual(background.read_text(), off)
            self.assertEqual(on.read_text(), SAMPLE)
            return json.loads(proc.stdout) if proc.stdout else None

    def test_background_correction_and_limit(self):
        off = SAMPLE.replace("75,40", "75,33").replace("60,50", "60,38").replace("120,38", "120,32")
        result = self.ambient(off, 1)
        worst = result["ambient"]["worst"]
        self.assertEqual(worst["hz"], 60e6)
        self.assertEqual(worst["level"], 35)
        self.assertEqual(worst["margin_db"], 0)
        self.assertEqual(worst["on_minus_off_db"], 12)
        self.assertFalse(result["ambient"]["receiver_checked"])
        self.assertEqual(result["ambient"]["issues"], [])
        self.assertEqual(result["worst"]["level"], 47)
        self.assertEqual(result["above_limit"], 1)

    def test_background_cannot_hide_excess(self):
        result = self.ambient(SAMPLE.replace("60,50", "60,54").replace("45,44\n", ""), 2)
        self.assertEqual(result["sampled_status"], "partial")
        self.assertEqual(result["above_limit"], 1)
        self.assertEqual(result["ambient"]["worst"]["on_minus_off_db"], -4)
        self.assertEqual(result["ambient"]["issues"][0], {"hz": 45e6, "reason": "ambient_missing"})
        self.assertEqual(result["retest"][0]["peak"]["remaining_db"], -6)

    def test_background_output_protection(self):
        self.assertIsNone(self.ambient(SAMPLE, 2, "--csv", "off.csv"))
        self.assertIsNone(self.ambient(SAMPLE, 2, "--ambient", "on.csv"))
        self.assertIsNone(self.ambient(SAMPLE, 2, "--ambient-headroom-db", "-1"))

    def test_ambient_svg(self):
        assets = ROOT/"assets"
        with tempfile.TemporaryDirectory() as tmp:
            plot = Path(tmp)/"trace.svg"
            cmd = [sys.executable, ROOT/"scripts/prescan.py", assets/"dut-on.csv",
                   assets/"receiver.json", "--ambient", assets/"dut-off.csv",
                   "--ambient-headroom-db", "6", "--reserve-db", "3", "--svg", plot]
            proc = subprocess.run(cmd, text=True, capture_output=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["sampled_status"], "partial")
            self.assertEqual(plot.read_text(), (assets/"ambient.svg").read_text())
            tree = ElementTree.parse(plot)
            self.assertEqual(len(tree.findall('.//{*}circle[@class="powered"]')), 5)
            self.assertEqual(len(tree.findall('.//{*}circle[@class="ambient"]')), 3)
            self.assertEqual(len(tree.findall('.//{*}path[@stroke="#007861"][@stroke-width="2"]')), 1)
            for label in ("Background high · 1", "Background missing · 1", "Settings mismatch · 1"):
                self.assertIn(label, plot.read_text())
            for other in (["--csv", plot], ["--svg", "bad.csv"]):
                proc = subprocess.run(cmd+other, cwd=tmp, text=True, capture_output=True)
                self.assertEqual(proc.returncode, 2)
                self.assertFalse(proc.stdout)
                self.assertEqual(plot.read_text(), (assets/"ambient.svg").read_text())

    def test_svg_log_axis_and_empty_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, cfg, plot = [Path(tmp)/name for name in ("input.csv", "cfg.json", "plot.svg")]
            path.write_text("Hz,dBuV,Detector,RBW_Hz,Dwell_ms\n100,41,PK,9000,10\n"
                            "1000,42,PK,9000,10\n10000,43,PK,9000,10\n")
            profile = json.loads((ROOT/"assets/receiver.json").read_text())
            cmd = [sys.executable, ROOT/"scripts/prescan.py", path, cfg, "--svg", plot]
            for limits, code in (([], 2), ([[100, 10000, 50, 54, "log"]], 0)):
                profile["limits"] = limits
                cfg.write_text(json.dumps(profile))
                proc = subprocess.run(cmd, text=True, capture_output=True)
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertIn("Frequency (Hz)  /  log", plot.read_text())
                circles = ElementTree.parse(plot).findall(".//{*}circle")
                if limits:
                    self.assertEqual([float(c.get("cx")) for c in circles], [90, 575, 1060])
                else:
                    self.assertFalse(circles)
                    self.assertIn("No powered samples", plot.read_text())

    def test_receiver_settings(self):
        self.cfg = json.loads((ROOT/"assets/receiver.json").read_text())
        data = (ROOT/"assets/receiver.csv").read_text()
        report = self.sweep(data, expected=2)
        self.assertEqual(report["receiver_rejected"], 3)
        self.assertEqual(report["frequency_hz"], [150000, 166000, 174000])
        self.assertEqual([p["receiver_issues"] for p in report["unrated"]],
                         [["detector"], ["rbw_hz"], ["dwell_ms"]])
        self.assertEqual(report["unrated"][1]["observed"]["rbw_hz"], 3000)
        self.assertEqual(report["unrated"][1]["raw"], 48)
        self.assertEqual(report["below_reserve"], 0)
        self.assertEqual(len(self.rows), 3)
        self.assertEqual(report["profile"], self.cfg)
        self.assertEqual(report["worst"]["observed"]["detector"], "PK")

    def test_receiver_missing_values_and_clusters(self):
        self.cfg = json.loads((ROOT/"assets/receiver.json").read_text())
        data = "Hz,dBuV,Detector,RBW_Hz,Dwell_ms\n150000,52,PK,9000,10\n154000,55,,,\n158000,53,PK,9000,12\n"
        report = self.sweep(data, expected=2)
        self.assertEqual(report["above_limit"], 2)
        self.assertEqual(len(report["retest"]), 2)
        self.assertEqual(set(report["unrated"][0]["receiver_issues"]), {"detector", "rbw_hz", "dwell_ms"})
        self.assertIsNone(self.sweep(data.replace("Dwell_ms", "RBW_Hz"), expected=2))
        self.cfg["receiver"]["columns"]["dwell_ms"] = "Hz"
        self.assertIsNone(self.sweep(data, expected=2))

    def test_receiver_invalid_criteria(self):
        data = (ROOT/"assets/receiver.csv").read_text()
        for update in (dict(detector=" "), dict(rbw_hz=0), dict(min_dwell_ms=True),
                       dict(min_dwell_ms=-1), dict(columns={}), dict(unknown=123)):
            self.cfg = json.loads((ROOT/"assets/receiver.json").read_text())
            self.cfg["receiver"].update(update)
            self.assertIsNone(self.sweep(data, expected=2))

    def test_invalid_frequency_or_unit(self):
        self.assertIsNone(self.sweep(SAMPLE.replace("45,44", "30,44"), expected=2))
        self.cfg["unit"] = "dBuV"
        self.assertIsNone(self.sweep(expected=2))

    def attenuation(self,code,repeat=None,update=None,same=False,ambient=False):
        cfg = json.loads((ROOT/"assets/attenuation.json").read_text())
        cfg["attenuation_check"].update(update or {})
        base = ROOT/"assets/attenuation-base.csv"
        with tempfile.TemporaryDirectory() as tmp:
            profile,other = Path(tmp,"profile.json"),Path(tmp,"repeat.csv")
            profile.write_text(json.dumps(cfg))
            other.write_text(repeat if repeat is not None else (ROOT/"assets/attenuation-repeat.csv").read_text())
            args = [sys.executable,ROOT/"scripts/prescan.py",base,profile,
                    "--attenuation-repeat",base if same else other]
            if ambient:
                off = Path(tmp,"off.csv")
                off.write_text(base.read_text())
                args.extend(["--ambient",off,"--ambient-headroom-db","0"])
            p = subprocess.run(args,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr or p.stdout)
            self.assertNotIn("Traceback",p.stderr)
            return json.loads(p.stdout) if p.stdout else None

    def test_internal_attenuation_already_compensated(self):
        repeat = (ROOT/"assets/attenuation-base.csv").read_text().replace(",10\n",",20\n")
        result = self.attenuation(0,repeat.replace("150000,44","150000,45"),ambient=True)
        self.assertEqual(result["attenuation"]["worst"]["delta_db"],1)
        self.assertEqual(result["worst"]["level"],49)
        self.assertEqual(result["ambient"]["issues"],[])
        bad = self.attenuation(2,repeat.replace(",12,20",",13,20"))
        self.assertEqual(len(bad["attenuation"]["issues"]),4)
        self.assertIsNone(bad["attenuation"]["worst"])

    def test_shift_missing_and_settings(self):
        result = self.attenuation(2)
        self.assertEqual(result["sampled_status"],"partial")
        self.assertEqual(result["attenuation"]["worst"]["delta_db"],-7)
        self.assertEqual([v["reason"] for v in result["attenuation"]["issues"]],
                         ["attenuation_shift","attenuation_missing","attenuation_settings"])

    def test_bad_attenuation_settings(self):
        for update in (dict(base_db=-1),dict(repeat_db=10),dict(max_delta_db=-1),dict(column="Hz")):
            self.assertIsNone(self.attenuation(2,update=update))
        self.assertIsNone(self.attenuation(2,same=True))

    def test_repeat_plot_and_evidence(self):
        assets = ROOT/"assets"
        with tempfile.TemporaryDirectory() as tmp:
            plot, detail = Path(tmp,"chart.svg"),Path(tmp,"detail.csv")
            cmd = [sys.executable, ROOT/"scripts/prescan.py",assets/"attenuation-base.csv",
                   assets/"attenuation.json","--attenuation-repeat",assets/"attenuation-repeat.csv",
                   "--reserve-db","3","--svg",plot,"--attenuation-csv",detail]
            p = subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(p.returncode,2,p.stderr)
            data = json.loads(p.stdout)["attenuation"]
            self.assertEqual(plot.read_bytes(),(assets/"attenuation.svg").read_bytes())
            tree = ElementTree.parse(plot)
            markers = tree.findall('.//{*}circle[@class="attenuation"]')
            self.assertEqual(len(markers),2)
            self.assertLess(float(markers[0].get("cy")),float(markers[1].get("cy")))
            self.assertIn("Incomplete",plot.read_text())
            self.assertEqual(len(tree.findall('.//{*}g[@class="attenuation_missing"]')),1)
            self.assertEqual(len(tree.findall('.//{*}g[@class="attenuation_settings"]')),1)
            rows = list(csv.DictReader(detail.read_text().splitlines()))
            self.assertEqual([r["status"] for r in rows],["within"]+[i["reason"] for i in data["issues"]])
            self.assertEqual([r["delta_db"] for r in rows],["1.0","-7.0","",""])
            self.assertEqual([r["observed_repeat_att_db"] for r in rows],["20.0","20.0","","10.0"])
            self.assertEqual(rows[-1]["fields"],"attenuation_db")
            before = detail.read_bytes()
            conflict = subprocess.run(cmd+["--csv",detail],capture_output=True,text=True)
            self.assertEqual(conflict.returncode,2)
            self.assertFalse(conflict.stdout)
            self.assertEqual(detail.read_bytes(),before)

    def test_floor_clearance_per_acquisition(self):
        assets = ROOT/"assets"
        with tempfile.TemporaryDirectory() as tmp:
            plot, detail = Path(tmp,"chart.svg"),Path(tmp,"detail.csv")
            cmd = [sys.executable, ROOT/"scripts/prescan.py",assets/"floor-base.csv",
                   assets/"floor.json","--attenuation-repeat",assets/"floor-repeat.csv",
                   "--attenuation-csv",detail,"--svg",plot]
            p = subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(p.returncode,2,p.stderr)
            result = json.loads(p.stdout)
            self.assertEqual(result["sampled_status"],"partial")
            self.assertEqual(result["evaluated"],4)
            self.assertEqual(result["attenuation"]["valid_hz"],[150000])
            self.assertEqual(result["attenuation"]["worst"]["repeat_clearance_db"],6)
            rows = list(csv.DictReader(detail.read_text().splitlines()))
            self.assertEqual([r["fields"] for r in rows],["","repeat","base","repeat"])
            self.assertEqual([r["delta_db"] for r in rows],["1.0","","",""])
            self.assertEqual(rows[1]["repeat_clearance_db"],"4.0")
            self.assertEqual(rows[2]["base_clearance_db"],"4.0")
            self.assertEqual(rows[3]["repeat_clearance_db"],"")
            tree = ElementTree.parse(plot)
            self.assertEqual(len(tree.findall('.//{*}g[@class="attenuation_floor"]')),3)
            self.assertEqual(len(tree.findall('.//{*}circle[@class="attenuation"]')),1)
            off = Path(tmp,"off.csv")
            off.write_text((assets/"floor-base.csv").read_text().replace(",44,",",20,"))
            p = subprocess.run(cmd+["--ambient",off,"--ambient-headroom-db","6"],capture_output=True,text=True)
            self.assertEqual(json.loads(p.stdout)["ambient"]["issues"],[])

    def test_floor_configuration_required_together(self):
        for update in ({"floor_column":"Floor"},{"min_clearance_db":3},
                       {"floor_column":"dBuV","min_clearance_db":3},
                       {"floor_column":"Floor","min_clearance_db":-1}):
            self.assertIsNone(self.attenuation(2,update=update))

    def test_independent_floor_files_are_distinct(self):
        assets = ROOT/"assets"
        base, repeat = assets/"noise-base.csv", assets/"noise-repeat.csv"
        for profile,files in [("floor-files.json",[]),("floor.json",[base,repeat]),
                              ("floor-files.json",[base,base]),("floor-files.json",[base,assets/"floor-repeat.csv"])]:
            cmd = [sys.executable,ROOT/"scripts/prescan.py",assets/"floor-base.csv",assets/profile,
                   "--attenuation-repeat",assets/"floor-repeat.csv"]
            if files:
                cmd.extend(["--noise-floors",*files])
            p = subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(p.returncode,2)
            self.assertFalse(p.stdout)
            self.assertNotIn("Traceback",p.stderr)

    def test_receiver_status_preserves_display_and_excludes_invalid_levels(self):
        self.cfg = json.loads((ROOT/"assets/receiver-status.json").read_text())
        text = (ROOT/"assets/receiver-status.csv").read_text()
        report = self.sweep(text,expected=2)
        self.assertEqual(report["invalid_status_hz"],[154000,158000,162000])
        self.assertEqual(report["worst"]["remaining_db"],1)
        self.assertEqual([p["observed"]["display"] for p in report["unrated"]],["41","OVER","44"])
        self.assertEqual([float(row[0]) for row in self.rows],[150000,166000])
        self.assertIsNone(self.sweep(text.replace("IF_OVLD","OK"),expected=2))
        self.assertIsNone(self.sweep(text.replace("State","Other"),expected=2))
        self.cfg["receiver"]["status"] = " "
        self.assertIsNone(self.sweep(text,expected=2))

    def test_receiver_status_all_invalid_and_legacy(self):
        self.cfg = json.loads((ROOT/"assets/receiver-status.json").read_text())
        text = (ROOT/"assets/receiver-status.csv").read_text().replace(",OK",",ok")
        report = self.sweep(text,expected=2)
        self.assertIsNone(report["worst"])
        self.assertEqual(report["evaluated"],0)
        self.assertEqual(self.rows,[])
        del self.cfg["receiver"]["columns"]["status"]
        self.assertIsNone(self.sweep(text,expected=2))
        del self.cfg["receiver"]["status"]
        self.assertEqual(self.sweep(text.replace("OVER","40"),expected=0)["evaluated"],5)

    def test_uncertainty_budget(self):
        self.cfg = json.loads((ROOT/"assets/prescan-budget.json").read_text())
        data = self.sweep(expected=2)
        budget = data["uncertainty"]
        self.assertEqual((budget["over"], budget["within"], budget["pending"]), (1, 5, 1))
        self.assertEqual(budget["uncertain_hz"], [120e6])
        self.assertEqual(data["above_limit"], 1)
        self.assertEqual(len(self.rows), 7)
        self.assertEqual(budget["worst"]["hz"], 60e6)
        self.assertEqual(budget["worst"]["signed_standard_db"]["amplifier"], -.3)
        self.assertAlmostEqual(budget["worst"]["combined_db"], math.sqrt(.4**2+.8**2+.2**2+.1**2+.3**2))

    def test_uncertainty_group_signs_and_aliases(self):
        self.cfg.update(corrections={"preamp_gain":0,"cable_loss":0}, uncertainty=dict(k=2, components=[
            dict(id="common", source="reading", standard_db=.3),
            dict(id="gain", source="preamp_gain", standard_db=.5, group="common"),
            dict(id="loss", source="cable_loss", standard_db=.9, group="common")]))
        data = self.sweep(reserve=0, expected=1)["uncertainty"]
        self.assertAlmostEqual(data["rows"][0]["expanded_db"], 1)
        self.assertAlmostEqual(data["rows"][0]["remaining_range_db"][0], 17)

    def test_uncertainty_closed_boundary_and_missing_curve(self):
        component = dict(id="receiver", source="reading", standard_db=1)
        self.cfg.update(corrections={}, uncertainty=dict(k=2, components=[component]),
                        limits=[[30e6,120e6,52,52,"linear"]])
        self.assertEqual(self.sweep(reserve=0,expected=0)["uncertainty"]["within"], 7)
        data = self.sweep(reserve=4,expected=2)
        self.assertEqual(data["uncertainty"]["uncertain_hz"], [60e6])
        self.assertEqual(data["below_reserve"], 1)
        component["standard_db"] = [[45e6, 1], [105e6, 2]]
        data = self.sweep(reserve=0,expected=2)
        self.assertEqual([r["hz"] for r in data["uncertainty"]["missing"]], [30e6, 120e6])
        self.assertEqual(data["evaluated"], 7)
        self.assertFalse(data["unrated"])

    def test_bad_uncertainty_inputs(self):
        self.cfg.update(corrections={})
        good = dict(id="reader", source="reading", standard_db=1)
        for components in ([], [good, good], [dict(good, standard_db=-1)], [dict(good, group="")],
                           [dict(good, source="other")], [dict(good, standard_db=[[30e6, 1],[140e6,-1]])]):
            self.cfg["uncertainty"] = dict(k=2, components=components)
            self.assertIsNone(self.sweep(expected=2))
        self.cfg["uncertainty"] = dict(k=0, components=[good])
        self.assertIsNone(self.sweep(expected=2))
        self.cfg["corrections"] = {"antenna_factor": 1}
        self.cfg["uncertainty"]["k"] = 2
        self.assertIsNone(self.sweep(expected=2))

    def test_partial_correlation_budget_and_order(self):
        self.cfg = json.loads((ROOT/"assets/prescan-correlated.json").read_text())
        for _ in range(2):
            budget = self.sweep(expected=2)["uncertainty"]
            self.assertEqual(budget["correlation_pairs"], 2)
            self.assertAlmostEqual(budget["worst"]["cross_variance_db2"], -.22)
            self.assertAlmostEqual(budget["worst"]["combined_db"], math.sqrt(.72))
            self.assertAlmostEqual(budget["rows"][0]["cross_variance_db2"], -.18)
            self.cfg["uncertainty"]["components"].reverse()

    def test_singular_correlation_and_small_residual(self):
        self.cfg.update(corrections={}, limits=[[30e6,120e6,50,50,"linear"]])
        terms = [dict(id=name, source="reading", standard_db=1) for name in "abc"]
        self.cfg["uncertainty"] = dict(k=2, components=terms,
            correlations=[["a","b",-.5],["b","c",-.5],["c","a",-.5]])
        budget = self.sweep(reserve=0, expected=0)["uncertainty"]
        self.assertEqual(budget["worst"]["combined_db"], 0)
        terms[0]["standard_db"] = 1.000000001
        budget = self.sweep(reserve=0, expected=2)["uncertainty"]
        self.assertAlmostEqual(budget["worst"]["combined_db"], 1e-9, delta=1e-18)

    def test_perfect_correlation_matches_group(self):
        self.cfg.update(corrections={"preamp_gain":0})
        entries = [dict(id="a", source="reading", standard_db=.8, group="shared"),
                   dict(id="b", source="preamp_gain", standard_db=.3, group="shared")]
        self.cfg["uncertainty"] = dict(k=2, components=entries)
        shared = self.sweep(reserve=0)["uncertainty"]["rows"]
        for entry in entries:
            del entry["group"]
        self.cfg["uncertainty"]["correlations"] = [["a","b",1]]
        explicit = self.sweep(reserve=0)["uncertainty"]["rows"]
        for a, b in zip(shared, explicit):
            self.assertAlmostEqual(a["expanded_db"], b["expanded_db"])

    def test_invalid_correlation_matrix(self):
        self.cfg.update(corrections={})
        entries = [dict(id=name, source="reading", standard_db=1) for name in "abc"]
        for pairs in [[], {}, [["a","x",0]], [["a","a",1]], [["a","b",True]],
                      [["a","b",1.01]], [["a","b",.3],["b","a",.3]],
                      [["a","b",1],["a","c",.1]], [["a","b",.9],["b","c",.9],["c","a",-.9]]]:
            self.cfg["uncertainty"] = dict(k=2, components=entries, correlations=pairs)
            self.assertIsNone(self.sweep(expected=2))
        entries[0]["group"] = "common"
        self.cfg["uncertainty"]["correlations"] = [["a","b",.2]]
        self.assertIsNone(self.sweep(expected=2))

    def correlation_table(self):
        self.cfg = json.loads((ROOT/"assets/prescan-correlation-table.json").read_text())
        return self.cfg["uncertainty"]["correlation_table"]

    def test_correlation_table_interpolation(self):
        table = self.correlation_table()
        table["knots"][1]["pairs"] = [["antenna", "receiver", -.1], ["amplifier", "cable", .2]]
        budget = self.sweep(expected=2)["uncertainty"]
        self.assertEqual(budget["correlation_pairs"], 2)
        self.assertEqual(budget["evaluated"], 7)
        rows = budget["rows"]
        self.assertEqual(rows[2]["correlation_table"]["bounds_hz"], [30e6, 75e6])
        self.assertAlmostEqual(rows[2]["correlation_table"]["weight"], 2/3)
        self.assertAlmostEqual(rows[2]["combined_db"]**2, .94-.176)
        self.assertEqual(rows[4]["cross_variance_db2"], 0)
        self.assertAlmostEqual(rows[-1]["cross_variance_db2"], .24)
        self.assertEqual(rows[-1]["correlation_table"]["bounds_hz"], [120e6, 120e6])

    def test_correlation_table_missing_and_exact_only(self):
        table = self.correlation_table()
        table["max_gap_hz"] = 44999999
        data = self.sweep(expected=2)
        self.assertEqual(data["evaluated"], 7)
        self.assertEqual(data["uncertainty"]["evaluated"], 3)
        self.assertEqual(data["uncertainty"]["missing"][0]["correlation_table"]["reason"], "gap")
        table.update(max_gap_hz=0, knots=table["knots"][1:2])
        self.cfg["uncertainty"]["components"][1]["standard_db"][0][0] = 45e6
        budget = self.sweep(expected=2)["uncertainty"]
        self.assertEqual(budget["evaluated"], 1)
        self.assertEqual(budget["missing"][0]["components"], ["antenna"])
        self.assertEqual(budget["missing"][0]["correlation_table"]["reason"], "outside_table")
        self.assertEqual(budget["pending"], 6)

    def test_correlation_table_requires_consistent_valid_knots(self):
        for mutation in ("empty", "order", "negative", "pairs", "fixed", "group", "indefinite"):
            table = self.correlation_table()
            knots = table["knots"]
            budget = self.cfg["uncertainty"]
            if mutation == "empty":
                table["knots"] = []
            elif mutation == "order":
                knots[1]["hz"] = knots[0]["hz"]
            elif mutation == "negative":
                table["max_gap_hz"] = -1
            elif mutation == "pairs":
                knots[1]["pairs"].pop()
            elif mutation == "fixed":
                budget["correlations"] = knots[0]["pairs"]
            elif mutation == "group":
                budget["components"][0]["group"] = "shared"
            else:
                for knot in knots:
                    knot["pairs"] = [["cable", "pad", 0], ["pad", "antenna", 0]]
                knots[-1].update(hz=150e6, pairs=[["cable", "pad", .9], ["pad", "antenna", .9]])
            self.assertIsNone(self.sweep(expected=2), mutation)

    def test_correlation_table_singular_matrices(self):
        table = self.correlation_table()
        for knot, rho in zip(table["knots"], (1, -1, 1)):
            knot["pairs"] = [["receiver", "antenna", rho], ["cable", "receiver", 1],
                             ["antenna", "cable", rho]]
        data = self.sweep(expected=2)["uncertainty"]
        self.assertAlmostEqual(data["rows"][3]["combined_db"]**2, (.4+.2-.9)**2+.1**2+.3**2)
        self.assertAlmostEqual(data["rows"][1]["combined_db"]**2, .6**2+.7**2+2*.6*.7/3+.1**2+.3**2)

    def test_budget_svg_and_csv(self):
        table = self.correlation_table()
        with tempfile.TemporaryDirectory() as tmp:
            profile, out, svg = [Path(tmp, v) for v in ("profile.json", "out.csv", "plot.svg")]
            cmd = [sys.executable, ROOT/"scripts/prescan.py", ROOT/"assets/prescan.csv",
                   profile, "--reserve-db", "3", "--budget-csv", out, "--svg", svg]
            def run():
                profile.write_text(json.dumps(self.cfg))
                proc = subprocess.run(cmd, text=True, capture_output=True)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertTrue(proc.stdout, proc.stderr)
                tree = ElementTree.parse(svg)
                self.assertEqual(tree.getroot().get("height"), "970")
                with out.open() as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 7)
                return rows, [el.get("class") for el in tree.findall(".//{*}g")]

            rows, marks = run()
            self.assertEqual(svg.read_text(), (ROOT/"assets/prescan-budget.svg").read_text())
            self.assertEqual(marks.count("budget-over"), 1)
            self.assertEqual(marks.count("budget-uncertain"), 1)
            self.assertEqual(rows[2]["status"], "over")
            self.assertAlmostEqual(float(rows[2]["weight"]), 2/3)
            self.assertAlmostEqual(float(rows[-1]["remaining_high_db"]), 2.8142494559)
            self.assertEqual(rows[-1]["status"], "uncertain")
            table["max_gap_hz"] = 0
            self.cfg["limits"] = [[45e6, 120e6, 44, 44, "linear"]]
            rows, marks = run()
            self.assertEqual(marks.count("missing_budget"), 4)
            self.assertEqual(marks.count("unrated"), 1)
            self.assertEqual(rows[0]["status"], "unrated")
            self.assertEqual(rows[1]["status"], "missing_budget")
            self.assertEqual(json.loads(rows[1]["issues_json"])["correlation_table"]["reason"], "gap")
            self.assertEqual(rows[1]["remaining_low_db"], "")
            self.assertTrue(rows[1]["remaining_db"])
            self.cfg["limits"] = []
            rows, marks = run()
            self.assertEqual(marks.count("unrated"), 7)
            self.assertTrue(all(not r["remaining_db"] for r in rows))

    def test_budget_export_path_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg, out = Path(tmp,"settings.json"), Path(tmp,"out.csv")
            out.write_text("keep")
            cmd = [sys.executable, ROOT/"scripts/prescan.py", ROOT/"assets/prescan.csv",
                   cfg, "--budget-csv", out]
            for extra in ([], ["--csv", out], ["--budget-csv", cfg]):
                if extra:
                    self.correlation_table()
                cfg.write_text(json.dumps(self.cfg))
                proc = subprocess.run(cmd+extra, text=True, capture_output=True)
                self.assertEqual(proc.returncode, 2)
                self.assertFalse(proc.stdout)
                self.assertEqual(out.read_text(), "keep")
                self.assertEqual(json.loads(cfg.read_text()), self.cfg)

    def test_budget_panel_after_attenuation(self):
        assets = ROOT/"assets"
        cfg = json.loads((assets/"attenuation.json").read_text())
        cfg["uncertainty"] = dict(k=2, components=[dict(id="rx",source="reading",standard_db=1)])
        with tempfile.TemporaryDirectory() as tmp:
            settings, plot = Path(tmp,"profile.json"), Path(tmp,"combined.svg")
            settings.write_text(json.dumps(cfg))
            proc = subprocess.run([sys.executable, ROOT/"scripts/prescan.py", assets/"attenuation-base.csv",
                                   settings, "--attenuation-repeat", assets/"attenuation-repeat.csv",
                                   "--reserve-db","3","--svg",plot],capture_output=True,text=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            tree = ElementTree.parse(plot)
            self.assertEqual(tree.getroot().get("height"), "1310")
            self.assertEqual(len(tree.findall('.//{*}circle[@class="attenuation"]')), 2)
            marks = tree.findall('.//{*}g[@class="budget-uncertain"]/{*}circle')
            self.assertEqual(len(marks), 1)
            self.assertGreater(float(marks[0].get("cy")), 980)
