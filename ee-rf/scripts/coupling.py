# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Check bidirectional single-ended NEXT and FEXT against a sampled dB mask."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

from single_ended import load_network


def read_mask(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        values = np.array([[float(row[k]) for k in ("hz", "next_db", "fext_db")] for row in rows])
    if len(values) < 2 or not np.isfinite(values).all() or values[0,0] < 0 or np.any(np.diff(values[:,0]) <= 0):
        raise ValueError("Expected at least two finite mask rows with increasing nonnegative frequencies")
    return values.T


def db(value):
    return float(value) if np.isfinite(value) else None  # exact isolation


def analyze(args):
    a,b,c,d = args.ports
    if sorted(args.ports) != [1,2,3,4]:
        raise ValueError("Ports must be a permutation of 1 2 3 4")
    if args.max_gap_hz is not None and not 0 < args.max_gap_hz < math.inf:
        raise ValueError("Expected positive finite frequency spacing")
    net = load_network(args.file)
    if net.nports != 4:
        raise ValueError("Expected four single-ended ports")
    grid, near, far = read_mask(args.mask)
    # Decimal Touchstone units can differ from CSV coordinates by a few ulps.
    # Match each mask vertex to its closest sample before selecting the band.
    right = np.searchsorted(net.f, grid)
    left = net.f[np.maximum(right-1, 0)]
    right = net.f[np.minimum(right, len(net.f)-1)]
    nearest = np.where(abs(grid-left) <= abs(grid-right), left, right)
    matched = abs(nearest-grid) <= 4*np.spacing(grid)
    missing = grid[~matched].tolist()
    grid = np.where(matched, nearest, grid)
    if np.any(np.diff(grid) <= 0):
        raise ValueError("Mask frequencies indistinguishable at sweep precision")
    use = (net.f >= grid[0]) & (net.f <= grid[-1])
    hz, s = net.f[use], net.s[use]
    if not len(hz):
        raise ValueError("No sweep samples in mask band")
    gap = float(np.diff(np.r_[grid[0], hz, grid[-1]]).max())
    # Subtraction error scales with absolute frequency, not the small step.
    tolerance = 8*math.ulp(float(grid[-1]))
    incomplete = bool(missing or (args.max_gap_hz is not None and gap > args.max_gap_hz+tolerance))
    failed = np.zeros(len(hz), dtype=bool)
    paths = {}
    for name, src, dst, limits in (("forward_next", a,c,near), ("forward_fext", a,d,far),
                                   ("reverse_next", b,d,near), ("reverse_fext", b,c,far)):
        wave = s[:,dst-1,src-1]
        bound = np.interp(hz, grid, limits)
        with np.errstate(divide="ignore"):
            level = 20*np.log10(np.abs(wave))
        margin = bound-level
        margin[np.abs(margin) < 1e-12] = 0
        over = margin < 0
        failed |= over
        k = int(np.argmin(margin))
        peak = int(np.argmax(level))
        entry = dict(parameter=f"S{dst}{src}", peak_db=db(level[peak]), peak_hz=float(hz[peak]),
                     worst_hz=float(hz[k]), worst_db=db(level[k]), limit_db=float(bound[k]),
                     margin_db=db(margin[k]), failed_hz=hz[over].tolist())
        if args.trace:
            entry["points"] = [dict(hz=float(f), level_db=db(v), limit_db=float(u), margin_db=db(m))
                               for f,v,u,m in zip(hz,level,bound,margin)]
        paths[name] = entry
    return dict(file=args.file.name, mask=args.mask.name, ports=args.ports, z0_ohm=net.z0[0].real.tolist(),
                frequency_hz=hz.tolist(), samples=len(hz), first_hz=float(hz[0]), last_hz=float(hz[-1]), max_gap_hz=gap,
                gap_limit_hz=args.max_gap_hz, missing_mask_hz=missing, paths=paths,
                violations=int(failed.sum()), failed_hz=hz[failed].tolist(), incomplete=incomplete,
                sampled_status="over" if failed.any() else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("mask", type=Path, help="CSV with hz,next_db,fext_db columns")
    p.add_argument("--ports", type=int, nargs=4, required=True, metavar=("A_NEAR","A_FAR","B_NEAR","B_FAR"))
    p.add_argument("--max-gap-hz", type=float)
    p.add_argument("--trace", action="store_true")
    args = p.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0))
