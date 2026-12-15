# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Compare discrete P/N launch delays across S4P channel corners at fixed receive timing."""
import argparse
from functools import lru_cache
import json

import skrf
from pathlib import Path

from channel import analyze as simulate
from eye import finite

CHANNEL = {"edge_ps","swing_v","reference_delay_ps","bits","network","dc_s"}
PAIR = {"source_ohm","negative_skew_ps","load_pf","common_v","bridge_ohm"}


def settings(base,corner,code):
    unknown = set(corner)-CHANNEL-PAIR-{"delays_ps"}
    if unknown:
        raise ValueError(f"Unknown corner fields: {sorted(unknown)}")
    p,n = map(finite,corner["delays_ps"][code])
    if min(p,n)<0:
        raise ValueError("Specify actual nonnegative added delays for both legs")
    cfg = dict(base)
    pair = dict(base["differential"])
    if "network" in corner:
        cfg.pop("dc_s",None)
    cfg.update({k:corner[k] for k in CHANNEL if k in corner})
    pair.update({k:corner[k] for k in PAIR if k in corner})
    # Use delayed P as the time origin. Keep the physical sampling clock fixed.
    cfg["reference_delay_ps"] = finite(cfg["reference_delay_ps"])-p
    pair["negative_skew_ps"] = finite(pair["negative_skew_ps"])+n-p
    cfg["differential"] = pair
    return cfg


def analyze(plan,export=None):
    cfg = json.loads(plan.read_text())
    path = plan.parent/cfg["channel"]
    base = json.loads(path.read_text())
    corners = cfg["corners"]
    installed = cfg["installed"]
    if not isinstance(corners,dict) or not corners:
        raise ValueError("Specify at least one delay corner")
    codes = next(iter(corners.values()))["delays_ps"]
    if not isinstance(codes,dict) or installed not in codes:
        raise ValueError("Include the installed code in the delay table")
    if any(set(row["delays_ps"])!=set(codes) for row in corners.values()):
        raise ValueError("Provide measured or modeled delays for the same codes in every corner")
    load = lru_cache(maxsize=len(corners))(skrf.Network)
    results = {}
    for code in codes:
        cases = {}
        for name,corner in corners.items():
            channel = settings(base,corner,code)
            data = simulate(channel,path.parent,load=load)
            margins = dict(aperture=data["aperture_margin_v"],common=data["common"]["margin_v"])
            if data["pins"]["margin_v"] is not None:
                margins["pins"] = data["pins"]["margin_v"]
            limiting = min(margins,key=margins.get)
            cases[name] = dict(delays_ps=corner["delays_ps"][code],
                               launch_skew_ps=channel["differential"]["negative_skew_ps"],
                               reference_delay_ps=channel["reference_delay_ps"],margins_v=margins,
                               limiting=limiting,margin_v=margins[limiting],
                               common_pp_v=data["common"]["peak_to_peak_v"])
        worst = min(cases,key=lambda c:cases[c]["margin_v"])
        bounds = {}
        for metric in cases[worst]["margins_v"]:
            name = min(cases,key=lambda c:cases[c]["margins_v"][metric])
            bounds[metric] = dict(corner=name,margin_v=cases[name]["margins_v"][metric])
        results[code] = dict(code=code,cases=cases,worst_corner=worst,bounds=bounds,
                             limiting=cases[worst]["limiting"],margin_v=cases[worst]["margin_v"])
    feasible = [k for k,r in results.items() if r["margin_v"]>=0]
    best = max(feasible,key=lambda k:(results[k]["margin_v"],k==installed),default=None)
    if export is not None:
        for group,code in (("installed",installed),("recommended",best)):
            if code is None:
                continue
            name = results[code]["worst_corner"]
            channel = settings(base,corners[name],code)
            folder = export/group
            report = simulate(channel,path.parent,folder,load=load)
            (folder/"result.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    return dict(installed=results[installed],recommended=results.get(best),feasible=feasible,
                candidates=results,sampled_status="within" if installed in feasible else "over")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    parser.add_argument("--export",type=Path,help="Export installed and recommended worst-corner waveforms")
    args = parser.parse_args()
    try:
        report = analyze(args.config,args.export)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (OSError,KeyError,IndexError,ValueError,TypeError,ArithmeticError,AttributeError) as exc:
        parser.error(str(exc))
    raise SystemExit(int(report["sampled_status"]=="over"))
