"""Bracket ADC transition voltages from settled, repeated up/down staircase readings."""
import argparse
from bisect import bisect_left
import csv
from decimal import Decimal, InvalidOperation
from itertools import accumulate
import json
import math
from pathlib import Path


def voltage(value):
    v = Decimal(value)
    if not v.is_finite() or not math.isfinite(float(v)):
        raise ValueError("Expected finite voltage")
    return v


def levels(path, low, high, minimum):
    sweeps = {"up": [], "down": []}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["direction", "input_v", "code"]:
            raise ValueError("Expected direction,input_v,code")
        for row in rows:
            direction = row["direction"]
            v, code = voltage(row["input_v"]), int(row["code"])
            if direction not in sweeps or not low <= code <= high or None in row:
                raise ValueError(f"Check direction, code and row width at line {rows.line_num}")
            steps = sweeps[direction]
            if not steps or v != steps[-1][0]:
                if steps and (v > steps[-1][0]) != (direction == "up"):
                    raise ValueError(f"Out-of-order input at line {rows.line_num}")
                steps.append((v, []))
            steps[-1][1].append(code)
    if not any(sweeps.values()):
        raise ValueError("No ADC records")
    result = {}
    for direction, steps in sweeps.items():
        usable, sparse, observed = [], [], set()
        for v, codes in steps:
            codes.sort()
            size = len(codes)
            if size < minimum:
                sparse.append(dict(input_v=float(v), samples=size))
            else:
                observed.update(codes)
                usable.append((v, codes[(size-1)//2], codes[size//2]))
        if direction == "down":
            usable.reverse()
        # First strict majority >= k and last strict majority < k, even on reversals.
        upper = list(accumulate((s[1] for s in usable), max))
        lower = list(accumulate((s[2] for s in reversed(usable)), min))[::-1]
        result[direction] = usable, upper, lower, sparse, observed
    return result


def bracket(sweep, code, max_step):
    steps, upper, lower, _, _ = sweep
    i, j = bisect_left(lower, code)-1, bisect_left(upper, code)
    if i < 0 or j == len(steps):
        return dict(reason="not_bracketed"), None
    a, b = steps[i][0], steps[j][0]
    reason = "reversal" if i >= j else "coarse" if b-a > max_step else None
    return dict(below_v=float(a), above_v=float(b), reason=reason), None if reason else (a, b)


def analyze(args):
    if not 2 <= args.bits <= 32 or args.min_samples < 1 or args.max_step_v <= 0:
        raise ValueError("Check ADC bits, minimum repeats and maximum voltage step")
    if args.input_error_v < 0 or args.max_hysteresis_v < 0:
        raise ValueError("Expected nonnegative voltage error and hysteresis limit")
    low = -(1 << (args.bits-1)) if args.signed else 0
    high = low+(1 << args.bits)-1
    first, last = args.transitions or (low+1, high)
    if not low < first <= last <= high or last-first >= 65536:
        raise ValueError("Select at most 65536 internal transition codes with --transitions FIRST LAST")
    sweeps = levels(args.file, low, high, args.min_samples)
    results, failed, unknown = {}, [], []
    worst = None
    for code in range(first, last+1):
        up, a = bracket(sweeps["up"], code, args.max_step_v)
        down, b = bracket(sweeps["down"], code, args.max_step_v)
        row = dict(up=up, down=down, status="unconfirmed", signed_range_v=None,
                   min_abs_v=None, max_abs_v=None)
        results[code] = row
        if a and b:
            lo = a[0]-b[1]-2*args.input_error_v
            hi = a[1]-b[0]+2*args.input_error_v
            minimum = max(Decimal(0), lo, -hi)
            maximum = max(abs(lo), abs(hi))
            if minimum > args.max_hysteresis_v:
                row["status"] = "over"
                failed.append(code)
            elif maximum <= args.max_hysteresis_v:
                row["status"] = "within"
            row.update(signed_range_v=[float(lo), float(hi)],
                       min_abs_v=float(minimum), max_abs_v=float(maximum))
            if worst is None or maximum > worst[0]:
                worst = maximum, code
        if row["status"] == "unconfirmed":
            unknown.append(code)
    # Only report skipped codes between the observed extrema of each direction.
    candidates = {}
    for direction, sweep in sweeps.items():
        seen = sweep[4]
        candidates[direction] = ([k for k in range(max(first-1, min(seen)+1), min(last+1, max(seen)))
                                  if k not in seen] if seen else [])
    return dict(unseen_internal_codes=candidates, criteria=dict(bits=args.bits, signed=args.signed, transitions=[first,last],
                              min_samples=args.min_samples, max_step_v=float(args.max_step_v),
                              input_error_v=float(args.input_error_v), max_hysteresis_v=float(args.max_hysteresis_v)),
                sparse_steps={d:s[3] for d,s in sweeps.items()}, transitions=results,
                worst_code=worst[1] if worst else None, max_abs_v=float(worst[0]) if worst else None,
                failed=failed, unconfirmed=unknown, incomplete=bool(unknown),
                sampled_status="over" if failed else "unconfirmed" if unknown else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--bits", type=int, required=True)
    p.add_argument("--signed", action="store_true")
    p.add_argument("--transitions", type=int, nargs=2, metavar=("FIRST", "LAST"))
    p.add_argument("--min-samples", type=int, required=True)
    for option in ("max-step-v", "max-hysteresis-v", "input-error-v"):
        p.add_argument("--"+option, required=True)
    a = p.parse_args()
    try:
        for field in ("max_step_v", "max_hysteresis_v", "input_error_v"):
            setattr(a, field, voltage(getattr(a, field)))
        result = analyze(a)
        print(json.dumps(result, allow_nan=False, indent=2))
        return {"within":0, "over":1, "unconfirmed":3}[result["sampled_status"]]
    except (OSError, ValueError, TypeError, InvalidOperation, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
