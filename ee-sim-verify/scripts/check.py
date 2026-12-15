# /// script
# requires-python = ">=3.10"
# dependencies = ["scikit-rf", "numpy"]
# ///
"""Report extrema and optional upper limits on sampled engineering traces."""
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
    if a.mode == "rf":
        import skrf
        n = skrf.Network(str(a.file))
        if not np.allclose(n.z0, a.z0):
            raise ValueError("Check Touchstone reference impedance or specify --z0")
        x = n.f
        with np.errstate(divide="ignore"):
            y = 20*np.log10(abs(n.s[:, 0, 0]))
        y = np.maximum(y, -300)  # display floor for exact matches
    elif a.mode == "emi":
        x, level, limit = np.loadtxt(a.file, delimiter=",", skiprows=1, ndmin=2).T
        y = level - limit
    else:
        x, y = simulate(a.file)
        if a.target is not None:
            y = abs(y - a.target)
    if not np.isfinite([x, y]).all() or np.any(np.diff(x) <= 0):
        raise ValueError("Expected finite samples on a strictly increasing axis")
    lo = x[0] if a.lo is None else a.lo
    hi = x[-1] if a.hi is None else a.hi
    mask = (x >= lo) & (x <= hi)
    if lo < x[0] or hi > x[-1] or not mask.any():
        raise ValueError(f"Check requested interval against {x[0]} .. {x[-1]}")
    x, y = x[mask], y[mask]
    limit = a.limit if a.limit is not None else (0 if a.mode == "emi" else None)
    status = "unrated" if limit is None else ("over" if max(y) > limit else "within")
    return dict(file=a.file.name, mode=a.mode, samples=len(x), first=float(x[0]),
                last=float(x[-1]), max_gap=float(np.diff(x).max()) if len(x)>1 else None,
                minimum=float(min(y)), maximum=float(max(y)), peak_at=float(x[y.argmax()]),
                target=a.target, upper_limit=limit, sampled_status=status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["spice", "rf", "emi"])
    parser.add_argument("file", type=Path)
    for key in ("lo", "hi", "limit", "target"):
        parser.add_argument("--"+key, type=float)
    parser.add_argument("--z0", type=float, default=50)
    args = parser.parse_args()
    if args.target is not None and args.mode != "spice":
        parser.error("--target is for SPICE absolute deviation")
    try:
        report = evaluate(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))
    raise SystemExit(int(report["sampled_status"] == "over"))
