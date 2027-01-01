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


def review(report, sweeps, step, threshold, error):
    if step <= 0 or error < 0:
        raise ValueError("Require positive maximum step and nonnegative frequency error")
    plan = report["retest"]
    windows, tracks, owners = [], {}, {}
    for gap in plan["unresolved"]:
        tracks[gap["state"], gap["track"]] = ({"no_candidate"}, {})
    for window in plan["windows"]:
        state = window["state"]
        result = inspect_window(window, sweeps.get(state, ([], [])), step, threshold)
        peaks = result.pop("peaks")
        result["peaks"] = [dict(hz=float(f), level_dbuv=float(y)) for f, y in peaks]
        windows.append(result)
        for target in window["targets"]:
            key = state, target["track"]
            issues, matches = tracks.setdefault(key, (set(), {}))
            issues.update(result["issues"])
            lo, hi = target["predicted_hz"]
            for f, y in peaks:
                if f+error >= lo and f-error <= hi:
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
                windows=windows, proposals=proposals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("sweeps", type=Path)
    parser.add_argument("--max-order", type=int, required=True)
    parser.add_argument("--mix-order", type=int)
    for name in ("retest-padding-hz", "max-step-hz", "threshold-dbuv", "error-hz"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    try:
        report = screen(args.observations, args.max_order, mix_order=args.mix_order,
                        padding=args.retest_padding_hz)
        original = {} if args.draft else None
        sweeps = read_sweeps(args.sweeps, report["states"], original)
        result = review(report, sweeps, value(args.max_step_hz), value(args.threshold_dbuv),
                        value(args.error_hz))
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
