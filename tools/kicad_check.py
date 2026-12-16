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
    original = PCB/"assets"/(name+".kicad_pcb")
    board = directory/original.name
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
    if name == "split":
        nets = solve("return_path", "--drc", report, "--layer", "F.Cu", "--reference-layer", "B.Cu",
                     "--reference-net", "GND", "--net", "DP", "--net", "DM")["nets"]
        result = solve("sheet", PCB/"assets/sheet.json", "--drc", report, "--svg", directory/"sheet.svg")
        drop = result["loads"]["right"]["drop_mv"]
        gap = nets["DP"]["uncovered_mm"]
        ok = (abs(gap-2) < .01 and nets["DM"]["status"] == "within" and abs(drop-1.939) < .02
              and abs(result["source_a"]-2) < 1e-6 and not result["incomplete"])
        metrics = dict(uncovered_mm=gap, drop_mv=drop, current_a=result["source_a"], dm=nets["DM"]["status"])
    elif name == "vias":
        result = solve("stitch", "--drc", report, "--net", "DP", "--net", "DM", "--transition",
                       "F.Cu", "In1.Cu", "B.Cu", "In2.Cu", "--reference-net", "GND", "--max-mm", "1.5")
        rows = {r["net"]: r for r in result["transitions"]}
        best = rows["DP"]["best_qualified_mm"]
        ok = not result["incomplete"] and abs(best-1.2) < 1e-6 and rows["DM"]["status"] == "over"
        metrics = dict(best_mm=best, dm=rows["DM"]["status"])
    elif name == "crosstalk":
        result = solve("crosstalk", "--victim", "SENSE", "--aggressor", "CLK",
                       "--gap-below-mm", ".5", "--max-parallel-mm", "8")
        ok = (not result["incomplete"] and result["violations"] == 1
              and abs(result["longest_mm"]-13.2) < 1e-6 and abs(result["min_gap_mm"]-.4) < 1e-6)
        metrics = dict(length_mm=result["longest_mm"], gap_mm=result["min_gap_mm"])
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
        metrics = dict(lead_ps=delays["lead"]["total_ps"], post_ps=delays["post"]["total_ps"],
                       margin_v=margin, same_after_save=result==original_result)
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
        for name in ("pair", "split", "vias", "crosstalk", "stubs", "supply", "bridge", "placement", "weave"):
            try:
                results[name] = check_board(directory, name)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors[name] = str(exc)
    print(json.dumps(dict(status="failed" if errors else "passed", fixtures=results, errors=errors)))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
