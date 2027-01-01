import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name)
        for version in ("a", "b"):
            plan = ROOT / f"assets/revision-{version}.json"
            p = subprocess.run([sys.executable, ROOT / "scripts/project.py", plan, "--out", version],
                               cwd=cls.base, text=True, capture_output=True)
            if p.returncode != 1:
                raise AssertionError(p.stderr or p.stdout)
            setattr(cls, version, json.loads((cls.base / f"{version}.json").read_text()))

    def run_diff(self, first, second, code, prefix="reports/diff"):
        paths = [self.base / f"{i}.json" for i in range(2)]
        for f, source in zip(paths, (first, second)):
            f.write_text(json.dumps(source))
        p = subprocess.run([sys.executable, ROOT / "scripts/compare.py", *paths, "--out", prefix],
                           cwd=self.base, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        for f, source in zip(paths, (first, second)):
            self.assertEqual(json.loads(f.read_text()), source)
        if code == 2 and not p.stdout:
            return p.stderr
        report = json.loads((self.base / (prefix + ".json")).read_text())
        self.assertEqual(report["exit_code"], code)
        self.assertEqual(report["counts"], json.loads(p.stdout))
        self.markdown = (self.base / (prefix + ".md")).read_text()
        return report

    def test_emi_cross_model_changes_in_place(self):
        plan = json.loads((ROOT/"assets/emi-change-project.json").read_text())
        args = plan["checks"][0]["args"]
        args[args.index("--shared"):] = ["--cross-correlations", "cross.json"]
        args[:3] = [str((ROOT/"assets"/v).resolve()) for v in args[:3]]
        (self.base/"emi.json").write_text(json.dumps(plan))
        reports = []
        for rho in (.8, .9):
            (self.base/"cross.json").write_text(json.dumps([["antenna", "antenna", rho]]))
            proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", "emi.json", "--out", "emi-out"],
                                  cwd=self.base, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            reports.append(json.loads((self.base/"emi-out.json").read_text()))
        result = self.run_diff(*reports, 1)["results"][0]
        self.assertEqual(result["change"], "changed")
        self.assertIn("cross_correlations", result["changes"])

    def test_emi_recalibration_in_place(self):
        plan = json.loads((ROOT/"assets/emi-change-project.json").read_text())
        args = plan["checks"][0]["args"]
        args[args.index("--shared"):] = ["--independent", "--after-profile", "recal.json"]
        args[:3] = [str((ROOT/"assets"/v).resolve()) for v in args[:3]]
        (self.base/"recal-plan.json").write_text(json.dumps(plan))
        profile = json.loads(Path(args[2]).read_text())
        reports = []
        for gain in (18, 17):
            profile["corrections"]["preamp_gain"] = gain
            (self.base/"recal.json").write_text(json.dumps(profile))
            proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", "recal-plan.json",
                                   "--out", "recal-out"], cwd=self.base, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            reports.append(json.loads((self.base/"recal-out.json").read_text()))
        result = self.run_diff(*reports, 1)["results"][0]
        self.assertEqual(result["change"], "changed")
        self.assertIn("after_profile", result["changes"])

    def test_trigger_uses_current_table(self):
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", ROOT/"assets/project.json",
                               "--only", "CSA-05", "--jobs", "2", "--out", "timing"],
                              cwd=self.base, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        data = json.loads((self.base/"timing.json").read_text())
        self.assertEqual(data["scope"]["dependencies"], ["CSA-04"])
        old = copy.deepcopy(data)
        old["results"][0]["data"]["validated_table"][0] += 1
        trigger = self.run_diff(old, data, 1)["results"][1]
        self.assertEqual(trigger["change"], "changed")
        self.assertIn("upstream", trigger["changes"])
        for metric in trigger["metrics"]:
            self.assertNotIn("margin_delta", metric)
            self.assertNotIn("value_delta", metric)

    def test_actual_plans(self):
        report = self.run_diff(self.a, self.b, 1)
        self.assertEqual(report["counts"], dict(regressed=1, resolved=1, removed=1))
        first, second, missing = report["results"]
        self.assertAlmostEqual(first["metrics"][1]["margin_delta"], 150)
        self.assertAlmostEqual(second["metrics"][1]["margin_delta"], -200)
        self.assertEqual(second["metrics"][1]["crossing"], "regressed")
        self.assertIsNone(missing["after"])
        self.assertIn("最大跌落", self.markdown)
        self.assertIn("缺少检查", self.markdown)
        self.assertIn("新版", self.markdown)

    def pair(self):
        a, b = copy.deepcopy((self.a, self.b))
        for report in (a, b):
            report["results"] = report["results"][:1]
        return a, b

    def test_reordered_paths_and_labels(self):
        a, b = self.pair()
        row = b["results"][0]
        row["metrics"].reverse()
        row["spec"]["metrics"].reverse()
        row["spec"]["metrics"][0]["path"] = ["scope", "sda", "rise", "worst_ns"]
        row["metrics"][0]["label"] = "renamed"
        self.assertEqual(self.run_diff(a, b, 0)["counts"], {"resolved": 1})

    def test_changed_criteria_do_not_resolve(self):
        for field in ("upper", "unit", "source", "args", "tool", "path"):
            with self.subTest(field):
                a, b = self.pair()
                row = b["results"][0]
                if field in ("upper", "unit"):
                    row["metrics"][0][field] = 400 if field == "upper" else "ps"
                elif field == "args":
                    row["spec"]["args"][-1] = "3.2"
                elif field == "path":
                    row["spec"]["metrics"][0]["path"] = "other"
                else:
                    row["spec"][field] = "changed"
                result = self.run_diff(a, b, 3)["results"][0]
                self.assertEqual(result["change"], "changed")
                self.assertNotIn("margin_delta", result["metrics"][0])

    def test_error_and_missing_coverage(self):
        for status, code in [("incomplete", 3), ("unrated", 3), ("error", 2)]:
            a, b = self.pair()
            row = b["results"][0]
            row.update(status=status, incomplete=status == "incomplete")
            if status == "error":
                row.update(error="capture not found", metrics=[])
            self.assertEqual(self.run_diff(a, b, code)["counts"], {"unknown": 1})
        _, b = self.pair()
        self.assertEqual(self.run_diff(self.a, b, 3)["counts"]["removed"], 2)

    def test_keep_new_and_existing_violations(self):
        a, _ = self.pair()
        report = self.run_diff(a, self.a, 1)
        self.assertEqual(report["counts"], {"persistent": 1, "added": 2})

    def test_input_and_output_errors(self):
        a, b = self.pair()
        self.assertIn("prefix", self.run_diff(a, b, 2, prefix="1"))
        b["results"][0]["spec"]["input_indices"] = [4]
        self.assertIn("numeric", self.run_diff(a, b, 2))
        a["results"] *= 2
        self.assertIn("duplicate", self.run_diff(a, b, 2))

    def test_upstream_changes_and_missing_coverage(self):
        a, b = self.pair()
        for report in (a, b):
            parent = copy.deepcopy(b["results"][0])
            parent["spec"].update(id="fit", tool="norton", args=["source.csv", "--coupled"], input_indices=[0])
            parent["export_csv"] = "hz,status,v1_re_v\n800000,ok,1.2\n"
            report["results"].append(parent)
            report["results"][0]["spec"]["input_from"] = "fit"
        b["results"][1]["spec"]["args"][0] = "new.csv"
        self.assertEqual(self.run_diff(a, b, 0)["results"][0]["change"], "resolved")
        b["results"][1]["export_csv"] = "hz,status,v1_re_v\n800000,ok,0.1\n"
        self.assertEqual(self.run_diff(a, b, 0)["results"][0]["change"], "resolved")
        for change in ("args", "limit", "grid", "missing", "partial"):
            candidate = copy.deepcopy(b)
            parent = candidate["results"][1]
            if change == "args":
                parent["spec"]["args"].pop()
            if change == "limit":
                parent["metrics"][0]["upper"] = 100
            if change == "grid":
                parent["export_csv"] = "hz,status,v1_re_v\n900000,ok,0.1\n"
            if change == "missing":
                candidate["results"].pop()
            if change == "partial":
                parent["incomplete"] = True
            row = self.run_diff(a, candidate, 3)["results"][0]
            self.assertEqual(row["change"], "changed" if change in ("args", "limit", "grid") else "unknown")
            for metric in row["metrics"]:
                self.assertNotIn("crossing", metric)
                self.assertNotIn("value_delta", metric)

    def test_partial_outside_is_not_resolved(self):
        a, b = self.pair()
        a["results"][0]["incomplete"] = True
        self.assertEqual(self.run_diff(a, b, 3)["results"][0]["change"], "unknown")

    def test_interior_frequency_change_suppresses_crossing(self):
        a, b = self.pair()
        for report, grid in [(a, [100, 200, 400, 500]), (b, [100, 300, 400, 500])]:
            report["results"][0]["coverage"] = dict(hz=grid, interpolated_hz={})
        row = self.run_diff(a, b, 3)["results"][0]
        self.assertIn("frequency_grid", row["changes"])
        self.assertEqual(row["change"], "changed")
        self.assertNotIn("crossing", row["metrics"][0])
        self.assertIn("频点或插值范围变化", self.markdown)
        b["results"][0]["coverage"] = copy.deepcopy(a["results"][0]["coverage"])
        self.assertEqual(self.run_diff(a, b, 0)["counts"], {"resolved": 1})
        b["results"][0]["coverage"]["interpolated_hz"] = {"1": [200]}
        self.assertEqual(self.run_diff(a, b, 3)["counts"], {"changed": 1})

    def test_resonance_missed_by_second_grid(self):
        reports = []
        for key, code in (("a", 1), ("b", 3)):
            p = subprocess.run([sys.executable, ROOT/"scripts/project.py",
                                ROOT/f"assets/sweep-{key}.json", "--out", "sweep"],
                               cwd=self.base, text=True, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
            reports.append(json.loads((self.base/"sweep.json").read_text()))
        first, second = [d["results"][0] for d in reports]
        for k in ("first", "last", "max_gap", "samples"):
            self.assertEqual(first["data"][k], second["data"][k])
        self.assertAlmostEqual(first["data"]["minimum"], -22.60667537)
        self.assertEqual(second["coverage"]["missing_hz"], [1e8])
        self.assertEqual(second["data"]["sampled_status"], "within")
        self.assertEqual(self.run_diff(*reports, 3)["counts"], {"changed": 1})

    def acquisition(self, tool, args, metric):
        check = dict(id="capture",tool=tool,args=args,metrics=[dict(path=metric)])
        (self.base/"acquisition.json").write_text(json.dumps(dict(title="bench",checks=[check])))
        proc = subprocess.run([sys.executable,ROOT/"scripts/project.py","acquisition.json","--out","capture"],
                              cwd=self.base,text=True,capture_output=True)
        self.assertEqual(proc.returncode,0,proc.stderr or proc.stdout)
        return json.loads((self.base/"capture.json").read_text())

    def test_stability_changed_reference_blocks_delta(self):
        source = (ROOT.parent/"ee-rf/assets/amplifier.s2p").read_text()
        def measure(z):
            (self.base/"dut.s2p").write_text(source.replace("R 50",f"R {z}"))
            return self.acquisition("stability",["dut.s2p","--lo","9e8","--source-max",".8",
                                                "--load-max",".9"],"minimum_mu")
        a,b = measure(50),measure(75)
        row = self.run_diff(a,b,3)["results"][0]
        self.assertEqual(row["changes"],["reference_ohm"])
        self.assertNotIn("value_delta",row["metrics"][0])
        self.assertEqual(self.run_diff(a,measure(50),0)["counts"],{"stable":1})

    def test_actual_dwell_change_outside_worst_point(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        def measure(ms,level):
            (self.base/"dut.csv").write_text("Hz,dBuV,Detector,RBW_Hz,Dwell_ms\n"
                f"150000,41,PK,9000,{ms}\n154000,{level},PK,9000,12\n")
            return self.acquisition("prescan",["dut.csv",str(assets/"receiver.json")],"worst.margin_db")
        a,b = measure(12,49),measure(14,48)
        row = self.run_diff(a,b,3)["results"][0]
        self.assertEqual(row["changes"],["receiver_dwell_ms"])
        self.assertNotIn("value_delta",row["metrics"][0])
        same = self.run_diff(a,measure(12,48),0)["results"][0]
        self.assertEqual(same["metrics"][0]["value_delta"],1)
