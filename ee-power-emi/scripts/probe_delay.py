"""Measure relative delay on a resistive probe fixture, independent of DUT waveforms."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from decimal import Decimal
import json
from pathlib import Path
from statistics import median

NS = Decimal("1e9")


def num(x):
    v = Decimal(str(x))
    if not v.is_finite():
        raise ValueError("Expected finite numbers")
    return v


def crossings(values, times, bounds):
    a, b, c, d = bounds
    first = values[bisect_left(times, a):bisect_right(times, b)]
    last = values[bisect_left(times, c):bisect_right(times, d)]
    if min(len(first), len(last)) < 2:
        return dict(reason="short_plateau")
    start, stop = median(first), median(last)
    if start == stop:
        return dict(reason="flat")
    direction = 1 if stop > start else -1
    points = []
    for pct in (20, 50, 80):
        level = start+(stop-start)*pct/100
        hits = set()
        for j in range(bisect_right(times, b)-1, bisect_left(times, c)):
            x, y = values[j], values[j+1]
            if x == y:
                if x == level:
                    return dict(reason="threshold_plateau", percent=pct)
                continue
            if min(x, y) <= level <= max(x, y):
                t = times[j]+(times[j+1]-times[j])*(level-x)/(y-x)
                if b <= t <= c:
                    hits.add((t, y > x))
        if len(hits) != 1 or next(iter(hits))[1] != (direction > 0):
            return dict(reason="ambiguous_crossing", percent=pct, count=len(hits))
        points.append(next(iter(hits))[0])
    return dict(direction="rise" if direction > 0 else "fall", times=points)


def calibrate(path, *, dut=None):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)
    gap, limit, fixture = (num(cfg["max_gap_ns"]), num(cfg["max_residual_ns"]),
                           num(cfg.get("fixture_lag_ns", 0)))
    if gap <= 0 or limit < 0 or not cfg["edges"]:
        raise ValueError("Check maximum gap, residual limit and edge windows")
    names = ["time_s", cfg.get("v_col", "vds_v"), cfg.get("i_col", "id_a")]
    source = path.parent/cfg["file"]
    if dut is not None and source.samefile(dut):
        raise ValueError("Use an independent probe fixture recording")
    with source.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if len(set(names)) != 3 or any((reader.fieldnames or []).count(k) != 1 for k in names):
            raise ValueError(f"Expected distinct columns {names}")
        samples = [tuple(num(row[k]) for k in names) for row in reader]
    if not samples:
        raise ValueError("No fixture samples")
    times, volts, amps = zip(*samples)
    if any(x >= y for x, y in zip(times, times[1:])):
        raise ValueError("Expected increasing time_s")
    edges, offsets, directions = [], [], set()
    for window in cfg["edges"]:
        a, b, c, d = bounds = list(map(num, window))
        if not a < b < c < d:
            raise ValueError("Expected four ordered edge window times")
        row = dict(window_s=list(map(float, bounds)))
        edges.append(row)
        if a < times[0] or d > times[-1]:
            row["reason"] = "outside_trace"
            continue
        if any((times[j+1]-times[j])*NS > gap
               for j in range(bisect_right(times, a)-1, bisect_left(times, d))):
            row["reason"] = "sampling_gap"
            continue
        v, i = (crossings(values, times, bounds) for values in (volts, amps))
        if "reason" in v or "reason" in i:
            row.update(reason="unresolved_edge", voltage=v.get("reason"), current=i.get("reason"))
            continue
        delta = [(ti-tv)*NS-fixture for tv, ti in zip(v["times"], i["times"])]
        offsets.append(delta)
        directions.add(v["direction"])
        row.update(voltage=v["direction"], current=i["direction"], lag_ns=list(map(float, delta)))
    signs = {r["voltage"] == r["current"] for r in edges if "lag_ns" in r}
    incomplete = len(directions) != 2 or len(signs) != 1 or len(offsets) != len(edges)
    center = median([v[1] for v in offsets]) if offsets else None
    shifts = sorted(set(x-center for edge in offsets for x in edge))
    peak = max(map(abs, shifts), default=None)
    # Missing edges can move the median. A span wider than twice the limit
    # cannot be covered even if the center is shifted.
    over = bool(shifts) and (shifts[-1]-shifts[0] > 2*limit if incomplete else peak > limit)
    usable = not incomplete and not over
    return dict(edges=edges, fractions=[.2, .5, .8], fixture_lag_ns=float(fixture),
                observed_center_ns=float(center) if center is not None else None,
                current_lag_ns=float(center) if usable else None,
                residual_ns=list(map(float, shifts)), max_residual_ns=float(limit),
                max_abs_residual_ns=float(peak) if peak is not None else None,
                incomplete=incomplete, sampled_status="over" if over else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    try:
        result = calibrate(p.parse_args().config)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, ArithmeticError, TypeError, KeyError, OSError, csv.Error, AttributeError) as exc:
        p.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
