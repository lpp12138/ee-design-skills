import csv
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT/"scripts"))
from sweep import assess, missing_targets
from retest import additions
sys.path.pop(0)


class RetestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def generate(self, report, *args, code=0):
        path = self.tmp/"requests.csv"
        result = subprocess.run([sys.executable, ROOT/"scripts/retest.py", report, *args, "--out", path],
                                cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        with path.open() as f:
            return json.loads(result.stdout), list(csv.DictReader(f))

    def test_prescan_budget_review_without_duplicate_sweep(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        plan = self.tmp/"budget.json"
        plan.write_text(json.dumps(dict(checks=[dict(id="EMI", tool="prescan", args=[
            str(assets/"prescan.csv"), str(assets/"prescan-budget.json"), "--reserve-db", "3"])])))
        prefix = self.tmp/"result"
        result = subprocess.run([sys.executable, ROOT/"scripts/project.py", plan, "--out", prefix],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("跨界 1 点", prefix.with_suffix(".md").read_text())
        summary, rows = self.generate(prefix.with_suffix(".json"), code=3)
        self.assertEqual(rows, [])
        self.assertEqual(summary["unresolved"]["EMI"], "review_uncertainty")
        self.assertEqual(summary["uncertainty_issues"]["EMI"][0]["uncertain_hz"], [120e6])

    def test_coupon_retest_and_comparison(self):
        assets = ROOT.parent/"ee-pcb-layout/assets"
        cfg = json.loads((assets/"coupon_guard.json").read_text())
        cfg["stack"] = str(assets/"stack.json")
        row = cfg["coupons"][0]
        row["csv"] = "traces/one.csv"
        folder = self.tmp/"factory"
        (folder/"traces").mkdir(parents=True)
        (folder/row["csv"]).write_bytes((assets/"coupon.csv").read_bytes())
        plan = dict(checks=[dict(id="lot", tool="coupon", args=["factory/plan.json"])])
        (self.tmp/"project.json").write_text(json.dumps(plan))
        cfg["coupons"].extend([dict(row, id="ok", rule="mean"),
                               dict(row, id="gap", max_step_ns=.1),
                               dict(row, id="fail", uncertainty_ohm=.5)])

        def run(name, code):
            (folder/"plan.json").write_text(json.dumps(cfg))
            p = subprocess.run([sys.executable, ROOT/"scripts/project.py", "project.json",
                                "--out", name], cwd=self.tmp, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)

        run("before", 1)
        md = (self.tmp/"before.md").read_text()
        self.assertIn("不确定度跨界 1 张", md)
        self.assertIn("波形覆盖不足 1 张", md)
        summary, rows = self.generate("before.json", "--coupons")
        self.assertEqual(summary["requests"], 3)
        self.assertEqual({r["coupon_id"]: r["reason"] for r in rows},
                         {"P01-A": "uncertainty_overlap", "gap": "sampling_gap", "fail": "outside_limit"})
        self.assertEqual(rows[0]["source_path"], "factory/traces/one.csv")
        self.assertEqual(float(rows[0]["guarded_margin_ohm"]), -2.2)
        self.assertEqual(rows[1]["margin_ohm"], "")
        for r in cfg["coupons"]:
            r.update(rule="mean", max_step_ns=.2)
        run("after", 0)
        p = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "before.json",
                            "after.json", "--out", "diff"], cwd=self.tmp, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        diff = json.loads((self.tmp/"diff.json").read_text())
        self.assertEqual(diff["counts"], {"changed": 1})
        self.assertEqual(diff["results"][0]["changes"], ["coupon_criteria"])

    def test_coupon_example(self):
        result = subprocess.run([sys.executable, ROOT/"scripts/project.py",
                                 ROOT/"assets/coupon-project.json", "--out", "board"],
                                cwd=self.tmp, capture_output=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        summary, rows = self.generate("board.json", "--coupons")
        self.assertEqual(summary["requests"], 1)
        self.assertEqual(rows[0]["uncertainty_ohm"], "1.2")
        self.assertEqual(rows[0]["source_path"], "../../ee-pcb-layout/assets/coupon.csv")
        path = self.tmp/"requests.csv"
        original = path.read_bytes()
        result = subprocess.run([sys.executable, ROOT/"scripts/retest.py", "board.json",
                                 "--coupons", "--out", path], cwd=self.tmp, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(path.read_bytes(), original)

    def test_ambient_pair_retest(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        plan = json.loads((ROOT/"assets/ambient-project.json").read_text())
        args = plan["checks"][0]["args"]
        for i in (0, 1, 3):
            args[i] = Path(args[i]).name
            (self.tmp/args[i]).write_bytes((assets/args[i]).read_bytes())
        (self.tmp/"plan.json").write_text(json.dumps(plan))

        def run(code):
            proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", "plan.json",
                                   "--out", "pair"], cwd=self.tmp, text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            return json.loads((self.tmp/"pair.json").read_text())["results"][0]

        result = run(1)
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["data"]["ambient"]["worst"]["margin_db"], -8)
        self.assertIn("背景余量不足 1 点", (self.tmp/"pair.md").read_text())
        _, rows = self.generate("pair.json")
        self.assertEqual([(r["file"], float(r["hz"]), r["reason"]) for r in rows], [
            ("dut-on.csv", 154000, "ambient_high"), ("dut-off.csv", 154000, "ambient_high"),
            ("dut-off.csv", 158000, "ambient_missing"), ("dut-off.csv", 162000, "ambient_settings")])
        on, off = self.tmp/args[0], self.tmp/args[3]
        on.write_text(on.read_text().replace("154000,51", "154000,45"))
        self.assertEqual(run(3)["status"], "incomplete")
        off.write_text(off.read_text().replace("154000,49", "154000,30")
                       .replace("162000,31,PK,9000,10", "158000,30,PK,9000,12\n162000,31,PK,9000,12"))
        self.assertEqual(run(0)["status"], "within")
        self.assertEqual(self.generate("pair.json")[1], [])
        on.write_text(on.read_text().replace("158000,45,PK,9000,12\n", ""))
        run(3)
        self.assertEqual([r["file"] for r in self.generate("pair.json")[1]], ["dut-on.csv"])
        off.write_text(off.read_text().replace("158000,30,PK,9000,12\n", ""))
        run(3)
        self.assertEqual([r["file"] for r in self.generate("pair.json")[1]], ["dut-on.csv", "dut-off.csv"])

    def test_receiver_retest_and_replay(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        plan = json.loads((ROOT/"assets/receiver-project.json").read_text())
        profile = json.loads((assets/"receiver.json").read_text())
        plan["checks"][0]["args"][:2] = ["raw.csv", "profile.json"]
        (self.tmp/"plan.json").write_text(json.dumps(plan))
        raw = self.tmp/"raw.csv"
        raw.write_bytes((assets/"receiver.csv").read_bytes())

        def run(name, code):
            (self.tmp/"profile.json").write_text(json.dumps(profile))
            proc = subprocess.run([sys.executable, ROOT/"scripts/project.py", "plan.json",
                                   "--out", name], cwd=self.tmp, text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)

        run("initial", 3)
        self.assertIn("接收机设置不符 3 点", (self.tmp/"initial.md").read_text())
        summary, rows = self.generate("initial.json")
        self.assertEqual(summary["requests"], 5)
        self.assertEqual([float(r["hz"]) for r in rows], [154000, 158000, 162000, 170000, 178000])
        self.assertEqual([r["reason"] for r in rows], ["receiver_settings"]*3+["gap", "required"])
        with raw.open() as stream:
            header, *samples = csv.reader(stream)
        trace = {float(r[0]): r for r in samples}
        for row in rows:
            trace[float(row["hz"])] = [row["hz"], 42, "PK", 9000, 10]
        with raw.open("w", newline="") as stream:
            csv.writer(stream).writerows([header, *(trace[f] for f in sorted(trace))])
        run("fixed", 0)
        self.assertEqual(self.generate("fixed.json")[1], [])
        profile["receiver"]["min_dwell_ms"] = 9
        run("relaxed", 0)
        p = subprocess.run([sys.executable, ROOT/"scripts/compare.py", "fixed.json",
                            "relaxed.json", "--out", "diff"], cwd=self.tmp, capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        diff = json.loads((self.tmp/"diff.json").read_text())
        self.assertEqual(diff["results"][0]["changes"], ["prescan_profile"])
        profile["limits"][0][0] = 154000
        run("missing", 3)
        summary, pending = self.generate("missing.json", code=3)
        self.assertEqual(pending, [])
        self.assertEqual(summary["unresolved"], {"EMI-A": "missing_correction_or_limit"})

    def test_align_two_real_reports(self):
        for name, code in [("a", 1), ("b", 3)]:
            p = subprocess.run([sys.executable, ROOT/"scripts/project.py", ROOT/f"assets/sweep-{name}.json",
                                "--out", name], cwd=self.tmp, capture_output=True)
            self.assertEqual(p.returncode, code, p.stderr)
        summary, rows = self.generate("b.json")
        self.assertEqual(summary["requests"], 1)
        self.assertEqual(rows[0]["reason"], "required")
        self.assertEqual(float(rows[0]["hz"]), 100e6)
        _, rows = self.generate("a.json", "--align-with", "b.json")
        self.assertEqual({r["file"]:float(r["hz"]) for r in rows}, {"sweep-a.s2p":120e6, "sweep-b.s2p":100e6})

    def test_feed_requests_only_missing_fixture(self):
        data = dict(frequency_hz=[100,150,200], inputs={
            "measured":dict(file="input.s1p",interpolated_hz=[]),
            "fixture":dict(file="cable.s2p",interpolated_hz=[150])})
        rule = dict(required_hz=[150])
        row = dict(spec=dict(id="feed",tool="feed",sweep=rule),data=data,coverage=assess("feed",data,rule))
        (self.tmp/"case.json").write_text(json.dumps(dict(results=[row])))
        _,rows = self.generate("case.json")
        self.assertEqual([(r["stage"],r["file"],float(r["hz"])) for r in rows],[("fixture","cable.s2p",150)])

    def test_interpolated_stages_and_gap(self):
        stages = [dict(file="a.s2p", interpolated_hz=[150]), dict(file="b.s2p", interpolated_hz=[])]
        data = dict(hz=[100, 150, 300], stages=stages)
        rule = dict(required_hz=[150], max_gap_hz=75)
        row = dict(spec=dict(id="link", tool="cascade", sweep=rule), data=data, coverage=assess("cascade", data, rule))
        (self.tmp/"case.json").write_text(json.dumps(dict(results=[row])))
        _, rows = self.generate("case.json")
        self.assertEqual([(r["stage"], int(float(r["hz"])), r["reason"]) for r in rows],
                         [("1",150,"required"), ("1",225,"gap"), ("2",225,"gap")])
        for stage in stages:
            stage["interpolated_hz"] = []
        data["hz"].insert(2, 225)
        self.assertFalse(assess("cascade", data, rule)["incomplete"])

    def test_no_invented_band_or_stale_requests(self):
        def report(hz):
            spec = dict(id="vna", tool="check", sweep={"max_gap_hz": 10})
            data = dict(frequency_hz=hz)
            row = dict(spec=spec, data=data, coverage=assess("check", data, spec["sweep"]))
            (self.tmp/"case.json").write_text(json.dumps(dict(results=[row])))
        report([10, 35])
        self.assertEqual(self.generate("case.json")[0]["requests"], 2)
        report([10])
        summary, rows = self.generate("case.json", code=3)
        self.assertEqual(summary["unresolved"], {"vna":"need_band_edges"})
        self.assertEqual(rows, [])
        report([10, 20])
        self.assertEqual(self.generate("case.json")[1], [])

    def test_tolerance_assignment_and_replay(self):
        self.assertEqual(missing_targets([101,102], [100,101,102], 1), [100])
        self.assertEqual(missing_targets([99,100], [100,101], 1), [])
        sets = [list(c) for n in range(6) for c in itertools.combinations(range(5), n)]
        for direct, targets, tolerance in itertools.product(sets, sets, [0,1,2]):
            rule = dict(required_hz=targets, max_gap_hz=1, tolerance_hz=tolerance)
            original = assess("check", dict(frequency_hz=direct), rule)
            row = dict(spec=dict(sweep=rule), coverage=original)
            requests = [f for f, _ in additions([row]) if f is not None]
            self.assertEqual(requests, sorted(set(requests)-set(direct)))
            full = sorted(requests+direct)
            if len(full) >= 2:
                self.assertFalse(assess("check", dict(frequency_hz=full), rule)["incomplete"])

    def test_rejected_calibration_is_not_an_absent_sample(self):
        config = ROOT.parent/"ee-rf/assets/osl/remate.json"
        check = dict(id="osl", tool="osl", args=[str(config)],
                     sweep=dict(required_hz=[2.4e9, 2.425e9, 2.45e9, 2.5e9], max_gap_hz=5e7))
        (self.tmp/"plan.json").write_text(json.dumps(dict(checks=[check])))
        p = subprocess.run([sys.executable, ROOT/"scripts/project.py", "plan.json", "--out", "board"],
                           cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        summary, rows = self.generate("board.json", code=3)
        self.assertEqual(summary["unresolved"]["osl"], "invalid_calibration")
        issue, = summary["calibration_issues"]["osl"]
        self.assertEqual(issue["hz"], 2.45e9)
        self.assertEqual(issue["reason"], "connection_span")
        self.assertEqual(issue["pairs"], [["verify_b.s1p", "verify_c.s1p"]])
        self.assertEqual(len(rows), 11)
        self.assertEqual({float(r["hz"]) for r in rows}, {2.425e9})

    def test_align_failed_calibration_with_other_grid(self):
        def report(name, grid, bad=None):
            spec = dict(id="osl", tool="osl", sweep=dict(max_gap_hz=.1))
            data = dict(points=[dict(hz=f, reason="rank_deficient") if f == bad else dict(hz=f, gamma={})
                                for f in grid], frequency_hz=[f for f in grid if f != bad],
                        inputs=dict(dut=dict(file=name+".s1p", interpolated_hz=[])))
            row = dict(spec=spec, data=data, coverage=assess("osl", data, spec["sweep"]))
            (self.tmp/(name+".json")).write_text(json.dumps(dict(results=[row])))
        report("a", [.3, .4, .6], bad=.4)
        report("b", [.3, .5, .6])
        summary, rows = self.generate("a.json", "--align-with", "b.json", code=3)
        self.assertEqual(summary["unresolved"], {"osl": "invalid_calibration"})
        self.assertEqual([(r["file"], float(r["hz"]), r["reason"]) for r in rows],
                         [("b.s1p", .4, "align"), ("a.s1p", .5, "align")])
        self.assertEqual(summary["calibration_issues"]["osl"][0]["hz"], .4)

    def test_resolution_does_not_emit_duplicates(self):
        spec = dict(id="rf", tool="check", sweep=dict(max_gap_hz=1e-9))
        data = dict(frequency_hz=[2400000000., 2400000000.1])
        row = dict(spec=spec, data=data, coverage=assess("check", data, spec["sweep"]))
        (self.tmp/"case.json").write_text(json.dumps(dict(results=[row])))
        summary, rows = self.generate("case.json", code=3)
        self.assertEqual(summary["unresolved"], {"rf": "frequency_resolution"})
        self.assertEqual(rows, [])

    def test_attenuation_retest_keeps_original_failure(self):
        plan = ROOT/"assets/attenuation-project.json"
        proc = subprocess.run([sys.executable, ROOT/"scripts/project.py",plan,"--out","att"],
                              cwd=self.tmp,text=True,capture_output=True)
        self.assertEqual(proc.returncode,1,proc.stderr)
        row = json.loads((self.tmp/"att.json").read_text())["results"][0]
        self.assertEqual(row["status"],"outside")
        self.assertTrue(row["incomplete"])
        self.assertIn("衰减复扫变化过大 1 点",(self.tmp/"att.md").read_text())
        _, rows = self.generate("att.json")
        self.assertEqual([(r["stage"],float(r["hz"]),r["reason"]) for r in rows],[
            ("input",154000,"attenuation_shift"),("attenuation",154000,"attenuation_shift"),
            ("attenuation",158000,"attenuation_missing"),("attenuation",162000,"attenuation_settings")])

    def test_insufficient_floor_retests_both_settings(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        plan = json.loads((ROOT/"assets/attenuation-project.json").read_text())
        args = plan["checks"][0]["args"]
        for index in (0,1,3):
            args[index] = str(assets/Path(args[index]).name.replace("attenuation","floor"))
        (self.tmp/"floor-plan.json").write_text(json.dumps(plan))
        p = subprocess.run([sys.executable,ROOT/"scripts/project.py","floor-plan.json","--out","floor"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,3,p.stderr)
        self.assertIn("噪底缺测或余量不足 3 点",(self.tmp/"floor.md").read_text())
        _,rows = self.generate("floor.json")
        self.assertEqual([(float(r["hz"]),r["stage"]) for r in rows],
                         [(f,s) for f in (154000,158000,162000) for s in ("input","attenuation")])
        self.assertEqual({r["reason"] for r in rows},{"attenuation_floor"})

    def test_independent_floor_evidence_and_selective_retest(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        plan = json.loads((ROOT/"assets/floor-project.json").read_text())
        args = plan["checks"][0]["args"]
        for i in (0,1,3,5,6):
            args[i] = Path(args[i]).name
            (self.tmp/args[i]).write_bytes((assets/args[i]).read_bytes())
        (self.tmp/"plan.json").write_text(json.dumps(plan))
        def run(code):
            p = subprocess.run([sys.executable,ROOT/"scripts/project.py","plan.json","--out","paired"],
                               cwd=self.tmp,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr)
            return json.loads((self.tmp/"paired.json").read_text())["results"][0]
        data = run(3)["data"]["attenuation"]
        self.assertEqual(data["valid_hz"],[150000])
        self.assertEqual(data["floors"]["base_floor"]["issues"][0]["fields"],["dwell_ms"])
        self.assertIn("复扫噪底 noise-repeat.csv，缺测 1 点",(self.tmp/"paired.md").read_text())
        _, rows = self.generate("paired.json")
        self.assertEqual(len(rows),6)
        self.assertEqual([(r["file"],float(r["hz"]),r["reason"]) for r in rows[4:]],[
            ("noise-base.csv",158000,"floor_settings"),("noise-repeat.csv",162000,"floor_missing")])
        base,repeat = self.tmp/args[5],self.tmp/args[6]
        base.write_text(base.read_text().replace("158000,40,PK,9000,14","158000,38,PK,9000,12"))
        repeat.write_text(repeat.read_text().replace("154000,41","154000,39")+"162000,37,PK,9000,12,20\n")
        self.assertEqual(run(0)["status"],"within")
        self.assertFalse(self.generate("paired.json")[1])

    def test_receiver_status_retests_only_invalid_primary_points(self):
        p = subprocess.run([sys.executable,ROOT/"scripts/project.py",ROOT/"assets/receiver-status.json",
                            "--out","states"],cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,3,p.stderr)
        self.assertIn("状态异常或缺失 3 点",(self.tmp/"states.md").read_text())
        _,rows = self.generate("states.json")
        self.assertEqual([(float(r["hz"]),r["reason"]) for r in rows],
                         [(f,"receiver_status") for f in (154000,158000,162000)])

    def test_receiver_status_auxiliary_sweeps(self):
        assets = ROOT.parent/"ee-power-emi/assets"
        cfg = json.loads((assets/"floor-files.json").read_text())
        cfg["receiver"].update(status="OK")
        cfg["receiver"]["columns"]["status"] = "State"
        (self.tmp/"cfg.json").write_text(json.dumps(cfg))
        for name,att,value,invalid in [("on",10,43,0),("off",10,22,150000),("again",20,43,154000),
                                      ("low",10,30,158000),("high",20,33,162000)]:
            body = ["Hz,dBuV,Detector,RBW_Hz,Dwell_ms,Att_dB,State"]
            for f in range(150000,166000,4000):
                state = "OVLD" if invalid==f else "OK"
                body.append(f"{f},{value},PK,9000,12,{att},{state}")
            (self.tmp/(name+".csv")).write_text("\n".join(body)+"\n")
        plan = json.loads((ROOT/"assets/floor-project.json").read_text())
        plan["checks"][0]["args"] = ["on.csv","cfg.json","--ambient","off.csv","--ambient-headroom-db","3",
                                     "--attenuation-repeat","again.csv","--noise-floors","low.csv","high.csv"]
        (self.tmp/"plan.json").write_text(json.dumps(plan))
        p = subprocess.run([sys.executable,ROOT/"scripts/project.py","plan.json","--out","aux"],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,3,p.stderr or p.stdout)
        _,rows = self.generate("aux.json")
        self.assertEqual([(r["file"],r["reason"]) for r in rows],
                         [(name+".csv","receiver_status") for name in ("off","again","low","high")])

    def test_discrete_grid_exhaustive_replay(self):
        from retest import exact, grid_targets, grid_gap
        subsets = [set(c) for n in range(4) for c in itertools.combinations(range(6),n)]
        ticks = {0,2,4}
        for known,targets,tol in itertools.product(subsets,subsets,(0,1,2)):
            proposed = grid_targets(known,targets,tol,exact(2),0,5)
            possible = not missing_targets(sorted(known|ticks),targets,tol)
            self.assertEqual(proposed is not None,possible,(known,targets,tol))
            if possible:
                self.assertTrue(proposed<=ticks-known)
                self.assertFalse(missing_targets(sorted(known|proposed),targets,tol))
        for a,b in itertools.combinations(range(12),2):
            for limit,step in itertools.product(range(1,6),repeat=2):
                plan = list(grid_gap(a,b,limit,exact(step)))
                available = [a]+[x for x in range(a+1,b) if x%step==0]+[b]
                possible = all(y-x<=limit for x,y in zip(available,available[1:]))
                self.assertEqual(all(x is not None for x,_ in plan),possible)
                if possible:
                    result = [a]+[x for x,_ in plan]+[b]
                    self.assertTrue(set(result)<=set(available))
                    self.assertTrue(all(0<y-x<=limit for x,y in zip(result,result[1:])))

    def test_decimal_instrument_ticks(self):
        from retest import exact, grid_gap
        plan = list(grid_gap(2400000000.0,2400000000.3,.1,exact(.1)))
        self.assertEqual(plan,[(2400000000.1,"gap"),(2400000000.2,"gap")])

    def test_offset_gaps_against_all_tunable_ticks(self):
        from retest import exact, grid_gap
        for start,stop in itertools.combinations(range(9),2):
            for origin,ceiling in itertools.combinations_with_replacement(range(9),2):
                for limit,step in itertools.product(range(1,5),repeat=2):
                    plan = list(grid_gap(start,stop,limit,exact(step),origin,ceiling))
                    ticks = [x for x in range(origin,ceiling+1,step) if start<x<stop]
                    all_points = [start,*ticks,stop]
                    feasible = all(b-a<=limit for a,b in zip(all_points,all_points[1:]))
                    self.assertEqual(all(x is not None for x,_ in plan),feasible)
                    if feasible:
                        added = [x for x,_ in plan]
                        self.assertTrue(set(added)<=set(ticks))
                        points = [start,*added,stop]
                        self.assertTrue(all(0<b-a<=limit for a,b in zip(points,points[1:])))

    def test_offset_targets_match_available_frequencies(self):
        from retest import exact, grid_targets
        sets = [set(c) for n in range(3) for c in itertools.combinations(range(6),n)]
        for known,targets,tol in itertools.product(sets,sets,(0,1,2)):
            for start,stop in ((1,4),(2,2),(3,5)):
                ticks = set(range(start,stop+1,2))
                proposed = grid_targets(known,targets,tol,exact(2),0,stop,start)
                feasible = not missing_targets(sorted(known|ticks),targets,tol)
                self.assertEqual(proposed is not None,feasible,(known,targets,tol,start,stop))
                if feasible:
                    self.assertTrue(proposed<=ticks-known)
                    self.assertFalse(missing_targets(sorted(known|proposed),targets,tol))

    def test_fractional_offset_with_non_tick_stop(self):
        from retest import exact, grid_gap
        plan = grid_gap(10,10.6,.25,exact(.2),10.05,10.47)
        self.assertEqual(list(plan),[(10.25,"gap"),(10.45,"gap")])

    def test_two_instrument_grids_against_explicit_intersection(self):
        from retest import exact, shared_grid
        grids = [(step,start,stop) for step in range(1,6)
                 for start in range(6) for stop in (start,8,19)]
        for a,b in itertools.product(grids,repeat=2):
            expected = sorted(set(range(a[1],a[2]+1,a[0])) & set(range(b[1],b[2]+1,b[0])))
            common = shared_grid(a,b)
            if not expected:
                self.assertIsNone(common)
            else:
                step,start,stop = common
                self.assertEqual(list(range(int(start),int(stop)+1,int(step))),expected)
        self.assertEqual(shared_grid((exact(.2),exact(.05),10),(exact(.3),exact(.15),9)),
                         (exact(.6),exact(.45),9))
