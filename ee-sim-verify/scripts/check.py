# /// script
# requires-python = ">=3.10"
# dependencies = ["scikit-rf", "numpy"]
# ///
"""Report extrema and optional lower and upper limits on sampled engineering traces."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np


def simulate(deck):
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(["ngspice", "-n", "-b", deck.resolve()], cwd=tmp,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        trace = Path(tmp, "trace.dat")
        if result.returncode or not trace.exists() or "Error:" in result.stdout:
            raise ValueError(result.stdout)
        return np.loadtxt(trace, ndmin=2).T


def evaluate(a):
    if a.mode != "rf" and (a.parameter or a.z0 is not None):
        raise ValueError("--parameter and --z0 require rf mode")
    if a.mode == "rf":
        parameter = a.parameter or "S11"
        row, col = int(parameter[1])-1, int(parameter[2])-1
        z0 = 50 if a.z0 is None else a.z0
        import skrf
        n = skrf.Network(str(a.file))
        if max(row, col) >= n.nports:
            raise ValueError(f"{parameter} needs more than {n.nports} port(s)")
        if z0 <= 0 or not np.allclose(n.z0, z0):
            raise ValueError("Check Touchstone reference impedance or specify --z0")
        x = n.f
        with np.errstate(divide="ignore"):
            y = 20*np.log10(abs(n.s[:, row, col]))
        y = np.maximum(y, -300)  # display floor for exact matches
    elif a.mode == "emi":
        x, level, limit = np.loadtxt(a.file, delimiter=",", skiprows=1, ndmin=2).T
        y = level - limit
    else:
        x, y = simulate(a.file)
        if a.target is not None:
            y = abs(y - a.target)
    if not len(x) or not np.isfinite([x, y]).all() or np.any(np.diff(x) <= 0):
        raise ValueError("Expected finite samples on a strictly increasing axis")
    lo = x[0] if a.lo is None else a.lo
    hi = x[-1] if a.hi is None else a.hi
    mask = (x >= lo) & (x <= hi)
    if lo < x[0] or hi > x[-1] or not mask.any():
        raise ValueError(f"Check requested interval against {x[0]} .. {x[-1]}")
    x, y = x[mask], y[mask]
    limit = a.limit if a.limit is not None else (0 if a.mode == "emi" else None)
    if limit is not None and a.lower is not None and a.lower > limit:
        raise ValueError("Lower limit exceeds upper limit")
    margins = []
    if a.lower is not None:
        margins.append(y - a.lower)
    if limit is not None:
        margins.append(limit - y)
    status = "unrated"
    worst = margin = violations = None
    if margins:
        slack = np.minimum.reduce(margins)
        index = slack.argmin()
        margin, worst = float(slack[index]), float(x[index])
        violations = int(np.count_nonzero(slack < 0))
        status = "within"
        if violations:
            status = "under" if a.lower is not None and y[index] < a.lower else "over"
    report = dict(file=a.file.name, mode=a.mode, samples=len(x), first=float(x[0]),
                  last=float(x[-1]), max_gap=float(np.diff(x).max()) if len(x)>1 else None,
                  minimum=float(min(y)), maximum=float(max(y)), peak_at=float(x[y.argmax()]),
                  minimum_at=float(x[y.argmin()]), worst_at=worst, margin=margin,
                  violations=violations, lower_limit=a.lower, upper_limit=limit,
                  target=a.target, sampled_status=status)
    if a.mode == "rf":
        report.update(parameter=parameter, z0_ohm=z0, unit="dB", axis="Hz")
    if a.mode == "emi":
        report.update(unit="dB", axis="Hz")
    return report


def finite(value):
    number = float(value)
    if not np.isfinite(number):
        raise argparse.ArgumentTypeError("Expected a finite number")
    return number


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["spice", "rf", "emi"])
    parser.add_argument("file", type=Path)
    for key in ("lo", "hi", "limit", "lower", "target"):
        parser.add_argument("--"+key, type=finite)
    parser.add_argument("--z0", type=finite)
    parser.add_argument("--parameter", type=str.upper, choices=["S11","S21","S12","S22"],
                        help="RF port pair, output first (default S11)")
    args = parser.parse_args()
    if args.target is not None and args.mode != "spice":
        parser.error("--target is for SPICE absolute deviation")
    try:
        report = evaluate(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    raise SystemExit(int(report["sampled_status"] in ("over", "under")))
