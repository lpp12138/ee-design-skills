# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy"]
# ///
"""Fit damped switch-node waveforms and pass corrected resonances to the RC sweep."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

import snubber


def capture(root, spec):
    column = spec.get("column", "voltage_v")
    if column == "time_s":
        raise ValueError("Select a voltage column distinct from time_s")
    lo, hi = float(spec["start_s"]), float(spec["end_s"])
    with (root/spec["file"]).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or any(reader.fieldnames.count(k) != 1 for k in ("time_s", column)):
            raise ValueError(f"Expected unique time_s and {column} columns")
        data = [(float(r["time_s"]), float(r[column])) for r in reader]
    if not data or not np.isfinite(data).all():
        raise ValueError("Expected nonempty finite scope samples")
    t, v = np.asarray(data).T
    if np.any(np.diff(t) <= 0) or not t[0] <= lo < hi <= t[-1]:
        raise ValueError("Use increasing time and a covered window")
    mask = (t >= lo) & (t <= hi)
    return t[mask], v[mask]


def extract(t, voltage, residual_limit):
    if len(t) < 24:
        raise ValueError("Select at least 24 samples of free ringing")
    duration = t[-1]-t[0]
    x = (t-t[0])/duration
    mean = float(np.mean(voltage))
    rms = float(np.std(voltage))
    if not rms:
        raise ValueError("No AC component in selected waveform")
    y = (voltage-mean)/rms
    # Use a uniform grid only for the initial frequency guess. Fit original samples.
    grid = np.linspace(0, 1, len(t))
    nfft = 8*len(t)
    spectrum = abs(np.fft.rfft(np.interp(grid, x, y), nfft))
    seed = (np.argmax(spectrum[1:])+1)*(len(t)-1)/nfft

    def residual(params):
        dc, a, b, decay, cycles = params
        theta = 2*np.pi*cycles*x
        return dc+np.exp(-decay*x)*(a*np.cos(theta)+b*np.sin(theta))-y

    theta = 2*np.pi*seed*x
    a, b = np.linalg.lstsq(np.column_stack((np.cos(theta), np.sin(theta))), y, rcond=None)[0]
    result = least_squares(residual, [0, a, b, 1, seed],
                           bounds=([-np.inf]*3+[0, 0], [np.inf]*4+[(len(t)-1)/2]))
    dc, a, b, decay, cycles = map(float, result.x)
    alpha = decay/duration
    damped = cycles/duration
    natural = math.hypot(damped, alpha/(2*math.pi))
    error = 100*float(np.sqrt(np.mean(result.fun**2)))
    spacing = float(np.max(np.diff(x)))*cycles
    reasons = []
    if not result.success:
        reasons.append("no_convergence")
    if cycles < 3:
        reasons.append("short_window")
    if spacing > .125:
        reasons.append("sparse_samples")
    if error > residual_limit:
        reasons.append("poor_single_mode_fit")
    if decay < .1:
        reasons.append("weak_decay")
    return dict(samples=len(t), first_s=float(t[0]), last_s=float(t[-1]), cycles=cycles,
                damped_mhz=damped/1e6, ring_mhz=natural/1e6, alpha_per_s=alpha,
                offset_v=mean+dc*rms, initial_amplitude_v=rms*math.hypot(a, b),
                residual_percent=error, reasons=reasons)


def analyze(path, export=None):
    plan = json.loads(path.read_text(encoding="utf-8-sig"))
    limit = snubber.value(plan["max_residual_percent"])
    spread_limit = snubber.value(plan["max_decay_spread_percent"])
    captures = []
    for spec in plan["measurements"]:
        row = extract(*capture(path.parent, spec), limit)
        row.update(added_pf=snubber.value(spec["added_pf"], True), file=spec["file"],
                   column=spec.get("column", "voltage_v"))
        captures.append(row)
    if not captures:
        raise ValueError("Supply scope measurements at multiple added capacitances")
    alpha = [r["alpha_per_s"] for r in captures]
    median = float(np.median(alpha))
    spread = 100*(max(alpha)-min(alpha))/median if median > 0 else None
    reasons = [f"capture {i}: {reason}" for i, row in enumerate(captures, 1) for reason in row["reasons"]]
    if spread is None or spread > spread_limit:
        reasons.append("inconsistent_decay")
    plan["measurements"] = captures
    try:
        model = snubber.fit(plan)
    except ValueError as exc:
        reasons.append(str(exc))
        model = None
    if model and model["max_error_percent"] > snubber.value(plan["max_fit_percent"]):
        reasons.append("inconsistent_resonance_shift")
    ohms = 2*median*model["loop_nh"]*1e-9 if model else None
    info = dict(captures=captures, decay_spread_percent=spread, inferred_loop_ohm=ohms,
                reasons=reasons, model=model)
    if reasons:
        return dict(**info, sampled_status="unconfirmed", incomplete=True, selected=None,
                    feasible=None, evaluated=0, baseline=None)
    plan["loop_ohm"] = ohms
    info.update(snubber.analyze(plan, export))
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--export", type=Path, help="Export the refined RC sweep .cir deck")
    args = parser.parse_args()
    try:
        if args.export and args.export.suffix.lower() != ".cir":
            raise ValueError("Choose a .cir output file")
        report = analyze(args.config, args.export)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[report["sampled_status"]])
