"""Compare source resistances across both edge polarities and required transition times."""
from bisect import bisect_left
from itertools import product
import csv
import json
import math


def sample(rows, time, column=2):
    i = bisect_left(rows, time, key=lambda row: row[0])
    if i == len(rows):
        if math.isclose(time, rows[-1][0], rel_tol=1e-10):
            return rows[-1][column]
        raise ValueError("Sample outside transient")
    if rows[i][0] == time:
        return rows[i][column]
    if not i:
        raise ValueError("Sample outside transient")
    a, b = rows[i-1], rows[i]
    return a[column]+(b[column]-a[column])*(time-a[0])/(b[0]-a[0])


def window_minimum(rows, start, end, sign=1, column=2):
    # A linear segment takes its minimum at an endpoint. Include both cuts.
    best = (sign*sample(rows, start, column), start)
    i = bisect_left(rows, start, key=lambda row: row[0])
    while i < len(rows) and rows[i][0] < end:
        best = min(best, (sign*rows[i][column], rows[i][0]))
        i += 1
    return min(best, (sign*sample(rows, end, column), end))


def valid_centers(rows, minimum, before, after, stop, sign=1, column=2):
    """Erode continuous high intervals by the required margins on either side."""
    windows = []
    t, v = rows[0][0], sign*rows[0][column]
    start = t if v >= minimum else None

    def add(end):
        a, b = max(0, start)+before, min(stop, end)-after
        if a <= b:
            windows.append([a, b])

    for row in rows[1:]:
        time, value = row[0], sign*row[column]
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


def resistance_cases(nominal, driver):
    if not driver:
        yield None
        return
    fraction = driver["tolerance_pct"]/100
    values = sorted({nominal*(1-fraction), nominal, nominal*(1+fraction)})
    for actual in values:
        yield dict(driver, series_ohm=nominal, actual_series_ohm=actual,
                   source_high_ohm=actual+driver["driver_high_ohm"],
                   source_low_ohm=actual+driver["driver_low_ohm"])


def feed_positions(feed, numeric):
    fields = {"length_mm", "z0_ohm", "ps_per_mm", "installed_mm", "positions_mm"}
    if not isinstance(feed, dict) or set(feed)-{"tail_mm"} != fields:
        raise ValueError("Expected feed length_mm, z0_ohm, ps_per_mm, installed_mm and positions_mm")
    total = numeric(feed["length_mm"])
    speed = numeric(feed["ps_per_mm"])
    impedance = numeric(feed["z0_ohm"])
    installed = numeric(feed["installed_mm"], True)
    tail = numeric(feed.get("tail_mm", 0), True)
    values = feed["positions_mm"]
    if not isinstance(values, list) or not values:
        raise ValueError("Expected a nonempty array of feed positions")
    positions = {numeric(v, True) for v in values}
    if len(positions) != len(values) or max(positions | {installed}) > total:
        raise ValueError("Positions must be distinct distances within the feed")
    return [dict(position_mm=x, feed_mm=total, feed_z0_ohm=impedance,
                 lead_ps=x*speed, post_ps=(total-x)*speed, tail_mm=tail, tail_ps=tail*speed)
            for x in sorted(positions | {installed})]


def sweep(cfg, run, spec, folder, simulate, save):
    def numeric(x, zero=False):
        if type(x) not in (float, int) or not math.isfinite(x) or x < 0 or (not zero and x == 0):
            raise ValueError("Invalid resistance or sweep setting")
        return float(x)

    def axis(name):
        values = spec[name]
        if not isinstance(values, list) or not values:
            raise ValueError(f"Expected nonempty array for {name}")
        numbers = [numeric(v, name == "series_ohm") for v in values]
        if len(set(numbers)) != len(values):
            raise ValueError(f"Repeated value in {name}")
        # A proposed grid must never erase the original operating point.
        return sorted(set(numbers) | ({numeric(cfg[name])} if name in cfg else set()))

    series_mode = isinstance(spec, dict) and "series_ohm" in spec
    axis_name = "series_ohm" if series_mode else "source_ohm"
    driver_keys = {"driver_high_ohm", "driver_low_ohm", "tolerance_pct"}
    required = {"rise_ps", axis_name, "aggressor_sample_ps", "aggressor_min_v"}
    if series_mode:
        required.update(driver_keys)
    optional = {"setup_ps", "hold_ps", "jitter_peak_ps"}
    positions = [{}]
    if series_mode and "feed" in spec:
        required.add("feed")
        positions = feed_positions(spec["feed"], numeric)
    fall_keys = {"fall_ps", "aggressor_low_max_v"}
    if not isinstance(spec, dict) or not required <= set(spec) <= required | optional | fall_keys:
        raise ValueError("Specify either source_ohm or series_ohm with driver_high_ohm, driver_low_ohm and tolerance_pct, plus timing and thresholds")
    if set(spec) & fall_keys and not fall_keys <= set(spec):
        raise ValueError("Provide fall_ps and aggressor_low_max_v together")
    resistors, rises = axis(axis_name), axis("rise_ps")
    installed = numeric(cfg["source_ohm"])
    driver = None
    if series_mode:
        driver = {k: numeric(spec[k], k == "tolerance_pct") for k in sorted(driver_keys)}
        if driver["tolerance_pct"] >= 100:
            raise ValueError("Resistor tolerance must be below 100 percent")
        installed -= driver["driver_high_ohm"]
        if installed < 0:
            raise ValueError("Base source_ohm must include at least the high-state driver resistance")
        installed = next((r for r in resistors if math.isclose(r, installed, abs_tol=1e-12)), installed)
        resistors = sorted(set(resistors+[installed]))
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
    for resistance, position in product(resistors, positions):
        group = []
        common = [[0, stop]]
        corners = resistance_cases(resistance, driver)
        for corner, (edge, duration) in product(corners, edges):
            if position:
                corner = dict(corner, **position)
            falling = edge == "fall"
            case = dict(cfg, source_ohm=resistance if not corner else corner["source_high_ohm"])
            case[edge+"_ps"] = duration
            report, deck, wave = simulate(case, run, edge, corner)
            column = -1 if position.get("tail_ps") else 2
            level = sample(wave, time, column)
            # Negate both voltage and threshold for the low-state upper bound.
            sign = -1 if falling else 1
            threshold = maximum if falling else minimum
            signed, at = window_minimum(wave, start, end, sign, column)
            extreme = sign*signed
            valid = valid_centers(wave, sign*threshold, before, after, stop, sign, column)
            common = intersect(common, valid)
            key = f"case-{len(cases)+1:03d}"
            item = dict(id=key, edge=edge,
                        rise_ps=None if falling else duration, fall_ps=duration if falling else None,
                        aggressor_far_v=sample(wave, time), receiver_v=level,
                        sample_node=report["sample_node"], window_start_ps=start, window_end_ps=end,
                        window_min_v=None if falling else extreme, window_min_ps=None if falling else at,
                        window_max_v=extreme if falling else None, window_max_ps=at if falling else None,
                        signal_margin_mv=sign*(extreme-threshold)*1000)
            item[axis_name] = resistance
            if corner:
                item.update(corner)
            if position:
                item.update(pin_min_v=report["pin_min_v"], pin_max_v=report["pin_max_v"])
            for port in ("next", "fext"):
                if "boundary" in report:
                    item["boundary_"+port+"_mv"] = report["boundary"][port]["peak_mv"]
                for metric in ("peak_mv", "margin_mv", "total_over_ps", "over_at_end"):
                    item[port+"_"+metric] = report[port][metric]
            margins = {k: item[k+"_margin_mv"] for k in ("next", "fext", "signal")}
            item["limiting_check"] = min(margins, key=margins.get)
            item["worst_margin_mv"] = min(margins.values())
            item["passed"] = item["worst_margin_mv"] >= 0
            nominal = not corner or corner["actual_series_ohm"] == resistance
            original = not position or position["position_mm"] == spec["feed"]["installed_mm"]
            if original and nominal and not falling and resistance == installed and duration == cfg["rise_ps"]:
                baseline = item
            if "probe_readings" in report:
                item["probe_readings"] = report["probe_readings"]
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
        candidates.append(dict({axis_name: resistance}, **position, worst_case=worst["id"],
                               noise_passed=noise_ok, common_signal_centers_ps=common,
                               worst_margin_mv=worst["worst_margin_mv"], limiting_check=worst["limiting_check"],
                               passed=all(row["passed"] for row in group)))
    candidates.sort(key=lambda row: (-row["worst_margin_mv"], row[axis_name], row.get("position_mm", 0)))
    if folder:
        with (folder/"cases.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(cases[0]))
            writer.writeheader()
            for case in cases:
                fields = dict(case)
                if "probe_readings" in case:
                    fields["probe_readings"] = json.dumps(case["probe_readings"], allow_nan=False)
                writer.writerow(fields)
    passed = candidates[0]["passed"]
    settings = dict(spec, rise_ps=rises, **timing)
    settings[axis_name] = resistors
    if falls:
        settings["fall_ps"] = falls
    extra = {}
    if "feed" in spec:
        settings["feed"] = dict(spec["feed"], positions_mm=[p["position_mm"] for p in positions])
        extra["selected_position_mm"] = candidates[0]["position_mm"] if passed else None
    selected = "selected_series_ohm" if series_mode else "selected_ohm"
    return dict(run=run, model_source=cfg["model_source"], baseline_case=baseline["id"],
                sweep=settings, cases=cases, candidates=candidates,
                next_limit_mv=cfg["next_limit_mv"], fext_limit_mv=cfg["fext_limit_mv"],
                selection_axis=axis_name, **extra, **{selected: candidates[0][axis_name] if passed else None},
                sampled_status="within" if passed else "over")
