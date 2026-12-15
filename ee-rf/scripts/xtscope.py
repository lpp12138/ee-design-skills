# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Measure paired TX/RX delay changes and optionally compare with a terminated S4P."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
from statistics import median, mean, stdev


def number(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError("Expected a finite number")
    return float(value)


def waveform(path, cap):
    t, tx, rx = [], [], []
    with (path.parent/cap["file"]).open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            stamp = Decimal(row["time_s"])
            if not t:
                origin = stamp
            ps = number((stamp-origin)*10**12)
            if t and ps <= t[-1]:
                raise ValueError("Expected increasing time_s")
            t.append(ps)
            tx.append(number(row[cap.get("tx", "tx_v")]))
            rx.append(number(row[cap.get("rx", "rx_v")]))
    if len(t) < 2:
        raise ValueError("Need at least two samples")
    return t, tx, rx


def crossing(t, v, threshold, center, radius, gap, edge):
    lo, hi = center-radius, center+radius
    if lo < t[0] or hi > t[-1]:
        raise ValueError("truncated window")
    hits = []
    for i in range(max(0, bisect_left(t, lo)-1), min(len(t)-1, bisect_right(t, hi))):
        dt = t[i+1]-t[i]
        a, b = v[i:i+2]
        if dt > gap+1e-9 and t[i] < hi and t[i+1] > lo:
            raise ValueError("sampling gap")
        if a == b == threshold:
            raise ValueError("threshold plateau")
        if (a < threshold) != (b < threshold):
            at = t[i]+dt*(threshold-a)/(b-a)
            if lo <= at <= hi:
                hits.append((at, "rise" if b > a else "fall"))
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} crossings")
    if hits[0][1] != edge:
        raise ValueError("wrong direction")
    return hits[0][0]


def stats(values):
    return dict(count=len(values), median_ps=median(values), mean_ps=mean(values),
                stdev_ps=stdev(values) if len(values)>1 else None,
                min_ps=min(values), max_ps=max(values))


def analyze(path):
    cfg = json.loads(path.read_text())
    period, duty, delay, radius, gap, advance, late, tx_mv, rx_mv = (
        number(cfg[k]) for k in ("period_ps", "duty", "expected_delay_ps", "window_radius_ps",
                                 "max_gap_ps", "max_advance_ps", "max_delay_ps",
                                 "tx_threshold_mv", "rx_threshold_mv"))
    if not 0 < duty < 1 or not 0 < 2*radius < period*min(duty, 1-duty) or gap <= 0:
        raise ValueError("Check period, duty, sampling gap and nonoverlapping windows")
    if min(delay, advance, late) < 0 or not cfg["captures"]:
        raise ValueError("Need nonnegative delays and budgets and at least one capture")
    phases, pairs, skipped = set(), [], []
    edges = {"rise":0, "fall":duty}
    for index, cap in enumerate(cfg["captures"]):
        t, tx, rx = waveform(path, cap)
        phase = number(cap["phase_ps"]) if "phase_ps" in cap else None
        if phase is not None:
            if not 0 <= phase < period:
                raise ValueError("Phase outside one period")
            phases.add(phase)
        start = number(cap["first_rise_ps"])
        skew = number(cap.get("deskew_ps", 0))
        if type(cap["cycles"]) is not int or cap["cycles"] < 1:
            raise ValueError("Expected positive integer cycles")
        for cycle in range(cap["cycles"]):
            for edge, fraction in edges.items():
                record = dict(capture=index, cycle=cycle, edge=edge, phase_ps=phase)
                channel = "tx"
                try:
                    launch = crossing(t, tx, tx_mv/1000, start+(cycle+fraction)*period, radius, gap, edge)
                    channel = "rx"
                    arrival = crossing(t, rx, rx_mv/1000, launch+delay+skew, radius, gap, edge)
                except ValueError as exc:
                    skipped.append(dict(record, channel=channel, reason=str(exc)))
                    continue
                pairs.append(dict(record, tx_ps=launch, rx_ps=arrival, delay_ps=arrival-launch-skew))

    predicted, model_incomplete, tolerance = {}, False, None
    if "model" in cfg:
        from xtiming import analyze as predict
        tolerance = number(cfg["max_model_error_ps"])
        model = predict(path.parent/cfg["model"], None, sorted(phases))
        ref = model["config"]
        if (tolerance < 0 or not math.isclose(period, model["period_ps"])
                or duty != ref["victim"]["duty"] or rx_mv != ref["threshold_mv"]):
            raise ValueError("Check model period, duty, receiver threshold and error budget")
        predicted = {row["phase_ps"]:row["shift_ps"] for row in model["phases"]}
        model_incomplete = model["incomplete"]

    baseline, events, groups, errors = {}, [], [], []
    for edge in edges:
        quiet = [p["delay_ps"] for p in pairs if p["edge"] == edge and p["phase_ps"] is None]
        if quiet:
            baseline[edge] = stats(quiet)
    samples = {}
    for pair in pairs:
        edge, phase = pair["edge"], pair["phase_ps"]
        if phase is None or edge not in baseline:
            continue
        shift = pair["delay_ps"]-baseline[edge]["median_ps"]
        events.append(dict(pair, shift_ps=shift, margin_ps=min(advance+shift, late-shift)))
        samples.setdefault((phase, edge), []).append(shift)
    for (phase, edge), values in sorted(samples.items()):
        group = dict(phase_ps=phase, edge=edge, **stats(values))
        prediction = (predicted.get(phase) or {}).get(edge)
        if prediction is not None:
            error = abs(group["median_ps"]-prediction)
            group.update(predicted_ps=prediction, error_ps=error)
            errors.append(error)
        groups.append(group)
    incomplete = bool(skipped or model_incomplete or not phases or len(groups) != 2*len(phases))
    violations = sum(e["margin_ps"] < 0 for e in events)
    model_over = sum(e > tolerance for e in errors)
    return dict(baseline=baseline, pairs=pairs, skipped=skipped, events=events, groups=groups,
                worst=min(events, key=lambda e:e["margin_ps"], default=None),
                violations=violations, max_error_ps=max(errors, default=None), model_over=model_over,
                model_incomplete=model_incomplete, incomplete=incomplete,
                sampled_status="over" if violations or model_over else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        data = analyze(args.config)
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, IndexError, OSError, ArithmeticError, InvalidOperation, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0, "over":1, "unconfirmed":3}[data["sampled_status"]])
