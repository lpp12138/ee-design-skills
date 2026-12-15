# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy"]
# ///
"""Solve periodic multiplexed SAR charge sharing and per-channel RC recovery."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

import numpy as np
from scipy.linalg import expm


def number(x, positive=False):
    if type(x) not in (int, float) or not math.isfinite(x) or x < 0 or (positive and not x):
        raise ValueError(f"Expected a finite {'positive' if positive else 'nonnegative'} number: {x}")
    return x


def step_matrix(channels, slot, ron, sample, conversion):
    # State: one pin voltage per channel, hold voltage, constant 1.
    # Units: ns, pF, kohm. All pins except the selected one recover independently.
    n = len(channels)
    chosen = slot["channel"]
    if chosen not in channels or type(slot.get("discard", False)) is not bool:
        raise ValueError("Expected a known channel and boolean discard")
    acq = number(slot["acquire_ns"], True)
    matrix = np.eye(n+2)
    for i, (name, (target, r, c)) in enumerate(channels.items()):
        if name == chosen:
            if c:
                dynamics = np.array([[-(1/r+1/ron)/c, 1/(ron*c)],
                                     [1/(ron*sample), -1/(ron*sample)]])
                transfer = expm(acq*dynamics)
            else:
                alpha = math.exp(-acq/((r+ron)*sample))
                transfer = np.array([[0, alpha*r/(r+ron)], [0, alpha]])
            for row, (a, b) in zip((i, n), transfer):
                matrix[row, i], matrix[row, n] = a, b
                matrix[row, -1] = (1-a-b)*target
        else:
            alpha = math.exp(-acq/(r*c)) if c else 0
            matrix[i, i], matrix[i, -1] = alpha, (1-alpha)*target
    recovery = np.eye(n+2)
    for i, (target, r, c) in enumerate(channels.values()):
        alpha = math.exp(-conversion/(r*c)) if c else 0
        recovery[i, i], recovery[i, -1] = alpha, (1-alpha)*target
    return matrix, recovery


def scan(slots, channels, ron, sample, conversion, initial, lsb, limit, rounds, warmup):
    if not isinstance(slots, list) or not slots:
        raise ValueError("Expected nonempty scan")
    transforms = [step_matrix(channels, s, ron, sample, conversion) for s in slots]
    period = sum(s["acquire_ns"]+conversion for s in slots)
    counts = Counter(s["channel"] for s in slots if not s.get("discard"))
    if not counts:
        raise ValueError("At least one conversion must be retained")
    cycle = np.eye(len(channels)+2)
    for track, recover in transforms:
        cycle = recover @ track @ cycle
    fixed = np.linalg.solve(np.eye(len(initial)-1)-cycle[:-1, :-1], cycle[:-1, -1])
    steady = np.r_[fixed, 1.]
    residual = float(np.max(np.abs(cycle @ steady-steady)))
    if not np.isfinite(steady).all() or residual > 1e-6*lsb:
        raise ValueError("Periodic boundary did not close within 1e-6 LSB")
    rows = []
    state = initial.copy()
    elapsed = 0.
    for i, (slot, (track, recover)) in enumerate(zip(slots, transforms)):
        name = slot["channel"]
        elapsed += slot["acquire_ns"]
        prev = float(steady[-2])
        steady, state = track @ steady, track @ state
        target = channels[name][0]
        error = float(steady[-2])-target
        startup = float(state[-2])-target
        rows.append(dict(slot=i+1, channel=name, sample_ns=elapsed, discard=slot.get("discard", False),
                         prior_hold_v=prev, sample_v=float(steady[-2]), target_v=target,
                         error_uv=error*1e6, error_lsb=error/lsb, first_scan_error_lsb=startup/lsb))
        elapsed += conversion
        steady, state = recover @ steady, recover @ state
    kept = [row for row in rows if not row["discard"]]
    worst = max(kept, key=lambda r: abs(r["error_lsb"]))
    magnitude = abs(worst["error_lsb"])
    first = max(abs(r["first_scan_error_lsb"]) for r in kept)
    # Warmup still drives every switch. Skip complete cycles without iterating
    # through potentially long firmware delays.
    state = np.linalg.matrix_power(cycle, warmup) @ initial
    peak = None
    first_failure = last_failure = None
    for index in range(warmup+1, warmup+rounds+1):
        for row, (track, recover) in zip(rows, transforms):
            sample_state = track @ state
            state = recover @ sample_state
            if row["discard"]:
                continue
            signed = (float(sample_state[-2])-row["target_v"])/lsb
            if peak is None or abs(signed) > peak["max_abs_lsb"]:
                peak = dict(scan=index, channel=row["channel"], slot=row["slot"],
                            sample_ns=(index-1)*period+row["sample_ns"],
                            error_lsb=signed, max_abs_lsb=abs(signed))
            if abs(signed) > limit:
                first_failure = first_failure or index
                last_failure = index
    # Earliest nonempty passing suffix inside the inspected window.
    start = (last_failure or warmup)+1
    peak["passing_suffix_start_scan"] = start if start <= warmup+rounds and magnitude <= limit else None
    peak.update(first_failed_scan=first_failure, last_failed_scan=last_failure,
                passed=first_failure is None)
    return dict(startup=peak, warmup_ns=warmup*period, period_ns=period, retained_sps={k: v*1e9/period for k, v in counts.items()},
                periodic_residual_v=residual, worst_slot=worst["slot"], worst_channel=worst["channel"],
                max_abs_lsb=magnitude, first_scan_max_abs_lsb=first, margin_lsb=limit-magnitude,
                passed=magnitude <= limit, slots=rows)


def analyze(cfg, include_startup=False, startup_scans=None, warmup_scans=0):
    include_startup = include_startup or startup_scans is not None or warmup_scans > 0
    rounds = 1 if startup_scans is None else startup_scans
    if rounds < 1 or warmup_scans < 0:
        raise ValueError("startup-scans must be positive and warmup-scans nonnegative")
    bits = cfg["bits"]
    if type(bits) is not int or bits < 1:
        raise ValueError("Expected positive integer ADC resolution")
    span = number(cfg["span_v"], True)
    lsb = math.ldexp(span, -bits)
    limit = number(cfg["budget_lsb"])
    ron = number(cfg["switch_ohm"], True)/1000
    sample = number(cfg["sample_pf"], True)
    conversion = number(cfg["conversion_ns"])
    hold = number(cfg["initial_hold_v"])
    channels = {k: (number(v["voltage_v"]), number(v["source_ohm"], True)/1000, number(v["shunt_pf"]))
                for k, v in cfg["channels"].items()}
    pins = []
    for name, (target, _, cap) in channels.items():
        channel = cfg["channels"][name]
        if "initial_pin_v" in channel and not cap:
            raise ValueError(f"{name}: initial_pin_v requires a shunt capacitor")
        pins.append(number(channel.get("initial_pin_v", target)))
    initial = np.array([*pins, hold, 1.])
    if max([*pins, hold]) > span or any(v > span for v, r, c in channels.values()):
        raise ValueError("Expected unipolar voltages within ADC span")
    scans = {k: scan(slots, channels, ron, sample, conversion, initial, lsb, limit, rounds, warmup_scans)
             for k, slots in cfg["scans"].items()}
    if not scans:
        raise ValueError("Expected at least one scan")
    for row in scans.values():
        row["first_scan_passed"] = row["first_scan_max_abs_lsb"] <= limit
        row["periodic_passed"] = row["passed"]
        if include_startup:
            row["passed"] = row["passed"] and row["startup"]["passed"]
            row["margin_lsb"] = limit-max(row["max_abs_lsb"], row["startup"]["max_abs_lsb"])
    failed = [name for name, row in scans.items() if not row["passed"]]
    return dict(startup_scans=rounds, warmup_scans=warmup_scans,
                include_startup=include_startup, lsb_uv=lsb*1e6, budget_lsb=limit, scans=scans, failed=failed,
                sampled_status="over" if failed else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--include-startup", action="store_true", help="Rate startup as well as periodic state (default one scan)")
    p.add_argument("--startup-scans", type=int, help="Rate N consecutive scans after warmup, plus periodic state")
    p.add_argument("--warmup-scans", type=int, default=0, help="Run K complete scans before rating startup")
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")),
                         args.include_startup, args.startup_scans, args.warmup_scans)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return int(bool(report["failed"]))
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
