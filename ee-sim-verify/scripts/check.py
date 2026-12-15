# /// script
# requires-python = ">=3.10"
# dependencies = ["scikit-rf", "numpy"]
# ///
"""Report extrema and optional lower and upper limits on sampled engineering traces."""
import argparse
import json
import re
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


def rf_trace(a):
    import skrf

    name = a.parameter or "S11"
    mixed = len(name) == 5
    if mixed != bool(a.ports):
        raise ValueError("Specify --ports near+ near- far+ far- exactly for mixed-mode parameters")
    n = skrf.Network(str(a.file))
    z0 = 50 if a.z0 is None else a.z0
    if np.any(n.port_modes != "S"):
        raise ValueError("Use the original single-ended Touchstone measurements")
    if z0 <= 0 or not np.allclose(n.z0, z0):
        raise ValueError("Check Touchstone reference impedance or specify --z0")
    row, col = (int(k)-1 for k in name[-2:])
    metadata = dict(parameter=name, z0_ohm=z0, unit="dB", axis="Hz")
    if mixed:
        if n.nports != 4 or sorted(a.ports) != [1, 2, 3, 4]:
            raise ValueError("Expected a single-ended four-port file and a permutation of 1 2 3 4")
        n.renumber([port-1 for port in a.ports], [0, 1, 2, 3])
        n.se2gmm(p=2)
        # scikit-rf orders both axes as differential 1, 2 then common 1, 2.
        row += 2 if name[1] == "C" else 0
        col += 2 if name[2] == "C" else 0
        metadata.update(near_pair=a.ports[:2], far_pair=a.ports[2:],
                        differential_ohm=2*z0, common_ohm=z0/2)
    if max(row, col) >= n.nports:
        raise ValueError(f"{name} needs more than {n.nports} port(s)")
    return n.f, n.s[:, row, col], metadata


def delay_intervals(x, wave):
    """Principal phase slope. The caller must establish adequate frequency resolution."""
    rows = []
    for i, width in enumerate(np.diff(x)):
        left, right = wave[i:i+2]
        delay = None
        if min(abs(left), abs(right)) > 1e-15:
            delta = float(np.angle(right * left.conjugate()))
            if abs(delta) < np.pi - 1e-12:
                delay = -delta / (2*np.pi*float(width))
        rows.append(dict(mid_hz=float(x[i]+width/2), aperture_hz=float(width),
                         group_delay_s=delay))
    return rows


def evaluate(a):
    if a.mode != "rf" and (a.parameter or a.z0 is not None or a.ports or a.complex_trace):
        raise ValueError("RF options require rf mode")
    if a.mode == "rf":
        x, wave, metadata = rf_trace(a)
        y = 20*np.log10(np.maximum(abs(wave), 1e-15))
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
    if a.mode in ("rf", "emi"):
        report["frequency_hz"] = x.tolist()
    if a.mode == "rf":
        report.update(metadata)
        if a.complex_trace:
            report["intervals"] = delay_intervals(x, wave[mask])
            report["trace"] = [dict(hz=float(f), real=float(v.real), imag=float(v.imag),
                                    db=float(db), phase_deg=float(np.angle(v, deg=True))
                                    if abs(v) > 1e-15 else None)
                               for f, v, db in zip(x, wave[mask], y)]
    if a.mode == "emi":
        report.update(unit="dB", axis="Hz")
    return report


def finite(value):
    number = float(value)
    if not np.isfinite(number):
        raise argparse.ArgumentTypeError("Expected a finite number")
    return number


def parameter(value):
    name = value.upper()
    if not re.fullmatch(r"S(?:[DC]{2}[12]{2}|[1-9]{2})", name):
        raise argparse.ArgumentTypeError("Expected Sij or Sxyij, e.g. S21 or SCD21")
    return name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["spice", "rf", "emi"])
    parser.add_argument("file", type=Path)
    for key in ("lo", "hi", "limit", "lower", "target"):
        parser.add_argument("--"+key, type=finite)
    parser.add_argument("--z0", type=finite)
    parser.add_argument("--parameter", type=parameter,
                        help="RF port pair, output first (default S11)")
    parser.add_argument("--ports", nargs=4, type=int, metavar=("NEAR_P", "NEAR_N", "FAR_P", "FAR_N"),
                        help="1-based single-ended ports for differential pairs")
    parser.add_argument("--complex-trace", action="store_true", help="Include selected RF samples")
    args = parser.parse_args()
    if args.target is not None and args.mode != "spice":
        parser.error("--target is for SPICE absolute deviation")
    try:
        report = evaluate(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    raise SystemExit(int(report["sampled_status"] in ("over", "under")))
