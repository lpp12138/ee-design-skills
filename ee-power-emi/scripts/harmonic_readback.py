"""Check EMI rescan coverage and propose unambiguous peak observations."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from decimal import InvalidOperation
from fractions import Fraction
import json
from pathlib import Path

if __package__:
    from .harmonics import screen, value
else:
    from harmonics import screen, value


def read_sweeps(path, states, original=None):
    sweeps = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != ["state", "hz", "level_dbuv"]:
            raise ValueError("Expected state,hz,level_dbuv")
        for row in reader:
            state, hz, level = map(str.strip, row)
            if state not in states:
                raise ValueError(f"Unknown state at line {reader.line_num}")
            f, y = value(hz), value(level)
            freq, levels = sweeps.setdefault(state, ([], []))
            if f < 0 or (freq and f <= freq[-1]):
                raise ValueError(f"Frequencies must increase within each state at line {reader.line_num}")
            if original is not None:
                original[state, float(f)] = hz
            freq.append(f)
            levels.append(y)
    if not sweeps:
        raise ValueError("Empty rescan")
    return sweeps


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


def check_background(sweep, peak, level, step, radius, minimum):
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
    return dict(result, sampled_hz=[float(freq[start]), float(freq[stop])],
                worst_hz=float(freq[worst]), worst_dbuv=float(levels[worst]),
                contrast_db=float(delta), margin_db=float(delta-minimum),
                issue="background_overlap" if delta < minimum else None)


def review(report, sweeps, step, threshold, error, background=None, radius=None, minimum=None):
    if step <= 0 or error < 0:
        raise ValueError("Require positive maximum step and nonnegative frequency error")
    if background is None:
        if radius is not None or minimum is not None:
            raise ValueError("Background settings require an off-state sweep")
    elif radius is None or minimum is None or radius < 0 or minimum <= 0:
        raise ValueError("Supply a nonnegative background radius and positive minimum contrast")
    plan = report["retest"]
    windows, tracks, owners = [], {}, {}
    for gap in plan["unresolved"]:
        tracks[gap["state"], gap["track"]] = ({"no_candidate"}, {})
    for window in plan["windows"]:
        state = window["state"]
        result = inspect_window(window, sweeps.get(state, ([], [])), step, threshold)
        peaks = result.pop("peaks")
        checks = {}
        result["peaks"] = []
        for f, y in peaks:
            point = dict(hz=float(f), level_dbuv=float(y))
            if background is not None:
                checks[f] = check_background(background.get(state, ([], [])), f, y, step, radius, minimum)
                point["background"] = checks[f]
            result["peaks"].append(point)
        windows.append(result)
        for target in window["targets"]:
            key = state, target["track"]
            issues, matches = tracks.setdefault(key, (set(), {}))
            issues.update(result["issues"])
            lo, hi = target["predicted_hz"]
            for f, y in peaks:
                if f+error >= lo and f-error <= hi:
                    if f in checks and checks[f]["issue"]:
                        issues.add(checks[f]["issue"])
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
    return dict(max_step_hz=float(step), threshold_dbuv=float(threshold), error_hz=float(error),
                background=None if background is None else dict(radius_hz=float(radius),
                                                               minimum_contrast_db=float(minimum)),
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
    parser.add_argument("--background-radius-hz")
    parser.add_argument("--min-contrast-db")
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    try:
        report = screen(args.observations, args.max_order, mix_order=args.mix_order,
                        padding=args.retest_padding_hz)
        original = {} if args.draft else None
        sweeps = read_sweeps(args.sweeps, report["states"], original)
        if args.background and args.background.samefile(args.sweeps):
            parser.error("Use a distinct off-state sweep")
        off = read_sweeps(args.background, report["states"]) if args.background else None
        result = review(report, sweeps, value(args.max_step_hz), value(args.threshold_dbuv),
                        value(args.error_hz), off,
                        value(args.background_radius_hz) if args.background_radius_hz is not None else None,
                        value(args.min_contrast_db) if args.min_contrast_db is not None else None)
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
