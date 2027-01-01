"""Run native KiCad DRC and check the geometry consumed by the PCB tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PCB = Path(__file__).resolve().parents[1]/"ee-pcb-layout"
CLI = os.environ.get("KICAD_CLI", "kicad-cli")


def run(directory, *args, expected=0):
    proc = subprocess.run(args, cwd=directory, text=True, capture_output=True)
    if proc.returncode != expected:
        raise ValueError(f"{args[0]} returned {proc.returncode}, expected {expected}: "
                         f"{proc.stderr[-1500:]} {proc.stdout[-500:]}")
    return proc.stdout


def check_board(directory, name):
    # DRC can create project state even without --save-board.
    fixture = "split" if name == "split-segmented" else name
    original = PCB/"assets"/(fixture+".kicad_pcb")
    board = directory/(name+".kicad_pcb")
    if name == "split-segmented":
        # Only the temporary board is changed. Reverse one fragment at the slot.
        source = original.read_text()
        span = "(start 10 10) (end 20 10)"
        if source.count(span) != 1:
            raise ValueError("Expected one DP span in the split fixture")
        board.write_text(source.replace(span,
            '(start 10 10) (end 15 10) (width 0.2) (layer "F.Cu") (net 1) '
            '(tstamp 37f48a87-90dd-4874-930f-b35c39aa1e73))\n'
            '  (segment (start 20 10) (end 15 10)'))
    else:
        shutil.copyfile(original, board)
    report = directory/(name+".json")
    flags = []
    if name != "pair":
        flags = ["--refill-zones", "--save-board"]
    run(directory, CLI, "pcb", "drc", "--exit-code-violations", *flags, "--format", "json",
        "-o", report, board)
    json.loads(report.read_text())

    def solve(script, *options, expected=1):
        text = run(directory, "uv", "run", PCB/"scripts"/(script+".py"), board, *options,
                   expected=expected)
        return json.loads(text)

    if name == "pair":
        if "stats" in run(directory, CLI, "pcb", "export", "--help").split():
            stats = directory/"stats.json"
            run(directory, CLI, "pcb", "export", "stats", "--format", "json", "-o", stats, board)
            json.loads(stats.read_text())
        result = solve("kicad_weave", PCB/"assets/weave-layers.json")
        case = result["installed"]["cases"]["nominal"]
        if abs(case["center_ps"]-12.699111843)>1e-6 or case["via_ps"] != {"positive": 5, "negative": 5}:
            raise ValueError("Unexpected via or routing contribution to pair delay")
        return dict(drc="passed", center_ps=case["center_ps"])
    if fixture == "split":
        nets = solve("return_path", "--drc", report, "--layer", "F.Cu", "--reference-layer", "B.Cu",
                     "--reference-net", "GND", "--net", "DP", "--net", "DM", "--detour")["nets"]
        gaps = nets["DP"]["gaps"]
        if len(gaps) != 1 or gaps[0]["detour"]["status"] != "routed":
            raise ValueError(f"Expected one routed DP gap after refill: {gaps}")
        route = gaps[0]["detour"]
        fragments = len(gaps[0].get("fragments", [gaps[0]]))
        if (fragments != (2 if name == "split-segmented" else 1)
                or abs(route["length_mm"]-8) > .01 or abs(route["extra_mm"]-6) > .01
                or nets["DP"]["blocked_joins"] or nets["DM"]["gaps"]):
            raise ValueError(f"Unexpected refilled detour: {nets}")
        result = solve("sheet", PCB/"assets/sheet.json", "--drc", report, "--svg", directory/"sheet.svg")
        drop = result["loads"]["right"]["drop_mv"]
        gap = nets["DP"]["uncovered_mm"]
        ok = (abs(gap-2) < .01 and nets["DM"]["status"] == "within" and abs(drop-1.939) < .02
              and abs(result["source_a"]-2) < 1e-6 and not result["incomplete"])
        metrics = dict(uncovered_mm=gap, drop_mv=drop, current_a=result["source_a"], dm=nets["DM"]["status"],
                       detour_mm=route["length_mm"], extra_mm=route["extra_mm"], fragments=fragments)
    elif name == "vias":
        result = solve("stitch", "--drc", report, "--net", "DP", "--net", "DM", "--transition",
                       "F.Cu", "In1.Cu", "B.Cu", "In2.Cu", "--reference-net", "GND", "--max-mm", "1.5")
        rows = {r["net"]: r for r in result["transitions"]}
        best = rows["DP"]["best_qualified_mm"]
        ok = not result["incomplete"] and abs(best-1.2) < 1e-6 and rows["DM"]["status"] == "over"
        check = solve("crosstalk", "--victim", "DP", "--aggressor", "GND", "--gap-below-mm", ".85",
                      "--max-parallel-mm", "1", "--max-near-mm", ".9", "--include-vias")
        near = check["proximity"]
        ok = (ok and not check["incomplete"] and near["over"] and len(near["vias"]) == 1
              and [(s["layer"], s["length_mm"]) for s in near["sections"]] == [("B.Cu", .5), ("F.Cu", .5)])
        metrics = dict(best_mm=best, dm=rows["DM"]["status"], near_mm=near["length_mm"])
    elif name == "crosstalk":
        result = solve("crosstalk", "--victim", "SENSE", "--aggressor", "CLK",
                       "--gap-below-mm", ".5", "--max-parallel-mm", "8")
        ok = (not result["incomplete"] and result["violations"] == 1
              and abs(result["longest_mm"]-13.2) < 1e-6 and abs(result["min_gap_mm"]-.4) < 1e-6)
        step = solve("coupled", PCB/"assets/coupled.json")
        ok = (ok and step["run"]["length_mm"] == result["longest_mm"]
              and abs(step["next"]["peak_mv"]-50.505) < .01 and abs(step["fext"]["peak_mv"]+27.15) < .25)
        metrics = dict(length_mm=result["longest_mm"], gap_mm=result["min_gap_mm"],
                       next_mv=step["next"]["peak_mv"], fext_mv=step["fext"]["peak_mv"])
    elif name == "crosstalk-multi":
        result = solve("crosstalk", "--victim", "SENSE", "--aggressor", "DATA", "--aggressor", "CLK",
                       "--gap-below-mm", ".5", "--max-parallel-mm", "10",
                       "--max-multi-mm", "3", "--max-exposed-mm", "15")
        metrics = {k: result[k] for k in ("exposed_mm", "longest_multi_mm", "max_neighbors")}
        ok = (not result["incomplete"] and result["violations"] == 2
              and metrics == dict(exposed_mm=16, longest_multi_mm=4, max_neighbors=2))
    elif name == "crosstalk-angle":
        result = solve("crosstalk", "--victim", "SENSE", "--aggressor", "CLK", "--aggressor", "DATA",
                       "--gap-below-mm", ".5", "--max-parallel-mm", "10", "--max-angle-deg", "3",
                       "--max-multi-mm", "3", "--max-near-mm", "11.2")
        clk, = [r for r in result["runs"] if r["aggressor"] == "CLK"]
        metrics = dict(length_mm=clk["length_mm"], multi_mm=result["longest_multi_mm"],
                       near_mm=result["proximity"]["length_mm"])
        ok = (not result["incomplete"] and result["violations"] == 2
              and abs(metrics["near_mm"]-11.374549532) < 1e-6
              and abs(metrics["length_mm"]-4.9939944045) < 1e-6 and abs(metrics["multi_mm"]-3.98) < 1e-6)
    elif name == "weave":
        config = PCB/"assets/kicad-weave.json"
        result = solve("kicad_weave", config)
        before = json.loads(run(directory, "uv", "run", PCB/"scripts/kicad_weave.py",
                                original, config, expected=1))
        skew = result["installed"]["worst_abs_ps"]
        ok = (before == result and abs(skew-9.930142556) < 1e-6 and result["best"]["angle_deg"] == 30)
        panel_cfg = PCB/"assets/weave-panel.json"
        panel = solve("kicad_weave", panel_cfg)
        original_panel = json.loads(run(directory, "uv", "run", PCB/"scripts/kicad_weave.py",
                                        original, panel_cfg, expected=1))
        ok = ok and panel == original_panel and panel["recommendation_deg"] == 15
        metrics = dict(worst_abs_ps=skew, same_after_save=before == result,
                       panel_same_after_save=panel == original_panel, panel_deg=panel["recommendation_deg"])
    elif name == "stubs":
        result = solve("stubs", PCB/"assets/stubs.json")
        low = result["lowest_corner_ghz"]
        ok = not result["incomplete"] and result["violations"] == 1 and abs(low-24.6135023) < 1e-6
        metrics = dict(lowest_corner_ghz=low, violations=result["violations"])
    elif name == "supply":
        result = solve("irdrop", PCB/"assets/supply.json")
        drop = result["loads"]["TP3"]["drop_mv"]
        ok = result["worst_load"] == "TP3" and abs(drop-14.0100366) < 1e-6 and len(result["edges"]) == 6
        metrics = dict(drop_mv=drop, worst=result["worst_load"], edges=len(result["edges"]))
    elif name == "placement":
        result = solve("series_route", PCB/"assets/series-route.json")
        original_result = json.loads(run(directory, "uv", "run", PCB/"scripts/series_route.py",
                                         original, PCB/"assets/series-route.json", expected=1))
        delays = result["delays"]["nominal"]
        margin = result["installed"]["margin_v"]
        ok = (result == original_result and delays["lead"]["total_ps"] == 90
              and delays["post"]["total_ps"] == 230 and abs(margin+.25991)<.003)
        options = ("--victim", "TX", "--aggressor", "RX", "--gap-below-mm", "2",
                   "--max-parallel-mm", "1", "--max-near-mm", ".5", "--include-pads")
        near = solve("crosstalk", *options)["proximity"]
        before = json.loads(run(directory, "uv", "run", PCB/"scripts/crosstalk.py",
                                original, *options, expected=1))["proximity"]
        land = next(p for p in near["pads"] if p["reference"] == "R1")
        ok = (ok and abs(land["exclusive_mm"]-.4) < 1e-9 and land["number"] == "2"
              and near["sections"] == before["sections"] and abs(near["length_mm"]-.6) < 1e-9
              and {p["reference"] for p in near["pads"]} == {"R1", "U2"})
        metrics = dict(pad_near_mm=near["length_mm"], exclusive_mm=land["exclusive_mm"],
                       lead_ps=delays["lead"]["total_ps"], post_ps=delays["post"]["total_ps"],
                       margin_v=margin, same_after_save=result==original_result)
    elif name == "coupled-route":
        options = (PCB/"assets/coupled.json", "--sweep", PCB/"assets/coupled-route.json")
        saved = solve("coupled", *options)
        before = json.loads(run(directory, "uv", "run", PCB/"scripts/coupled.py",
                                original, *options, expected=1))
        feed = saved["routed_feed"]
        metrics = {k: feed[k] for k in ("installed_mm", "post_to_near_mm", "coupled_mm", "tail_mm")}
        base = next(r for r in saved["cases"] if r["id"] == saved["baseline_case"])
        pads = solve("coupled", PCB/"assets/coupled-pads.json", *options[1:])
        hit = next(r for r in pads["cases"] if r["id"] == pads["baseline_case"])
        metrics.update(tail_ps=base["tail_ps"], receiver_v=base["receiver_v"],
                       quiet_far_ps=pads["run"]["victim_route"]["far_ps"], pad_fext_mv=hit["fext_peak_mv"])
        ok = (saved == before and base["sample_node"] == "rx"
              and abs(metrics["quiet_far_ps"]-28.84996) < .0001 and abs(hit["fext_peak_mv"]+44.39) < .3 and abs(base["tail_ps"]-20.4) < 1e-7
              and abs(base["receiver_v"]-.49161) < .001 and abs(feed["installed_mm"]-6.828427125) < 1e-7
              and abs(feed["post_to_near_mm"]-3.4) < 1e-7 and abs(feed["coupled_mm"]-13.2) < 1e-7
              and abs(feed["tail_mm"]-3.4) < 1e-7 and saved["baseline_case"] == "case-003")
    elif name == "bridge":
        result = solve("bridge", PCB/"assets/bridge.json", "--drc", report, expected=0)
        amps = [v["current_a"] for v in result["vias"]]
        drop = result["loads"]["TP2"]["drop_mv"]
        ok = len(amps) == 2 and all(abs(i-1) < .001 for i in amps) and abs(drop-2.514) < .02
        metrics = dict(via_currents_a=amps, drop_mv=drop)
    else:
        raise ValueError(f"Unknown fixture {name}")
    if not ok:
        raise ValueError(f"{name} outside expected range: {metrics}")
    return metrics


def main():
    missing = [name for name in (CLI, "uv") if not shutil.which(name)]
    if missing:
        print(json.dumps(dict(status="missing", missing=missing)))
        return 3
    errors, results = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for asset in ("fp-lib-table", "Fixture.pretty"):
            (directory/asset).symlink_to(PCB/"assets"/asset)
        for name in ("pair", "split", "split-segmented", "vias", "crosstalk", "crosstalk-multi", "crosstalk-angle", "stubs", "supply", "bridge", "placement", "coupled-route", "weave"):
            try:
                results[name] = check_board(directory, name)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors[name] = str(exc)
    print(json.dumps(dict(status="failed" if errors else "passed", fixtures=results, errors=errors)))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
