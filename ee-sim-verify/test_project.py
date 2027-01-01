import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent
POWER = ROOT.parent / "ee-power-emi/assets"
EXAMPLE = ROOT / "assets/project.json"


class ProjectTests(unittest.TestCase):
    def execute(self, checks=None, code=0):
        with tempfile.TemporaryDirectory() as tmp:
            plan = EXAMPLE
            if checks is not None:
                plan = Path(tmp, "input.json")
                plan.write_text(json.dumps({"checks": checks}))
            result = subprocess.run([sys.executable, ROOT / "scripts/project.py", plan,
                                     "--out", "reports/board",
                                     *(["--jobs", "2"] if checks is None else [])], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, code, result.stderr)
            report = Path(tmp, "reports/board.json")
            summary = report.with_suffix(".md").read_text()
            content = json.loads(report.read_text())
            self.assertEqual(content["counts"], json.loads(result.stdout))
            return content, summary

    def test_reset_release(self):
        check = dict(id="POR", tool="sequence", args=[str(POWER/"reset-release.json")],
                     metrics=[dict(path="valid_before.0.duration_s.0")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("reset_n 前共同稳定时间过短", md)
        self.assertIn("io_v 窗内 253.333 至 380 μs", md)

    def test_power_cycle_before_enable(self):
        check = dict(id="ENABLE", tool="sequence", args=[str(POWER/"restart-enable.json")],
                     metrics=[dict(path="power_cycles.0.duration_s.1")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("紧邻 enable 之前", md)
        self.assertIn("边沿 3.49 至 4.01 ms，保持 0.27 至 0.83 ms", md)

    def test_power_cycle(self):
        check = dict(id="OFF", tool="sequence", args=[str(POWER/"restart.json")],
                     metrics=[dict(path="power_cycles.0.duration_s.1")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("共同低电压保持时间过短 1.56 至 1.64 ms", md)

    def test_supply_transitions(self):
        check = dict(id="EDGE", tool="sequence", args=[str(POWER/"transitions.json")],
                     metrics=[dict(path="transitions.1.duration_s.1")])
        result, md = self.execute([check], code=3)
        self.assertEqual(result["results"][0]["status"], "incomplete")
        self.assertIn("core_v 上升时间 满足", md)
        self.assertIn("io_v 下降时间 待复核", md)
        self.assertIn("duration_uncertain", md)

    def test_rail_reversal(self):
        check = dict(id="RAMP", tool="sequence", args=[str(POWER/"ramp.json")],
                     metrics=[dict(path="ramps.0.reverse_range_v.0")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("core_v 上电回落 超限", md)
        self.assertIn("采样点 200 与 400 μs", md)
        self.assertIn("io_v 上电回落 满足", md)

    def test_voltage_tracking(self):
        check = dict(id="TRACK", tool="sequence", args=[str(POWER/"sequence-tracking.json")],
                     metrics=[dict(path="tracking.0.violations")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("core_v − io_v 超限", md)
        self.assertIn("确认超限 7 点，首次 600 μs", md)

    def test_power_sequence(self):
        check = dict(id="SEQ", tool="sequence", args=[str(POWER/"sequence.json")],
                     metrics=[dict(path="delays.1.margin_s", unit="s")])
        result, md = self.execute([check], code=1)
        self.assertEqual(result["results"][0]["status"], "outside")
        self.assertIn("io_fall → core_fall 超限 490 至 710 μs", md)
        self.assertIn("core_rise → io_rise 满足 590 至 810 μs", md)

    def test_skew_uncertainty_alongside_scd_failure(self):
        check = dict(id="PAIR", name="pair", tool="skew",
                     args=[str(ROOT/"assets/skew.s4p"), "--ports", *"1234", "--bound-ps", "100",
                           "--max-scd-db", "-20", "--max-abs-skew-ps", "25",
                           "--relative-phase-error-deg", "0.1"],
                     metrics=[dict(path="max_scd_db", unit="dB")])
        report, summary = self.execute([check], code=1)
        row = report["results"][0]
        self.assertEqual(row["status"], "outside")
        self.assertTrue(row["incomplete"])
        self.assertIn("待复核 10 段", summary)
        self.assertIn("P−N -24 ± 1.11111 ps", summary)

    def test_coupon_coverage(self):
        assets = ROOT.parent/"ee-pcb-layout/assets"
        cfg = json.loads((assets/"coupon.json").read_text())
        cfg["stack"] = str(assets/"stack.json")
        row = cfg["coupons"][0]
        row["csv"] = str(assets/"coupon.csv")
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp)/"coupons.json"
            check = dict(id="TDR", name="coupon", tool="coupon", args=[str(plan)],
                         metrics=[dict(path="minimum_margin_ohm", unit="Ω")])
            cfg["coupons"].append(dict(row, id="missing", gate_ns=[0, 2]))
            plan.write_text(json.dumps(cfg))
            report, _ = self.execute([check], code=1)
            result = report["results"][0]
            self.assertEqual(result["status"], "outside")
            self.assertTrue(result["incomplete"])
            self.assertEqual(result["metrics"][0]["value"], -1)
            cfg["coupons"].pop(0)
            plan.write_text(json.dumps(cfg))
            report, _ = self.execute([check], code=3)
            self.assertEqual(report["counts"], {"incomplete": 1})

    def test_incomplete_table_and_dependent_trigger(self):
        checks = [c for c in json.loads(EXAMPLE.read_text())["checks"] if c["id"] in ("CSA-04", "CSA-05")]
        for check in checks:
            for i, arg in enumerate(check["args"]):
                if arg.startswith("../../"):
                    check["args"][i] = str((EXAMPLE.parent/arg).resolve())
        with tempfile.TemporaryDirectory() as folder:
            cfg = json.loads(Path(checks[0]["args"][0]).read_text())
            cfg["min_per_bin"] = 3
            path = Path(folder)/"more.json"
            path.write_text(json.dumps(cfg))
            checks[0]["args"][0] = str(path)
            report, _ = self.execute(checks[::-1], code=3)
            self.assertEqual(report["counts"], {"incomplete": 2})
            self.assertEqual(report["results"][0]["data"]["checked_count"], 0)

    def test_unresolved_weave_angle(self):
        item = next(c for c in json.loads(EXAMPLE.read_text())["checks"] if c["id"] == "PCB-13")
        with tempfile.TemporaryDirectory() as folder:
            board, config = [(EXAMPLE.parent/p).resolve() for p in item["args"][:2]]
            model = json.loads(config.read_text())
            model.update(installed_deg=15, candidate_deg=[], angle_max_samples=3)
            path = Path(folder)/"window.json"
            path.write_text(json.dumps(model))
            item["args"][:2] = [str(board), str(path)]
            report, _ = self.execute([item], code=3)
            self.assertEqual(report["counts"], {"incomplete": 1})
            self.assertIsNone(report["results"][0]["metrics"][3]["value"])
            item["args"].extend(["--angle-max-samples", "100"])
            report, _ = self.execute([item])
            self.assertEqual(report["counts"], {"within": 1})

    def test_partial_esr_curve(self):
        item = next(c for c in json.loads(EXAMPLE.read_text())["checks"] if c["id"] == "PWR-10")
        with tempfile.TemporaryDirectory() as folder:
            curve = Path(folder)/"partial.csv"
            curve.write_text("hz,esr_mohm\n500000,30\n1000000,30\n")
            item["args"] = [str(POWER/"cap_current.csv"), "--esr-table", str(curve)]
            report, _ = self.execute([item], code=1)
            row = report["results"][0]
            self.assertTrue(row["incomplete"])
            self.assertEqual(row["status"], "outside")
            self.assertIsNone(row["metrics"][1]["value"])
            self.assertAlmostEqual(row["metrics"][3]["margin"], -10)
            curve.write_text("hz,esr_mohm\n500000,20\n1000000,20\n")
            report, _ = self.execute([item], code=3)
            self.assertEqual(report["counts"], {"incomplete": 1})

    def test_missing_clock_edge(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"gap.csv"
            path.write_text("time_s\n0\n8e-9\n24e-9\n32e-9\n")
            clock = next(c for c in json.loads(EXAMPLE.read_text())["checks"] if c["id"]=="CLK-01")
            clock["args"][0] = str(path)
            data, summary = self.execute([clock], code=3)
            self.assertEqual(data["counts"], {"incomplete": 1})
            self.assertEqual(data["results"][0]["data"]["suspect_intervals"][0]["index"], 1)

    def test_project_from_another_directory(self):
        data, summary = self.execute(code=1)
        self.assertEqual(data["counts"], {"within": 18, "outside": 74, "unrated": 1})
        self.assertIn("BUS-01", summary)
        by_id = {row["spec"]["id"]: row for row in data["results"]}
        self.assertEqual(by_id["PDN-01"]["status"], "outside")
        self.assertEqual(by_id["PDN-02"]["status"], "within")
        self.assertAlmostEqual(by_id["PDN-02"]["metrics"][0]["value"], 9.75, delta=0.02)
        self.assertEqual(by_id["PCB-07"]["status"], "outside")
        self.assertAlmostEqual(by_id["PCB-07"]["metrics"][1]["value"], 24.613502299)
        burst = by_id["PDN-06"]
        self.assertEqual(burst["status"], "outside")
        self.assertEqual(burst["metrics"][0]["value"], 200)
        self.assertAlmostEqual(burst["metrics"][1]["value"], 11.7, delta=.02)
        self.assertEqual(burst["metrics"][3]["value"], 700)
        transfer = by_id["PDN-05"]
        self.assertEqual(transfer["status"], "outside")
        self.assertAlmostEqual(transfer["metrics"][1]["value"], 7.212993513)
        self.assertAlmostEqual(transfer["metrics"][2]["margin"], -1.234465659)
        shunt = by_id["PDN-04"]
        self.assertEqual(shunt["status"], "outside")
        self.assertTrue(shunt["incomplete"])
        self.assertAlmostEqual(shunt["metrics"][2]["value"], 25)
        self.assertEqual([m["value"] for m in shunt["metrics"][3:]], [11, 2])
        decap = by_id["PDN-03"]
        self.assertEqual(decap["status"], "within")
        self.assertEqual(decap["metrics"][1]["value"], 3)
        self.assertAlmostEqual(decap["metrics"][3]["margin"], 1.386752173)
        skew = by_id["SI-02"]
        self.assertEqual(skew["status"], "outside")
        self.assertAlmostEqual(skew["metrics"][0]["value"], -9.996904839)
        self.assertEqual(skew["metrics"][4]["value"], 24)
        self.assertAlmostEqual(skew["metrics"][5]["value"], -26.020599913)
        lossy = by_id["RF-16"]
        self.assertEqual(lossy["status"], "outside")
        self.assertEqual(lossy["data"]["file"], "RF-15")
        self.assertTrue(lossy["data"]["feed_bounds"])
        self.assertAlmostEqual(lossy["metrics"][0]["value"], 15.697563419)
        self.assertAlmostEqual(lossy["metrics"][1]["value"], 88.235236378)
        self.assertEqual(lossy["metrics"][3]["value"], "alternate")
        modeled = by_id["RF-19"]
        self.assertEqual(modeled["status"], "within")
        self.assertEqual(len(modeled["data"]["models"]), 3)
        self.assertLess(modeled["data"]["max_check_error"], 1e-12)
        self.assertAlmostEqual(modeled["data"]["worst_corrected_db"], 11.13489215)
        remate = by_id["RF-18"]
        self.assertEqual(remate["status"], "outside")
        self.assertEqual(remate["data"]["failed_hz"], [2450000000])
        self.assertAlmostEqual(remate["data"]["max_span"], .007535972)
        self.assertIn("verify_b.s1p", summary)
        self.assertIn("verify_c.s1p", summary)
        osl = by_id["RF-17"]
        self.assertEqual(osl["status"], "within")
        self.assertEqual(osl["coverage"]["direct_count"], 3)
        self.assertLess(osl["data"]["max_check_error"], 1e-12)
        self.assertAlmostEqual(osl["data"]["worst_corrected_db"], 11.13489215)
        feed = by_id["RF-15"]
        self.assertIn("# Hz S RI", feed["export_s1p"])
        self.assertEqual(feed["status"], "outside")
        self.assertEqual(feed["coverage"]["direct_count"], 3)
        self.assertAlmostEqual(feed["metrics"][0]["value"], 11.13489215)
        self.assertAlmostEqual(feed["metrics"][2]["value"], 5.462548665)
        scope = by_id["RF-14"]
        self.assertEqual(scope["status"], "outside")
        self.assertAlmostEqual(scope["metrics"][0]["margin"], -5.19870088)
        self.assertAlmostEqual(scope["metrics"][1]["value"], .247956995)
        self.assertEqual(scope["metrics"][3]["value"], 4)
        xt = by_id["RF-13"]
        self.assertEqual(xt["status"], "outside")
        self.assertAlmostEqual(xt["metrics"][0]["margin"], -5.11852093)
        self.assertAlmostEqual(xt["metrics"][1]["margin"], -4.96964367)
        self.assertEqual(xt["metrics"][3]["value"], "fall")
        rx = by_id["RF-12"]
        self.assertEqual(rx["status"], "outside")
        self.assertAlmostEqual(rx["metrics"][1]["margin"], -4.75956701)
        self.assertAlmostEqual(rx["metrics"][2]["value"], 213.24986855)
        self.assertGreater(rx["metrics"][3]["margin"], 0)
        self.assertEqual(rx["coverage"]["direct_count"], 21)
        edge = by_id["RF-11"]
        self.assertEqual(edge["status"], "outside")
        self.assertAlmostEqual(edge["metrics"][0]["margin"], -2.018721916)
        self.assertAlmostEqual(edge["metrics"][2]["value"], -2.639125065)
        self.assertIn("source_y_dc_re", by_id["EMI-06"]["export_csv"])
        self.assertAlmostEqual(by_id["EMI-07"]["metrics"][0]["margin"], -6.99894033)
        self.assertEqual(by_id["EMI-08"]["metrics"][2]["value"], 129)
        self.assertIn("输入 EMI-06", summary)
        coupled = by_id["RF-10"]
        self.assertEqual(coupled["status"], "outside")
        self.assertAlmostEqual(coupled["metrics"][0]["value"], -1.27579722)
        self.assertEqual(coupled["metrics"][-1]["value"], 13)
        aperture = by_id["CSA-06"]
        self.assertEqual(aperture["status"], "outside")
        self.assertEqual(aperture["data"]["missing_pulses"], [3])
        self.assertEqual(aperture["data"]["multiple_pulses"], [4])
        self.assertEqual(aperture["data"]["failed_count"], 2)
        self.assertEqual(aperture["data"]["min_margin_ns"], -1085)
        triggers = by_id["CSA-05"]
        self.assertEqual(triggers["status"], "outside")
        self.assertEqual(triggers["data"]["previous_match_count"], 2)
        self.assertEqual(triggers["data"]["covered_directions"], 2)
        self.assertEqual(triggers["data"]["max_abs_error_ticks"], 185)
        table = by_id["CSA-04"]
        self.assertEqual(table["status"], "within")
        self.assertEqual(table["data"]["fixed_common_ticks"], [])
        self.assertEqual(table["data"]["validated_table"], [111, 296])
        self.assertEqual([r["min_margin_ns"] for r in table["data"]["rows"]], [365, 715])
        holdout = by_id["CSA-03"]
        self.assertEqual(holdout["status"], "outside")
        self.assertEqual(holdout["metrics"][3]["margin"], -80)
        self.assertIsNone(holdout["data"]["validated_tick"])
        pwm = by_id["CSA-02"]
        self.assertEqual(pwm["status"], "outside")
        self.assertEqual(pwm["metrics"][1]["margin"], -3)
        self.assertEqual(pwm["metrics"][3]["value"], 2560)
        sense = by_id["CSA-01"]
        self.assertEqual(sense["status"], "outside")
        self.assertEqual(sense["data"]["recommended"], "kelvin")
        self.assertAlmostEqual(sense["metrics"][1]["margin"], -96.076333385)
        self.assertAlmostEqual(sense["metrics"][4]["value"], 100.926333385)
        calibrated = by_id["PCB-15"]
        self.assertEqual(calibrated["status"], "outside")
        self.assertEqual(calibrated["data"]["sampled_status"], "within")
        self.assertAlmostEqual(calibrated["metrics"][1]["value"], .34040388677)
        self.assertLess(calibrated["metrics"][2]["margin"], 0)
        panel = by_id["PCB-14"]
        self.assertEqual(panel["status"], "outside")
        self.assertEqual(panel["metrics"][1]["value"], 3)
        self.assertEqual(panel["metrics"][2]["value"], 15)
        self.assertAlmostEqual(panel["metrics"][3]["value"], .1115083795)
        angle = by_id["PCB-13"]
        self.assertEqual(angle["status"], "outside")
        self.assertEqual(angle["metrics"][4]["value"], 15)
        self.assertAlmostEqual(angle["metrics"][5]["value"], .052155175)
        layers = by_id["PCB-12"]
        self.assertEqual(layers["status"], "outside")
        self.assertAlmostEqual(layers["metrics"][1]["value"]-layers["metrics"][0]["value"], .6)
        self.assertAlmostEqual(layers["metrics"][3]["margin"], -.874799713)
        routed = by_id["PCB-11"]
        self.assertEqual(routed["status"], "outside")
        self.assertAlmostEqual(routed["metrics"][3]["margin"], -6.430142556)
        fitted = by_id["PCB-10"]
        self.assertEqual(fitted["status"], "outside")
        self.assertEqual(fitted["data"]["sampled_status"], "within")
        self.assertAlmostEqual(fitted["metrics"][0]["margin"], .06)
        self.assertAlmostEqual(fitted["metrics"][3]["margin"], -6.18)
        weave = by_id["PCB-09"]
        self.assertEqual(weave["status"], "outside")
        self.assertAlmostEqual(weave["metrics"][0]["margin"], -6.9)
        self.assertAlmostEqual(weave["metrics"][1]["value"], 30)
        parallel = by_id["PCB-08"]
        self.assertEqual(parallel["status"], "outside")
        self.assertAlmostEqual(parallel["metrics"][0]["margin"], -5.2)
        self.assertAlmostEqual(parallel["metrics"][1]["value"], .4)
        snubber = by_id["PWR-05"]
        self.assertEqual(snubber["status"], "within")
        self.assertEqual([m["value"] for m in snubber["metrics"][3:6]], [2, 12, 330])
        self.assertAlmostEqual(snubber["metrics"][7]["margin"], 3, delta=.15)
        self.assertAlmostEqual(snubber["metrics"][8]["value"], 1, delta=.001)
        self.assertAlmostEqual(snubber["metrics"][10]["value"], 99.95, delta=.01)
        corners = by_id["PWR-06"]
        self.assertEqual(corners["status"], "outside")
        self.assertEqual([m["value"] for m in corners["metrics"][:3]], [6, 18, 0])
        self.assertAlmostEqual(corners["metrics"][4]["value"], 63.2, delta=.15)
        sharing = by_id["PWR-11"]
        self.assertEqual(sharing["status"], "outside")
        self.assertAlmostEqual(sharing["metrics"][1]["margin"], -1.023205166)
        self.assertAlmostEqual(sharing["metrics"][5]["value"], 16.735733196)
        cap = by_id["PWR-10"]
        self.assertEqual(cap["status"], "outside")
        self.assertGreater(cap["metrics"][0]["margin"], 0)
        self.assertAlmostEqual(cap["metrics"][1]["margin"], -11.25)
        flux = by_id["PWR-09"]
        self.assertEqual(flux["status"], "outside")
        self.assertAlmostEqual(flux["metrics"][0]["margin"], -.120346755)
        self.assertAlmostEqual(flux["metrics"][3]["value"], .025127151)
        self.assertEqual(flux["metrics"][2]["value"], 3.8)
        inductor = by_id["PWR-08"]
        self.assertEqual(inductor["status"], "outside")
        self.assertAlmostEqual(inductor["metrics"][0]["margin"], -.149437037)
        self.assertAlmostEqual(inductor["metrics"][2]["value"], 115.312351217)
        self.assertEqual(inductor["metrics"][4]["value"], "wide")
        offsets = by_id["PWR-14"]
        self.assertEqual(offsets["status"], "outside")
        self.assertAlmostEqual(offsets["metrics"][-1]["margin"], -.504164)
        fixture = by_id["PWR-12"]
        self.assertEqual(fixture["status"], "within")
        self.assertEqual(fixture["data"]["current_lag_ns"], .6)
        calibrated_power = by_id["PWR-13"]
        self.assertEqual(calibrated_power["status"], "within")
        self.assertAlmostEqual(calibrated_power["metrics"][1]["value"], 32.5265)
        switching = by_id["PWR-07"]
        self.assertEqual(switching["status"], "outside")
        self.assertAlmostEqual(switching["metrics"][2]["value"], 32)
        self.assertAlmostEqual(switching["metrics"][3]["margin"], -.4375)
        damping = by_id["PWR-04"]
        self.assertEqual(damping["status"], "within")
        self.assertEqual([m["value"] for m in damping["metrics"]], [16, 3, 0])
        filters = by_id["PWR-03"]
        self.assertEqual(filters["status"], "outside")
        self.assertAlmostEqual(filters["metrics"][1]["value"], 21.48, places=2)
        passive = by_id["RF-09"]
        self.assertEqual(passive["status"], "outside")
        self.assertAlmostEqual(passive["metrics"][0]["value"], .72)
        self.assertAlmostEqual(passive["metrics"][1]["margin"], -.439)
        self.assertEqual(passive["metrics"][2]["value"], 2e9)
        selection = by_id["RF-08"]
        self.assertEqual(selection["status"], "within")
        self.assertEqual([m["value"] for m in selection["metrics"]], [8, 4, 3, 3])
        two_tone = by_id["RF-07"]
        self.assertEqual(two_tone["status"], "outside")
        self.assertAlmostEqual(two_tone["metrics"][1]["margin"], -18.5816356)
        rx = by_id["RF-06"]
        self.assertEqual(rx["status"], "outside")
        self.assertAlmostEqual(rx["metrics"][1]["margin"], .57728344)
        gain = by_id["RF-05"]
        self.assertEqual(gain["status"], "outside")
        self.assertAlmostEqual(gain["metrics"][0]["margin"], -.96688275)
        strobe = by_id["BUS-03"]
        self.assertEqual(strobe["status"], "outside")
        self.assertEqual(strobe["metrics"][0]["value"], 3)
        self.assertAlmostEqual(strobe["metrics"][1]["value"], -42.531481282)
        self.assertAlmostEqual(strobe["metrics"][4]["value"], 140.641666152)
        self.assertIn("source_y_dc_re", by_id["EMI-06"]["export_csv"])
        self.assertAlmostEqual(by_id["EMI-07"]["metrics"][0]["margin"], -6.99894033)
        self.assertEqual(by_id["EMI-08"]["metrics"][2]["value"], 129)
        self.assertIn("输入 EMI-06", summary)
        coupled = by_id["EMI-06"]
        self.assertEqual(coupled["status"], "within")
        self.assertAlmostEqual(coupled["metrics"][0]["value"], .00092535)
        self.assertAlmostEqual(coupled["metrics"][1]["value"], 7.23140462)
        self.assertFalse(coupled["metrics"][1]["rated"])
        self.assertAlmostEqual(coupled["metrics"][2]["margin"], 21.8384739)
        source = by_id["EMI-05"]
        self.assertEqual(source["status"], "within")
        self.assertAlmostEqual(source["metrics"][0]["margin"], .91068418)
        self.assertEqual(source["metrics"][1]["value"], 3)
        self.assertEqual(source["metrics"][3]["value"], "minus")
        choke = by_id["EMI-04"]
        self.assertEqual(choke["status"], "outside")
        self.assertAlmostEqual(choke["metrics"][0]["margin"], -3.58016778)
        self.assertEqual(choke["metrics"][2]["value"], "plus")
        self.assertAlmostEqual(choke["metrics"][5]["value"], 32.74715757)
        self.assertEqual(choke["metrics"][6]["value"], "reversed")
        self.assertAlmostEqual(choke["metrics"][7]["value"], -4.91591609)
        self.assertFalse(choke["metrics"][7]["rated"])
        dm = by_id["EMI-03"]
        self.assertEqual(dm["status"], "outside")
        self.assertAlmostEqual(dm["metrics"][0]["margin"], -28.05169479)
        self.assertAlmostEqual(dm["metrics"][4]["value"], 3.87316765)
        deskew = by_id["EYE-04"]
        self.assertEqual(deskew["status"], "outside")
        self.assertAlmostEqual(deskew["metrics"][1]["margin"], -.129224755)
        self.assertEqual(deskew["metrics"][3]["value"], "P5")
        self.assertAlmostEqual(deskew["metrics"][4]["value"], .048963436)
        pair = by_id["EYE-03"]
        self.assertEqual(pair["status"], "outside")
        self.assertAlmostEqual(pair["metrics"][0]["margin"], .248388594)
        self.assertAlmostEqual(pair["metrics"][2]["margin"], -.100559945)
        self.assertAlmostEqual(pair["metrics"][3]["margin"], .203384105)
        channel = by_id["EYE-02"]
        self.assertEqual(channel["status"], "outside")
        self.assertAlmostEqual(channel["metrics"][1]["margin"], -.049710263)
        self.assertAlmostEqual(channel["metrics"][2]["value"], -39.205053248)
        routed = by_id["TERM-03"]
        self.assertEqual(routed["status"], "outside")
        self.assertEqual([m["value"] for m in routed["metrics"][:3]], [15,90,230])
        self.assertAlmostEqual(routed["metrics"][4]["value"], -.25991, delta=.003)
        place = by_id["TERM-02"]
        self.assertEqual(place["status"], "outside")
        self.assertAlmostEqual(place["metrics"][0]["value"], -.27577, delta=.003)
        self.assertGreater(place["metrics"][1]["value"], .09)
        self.assertEqual([m["value"] for m in place["metrics"][2:]], [1,2,36])
        term = by_id["TERM-01"]
        self.assertEqual(term["status"], "outside")
        self.assertLess(term["metrics"][2]["value"], -.35)
        self.assertEqual(term["metrics"][3]["value"], 33)
        self.assertAlmostEqual(term["metrics"][4]["value"], .01005, delta=.001)
        eye = by_id["EYE-01"]
        self.assertEqual(eye["status"], "outside")
        self.assertAlmostEqual(eye["metrics"][1]["value"], 687.275793564)
        self.assertAlmostEqual(eye["metrics"][3]["margin"], -.1180691306)
        self.assertAlmostEqual(eye["metrics"][4]["value"], -42.724206436)
        tia = by_id["TIA-01"]
        self.assertEqual(tia["status"], "outside")
        self.assertAlmostEqual(tia["metrics"][0]["margin"], -34.044081394)
        self.assertAlmostEqual(tia["metrics"][3]["margin"], .490257271)
        self.assertEqual(tia["metrics"][4]["value"], 2.2)
        amp = by_id["RF-04"]
        self.assertEqual(amp["status"], "outside")
        self.assertAlmostEqual(amp["metrics"][0]["value"], 10/13)
        chain = by_id["RF-01"]
        self.assertEqual(chain["status"], "outside")
        self.assertAlmostEqual(chain["metrics"][0]["margin"], -0.421335, places=5)
        self.assertEqual(chain["metrics"][1]["value"], 2.45e9)
        dut = by_id["RF-02"]
        self.assertEqual(dut["status"], "within")
        self.assertAlmostEqual(dut["metrics"][0]["value"], 2.498775, places=5)
        self.assertLess(dut["metrics"][1]["value"], 1e-12)
        tdr = by_id["RF-03"]
        self.assertEqual(tdr["status"], "outside")
        self.assertAlmostEqual(tdr["metrics"][1]["value"], 75, delta=0.2)
        self.assertEqual(tdr["data"]["excursions"][0]["direction"], "high")
        dual = by_id["AMP-02"]
        self.assertEqual(dual["status"], "outside")
        self.assertAlmostEqual(dual["metrics"][0]["value"], 66.1257951)
        self.assertAlmostEqual(dual["metrics"][1]["margin"], -23.486, delta=.02)
        self.assertEqual(dual["metrics"][4]["value"], 68)
        amp = by_id["AMP-01"]
        self.assertEqual(amp["status"], "outside")
        self.assertEqual(amp["metrics"][0]["value"], 1500)
        self.assertAlmostEqual(amp["metrics"][1]["margin"], -30.104372401)
        self.assertEqual(amp["metrics"][4]["value"], 47)
        crystal = by_id["XTAL-01"]
        self.assertEqual(crystal["status"], "outside")
        self.assertAlmostEqual(crystal["metrics"][0]["margin"], -5.766521005)
        self.assertAlmostEqual(crystal["metrics"][2]["value"], 4.757288408)
        self.assertEqual(crystal["metrics"][3]["value"], 21)
        clock = by_id["CLK-01"]
        self.assertEqual(clock["status"], "within")
        self.assertAlmostEqual(clock["metrics"][2]["margin"], .0638608083)
        self.assertAlmostEqual(clock["metrics"][4]["margin"], .02351)
        jitter = by_id["ADC-08"]
        self.assertEqual(jitter["status"], "outside")
        self.assertAlmostEqual(jitter["metrics"][1]["value"],311.892942043)
        self.assertAlmostEqual(jitter["metrics"][3]["margin"],-6.284876274)
        psrr = by_id["ADC-07"]
        self.assertEqual(psrr["status"], "outside")
        self.assertEqual(psrr["metrics"][0]["value"],100000)
        self.assertAlmostEqual(psrr["metrics"][1]["value"],40.00044998)
        mux = by_id["ADC-06"]
        self.assertEqual(mux["status"], "outside")
        self.assertAlmostEqual(mux["metrics"][2]["value"], .241236206)
        self.assertEqual(mux["metrics"][3]["value"], 156250)
        self.assertAlmostEqual(mux["metrics"][4]["value"], 26.563660589)
        self.assertAlmostEqual(mux["metrics"][6]["value"], .241238352)
        folded = by_id["ADC-05"]
        self.assertEqual(folded["status"], "outside")
        self.assertAlmostEqual(folded["metrics"][0]["value"], 16.877, places=3)
        noise = by_id["ADC-04"]
        self.assertEqual(noise["status"], "outside")
        self.assertAlmostEqual(noise["metrics"][1]["value"], .42199468)
        hist = by_id["ADC-03"]
        self.assertEqual(hist["status"], "outside")
        self.assertEqual(hist["metrics"][2]["value"], 7)
        self.assertAlmostEqual(hist["metrics"][1]["margin"], 0.1)
        modes = by_id["EMI-02"]
        self.assertEqual(modes["status"], "outside")
        self.assertAlmostEqual(modes["metrics"][0]["margin"], -5)
        self.assertAlmostEqual(modes["metrics"][3]["value"], 8e5)
        fit = by_id["PCB-06"]
        self.assertEqual(fit["status"], "within")
        self.assertAlmostEqual(fit["metrics"][0]["margin"], .05)
        heated = by_id["PCB-05"]
        self.assertEqual(heated["status"], "outside")
        self.assertAlmostEqual(heated["metrics"][2]["value"], 46.78636, places=5)
        bridge = by_id["PCB-04"]
        self.assertEqual(bridge["status"], "within")
        self.assertAlmostEqual(bridge["metrics"][0]["value"], 2.51356, places=5)
        sheet = by_id["PCB-03"]
        self.assertEqual(sheet["status"], "outside")
        self.assertAlmostEqual(sheet["metrics"][0]["value"], 1.93878, places=5)
        dc = by_id["PCB-02"]
        self.assertEqual(dc["status"], "outside")
        self.assertAlmostEqual(dc["metrics"][1]["margin"], -2.0100366)
        clock = by_id["BUS-02"]
        self.assertEqual(clock["status"], "outside")
        self.assertAlmostEqual(clock["metrics"][1]["margin"], -100)
        self.assertAlmostEqual(clock["metrics"][3]["value"] * 1e6, 3.1)
        bus = by_id["BUS-01"]
        self.assertEqual(bus["status"], "outside")
        self.assertAlmostEqual(bus["metrics"][1]["margin"], -50)
        self.assertIn("ADC-02", summary)
        self.assertIn("未评级", summary)
        self.assertEqual(data["results"][-1]["data"]["worst"]["hz"], 60e6)

    def test_continue_and_do_not_hide_errors(self):
        rows = [{"id": "absent", "tool": "loop", "args": ["absent.csv"]},
                {"id": "bad", "tool": "adc", "args": []},
                {"id": "ok", "tool": "loop", "args": [str(POWER/"loop.csv"), "--min-pm-deg", "7"]}]
        data, summary = self.execute(rows, code=2)
        self.assertEqual(data["counts"], {"error": 2, "within": 1})
        self.assertIn("absent.csv", summary)

    def test_metric_thresholds(self):
        common = dict(tool="loop", args=[str(POWER/"loop.csv")])
        rows = [dict(common, id="A", metrics=[dict(path="unity_gain.0.pm_deg", min=40)]),
                dict(common, id="B", metrics=[dict(path="min_pm_deg", min=10)]),
                dict(common, id="C", metrics=[dict(path=["negative_real_axis", 0, "gm_db"], max=3)])]
        data, _ = self.execute(rows, code=1)
        self.assertEqual(data["counts"], {"within": 2, "outside": 1})
        self.assertEqual(data["results"][1]["metrics"][0]["margin"], -3)

    def test_unknown_margin(self):
        common = dict(tool="rail", args=[str(POWER/"rail.csv"), "--target-v", "3.3", "--band-mv",
                                         "20", "--hold-s", "1", "--max-settle-s", "5e-6"])
        data, _ = self.execute([dict(common, id="unsettled")], code=3)
        self.assertEqual(data["counts"], {"incomplete": 1})

    def test_partial_and_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = json.loads((POWER/"prescan.json").read_text())
            cfg["limits"] = cfg["limits"][1:]
            profile = Path(tmp, "profile.json")
            profile.write_text(json.dumps(cfg))
            rows = [dict(id="pre", tool="prescan", args=[str(POWER/"prescan.csv"), str(profile)])]
            data, md = self.execute(rows, code=1)
            self.assertTrue(data["results"][0]["incomplete"])
            self.assertIn("覆盖不全", md)

    def test_live_route_extraction(self):
        assets = ROOT.parent / "ee-pcb-layout/assets"
        routes = dict(board=str(assets/"pair.kicad_pcb"), config=str(assets/"pair.json"))
        row = dict(id="route", tool="delay", routes=routes, args=["--limit-ps", "13"])
        data, _ = self.execute([row])
        self.assertAlmostEqual(data["results"][0]["data"]["skew_ps"], 12.69911, places=5)
        self.assertIn("DM,F.Cu", data["results"][0]["routes_csv"])

    def test_plane_gaps_and_missing_net(self):
        board = ROOT.parent / "ee-pcb-layout/assets/split.kicad_pcb"
        row = dict(id="reference", tool="return_path",
                   args=[str(board), "--detour", "--net", "DP", "--net", "UNKNOWN", "--layer", "F.Cu",
                         "--reference-layer", "B.Cu", "--reference-net", "GND"],
                   metrics=[dict(path="nets.DP.uncovered_mm", unit="mm")])
        data, summary = self.execute([row], code=1)
        self.assertTrue(data["results"][0]["incomplete"])
        self.assertIn("覆盖不全", summary)
        self.assertIn("已求解路径最大几何增量 6 mm", summary)

    def test_reference_gap_crosses_two_tracks(self):
        board = ROOT.parent / "ee-pcb-layout/assets/split.kicad_pcb"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"segmented.kicad_pcb")
            path.write_text(board.read_text().replace("(start 10 10) (end 20 10)",
                '(start 10 10) (end 15 10) (width 0.2) (layer "F.Cu") (net 1)) '
                '(segment (start 15 10) (end 20 10)'))
            row = dict(id="segmented",tool="return_path",
                       args=[str(path),"--net","DP","--detour","--layer","F.Cu",
                             "--reference-layer","B.Cu","--reference-net","GND"])
            data,summary = self.execute([row],code=1)
            self.assertEqual(data["results"][0]["status"],"outside")
            self.assertIn("1 处跨越多段走线（共 2 个片段）",summary)
            self.assertIn("最大几何增量 6 mm",summary)
            path.write_text(path.read_text().rstrip()[:-1]+
                '(via (at 15 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1)))')
            _,summary = self.execute([row],code=1)
            self.assertIn("首处 (15, 10) mm 暂不拼接",summary)
            self.assertNotIn("需复核焊盘铜形",summary)
            path.write_text(path.read_text().rstrip()[:-1]+
                '(footprint "Fixture" (layer "F.Cu") (at 15 10) '
                '(pad "1" smd custom (at 0 0) (size 1 1) (layers "F.Cu") (net 1))))')
            _,summary = self.execute([row],code=1)
            self.assertIn("1 处使用标称外接圆，需复核焊盘铜形",summary)
            self.assertNotIn("最大几何增量",summary)

    def test_detour_search_limit_retains_gap(self):
        board = ROOT.parent / "ee-pcb-layout/assets/split.kicad_pcb"
        points = " ".join(f"(xy {14-.001*(i%2)} {9+i/200})" for i in range(1,300))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp,"dense.kicad_pcb")
            path.write_text(board.read_text().replace("(xy 14 13)",points+" (xy 14 13)"))
            row = dict(id="dense",tool="return_path",
                       args=[str(path),"--net","DP","--detour","--layer","F.Cu",
                             "--reference-layer","B.Cu","--reference-net","GND"])
            data,summary = self.execute([row],code=1)
            self.assertEqual(data["results"][0]["status"],"outside")
            self.assertIn("1 处局部搜索无法确认最短路径",summary)
            self.assertNotIn("最大几何增量",summary)

    def test_unrated(self):
        data, _ = self.execute([dict(id="response", tool="loop", args=[str(POWER/"loop.csv")])], code=3)
        self.assertEqual(data["counts"], {"unrated": 1})

    def test_pdn_worst_case(self):
        row = dict(id="pdn", tool="pdn", args=[str(POWER/"pdn.csv"), "--step-a", "0.1", "--droop-mv", "50"])
        data, _ = self.execute([row], code=1)
        self.assertEqual(data["results"][0]["status"], "outside")

    def test_uncertain_matching_threshold(self):
        rf = ROOT.parent/"ee-rf/assets"
        with tempfile.TemporaryDirectory() as tmp:
            parent = dict(id="input",tool="feed",args=[str(rf/"fed.s1p"),str(rf/"feed.s2p"),
                          "--min-rl-db","5.7","--error","0.01"])
            targets = []
            for name in ("two_parts","alternate"):
                cfg = json.loads((rf/"match-loss.json").read_text())
                cfg.update(installed=name, load="absent.s1p")
                path = Path(tmp)/(name+".json")
                path.write_text(json.dumps(cfg))
                targets.append(dict(id=name,tool="match_loss",input_from="input",args=[str(path)]))
            d,_ = self.execute([*targets,parent],code=3)
            self.assertEqual([r["status"] for r in d["results"]],["incomplete","within","incomplete"])

    def test_no_match_on_missing_feed(self):
        rf = ROOT.parent/"ee-rf/assets"
        with tempfile.TemporaryDirectory() as tmp:
            line = Path(tmp)/"blocked.s2p"
            line.write_text("# Hz S RI R 50\n2400000000 0 0 0 0 0 0 0 0\n")
            parent = dict(id="source",tool="feed",args=[str(rf/"fed.s1p"),str(line),"--min-rl-db","10",
                                                        "--lo","2.4e9","--hi","2.4e9"])
            target = dict(id="network",tool="match_loss",input_from="source",args=[str(rf/"match-loss.json")])
            d,_ = self.execute([target,parent],code=3)
            self.assertEqual(d["counts"],{"incomplete":2})
            self.assertNotIn("export_s1p",d["results"][1])

    def test_linked_partial_coverage(self):
        source = dict(id="fit", tool="norton", args=[str(POWER/"norton_mixed.csv"), "--reference", "ref",
                      "--coupled", "--min-spread-uv", "25", "--max-error-uv", "1"])
        receiver = dict(id="filter", tool="choke", input_from="fit", args=[str(POWER/"choke.json")])
        data, text = self.execute([receiver, source], code=1)
        output, model = data["results"]
        self.assertEqual(model["status"], "incomplete")
        self.assertEqual(output["status"], "outside")
        self.assertTrue(output["incomplete"])
        self.assertEqual(output["data"]["samples"], 2)
        self.assertIn("2400000 Hz (partial)", text)
        source["args"][-3] = "1000"
        data, _ = self.execute([source, receiver], code=3)
        self.assertEqual(data["counts"], {"incomplete": 2})
        self.assertIsNone(data["results"][1]["data"]["worst"])

    def test_shared_capture_and_bad_inputs(self):
        source = dict(id="fft", tool="modes", args=[str(POWER/"modes.csv"), "--lo", "800000",
                      "--hi", "2400000", "--window", "rect", "--max-dm-dbuv", "40"])
        target = dict(id="a", tool="choke", input_from="fft", args=[str(POWER/"choke.json")])
        data, _ = self.execute([target, source, dict(target, id="b")], code=1)
        a, src, b = data["results"]
        self.assertEqual(a["data"], b["data"])
        self.assertEqual(src["status"], "outside")
        self.assertEqual(a["data"]["samples"], 17)
        self.assertIn("v1_re_v", src["export_csv"])
        self.assertNotIn("--capture", a["spec"]["args"])
        cases = [dict(target, id="missing", input_from="absent"),
                 dict(target, id="conflict", args=[*target["args"], "--capture=old.csv"]),
                 dict(target, id="wrong", tool="interaction")]
        data, _ = self.execute([source, target, *cases], code=2)
        self.assertEqual(data["counts"], {"error": 3, "outside": 2})

    def test_failed_producer_does_not_use_default_capture(self):
        bad = dict(id="bad", tool="norton", args=["missing.csv"])
        target = dict(id="a", tool="choke", input_from="bad", args=[str(POWER/"choke.json")])
        data, _ = self.execute([bad, target, dict(id="independent", tool="choke", args=target["args"])], code=2)
        self.assertEqual(data["counts"], {"error": 2, "outside": 1})
        self.assertIn("Cannot use bad", data["results"][1]["error"])

    def test_direct_grid_and_gap(self):
        check = dict(id="s11", tool="check", args=["rf", str(ROOT/"assets/demo.s1p"), "--limit", "-5"],
                     sweep={"required_hz": [2.4e9, 2.441e9, 2.48e9], "max_gap_hz": 40e6})
        result, summary = self.execute([check], code=3)
        self.assertIn("2441000000 Hz", summary)
        self.assertEqual(result["results"][0]["coverage"]["missing_hz"], [2.441e9])
        check["sweep"]["tolerance_hz"] = 1e6
        self.assertEqual(self.execute([check])[0]["counts"], {"within": 1})
        check["sweep"]["required_hz"].append(2.44e9)
        self.assertEqual(self.execute([check], code=3)[0]["counts"], {"incomplete": 1})
        check["sweep"] = {"max_gap_hz": 39e6}
        check["args"][-1] = "-15"
        result, text = self.execute([check], code=1)
        self.assertIn("超限，覆盖不全", text)
        self.assertEqual(len(result["results"][0]["coverage"]["excess_gaps"]), 2)

    def test_one_point_and_bad_rules(self):
        check = dict(id="emi", tool="check", args=["emi", str(ROOT/"assets/demo.csv"), "--hi", "150000"])
        result, _ = self.execute([dict(check, sweep={"max_gap_hz": 1e6})], code=3)
        self.assertTrue(result["results"][0]["coverage"]["too_few"])
        bad = [dict(check, id=str(i), sweep=r) for i, r in enumerate(
            [{"max_gap_hz": -1}, {"required_hz": [True]}, {"typo": 1}])]
        result, _ = self.execute([check, *bad], code=2)
        self.assertEqual(result["counts"], {"error": 3, "within": 1})

    def test_interpolation_does_not_fill_required_point(self):
        rf = ROOT.parent/"ee-rf/assets"
        with tempfile.TemporaryDirectory() as directory:
            partial = Path(directory)/"partial.s2p"
            partial.write_text("".join(line for line in (rf/"feed.s2p").read_text().splitlines(True)
                                       if not line.startswith("2450 ")))
            check = dict(id="cascade", tool="cascade",
                         args=[str(partial), str(rf/"filter.s2p"), "--interpolate", "--max-il-db", "100"],
                         sweep={"required_hz": [2.45e9], "max_gap_hz": 50e6})
            result, _ = self.execute([check], code=3)
            coverage = result["results"][0]["coverage"]
            self.assertEqual(coverage["interpolated_hz"], {"1": [2.45e9]})
            self.assertEqual(coverage["missing_hz"], [2.45e9])
            self.assertEqual(coverage["excess_gaps"], [[2.4e9, 2.5e9]])
            check["args"][0] = str(rf/"feed.s2p")
            self.assertEqual(self.execute([check])[0]["counts"], {"within": 1})
