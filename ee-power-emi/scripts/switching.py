"""Integrate deskewed Vds and Id over paired switching windows, in ns and nJ."""
import argparse
from bisect import bisect_left, bisect_right
import csv
import json
from itertools import product
import math
from statistics import median
from pathlib import Path


def finite(x):
    if isinstance(x, bool) or not math.isfinite(float(x)):
        raise ValueError(f"Expected a finite number: {x}")
    return float(x)


def capture(root, case):
    names = ["time_s", case.get("v_col", "vds_v"), case.get("i_col", "id_a")]
    with (root/case["file"]).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if len(set(names)) != 3 or any((reader.fieldnames or []).count(n) != 1 for n in names):
            raise ValueError(f"Expected three distinct columns: {names}")
        data = [tuple(finite(r[k]) for k in names) for r in reader]
    if len(data) < 2:
        raise ValueError("Need at least two samples")
    times, volts, amps = zip(*data)
    times = [t*1e9 for t in times]
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("Timestamps must increase")
    return times, volts, amps


def channel(times, samples, lo, hi):
    # Include the actual bracketing intervals when checking the sampling gaps.
    def snap(t):
        index = bisect_left(times, t)
        for j in (index-1, index):
            if 0 <= j < len(times) and abs(t-times[j]) <= 4*math.ulp(t):
                return times[j]
        return t

    lo, hi = snap(lo), snap(hi)
    if lo >= hi or lo < times[0] or hi > times[-1]:
        return None
    start = bisect_right(times, lo)-1
    stop = bisect_left(times, hi)
    gap = max(times[j+1]-times[j] for j in range(start, stop))

    def at(t):
        j = max(0, min(bisect_right(times, t)-1, len(times)-2))
        u = (t-times[j])/(times[j+1]-times[j])
        return samples[j]*(1-u)+samples[j+1]*u

    return gap, at, times[start+1:stop]


def window(data, bounds, lag, max_gap):
    times, volts, amps = data
    lo, hi = bounds
    # A positive current-channel lag means I_recorded(t+lag) represents I_true(t).
    v = channel(times, volts, lo, hi)
    i = channel(times, amps, lo+lag, hi+lag)
    if not v or not i:
        return dict(reason="outside_trace")
    gap = max(v[0], i[0])
    if gap > max_gap*(1+1e-10):
        return dict(reason="sampling_gap", max_gap_ns=gap)
    knots = sorted({lo, hi, *v[2], *(t-lag for t in i[2] if lo < t-lag < hi)})
    energy = []
    peak = (-math.inf, None)
    for a, b in zip(knots, knots[1:]):
        v0, v1 = v[1](a), v[1](b)
        i0, i1 = i[1](a+lag), i[1](b+lag)
        dv, di = v1-v0, i1-i0
        # Each channel is linear on this interval, their product is quadratic.
        c0, c1, c2 = v0*i0, v0*di+i0*dv, dv*di
        cuts = [0, 1]
        for val, slope in ((v0, dv), (i0, di)):
            if slope and 0 < -val/slope < 1:
                cuts.append(-val/slope)
        cuts.sort()
        for x, y in zip(cuts, cuts[1:]):
            energy.append((b-a)*(y-x)*(c0+c1*(x+y)/2+c2*(x*x+x*y+y*y)/3))
        for u in (0, 1, -c1/(2*c2) if c2 else 0):
            power = c0+u*(c1+u*c2)
            if 0 <= u <= 1 and power > peak[0]:
                peak = power, a+u*(b-a)
    return dict(net_nj=math.fsum(energy), positive_nj=math.fsum(e for e in energy if e > 0),
                returned_nj=math.fsum(-e for e in energy if e < 0), peak_w=peak[0],
                peak_at_s=peak[1]*1e-9, max_gap_ns=gap)


def zero_offsets(root, case, spec):
    source = root/spec["file"]
    if source.samefile(root/case["file"]):
        raise ValueError("Use an independent zero recording")
    minimum = spec["min_samples"]
    if type(minimum) is not int or minimum < 1:
        raise ValueError("Expected positive min_samples per stage")
    stages = {"before": [], "after": []}
    names = ("vds_v", "id_a")
    extra = [finite(spec.get("extra_v", 0)), finite(spec.get("extra_a", 0))]
    if min(extra) < 0:
        raise ValueError("Expected nonnegative offset allowances")
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if any((reader.fieldnames or []).count(k) != 1 for k in ("stage", *names)):
            raise ValueError("Expected stage,vds_v,id_a")
        for row in reader:
            stages[row["stage"]].append([finite(row[k]) for k in names])
    counts = {key: len(rows) for key, rows in stages.items()}
    result = dict(counts=counts, incomplete=min(counts.values()) < minimum)
    if result["incomplete"]:
        return result, []
    bounds, centers = [], []
    for j, name in enumerate(names):
        before, after = ([row[j] for row in rows] for rows in stages.values())
        a, b = median(before), median(after)
        center = (a+b)/2
        low = min(min(before), min(after))-extra[j]
        high = max(max(before), max(after))+extra[j]
        result[name] = dict(before=a, after=b, drift=b-a, center=center, bounds=[low, high])
        bounds.append((low, high))
        centers.append(center)
    # For fixed lag the signed energy is bilinear in the two offsets.
    return result, list(dict.fromkeys([tuple(centers), *product(*bounds)]))


def analyze(root, plan, case):
    cfg = {**plan, **case}
    data = capture(root, case)
    khz, limit, gap = (finite(cfg[k]) for k in ("switch_khz", "max_switching_mw", "max_gap_ns"))
    if min(khz, limit, gap) <= 0:
        raise ValueError("Expected positive frequency, power budget and sampling gap")
    on, off = [[finite(x)*1e9 for x in cfg[k]] for k in ("turn_on_s", "turn_off_s")]
    if any(len(w) != 2 or w[0] >= w[1] for w in (on, off)) or max(on[0], off[0]) < min(on[1], off[1]):
        raise ValueError("Use two ordered, non-overlapping windows")
    if max(on[1], off[1])-min(on[0], off[0]) > 1e6/khz*(1+1e-12):
        raise ValueError("Select one pair of edges inside one switching period")
    calibration = None
    shifts = list(map(finite, cfg.get("residual_ns", [])))
    if "calibration" in cfg:
        from probe_delay import calibrate
        if "current_lag_ns" in cfg:
            raise ValueError("Choose calibration or current_lag_ns")
        calibration = calibrate(root/cfg["calibration"], dut=root/case["file"])
        lag = calibration["current_lag_ns"]
        if lag is None:
            return dict(nominal=None, worst=None, sweeps=[], limit_mw=limit, switch_khz=khz,
                        calibration=calibration, incomplete=True, status="unconfirmed")
        shifts.extend(calibration["residual_ns"])
    else:
        lag = finite(cfg.get("current_lag_ns", 0))
    zero, offsets = None, [(0., 0.)]
    if "zero" in cfg:
        zero, offsets = zero_offsets(root, case, cfg["zero"])
    rows = []
    for v0, i0 in offsets:
        corrected = data if not (v0 or i0) else (
            data[0], [v-v0 for v in data[1]], [i-i0 for i in data[2]])
        for shift in dict.fromkeys([0., *shifts]):
            correction = lag+shift
            a, b = (window(corrected, w, correction, gap) for w in (on, off))
            row = dict(residual_ns=shift, applied_ns=correction, turn_on=a, turn_off=b)
            if zero is not None:
                row.update(zero_v=v0, zero_a=i0)
            rows.append(row)
            if "reason" in a or "reason" in b:
                row.update(status="unconfirmed", switching_mw=None)
                continue
            mw = (a["net_nj"]+b["net_nj"])*khz/1000
            status = "unconfirmed" if mw < 0 else "over" if mw > limit else "within"
            row.update(status=status, switching_mw=mw, margin_mw=limit-mw)
    worst = max((r for r in rows if r["switching_mw"] is not None),
                key=lambda r: r["switching_mw"], default=None)
    incomplete = not rows or any(r["status"] == "unconfirmed" for r in rows)
    failed = any(r["status"] == "over" for r in rows)
    report = dict(nominal=rows[0] if rows else None, worst=worst, sweeps=rows, limit_mw=limit, switch_khz=khz,
                incomplete=incomplete, status="over" if failed else "unconfirmed" if incomplete else "within")
    if zero is not None:
        report["zero"] = zero
        report["lowest"] = min((r for r in rows if r["switching_mw"] is not None),
                               key=lambda r: r["switching_mw"], default=None)
    if calibration is not None:
        report["calibration"] = calibration
    return report


def run(path):
    plan = json.loads(path.read_text(encoding="utf-8-sig"))
    cases = {name: analyze(path.parent, plan, spec) for name, spec in plan["cases"].items()}
    if not cases:
        raise ValueError("Supply at least one capture")
    incomplete = any(c["incomplete"] for c in cases.values())
    failed = [name for name, c in cases.items() if c["status"] == "over"]
    return dict(cases=cases, failed=failed, incomplete=incomplete,
                sampled_status="over" if failed else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    try:
        result = run(parser.parse_args().config)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, KeyError, ValueError, TypeError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
