"""Check sampled rail sequencing against explicit threshold and delay requirements."""
import argparse
import csv
from decimal import Decimal
from fractions import Fraction
import json
import math
from pathlib import Path


def number(x):
    if isinstance(x, bool):
        raise ValueError("Expected a finite number")
    n = Decimal(str(x))
    if not n.is_finite() or not math.isfinite(float(n)) or (n and not float(n)):
        raise ValueError("Expected a finite number")
    return Fraction(n)


def name(x):
    if not isinstance(x, str) or not x.strip():
        raise ValueError("Expected a nonempty name")
    return x


def pair(values):
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError("Expected a pair of limits")
    low, high = map(number, values)
    if low > high:
        raise ValueError("Reversed limits")
    return low, high


def read_trace(path, columns):
    samples = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        fields = rows.fieldnames or []
        if len(set(fields)) != len(fields) or not columns.union({"time_s"}) <= set(fields):
            raise ValueError("Check CSV channel names and time_s")
        for row in rows:
            t = number(row["time_s"])
            if None in row or (samples and t <= samples[-1][0]):
                raise ValueError("Expected aligned samples and strictly increasing time_s")
            samples.append((t, {k: number(row[k]) for k in columns}))
    if len(samples) < 2:
        raise ValueError("Need at least two samples")
    return samples


def event(samples, spec, max_gap):
    column = spec["column"]
    direction = spec["edge"]
    if direction not in ("rise", "fall") or column == "time_s":
        raise ValueError("Use rise or fall on a voltage channel")
    sign = 1 if direction == "rise" else -1
    threshold = number(spec["threshold_v"])
    error, timing = number(spec["error_v"]), number(spec["timing_error_s"])
    start, end = pair(spec["window_s"])
    if min(error, timing) < 0 or start == end:
        raise ValueError("Expected nonnegative errors and a positive window")
    trace = [(t, sign*(row[column]-threshold)) for t, row in samples if start <= t <= end]
    reasons = []
    bounds = None
    if len(trace) < 2 or trace[0][0] != start or trace[-1][0] != end:
        reasons.append("missing_window_edge")
    elif trace[0][1] >= -error:
        reasons.append("initial_state_unknown")
    else:
        if any(b[0]-a[0] > max_gap for a, b in zip(trace, trace[1:])):
            reasons.append("sample_gap")
        possible = next((i for i, (_, v) in enumerate(trace) if v >= -error), None)
        certain = next((i for i, (_, v) in enumerate(trace) if v >= error), None)
        if certain is None:
            reasons.append("no_confirmed_crossing")
        else:
            # First possible crossing is after the preceding sample. Retain
            # that sample as a conservative closed lower bound.
            bounds = trace[possible-1][0]-timing, trace[certain][0]+timing
            if any(v < -error for _, v in trace[certain+1:]):
                reasons.append("recrossed")
            elif any(v < error for _, v in trace[certain+1:]):
                reasons.append("hold_uncertain")
            if any(v < -error for _, v in trace[possible+1:certain]):
                reasons.append("possible_early_pulse")
    status = "over" if "recrossed" in reasons else "unconfirmed" if reasons else "within"
    report = dict(column=column, edge=direction, threshold_v=float(threshold), samples=len(trace),
                  window_s=[float(start), float(end)], error_v=float(error), timing_error_s=float(timing),
                  crossing_s=list(map(float, bounds)) if bounds else None, reasons=reasons, status=status)
    return report, bounds


def unique(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate JSON field or event name")
    return values


def analyze(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal, object_pairs_hook=unique)
    specs = cfg["events"]
    rules = cfg["delays"]
    gap = number(cfg["max_gap_s"])
    if not isinstance(specs, dict) or not isinstance(rules, list) or not rules or gap <= 0:
        raise ValueError("Expected named events, delay checks and positive max_gap_s")
    source = path.parent/name(cfg["csv"])
    samples = read_trace(source, {name(s["column"]) for s in specs.values()})
    events, bounds, checks = {}, {}, []
    for key, spec in specs.items():
        events[name(key)], bounds[key] = event(samples, spec, gap)
    for rule in rules:
        a, b = name(rule["from"]), name(rule["to"])
        if a == b or a not in events or b not in events:
            raise ValueError("Delays need two distinct defined events")
        lo, hi = pair(rule["limits_s"])
        row = dict(source=a, destination=b, limits_s=[float(lo), float(hi)],
                   delay_s=None, margin_s=None, status="unconfirmed")
        if bounds[a] and bounds[b]:
            lower, upper = bounds[b][0]-bounds[a][1], bounds[b][1]-bounds[a][0]
            margin = min(lower-lo, hi-upper)
            row.update(delay_s=[float(lower), float(upper)], margin_s=float(margin))
            if not any("sample_gap" in events[k]["reasons"] for k in (a,b)):
                if lower > hi or upper < lo:
                    row["status"] = "over"
                elif margin >= 0 and all(events[k]["status"] == "within" for k in (a,b)):
                    row["status"] = "within"
        checks.append(row)
    states = [x["status"] for x in [*events.values(), *checks]]
    incomplete = "unconfirmed" in states or any(
        set(e["reasons"])-{"recrossed"} for e in events.values())
    criteria = {key: value for key, value in cfg.items() if key != "csv"}
    return dict(criteria=criteria, file=source.name, max_gap_s=float(gap), events=events, delays=checks,
                violations=states.count("over"), incomplete=incomplete,
                sampled_status="over" if "over" in states else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        result = analyze(args.config)
        print(json.dumps(result, default=float, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
