"""Check EMI rescan coverage and propose unambiguous peak observations."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from decimal import InvalidOperation
from fractions import Fraction
import json
from pathlib import Path

if __package__:
    from .harmonic_receiver import FIELDS, Receiver
    from .harmonics import outward, screen, value
else:
    from harmonic_receiver import FIELDS, Receiver
    from harmonics import outward, screen, value


def read_sweeps(path, states, original=None, receiver=None, role="on"):
    sweeps = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = ["state", "hz", "level_dbuv"]
        if receiver:
            header.extend(FIELDS)
        if next(reader, None) != header:
            raise ValueError("Expected "+",".join(header))
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"Wrong sweep field count at line {reader.line_num}")
            state, hz, level, *settings = map(str.strip, row)
            if state not in states:
                raise ValueError(f"Unknown state at line {reader.line_num}")
            f, y = value(hz), value(level)
            freq, levels = sweeps.setdefault(state, ([], []))
            if f < 0 or (freq and f <= freq[-1]):
                raise ValueError(f"Frequencies must increase within each state at line {reader.line_num}")
            if receiver:
                receiver.record(role, state, len(freq), f, settings, reader.line_num)
            if original is not None:
                original[state, float(f)] = hz
            freq.append(f)
            levels.append(y)
    if not sweeps:
        raise ValueError("Empty rescan")
    return sweeps


def calibrate(path, traces):
    """Add signed, piecewise-linear corrections before selecting any peak."""
    tables = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, None)
        by_state = header == ["trace", "state", "hz", "correction_db"]
        if not by_state and header != ["trace", "hz", "correction_db"]:
            raise ValueError("Expected trace,hz,correction_db or trace,state,hz,correction_db")
        for row in reader:
            if len(row) != len(header):
                raise ValueError(f"Wrong number of correction fields at line {reader.line_num}")
            name, *label, hz, db = map(str.strip, row)
            key = (name, label[0] if by_state else None)
            freq, corrections = tables.setdefault(key, ([], []))
            f = value(hz)
            if f < 0 or (freq and f <= freq[-1]):
                raise ValueError(f"Correction nodes must increase at line {reader.line_num}")
            freq.append(f)
            corrections.append(value(db))
    expected = {(name, state if by_state else None)
                for name, states in traces.items() for state in states}
    if set(tables) != expected:
        missing = sorted(expected-tables.keys())
        extra = sorted(tables.keys()-expected)
        raise ValueError(f"Correction table mismatch. Missing {missing}, unexpected {extra}")
    corrected, evidence = {}, {}
    for name, states in traces.items():
        corrected[name], evidence[name] = {}, {}
        for state, (freq, levels) in states.items():
            label = state if by_state else None
            nodes, values = tables[name, label]
            adjusted, points = [], {}
            for f, y in zip(freq, levels, strict=True):
                i = bisect_left(nodes, f)
                if i < len(nodes) and nodes[i] == f:
                    delta = values[i]
                    first = i
                elif i == 0 or i == len(nodes):
                    raise ValueError(f"Missing correction for {name} state {state} at {float(f)} Hz")
                else:
                    first = i-1
                    t = (f-nodes[i-1])/(nodes[i]-nodes[i-1])
                    delta = values[i-1]+t*(values[i]-values[i-1])
                if float(f) in points:
                    raise ValueError("Sweep frequencies collapse at output precision")
                adjusted.append(y+delta)
                points[float(f)] = dict(raw_dbuv=float(y), correction_db=float(delta),
                                        correction_trace=name, correction_state=label,
                                        correction_nodes_hz=[float(nodes[first]), float(nodes[i])])
            corrected[name][state] = (freq, adjusted)
            evidence[name][state] = points
    return corrected, evidence


def annotate(result, evidence):
    """Retain original readings for the samples driving each decision."""
    for window in result["windows"]:
        state = window["state"]
        if "highest_sample" in window:
            point = window["highest_sample"]
            point.update(evidence["on"][state][point["hz"]])
        for point in window.get("possible_peaks", [])+window["peaks"]:
            point.update(evidence["on"][state][point["hz"]])
            pair = point.get("background_pair", {})
            for name in ("before", "after"):
                off = pair.get(name)
                if not pair and name == "before":
                    off = point.get("background")
                if off and "worst_hz" in off:
                    off["worst_sample"] = evidence[name][state][off["worst_hz"]]
                if "drift" in pair:
                    drift = pair["drift"]
                    drift[name+"_sample"] = evidence[name][state][drift["hz"]]


def peak_bounds(sweep, span, step, threshold, bound, gain=0):
    """Bound every possible strict local maximum, including subthreshold rivals."""
    freq, levels = sweep
    lo, hi = span
    candidates = {}
    absolute = bound+gain
    for i in range(bisect_left(freq, lo), bisect_right(freq, hi)):
        y = levels[i]
        if y+absolute < threshold:
            continue
        issues = []
        if y-absolute < threshold:
            issues.append("peak_threshold_uncertain")
        adjacent = [levels[j] for j in (i-1, i+1)
                    if 0 <= j < len(freq) and abs(freq[j]-freq[i]) <= step]
        if adjacent and y+bound <= max(adjacent)-bound:
            continue
        if len(adjacent) < 2:
            issues.append("unbracketed")
        gap = y-max(adjacent) if adjacent else None
        if gap is not None and gap <= 2*bound:
            issues.append("peak_position_uncertain")
        candidates[freq[i]] = dict(hz=float(freq[i]), level_dbuv=float(y),
                                   range_dbuv=outward(y-absolute, y+absolute),
                                   nominal_peak=y >= threshold and len(adjacent) == 2 and gap > 0,
                                   minimum_gap_db=float(gap-2*bound) if gap is not None else None,
                                   issues=issues)
    return candidates


def inspect_window(window, sweep, step, threshold):
    freq, levels = sweep
    lo, hi = map(Fraction, window["span_hz"])
    start, stop = bisect_right(freq, lo)-1, bisect_left(freq, hi)
    result = dict(state=window["state"], span_hz=window["span_hz"], peaks=[], issues=[])
    if start < 0 or stop == len(freq):
        result["issues"].append("missing_span")
        return result
    # Do not bridge separate sweep segments when checking local maxima.
    for j in range(start, stop):
        if freq[j+1]-freq[j] > step:
            result["issues"].append("coarse_step")
            result["gap_hz"] = [float(freq[j]), float(freq[j+1])]
            return result
    i = bisect_left(freq, lo)
    if i == len(freq) or freq[i] > hi:
        result["issues"].append("no_samples")
    else:
        top = max(range(i, bisect_right(freq, hi)), key=levels.__getitem__)
        result["highest_sample"] = dict(hz=float(freq[top]), level_dbuv=float(levels[top]),
                                        threshold_margin_db=float(levels[top]-threshold))
    while i < len(freq) and freq[i] <= hi:
        j = i
        while j+1 < len(freq) and levels[j+1] == levels[i] and freq[j+1] <= hi:
            j += 1
        if levels[i] >= threshold:
            if (not i or j+1 == len(freq) or freq[i]-freq[i-1] > step or
                    freq[j+1]-freq[j] > step):
                result["issues"].append("unbracketed")
            elif levels[i] >= max(levels[i-1], levels[j+1]):
                if j > i or levels[i] in (levels[i-1], levels[j+1]):
                    result["issues"].append("flat_peak")
                else:
                    result["peaks"].append((freq[i], levels[i]))
        i = j+1
    return result


def check_background(sweep, peak, level, step, radius, minimum, contrast_error=None):
    """Compare against the largest off-state sample bracketing the search band."""
    freq, levels = sweep
    lo, hi = max(0, peak-radius), peak+radius
    start, stop = bisect_right(freq, lo)-1, bisect_left(freq, hi)
    result = dict(band_hz=[float(lo), float(hi)])
    if start < 0 or stop == len(freq):
        return dict(result, issue="background_missing")
    for i in range(start, stop):
        if freq[i+1]-freq[i] > step:
            return dict(result, issue="background_gap", gap_hz=[float(freq[i]), float(freq[i+1])])
    # Zero radius requests an exact bin, never an interpolated background.
    if bisect_left(freq, lo) == bisect_right(freq, hi):
        return dict(result, issue="background_no_sample")
    worst = max(range(start, stop+1), key=levels.__getitem__)
    delta = level-levels[worst]
    result.update(sampled_hz=[float(freq[start]), float(freq[stop])],
                worst_hz=float(freq[worst]), worst_dbuv=float(levels[worst]),
                contrast_db=float(delta), margin_db=float(delta-minimum),
                issue="background_overlap" if delta < minimum else None)
    if contrast_error is not None:
        low, high = delta-contrast_error, delta+contrast_error
        result.update(contrast_range_db=outward(low, high),
                      minimum_margin_db=float(low-minimum))
        if low < minimum <= high:
            result["issue"] = "background_contrast_uncertain"
    return result


def drift_range(before, after, point_error, gain_error):
    """A single gain difference moves all bin deltas together."""
    changes = [b-a for a, b in zip(before, after)]
    left, right = min(changes), max(changes)
    worst = max(abs(left), abs(right))
    # The optimal common shift centers the extremes, clipped to the allowed gain.
    spread = Fraction(right-left)/2
    low = max(0, max(spread, worst-gain_error)-point_error)
    return low, worst+gain_error+point_error


def paired_background(before, after, peak, level, step, radius, minimum, drift_limit,
                      bounds=None, gains=(0, 0, 0)):
    """Check both off-state contrasts and pointwise changes at identical bins."""
    first = check_background(before, peak, level, step, radius, minimum,
                             bounds[0]+bounds[1]+gains[0]+gains[1] if bounds is not None else None)
    last = check_background(after, peak, level, step, radius, minimum,
                            bounds[0]+bounds[2]+gains[0]+gains[2] if bounds is not None else None)
    issues = {r["issue"] for r in (first, last) if r["issue"]}
    result = dict(before=first, after=last)
    if all("worst_dbuv" in r for r in (first, last)):
        def samples(sweep):
            freq, levels = sweep
            start = bisect_right(freq, max(0, peak-radius))-1
            end = bisect_left(freq, peak+radius)+1
            return freq[start:end], levels[start:end]

        f, a = samples(before)
        g, b = samples(after)
        result["peak_change_db"] = float(max(b)-max(a))
        if f != g:
            issues.add("background_grid_mismatch")
        else:
            i = max(range(len(f)), key=lambda j: abs(b[j]-a[j]))
            delta = b[i]-a[i]
            result["drift"] = dict(hz=float(f[i]), before_dbuv=float(a[i]), after_dbuv=float(b[i]),
                                   change_db=float(delta), margin_db=float(drift_limit-abs(delta)),
                                   bins=len(f))
            low = high = abs(delta)
            if bounds is not None:
                low, high = drift_range(a, b, bounds[1]+bounds[2], gains[1]+gains[2])
                result["drift"].update(max_abs_range_db=outward(low, high),
                                       minimum_margin_db=float(drift_limit-high))
            if low <= drift_limit < high:
                issues.add("background_drift_uncertain")
            elif low > drift_limit:
                issues.add("background_drift")
    return dict(result, issues=sorted(issues))


def review(report, sweeps, step, threshold, error, background=None, radius=None, minimum=None,
           after=None, drift_limit=None, bounds=None, gains=None, shared=0, receiver=None):
    if step <= 0 or error < 0:
        raise ValueError("Require positive maximum step and nonnegative frequency error")
    if background is None:
        if radius is not None or minimum is not None:
            raise ValueError("Background settings require an off-state sweep")
    elif radius is None or minimum is None or radius < 0 or minimum <= 0:
        raise ValueError("Supply a nonnegative background radius and positive minimum contrast")
    if after is not None or drift_limit is not None:
        if background is None or after is None or drift_limit is None or drift_limit < 0:
            raise ValueError("Paired checks require two off-state sweeps and a nonnegative maximum drift")
    if bounds is not None:
        if len(bounds) != 1+int(background is not None)+int(after is not None) or any(x < 0 for x in bounds):
            raise ValueError("Supply one nonnegative dB bound per acquisition in on, before, after order")
    count = 1+int(background is not None)+int(after is not None)
    if shared < 0 or (gains is not None and (len(gains) != count or any(x < 0 for x in gains))):
        raise ValueError("Require nonnegative common gain bounds, one sweep gain per acquisition")
    if bounds is None and (gains is not None or shared):
        raise ValueError("Supply --level-bounds-db for residual point errors when adding gain terms")
    gains = gains if gains is not None else [0]*count
    plan = report["retest"]
    windows, tracks, owners = [], {}, {}
    for gap in plan["unresolved"]:
        tracks[gap["state"], gap["track"]] = ({"no_candidate"}, {})
    for window in plan["windows"]:
        state = window["state"]
        sweep = sweeps.get(state, ([], []))
        result = inspect_window(window, sweep, step, threshold)
        if receiver:
            failures = receiver.inspect("on", state, sweep, window["span_hz"], step)
            if failures:
                result["receiver_mismatches"] = failures
                result["issues"].append("receiver_on")
        possible = {}
        if bounds is not None and not {"missing_span", "coarse_step"}.intersection(result["issues"]):
            possible = peak_bounds(sweep, window["span_hz"], step, threshold, bounds[0], gains[0]+shared)
            result["possible_peaks"] = list(possible.values())
        peaks = result.pop("peaks")
        checks = {}
        result["peaks"] = []
        for f, y in peaks:
            point = dict(hz=float(f), level_dbuv=float(y))
            if after is not None:
                pair = paired_background(background.get(state, ([], [])), after.get(state, ([], [])),
                                         f, y, step, radius, minimum, drift_limit, bounds, gains)
                point["background_pair"] = pair
                checks[f] = pair["issues"]
            elif background is not None:
                off = check_background(background.get(state, ([], [])), f, y, step, radius, minimum,
                                       sum(bounds)+sum(gains) if bounds is not None else None)
                point["background"] = off
                checks[f] = [off["issue"]] if off["issue"] else []
            if receiver and background is not None:
                for role, data in (("before", background), ("after", after)):
                    if data is None:
                        continue
                    failures = receiver.inspect(role, state, data.get(state, ([], [])),
                                                (max(0, f-radius), f+radius), step)
                    if failures:
                        point.setdefault("receiver_mismatches", []).extend(failures)
                        checks[f] = [*checks[f], "receiver_"+role]
            result["peaks"].append(point)
        windows.append(result)
        for target in window["targets"]:
            key = state, target["track"]
            issues, matches = tracks.setdefault(key, (set(), {}))
            issues.update(result["issues"])
            lo, hi = target["predicted_hz"]
            for f, candidate in possible.items():
                if f+error >= lo and f-error <= hi:
                    issues.update(candidate["issues"])
            for f, y in peaks:
                if f+error >= lo and f-error <= hi:
                    issues.update(checks.get(f, ()))
                    owners.setdefault((state, f), set()).add(key)
                    matches.setdefault(f, []).append(target)
    proposals = []
    for (state, key), (issues, matches) in sorted(tracks.items()):
        if not matches and not issues:
            issues.add("no_peak")
        if len(matches) > 1:
            issues.add("multiple_peaks")
        if any(len(owners[state, f]) > 1 for f in matches):
            issues.add("shared_peak")
        if any(f <= error for f in matches):
            issues.add("invalid_lower_bound")
        proposals.append(dict(state=state, track=key, status="review" if issues else "proposed",
                              issues=sorted(issues), matches=[dict(hz=float(f), targets=targets)
                                                             for f, targets in sorted(matches.items())]))
    settings = None
    if background is not None:
        settings = dict(radius_hz=float(radius), minimum_contrast_db=float(minimum))
        if bounds is not None:
            settings["level_bounds_db"] = dict(zip(("on", "before", "after"), map(float, bounds)))
        if after is not None:
            settings["max_drift_db"] = float(drift_limit)
    gain_budget = None
    if bounds is not None:
        gain_budget = dict(shared_db=float(shared),
                           sweep_db=dict(zip(("on", "before", "after"), map(float, gains))),
                           point_db=dict(zip(("on", "before", "after"), map(float, bounds))))
    return dict(max_step_hz=float(step), threshold_dbuv=float(threshold), error_hz=float(error),
                on_level_bound_db=float(bounds[0]+gains[0]+shared) if bounds is not None else None,
                gain_budget=gain_budget, background=settings,
                windows=windows, proposals=proposals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("sweeps", type=Path)
    parser.add_argument("--max-order", type=int, required=True)
    parser.add_argument("--mix-order", type=int)
    for name in ("retest-padding-hz", "max-step-hz", "threshold-dbuv", "error-hz"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--background", type=Path, help="Matched off-state sweep")
    parser.add_argument("--background-after", type=Path, help="Second off-state sweep taken after the on-state sweep")
    parser.add_argument("--max-background-drift-db")
    parser.add_argument("--background-radius-hz")
    parser.add_argument("--min-contrast-db")
    parser.add_argument("--level-bounds-db", nargs="+", metavar="DB",
                        help="Absolute level error bounds for peak and background checks in on, before, after order")
    parser.add_argument("--sweep-gain-db", nargs="+", metavar="DB",
                        help="Additional constant gain bound per trace in on, before, after order")
    parser.add_argument("--shared-gain-db", default="0", help="Additional gain bound common to all traces")
    parser.add_argument("--receiver", type=Path, help="Check per-bin settings against a JSON receiver profile")
    parser.add_argument("--corrections", type=Path, help="Signed correction curves for all supplied sweeps")
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    try:
        report = screen(args.observations, args.max_order, mix_order=args.mix_order,
                        padding=args.retest_padding_hz)
        original = {} if args.draft else None
        receiver = Receiver(args.receiver) if args.receiver else None
        sweeps = read_sweeps(args.sweeps, report["states"], original, receiver)
        if args.background and args.background.samefile(args.sweeps):
            parser.error("Use a distinct off-state sweep")
        if args.background_after and (args.background_after.samefile(args.sweeps) or
                                      (args.background and args.background_after.samefile(args.background))):
            parser.error("Use distinct before, on and after sweeps")
        after = read_sweeps(args.background_after, report["states"], receiver=receiver, role="after") if args.background_after else None
        off = read_sweeps(args.background, report["states"], receiver=receiver, role="before") if args.background else None
        if args.corrections:
            traces = {"on": sweeps}
            if off is not None:
                traces["before"] = off
            if after is not None:
                traces["after"] = after
            adjusted, evidence = calibrate(args.corrections, traces)
            sweeps, off, after = adjusted["on"], adjusted.get("before"), adjusted.get("after")
        result = review(report, sweeps, value(args.max_step_hz), value(args.threshold_dbuv),
                        value(args.error_hz), off,
                        value(args.background_radius_hz) if args.background_radius_hz is not None else None,
                        value(args.min_contrast_db) if args.min_contrast_db is not None else None, after,
                        value(args.max_background_drift_db) if args.max_background_drift_db is not None else None,
                        [value(x) for x in args.level_bounds_db] if args.level_bounds_db else None,
                        [value(x) for x in args.sweep_gain_db] if args.sweep_gain_db else None,
                        value(args.shared_gain_db), receiver)
        if receiver:
            result["receiver"] = receiver.summary()
        if args.corrections:
            result["correction_file"] = args.corrections.name
            annotate(result, evidence)
        if args.draft:
            if args.draft.suffix.lower() != ".csv":
                parser.error("Use a new .csv for the draft")
            if len(original) != sum(len(f) for f, _ in sweeps.values()):
                parser.error("Sweep frequencies collapse at output precision")
            with args.observations.open(encoding="utf-8-sig", newline="") as src, \
                    args.draft.open("x", encoding="utf-8", newline="") as dst:
                writer = csv.writer(dst)
                writer.writerows(csv.reader(src, strict=True))
                for p in result["proposals"]:
                    if p["status"] == "proposed":
                        writer.writerow(["peak", p["track"], p["state"],
                                         original[p["state"], p["matches"][0]["hz"]], args.error_hz])
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return int(any(p["issues"] for p in result["proposals"]))
    except (ValueError, InvalidOperation, OSError, csv.Error, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
