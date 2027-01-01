"""Compare source resistances across all required step rise times."""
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


def window_minimum(rows, start, end):
    # A linear segment takes its minimum at an endpoint. Include both cuts.
    best = (sample(rows, start), start)
    i = bisect_left(rows, start, key=lambda row: row[0])
    while i < len(rows) and rows[i][0] < end:
        best = min(best, (rows[i][2], rows[i][0]))
        i += 1
    return min(best, (sample(rows, end), end))


def valid_centers(rows, minimum, before, after, stop):
    """Erode continuous high intervals by the required margins on either side."""
    windows = []
    t, v = rows[0][0], rows[0][2]
    start = t if v >= minimum else None

    def add(end):
        a, b = max(0, start)+before, min(stop, end)-after
        if a <= b:
            windows.append([a, b])

    for row in rows[1:]:
        time, value = row[0], row[2]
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
        return sorted(set(numbers) | {numeric(cfg[name])})

    required = {"rise_ps", "source_ohm", "aggressor_sample_ps", "aggressor_min_v"}
    optional = {"setup_ps", "hold_ps", "jitter_peak_ps"}
    if not isinstance(spec, dict) or not required <= set(spec) <= required | optional:
        raise ValueError("Specify rise_ps, source_ohm, aggressor_sample_ps and aggressor_min_v")
    resistors, edges = axis("source_ohm"), axis("rise_ps")
    time, minimum = numeric(spec["aggressor_sample_ps"]), numeric(spec["aggressor_min_v"])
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
        for rise in edges:
            case = dict(cfg, rise_ps=rise, source_ohm=resistance)
            report, deck, wave = simulate(case, run)
            level = sample(wave, time)
            low, at = window_minimum(wave, start, end)
            valid = valid_centers(wave, minimum, before, after, stop)
            common = intersect(common, valid)
            key = f"case-{len(cases)+1:03d}"
            item = dict(id=key, source_ohm=resistance, rise_ps=rise, aggressor_far_v=level,
                        window_start_ps=start, window_end_ps=end, window_min_v=low, window_min_ps=at,
                        signal_margin_mv=(low-minimum)*1000)
            for port in ("next", "fext"):
                for metric in ("peak_mv", "margin_mv", "total_over_ps", "over_at_end"):
                    item[port+"_"+metric] = report[port][metric]
            margins = {k: item[k+"_margin_mv"] for k in ("next", "fext", "signal")}
            item["limiting_check"] = min(margins, key=margins.get)
            item["worst_margin_mv"] = min(margins.values())
            item["passed"] = item["worst_margin_mv"] >= 0
            if resistance == cfg["source_ohm"] and rise == cfg["rise_ps"]:
                baseline = item
            cases.append(item)
            group.append(item)
            if folder:
                report["signal_window"] = dict(sample_ps=time, sample_v=level, start_ps=start, end_ps=end,
                                               minimum_v=low, minimum_ps=at, required_v=minimum,
                                               valid_centers_ps=valid, **timing)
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
    return dict(run=run, model_source=cfg["model_source"], baseline_case=baseline["id"],
                sweep=dict(spec, source_ohm=resistors, rise_ps=edges, **timing), cases=cases, candidates=candidates,
                next_limit_mv=cfg["next_limit_mv"], fext_limit_mv=cfg["fext_limit_mv"],
                selected_ohm=candidates[0]["source_ohm"] if passed else None,
                sampled_status="within" if passed else "over")
