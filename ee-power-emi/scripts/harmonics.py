"""Screen labelled EMI peak tracks against measured clock harmonics."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math
from pathlib import Path


def value(text):
    n = Decimal(text)
    if not n.is_finite() or abs(n.adjusted()) > 100 or len(n.as_tuple().digits) > 100:
        raise ValueError("Invalid frequency or error bound")
    return Fraction(n)


def read(path):
    groups = {"source": {}, "peak": {}}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != ["kind", "id", "state", "hz", "error_hz"]:
            raise ValueError("Expected kind,id,state,hz,error_hz")
        for row in reader:
            if len(row) != 5:
                raise ValueError(f"Expected five columns at line {reader.line_num}")
            kind, key, state, hz, error = map(str.strip, row)
            if kind not in groups or not key or not state:
                raise ValueError(f"Invalid kind, id or state at line {reader.line_num}")
            series = groups[kind].setdefault(key, {})
            center, radius = value(hz), value(error)
            if state in series or not 0 <= radius < center:
                raise ValueError(f"Duplicate observation or invalid bounds at line {reader.line_num}")
            series[state] = center-radius, center+radius
    sources, peaks = groups.values()
    states = sorted({s for series in sources.values() for s in series})
    if len(states) < 2 or not peaks:
        raise ValueError("Need at least two source states and a peak track")
    if any(set(s) != set(states) for s in sources.values()):
        raise ValueError("Record every source in every state")
    if any(not set(s).issubset(states) for s in peaks.values()):
        raise ValueError("Peak with unknown source state")
    return states, sources, peaks


def interval(lo, hi):
    return [float(lo), float(hi)] if lo <= hi else None


def screen(path, max_order):
    if not 1 <= max_order <= 10000:
        raise ValueError("max-order must be 1 to 10000")
    states, sources, peaks = read(path)
    tracks = []
    for key, series in peaks.items():
        missing = sorted(set(states)-series.keys())
        fixed = interval(max(v[0] for v in series.values()), min(v[1] for v in series.values()))
        matches = []
        rejected = {}
        for name, clocks in sources.items():
            # For positive bounds, [n*a,n*b] intersects [l,h] iff l/b <= n <= h/a.
            lower = max((lo/clocks[s][1] for s, (lo, hi) in series.items()))
            upper = min((hi/clocks[s][0] for s, (lo, hi) in series.items()))
            first = max(1, math.ceil(lower))
            last = min(max_order, math.floor(upper))
            if first > last:
                rejected[name] = dict(min_order=first, max_order=last)
            for n in range(first, last+1):
                evidence = {}
                for state, (lo, hi) in series.items():
                    a, b = clocks[state]
                    evidence[state] = dict(predicted_hz=interval(n*a, n*b),
                                           overlap_hz=interval(max(lo, n*a), min(hi, n*b)),
                                           required_source_hz=interval(max(a, lo/n), min(b, hi/n)),
                                           residual_hz=float((lo+hi-n*(a+b))/2))
                matches.append(dict(source=name, order=n, evidence=evidence))
        if missing:
            status = "incomplete"
        elif len(matches)+int(fixed is not None) > 1:
            status = "ambiguous"
        elif fixed is not None:
            status = "fixed_possible"
        elif matches:
            status = "harmonic_candidate"
        else:
            status = "unexplained"
        tracks.append(dict(id=key, status=status, missing_states=missing, fixed_hz=fixed,
                           measured_hz={s: interval(*bounds) for s, bounds in series.items()},
                           candidates=matches, excluded_order_bounds=rejected))
    return dict(states=states, max_order=max_order, tracks=tracks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--max-order", type=int, required=True)
    args = parser.parse_args()
    try:
        report = screen(args.observations, args.max_order)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, InvalidOperation, OSError, csv.Error) as exc:
        parser.error(str(exc))
    return int(any(t["missing_states"] for t in report["tracks"]))


if __name__ == "__main__":
    raise SystemExit(main())
