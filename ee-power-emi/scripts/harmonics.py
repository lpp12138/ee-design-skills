"""Screen labelled EMI peak tracks against measured clock harmonics."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from itertools import combinations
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


def joint_fit(keys, tracks, peaks, sources, budget=50000):
    """Assign distinct harmonic lines while sharing one clock per source and state."""
    by_id = {t["id"]: t for t in tracks}
    if len(keys) < 2 or len(set(keys)) != len(keys) or not set(keys) <= by_id.keys():
        raise ValueError("Select at least two distinct known peak IDs for joint fitting")
    missing = {k: by_id[k]["missing_states"] for k in keys if by_id[k]["missing_states"]}
    if missing:
        return dict(status="incomplete", tracks=keys, missing_states=missing)
    ordered = sorted(keys, key=lambda k: len(by_id[k]["candidates"]))
    result = dict(tracks=keys, examined=0, fits_found=0, examples=[], conflicts=[],
                  without_candidates=[k for k in keys if not by_id[k]["candidates"]])
    supported = {k: set() for k in keys}

    # A stack of iterators keeps the search incremental even for broad bands.
    def choices(i, assignment, bounds):
        key = ordered[i]
        for candidate in by_id[key]["candidates"]:
            yield key, candidate["source"], candidate["order"], assignment, bounds

    stack = [choices(0, {}, {})]
    while stack:
        item = next(stack[-1], None)
        if item is None:
            stack.pop()
            continue
        if result["examined"] >= budget:
            result["status"] = "search_limit"
            return result
        result["examined"] += 1
        key, source, n, assigned, bounds = item
        conflict = None
        updated = {}
        if (source, n) in assigned.values():
            conflict = dict(reason="reused_line")
        else:
            for state, (lo, hi) in peaks[key].items():
                a, b = bounds.get(source, sources[source])[state]
                left, right = max(a, lo/n), min(b, hi/n)
                if left > right:
                    conflict = dict(reason="disjoint", state=state, gap_hz=float(left-right),
                                    previous_hz=interval(a, b), required_hz=interval(lo/n, hi/n))
                    break
                updated[state] = (left, right)
        if conflict:
            if len(result["conflicts"]) < 8:
                prior = {k: order for k, (src, order) in assigned.items() if src == source}
                result["conflicts"].append(dict(track=key, source=source, order=n, prior=prior, **conflict))
            continue
        new_bounds = {**bounds, source: updated}
        new_assignment = {**assigned, key: (source, n)}
        if len(new_assignment) < len(keys):
            stack.append(choices(len(new_assignment), new_assignment, new_bounds))
            continue
        result["fits_found"] += 1
        for k, pair in new_assignment.items():
            supported[k].add(pair)
        if len(result["examples"]) < 8:
            result["examples"].append(dict(
                lines={k: dict(source=src, order=order) for k, (src, order) in new_assignment.items()},
                shared_hz={src: {s: interval(*v) for s, v in series.items()}
                           for src, series in new_bounds.items()}))
    result["status"] = ("inconsistent" if not result["fits_found"] else
                        "unique" if result["fits_found"] == 1 else "ambiguous")
    result["supported"] = {k: [dict(source=src, order=n) for src, n in sorted(pairs)]
                           for k, pairs in supported.items()}
    return result


def mixed_lines(series, sources, limit):
    """Test |m*f1 + n*f2| with fixed coefficients and per-state sign branches."""
    matches = []
    for first, second in combinations(sources, 2):
        for order in range(2, limit+1):
            for m in range(1, order):
                for n in (order-m, m-order):
                    evidence = {}
                    for state, (lo, hi) in series.items():
                        a, b = sources[first][state]
                        c, d = sources[second][state]
                        left = m*a + min(n*c, n*d)
                        right = m*b + max(n*c, n*d)
                        lower = max(0, left, -right)
                        upper = max(abs(left), abs(right))
                        if upper < lo or lower > hi:
                            break
                        branches = []
                        for sign, l, h in ((1, left, right), (-1, -right, -left)):
                            overlap = interval(max(lo, l), min(hi, h))
                            if overlap is not None:
                                branches.append(dict(sign=sign, overlap_hz=overlap))
                        evidence[state] = dict(predicted_hz=interval(lower, upper),
                                               signed_hz=interval(left, right), branches=branches,
                                               residual_hz=float((lo+hi-abs(left+right))/2))
                    else:
                        matches.append(dict(coefficients={first: m, second: n},
                                            order=order, evidence=evidence))
    return matches


def outward(lo, hi):
    """Keep decimal bounds enclosed when converting the planned span to floats."""
    a, b = float(lo), float(hi)
    return [math.nextafter(a, -math.inf) if a > lo else a,
            math.nextafter(b, math.inf) if b < hi else b]


def retest(tracks, peaks, sources, padding):
    if padding < 0:
        raise ValueError("Retest padding must be nonnegative")
    jobs, unresolved = {}, []
    for track in tracks:
        key = track["id"]
        models = [("harmonic", {c["source"]: c["order"]}) for c in track["candidates"]]
        models.extend(("mix", c["coefficients"]) for c in track.get("mix_candidates", []))
        if track["fixed_hz"] is not None:
            models.append(("fixed", {}))
        for state in track["missing_states"]:
            if not models:
                unresolved.append(dict(track=key, state=state, reason="no_candidate"))
            for kind, terms in models:
                if terms:
                    left = sum(min(n*x for x in sources[k][state]) for k, n in terms.items())
                    right = sum(max(n*x for x in sources[k][state]) for k, n in terms.items())
                    lo, hi = max(0, left, -right), max(abs(left), abs(right))
                else:
                    lo = max(v[0] for v in peaks[key].values())
                    hi = min(v[1] for v in peaks[key].values())
                evidence = dict(track=key, kind=kind, coefficients=terms, predicted_hz=outward(lo, hi))
                jobs.setdefault(state, []).append((max(0, lo-padding), hi+padding, evidence))
    windows = []
    for state, entries in sorted(jobs.items()):
        merged = []
        for lo, hi, evidence in sorted(entries, key=lambda r: r[:2]):
            if merged and lo <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], hi)
                merged[-1][2].append(evidence)
            else:
                merged.append([lo, hi, [evidence]])
        for lo, hi, evidence in merged:
            windows.append(dict(state=state, span_hz=outward(lo, hi), targets=evidence))
    return dict(padding_hz=float(padding), windows=windows, unresolved=unresolved)


def export_retest(path, plan):
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["state", "start_hz", "stop_hz", "status", "targets_json"])
        for window in plan["windows"]:
            writer.writerow([window["state"], *window["span_hz"], "planned",
                             json.dumps(window["targets"], ensure_ascii=False)])
        for gap in plan["unresolved"]:
            writer.writerow([gap["state"], "", "", gap["reason"], json.dumps([gap], ensure_ascii=False)])


def screen(path, max_order, joint=None, mix_order=None, joint_mix=None, padding=None):
    if not 1 <= max_order <= 10000:
        raise ValueError("max-order must be 1 to 10000")
    if joint_mix is not None and (joint is not None or mix_order is None):
        raise ValueError("--joint-mix requires --mix-order and excludes --joint")
    states, sources, peaks = read(path)
    if mix_order is not None:
        if type(mix_order) is not int or not 2 <= mix_order <= 32 or len(sources) < 2:
            raise ValueError("mix-order needs at least two sources and an integer order from 2 to 32")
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
        mixed = mixed_lines(series, sources, mix_order) if mix_order else []
        if missing:
            status = "incomplete"
        elif len(matches)+len(mixed)+int(fixed is not None) > 1:
            status = "ambiguous"
        elif fixed is not None:
            status = "fixed_possible"
        elif matches:
            status = "harmonic_candidate"
        elif mixed:
            status = "mix_candidate"
        else:
            status = "unexplained"
        tracks.append(dict(id=key, status=status, missing_states=missing, fixed_hz=fixed,
                           measured_hz={s: interval(*bounds) for s, bounds in series.items()},
                           candidates=matches, excluded_order_bounds=rejected))
        if mix_order is not None:
            tracks[-1]["mix_candidates"] = mixed
    report = dict(states=states, max_order=max_order, tracks=tracks)
    if mix_order is not None:
        report["mix_order"] = mix_order
    if joint is not None:
        report["joint"] = joint_fit(joint, tracks, peaks, sources)
        if mix_order is not None:
            report["joint"]["model"] = "harmonics_only"
    if joint_mix is not None:
        if __package__:
            from .harmonic_fit import mixed_fit
        else:
            from harmonic_fit import mixed_fit
        report["joint"] = mixed_fit(joint_mix, tracks, peaks, sources)
    if padding is not None:
        report["retest"] = retest(tracks, peaks, sources, value(str(padding)))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--max-order", type=int, required=True)
    parser.add_argument("--mix-order", type=int, help="Also screen two-source sums and differences up to this total order")
    parser.add_argument("--joint", nargs="+", metavar="PEAK", help="Fit distinct harmonic tracks together")
    parser.add_argument("--joint-mix", nargs="+", metavar="PEAK", help="Fit harmonics and mixes together")
    parser.add_argument("--retest-padding-hz", help="Plan missing peak searches with this extra span on each side")
    parser.add_argument("--retest-csv", type=Path, help="Write missing peak search windows to a new CSV")
    args = parser.parse_args()
    try:
        if args.retest_csv and (args.retest_padding_hz is None or args.retest_csv.suffix.lower() != ".csv"):
            parser.error("Use --retest-csv with --retest-padding-hz and a new .csv file")
        report = screen(args.observations, args.max_order, args.joint, args.mix_order, args.joint_mix,
                        args.retest_padding_hz)
        if args.retest_csv:
            export_retest(args.retest_csv, report["retest"])
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, InvalidOperation, OSError, csv.Error) as exc:
        parser.error(str(exc))
    failed = report.get("joint", {}).get("status") in ("inconsistent", "search_limit")
    return int(failed or any(t["missing_states"] for t in report["tracks"]))


if __name__ == "__main__":
    raise SystemExit(main())
