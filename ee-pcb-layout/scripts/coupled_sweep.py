"""Compare source resistances across both edge polarities and required transition times."""
from bisect import bisect_left
import csv
import math


def sample(rows, time):
    i = bisect_left(rows, time, key=lambda row: row[0])
    if i == len(rows):
        if math.isclose(time, rows[-1][0], rel_tol=1e-10):
            return rows[-1][2]
        raise ValueError("Sample outside transient")
    if rows[i][0] == time:
        return rows[i][2]
    if not i:
        raise ValueError("Sample outside transient")
    a, b = rows[i-1], rows[i]
    return a[2]+(b[2]-a[2])*(time-a[0])/(b[0]-a[0])


def window_minimum(rows, start, end, sign=1):
    # A linear segment takes its minimum at an endpoint. Include both cuts.
    best = (sign*sample(rows, start), start)
    i = bisect_left(rows, start, key=lambda row: row[0])
    while i < len(rows) and rows[i][0] < end:
        best = min(best, (sign*rows[i][2], rows[i][0]))
        i += 1
    return min(best, (sign*sample(rows, end), end))


def valid_centers(rows, minimum, before, after, stop, sign=1):
    """Erode continuous high intervals by the required margins on either side."""
    windows = []
    t, v = rows[0][0], sign*rows[0][2]
    start = t if v >= minimum else None

    def add(end):
        a, b = max(0, start)+before, min(stop, end)-after
        if a <= b:
            windows.append([a, b])

    for row in rows[1:]:
        time, value = row[0], sign*row[2]
        if (value >= minimum) != (v >= minimum):
            cross = t+(time-t)*(minimum-v)/(value-v)
            if value >= minimum:
                start = cross
            else:
                add(cross)
                start = None
        t, v = time, value
    if start is not None:
        add(stop if math.isclose(stop, t, rel_tol=1e-10) else t)
    return windows


def intersect(left, right):
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        if max(a, c) <= min(b, d):
            result.append([max(a, c), min(b, d)])
        if b < d:
            i += 1
        else:
            j += 1
    return result


def sweep(cfg, run, spec, folder, simulate, save):
    def numeric(x):
        if type(x) not in (float, int) or not math.isfinite(x) or x <= 0:
            raise ValueError("Expected positive finite sweep settings")
        return float(x)

    def axis(name):
        values = spec[name]
        if not isinstance(values, list) or not values:
            raise ValueError(f"Expected nonempty array for {name}")
        numbers = list(map(numeric, values))
        if len(set(numbers)) != len(values):
            raise ValueError(f"Repeated value in {name}")
        # A proposed grid must never erase the original operating point.
        return sorted(set(numbers) | ({numeric(cfg[name])} if name in cfg else set()))

    required = {"rise_ps", "source_ohm", "aggressor_sample_ps", "aggressor_min_v"}
    optional = {"setup_ps", "hold_ps", "jitter_peak_ps"}
    fall_keys = {"fall_ps", "aggressor_low_max_v"}
    if not isinstance(spec, dict) or not required <= set(spec) <= required | optional | fall_keys:
        raise ValueError("Specify rise_ps, source_ohm, aggressor_sample_ps and aggressor_min_v")
    if set(spec) & fall_keys and not fall_keys <= set(spec):
        raise ValueError("Provide fall_ps and aggressor_low_max_v together")
    resistors, rises = axis("source_ohm"), axis("rise_ps")
    falls = axis("fall_ps") if "fall_ps" in spec else []
    edges = [("rise", x) for x in rises]+[("fall", x) for x in falls]
    time, minimum = numeric(spec["aggressor_sample_ps"]), numeric(spec["aggressor_min_v"])
    maximum = numeric(spec["aggressor_low_max_v"]) if falls else None
    if falls and maximum >= minimum:
        raise ValueError("Low-level ceiling must be below high-level floor")
    stop = numeric(cfg["observe_ps"])
    timing = {key: spec.get(key, 0) for key in sorted(optional)}
    if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in timing.values()):
        raise ValueError("Expected nonnegative finite setup, hold and peak jitter")
    before = timing["setup_ps"]+timing["jitter_peak_ps"]
    after = timing["hold_ps"]+timing["jitter_peak_ps"]
    start, end = time-before, time+after
    if start < 0 or end > stop:
        raise ValueError("Sampling window outside observation interval")
    cases, candidates = [], []
    baseline = None
    for resistance in resistors:
        group = []
        common = [[0, stop]]
        for edge, duration in edges:
            falling = edge == "fall"
            case = dict(cfg, source_ohm=resistance)
            case[edge+"_ps"] = duration
            report, deck, wave = simulate(case, run, edge)
            level = sample(wave, time)
            # Negate both voltage and threshold for the low-state upper bound.
            sign = -1 if falling else 1
            threshold = maximum if falling else minimum
            signed, at = window_minimum(wave, start, end, sign)
            extreme = sign*signed
            valid = valid_centers(wave, sign*threshold, before, after, stop, sign)
            common = intersect(common, valid)
            key = f"case-{len(cases)+1:03d}"
            item = dict(id=key, source_ohm=resistance, edge=edge,
                        rise_ps=None if falling else duration, fall_ps=duration if falling else None,
                        aggressor_far_v=level, window_start_ps=start, window_end_ps=end,
                        window_min_v=None if falling else extreme, window_min_ps=None if falling else at,
                        window_max_v=extreme if falling else None, window_max_ps=at if falling else None,
                        signal_margin_mv=sign*(extreme-threshold)*1000)
            for port in ("next", "fext"):
                for metric in ("peak_mv", "margin_mv", "total_over_ps", "over_at_end"):
                    item[port+"_"+metric] = report[port][metric]
            margins = {k: item[k+"_margin_mv"] for k in ("next", "fext", "signal")}
            item["limiting_check"] = min(margins, key=margins.get)
            item["worst_margin_mv"] = min(margins.values())
            item["passed"] = item["worst_margin_mv"] >= 0
            if not falling and resistance == cfg["source_ohm"] and duration == cfg["rise_ps"]:
                baseline = item
            cases.append(item)
            group.append(item)
            if folder:
                report["signal_window"] = dict(sample_ps=time, sample_v=level, start_ps=start, end_ps=end,
                                               required_v=threshold,
                                               valid_centers_ps=valid, **timing)
                metric = "maximum" if falling else "minimum"
                report["signal_window"][metric+"_v"] = extreme
                report["signal_window"][metric+"_ps"] = at
                report["sampled_status"] = "within" if item["passed"] else "over"
                save(folder/key, report, deck, wave)
        worst = min(group, key=lambda row: row["worst_margin_mv"])
        noise_ok = all(min(row["next_margin_mv"], row["fext_margin_mv"]) >= 0 for row in group)
        candidates.append(dict(source_ohm=resistance, worst_case=worst["id"],
                               noise_passed=noise_ok, common_signal_centers_ps=common,
                               worst_margin_mv=worst["worst_margin_mv"], limiting_check=worst["limiting_check"],
                               passed=all(row["passed"] for row in group)))
    candidates.sort(key=lambda row: (-row["worst_margin_mv"], row["source_ohm"]))
    if folder:
        with (folder/"cases.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(cases[0]))
            writer.writeheader()
            writer.writerows(cases)
    passed = candidates[0]["passed"]
    settings = dict(spec, source_ohm=resistors, rise_ps=rises, **timing)
    if falls:
        settings["fall_ps"] = falls
    return dict(run=run, model_source=cfg["model_source"], baseline_case=baseline["id"],
                sweep=settings, cases=cases, candidates=candidates,
                next_limit_mv=cfg["next_limit_mv"], fext_limit_mv=cfg["fext_limit_mv"],
                selected_ohm=candidates[0]["source_ohm"] if passed else None,
                sampled_status="within" if passed else "over")
