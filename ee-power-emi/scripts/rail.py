"""Analyze sampled supply voltage in a scope CSV. Units: seconds, volts, mV."""
import argparse
import csv
import json
import math
import statistics
from decimal import Decimal, InvalidOperation
from pathlib import Path


def finite(value):
    try:
        x = Decimal(value)
        if x.is_finite() and math.isfinite(float(x)):
            return x
    except (InvalidOperation, TypeError):
        pass
    raise ValueError(f"Expected finite number, got {value!r}")


def window(a):
    start, end = a.start_s, a.end_s
    first = last = None
    data = []
    with a.file.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        if not {a.time_col, a.voltage_col}.issubset(rows.fieldnames or ()):
            raise ValueError("Check --time-col and --voltage-col against the CSV header")
        for row in rows:
            t, v = finite(row[a.time_col]), finite(row[a.voltage_col])
            if last is not None and t <= last:
                raise ValueError(f"Line {rows.line_num}: timestamps must increase")
            if first is None:
                first = t
            last = t
            if (start is None or t >= start) and (end is None or t <= end):
                data.append((t, v))
    if len(data) < 2 or (start is not None and start < first) or (end is not None and end > last):
        raise ValueError("Choose an interval inside the trace with at least two samples")
    return data


def analyze(a):
    data = window(a)
    times, volts = zip(*data)
    low, high = min(volts), max(volts)
    mean = statistics.mean(volts)
    out = dict(samples=len(data), first_s=times[0], last_s=times[-1],
               max_gap_s=max(y-x for x, y in zip(times, times[1:])),
               min_v=low, min_at_s=times[volts.index(low)],
               max_v=high, max_at_s=times[volts.index(high)], mean_v=mean,
               pkpk_mv=(high-low)*1000, ac_rms_mv=statistics.pstdev(volts)*1000,
               target_v=a.target_v, undershoot_mv=max(0, (a.target_v-low)*1000),
               overshoot_mv=max(0, (high-a.target_v)*1000))
    checks = {}
    if a.max_pkpk_mv is not None:
        checks["pkpk_mv"] = dict(limit=a.max_pkpk_mv, margin=a.max_pkpk_mv-out["pkpk_mv"])
    if a.band_mv is not None:
        origin = times[0] if a.start_s is None else a.start_s
        index = 0
        for i, v in enumerate(volts):
            if abs(v-a.target_v)*1000 > a.band_mv:
                index = i+1
        entered = times[index] if index < len(times) else None
        held = times[-1]-entered if entered is not None else None
        confirmed = held is not None and held >= a.hold_s
        elapsed = entered-origin if confirmed else None
        out.update(origin_s=origin, band_mv=a.band_mv, hold_s=a.hold_s,
                   observed_hold_s=held, settling_s=elapsed)
        if a.max_settle_s is not None:
            margin = None if elapsed is None else a.max_settle_s-elapsed
            late = index > 0 and times[index-1]-origin >= a.max_settle_s
            checks["settling_s"] = dict(limit=a.max_settle_s, margin=margin,
                                        outside_at_or_after_deadline=late)
    status = "within" if checks else "unrated"
    if any(c["margin"] is None for c in checks.values()):
        status = "unconfirmed"
    if any(c.get("outside_at_or_after_deadline") or
           (c["margin"] is not None and c["margin"] < 0) for c in checks.values()):
        status = "over"
    out.update(checks=checks, sampled_status=status)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--time-col", default="time_s")
    p.add_argument("--voltage-col", default="voltage_v")
    p.add_argument("--target-v", type=finite, required=True)
    for key in ("start-s", "end-s", "band-mv", "hold-s", "max-settle-s", "max-pkpk-mv"):
        p.add_argument("--"+key, type=finite)
    a = p.parse_args()
    if (a.band_mv is None) != (a.hold_s is None) or (a.max_settle_s is not None and a.band_mv is None):
        p.error("Settling analysis requires both --band-mv and --hold-s")
    if a.hold_s is not None and a.hold_s <= 0:
        p.error("Hold time must be positive")
    if any(x is not None and x < 0 for x in (a.band_mv, a.max_settle_s, a.max_pkpk_mv)):
        p.error("Band and limits must be nonnegative")
    try:
        report = analyze(a)
        print(json.dumps(report, indent=2, default=float, allow_nan=False))
    except (OSError, ValueError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
