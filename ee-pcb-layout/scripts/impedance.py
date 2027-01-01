# /// script
# requires-python = ">=3.10"
# dependencies = ["scikit-rf", "numpy"]
# ///
"""Screen single-ended PCB cross sections and discrete width candidates."""
import argparse
import itertools
import json
import math
from pathlib import Path

import numpy as np
import skrf as rf


def positive(x, zero=False):
    if isinstance(x, bool):
        raise ValueError("Expected a number, not a boolean")
    x = float(x)
    if not math.isfinite(x) or x < 0 or (not zero and not x):
        raise ValueError(f"Invalid physical parameter {x}")
    return x


def solve(kind, geom, freq):
    args = dict(frequency=freq, w=geom["width_um"]*1e-6, h=geom["height_um"]*1e-6,
                t=geom["copper_um"]*1e-6, ep_r=geom["dk"], tand=0)
    if geom["dk"] <= 1:
        raise ValueError("Expected PCB substrate Dk > 1")
    if kind == "microstrip":
        medium = rf.media.MLine(**args, model="hammerstadjensen", disp="kirschningjansen")
    else:
        medium = rf.media.CPW(**args, s=geom["gap_um"]*1e-6, has_metal_backside=True)
    beta = medium.gamma.imag
    omega = 2*np.pi*freq.f
    return dict(geometry=geom, z_ohm=positive(medium.z0[1].real),
                phase_ps_per_mm=positive(beta[1]/omega[1]*1e9),
                group_ps_per_mm=positive((beta[2]-beta[0])/(omega[2]-omega[0])*1e9))


def screen(layer, freq):
    kind = layer["model"]
    if kind not in ("microstrip", "gcpw"):
        raise ValueError("Choose microstrip or gcpw")
    keys = ["width_um", "height_um", "copper_um", "dk"]
    if kind == "gcpw":
        keys.append("gap_um")
    variation = layer.get("variation", {})
    if set(layer["nominal"]) != set(keys) or not set(variation).issubset(keys):
        raise ValueError(f"Expected {kind} geometry {keys}")
    base = {k: positive(layer["nominal"][k]) for k in keys}
    delta = {k: positive(variation.get(k, 0), zero=True) for k in keys}
    target = positive(layer["target_ohm"])
    tolerance = positive(layer["tolerance_ohm"], zero=True)

    limits = layer.get("minimum_finished_um", {})
    allowed = {"width_um", "gap_um"}.intersection(keys)
    if not isinstance(limits, dict) or not set(limits) <= allowed:
        raise ValueError(f"Invalid finished dimensions for {kind}")
    limits = {k: positive(value) for k, value in limits.items()}
    cases = layer.get("joint_offsets", {})
    if not isinstance(cases, dict) or ("joint_offsets" in layer and not cases):
        raise ValueError("Supply named joint offsets")
    shared = None
    for name, offsets in cases.items():
        if (not name.strip() or name in ("nominal", "independent") or
                not isinstance(offsets, dict) or not offsets or not set(offsets) <= set(keys)):
            raise ValueError(f"Invalid joint offsets: {name}")
        if shared is None:
            shared = set(offsets)
        if shared != set(offsets) or any(delta[k] for k in offsets):
            raise ValueError("Joint cases need identical fields disjoint from nonzero variation")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in offsets.values()):
            raise ValueError("Expected finite numeric offsets")
    independent = [k for k in keys if delta[k]]
    changes = list(itertools.product(*[(-delta[k], delta[k]) for k in independent]))

    def assess(width):
        nominal = dict(base, width_um=positive(width))
        center = dict(solve(kind, nominal, freq), case="nominal")
        rows = []
        for name, offsets in (cases or {"independent": {}}).items():
            for point in changes:
                shift = {**offsets, **dict(zip(independent, point))}
                geom = {k: positive(v + shift.get(k, 0)) for k, v in nominal.items()}
                rows.append(dict(solve(kind, geom, freq), case=name))
        results = [center, *rows]
        worst = max(abs(r["z_ohm"]-target) for r in results)
        margin = tolerance - worst
        dimensions = {}
        for k, limit in limits.items():
            row = min(results, key=lambda r: r["geometry"][k])
            actual = row["geometry"][k]
            dimensions[k] = dict(limit=limit, minimum=actual, margin=actual-limit, case=row["case"])
        violations = ["impedance"] if margin < 0 else []
        violations.extend(k for k, d in dimensions.items() if d["margin"] < 0)
        return dict(nominal=center, corners=len(rows), finished=dimensions,
                    feasible=not violations, violations=violations,
                    lowest=min(results, key=lambda r: r["z_ohm"]),
                    highest=max(results, key=lambda r: r["z_ohm"]),
                    group_range_ps_per_mm=[min(r["group_ps_per_mm"] for r in results),
                                           max(r["group_ps_per_mm"] for r in results)],
                    margin_ohm=margin)

    current = assess(base["width_um"])
    candidates = [current]
    widths = layer.get("candidate_widths_um", [])
    if not isinstance(widths, list):
        raise ValueError("Expected a list of candidate widths")
    for width in sorted({positive(w) for w in widths} - {base["width_um"]}):
        candidates.append(assess(width))
    best = max(candidates, key=lambda r: r["margin_ohm"])
    recommended = max(
        (r for r in candidates if r["feasible"]), key=lambda r: r["margin_ohm"], default=None)
    return dict(joint_offsets=cases, recommended=recommended, model=kind, target_ohm=target, tolerance_ohm=tolerance, variation=delta,
                current=current, best_width_um=best["nominal"]["geometry"]["width_um"],
                options=[dict(width_um=r["nominal"]["geometry"]["width_um"],
                              min_ohm=r["lowest"]["z_ohm"], max_ohm=r["highest"]["z_ohm"],
                              feasible=r["feasible"], violations=r["violations"],
                              finished=r["finished"], margin_ohm=r["margin_ohm"]) for r in candidates])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stack", type=Path)
    args = p.parse_args()
    try:
        cfg = json.loads(args.stack.read_text(encoding="utf-8-sig"))
        hz = positive(cfg["frequency_hz"])
        freq = rf.Frequency.from_f(hz*np.array([.999, 1., 1.001]), unit="hz")
        layers = {name: screen(layer, freq) for name, layer in cfg["layers"].items()}
        if not layers:
            raise ValueError("Expected at least one cross section")
        over = any(not layer["current"]["feasible"] for layer in layers.values())
        print(json.dumps(dict(frequency_hz=hz, layers=layers, status="over" if over else "within"),
                         indent=2, allow_nan=False))
        return int(over)
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, AttributeError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
