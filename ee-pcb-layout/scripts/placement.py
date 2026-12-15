"""Sweep physical source termination positions and resistor values at a fixed RX clock."""
import argparse
import csv
import json
from pathlib import Path

from termination import analyze as sweep, positive


def analyze(path, export=None):
    cfg = json.loads(path.read_text())
    base = json.loads((path.parent/cfg["termination"]).read_text())
    installed = positive(cfg["installed_mm"],True)
    total = positive(cfg["total_mm"])
    positions = sorted({installed,*(positive(x,True) for x in cfg["candidates_mm"])})
    if positions[-1] > total:
        raise ValueError("Series resistor outside routed length")
    if not isinstance(base["corners"],dict) or not base["corners"]:
        raise ValueError("Provide at least one corner")
    results = []
    for n,mm in enumerate(positions):
        corners = {}
        for label,corner in base["corners"].items():
            flight = positive(corner["flight_ps"])
            before = flight*(mm/total)
            corners[label] = dict(corner,lead_ps=before)
        folder = export/f"p{n}" if export else None
        report = sweep(dict(base,corners=corners),folder)
        for row in report["candidates"]:
            row.update(lead_mm=mm,post_mm=total-mm)
            for case in row["cases"].values():
                if folder:
                    case["directory"] = str(Path(folder.name)/case["directory"])
                c = corners[case["line_corner"]]
                case["round_trip_edges"] = 2*case["lead_ps"]/c["edge_ps"]
            results.append(row)
    current = next(r for r in results if r["lead_mm"]==installed and r["series_ohm"]==base["installed_ohm"])
    passed = [r for r in results if r["margin_v"]>=0]
    fixed = [r for r in passed if r["series_ohm"]==current["series_ohm"]]
    return dict(installed=current,candidates=results,
                recommended=max(passed,key=lambda r:r["margin_v"],default=None),
                best_same_ohm=max(fixed,key=lambda r:r["margin_v"],default=None),
                farthest_tested_mm=max((r["lead_mm"] for r in fixed),default=None),
                sampled_status="over" if current["margin_v"]<0 else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--export",type=Path)
    args = p.parse_args()
    try:
        result = analyze(args.config,args.export)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,ArithmeticError,OSError,csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit(int(result["sampled_status"]=="over"))
