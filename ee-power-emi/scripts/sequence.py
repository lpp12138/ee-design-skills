"""Check sampled rail sequencing against explicit threshold and delay requirements."""
import argparse
import csv
from decimal import Decimal
from fractions import Fraction
import json
import math
from pathlib import Path

if __package__:
    from .sequence_off import below, intersect, longest, before_edge
else:
    from sequence_off import below, intersect, longest, before_edge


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


def transition(samples, rule, gap):
    """Bracket a single channel's edge duration without assuming linear ramps."""
    low, high = pair(rule["levels_v"])
    minimum, maximum = pair(rule["limits_s"])
    ppm = number(rule.get("timebase_ppm", 0))
    if low == high or minimum < 0 or not 0 <= ppm < 1_000_000:
        raise ValueError("Expected distinct thresholds, nonnegative duration and timebase error below 1e6 ppm")
    # Keep the original decimal thresholds. Fraction strings are not decimal literals.
    thresholds = rule["levels_v"] if rule["edge"] == "rise" else rule["levels_v"][::-1]
    (first, a), (last, b) = [event(samples, dict(rule, threshold_v=v), gap) for v in thresholds]
    reasons = sorted(set(first["reasons"] + last["reasons"]))
    row = dict(column=rule["column"], edge=rule["edge"], start=first, stop=last,
               duration_s=None, avg_slew_abs_v_s=None, margin_s=None, reasons=reasons,
               limits_s=[float(minimum), float(maximum)], status="unconfirmed")
    if reasons or a is None or b is None:
        return row
    scale = ppm/1_000_000
    lower = max(Fraction(0), b[0]-a[1])*(1-scale)
    upper = (b[1]-a[0])*(1+scale)
    if upper <= 0:
        raise ValueError("Inconsistent crossing order")
    span = high-low
    margin = min(lower-minimum, maximum-upper)
    row.update(duration_s=[float(lower), float(upper)], margin_s=float(margin),
               avg_slew_abs_v_s=[float(span/upper), float(span/lower) if lower else None])
    if upper < minimum or lower > maximum:
        row["status"] = "over"
    elif margin >= 0:
        row["status"] = "within"
    else:
        reasons.append("duration_uncertain")
    return row


def rail_bounds(trace, channel, error, slew):
    # Tighten the sample intervals using all earlier and later measurements.
    bounds = [[row[channel]-error, row[channel]+error] for _, row in trace]
    for order, step in ((range(1, len(trace)), 1), (range(len(trace)-2, -1, -1), -1)):
        for i in order:
            j = i-step
            span = slew*abs(trace[i][0]-trace[j][0])
            bounds[i][0] = max(bounds[i][0], bounds[j][0]-span)
            bounds[i][1] = min(bounds[i][1], bounds[j][1]+span)
            if bounds[i][0] > bounds[i][1]:
                return None
    return bounds


def peak(a, b, i, dt, sign):
    # Upper envelope of sign*(A-B). For each rail the minimum of the
    # cones from the two endpoints changes slope at most once.
    corners = {Fraction(0), dt}
    cones = []
    for (bounds, slope), direction in ((a, sign), (b, -sign)):
        side = 1 if direction == 1 else 0
        left, right = (direction*bounds[j][side] for j in (i, i+1))
        if slope:
            corners.add((right-left+slope*dt)/(2*slope))
        cones.append((left, right, slope))
    return max(sum(min(l+s*t, r+s*(dt-t)) for l, r, s in cones) for t in corners)


def window(samples, start, stop, gap):
    trace = [(t, row) for t, row in samples if start <= t <= stop]
    reasons = []
    if len(trace) < 2 or trace[0][0] != start or trace[-1][0] != stop:
        reasons.append("missing_window_edge")
    if any(b[0]-a[0] > gap for a, b in zip(trace, trace[1:])):
        reasons.append("sample_gap")
    return trace, reasons


def channel_errors(channel):
    error, timing, slew = (number(channel[k]) for k in ("error_v", "timing_error_s", "max_slew_v_s"))
    if min(error, timing, slew) < 0:
        raise ValueError("Expected nonnegative voltage errors, time errors and slew bounds")
    return error + timing*slew, slew


def ramp(samples, rule, gap):
    """Bound the maximum earlier-to-later reversal over a complete ramp window."""
    start, stop = pair(rule["window_s"])
    column, edge = name(rule["column"]), rule["edge"]
    limit = number(rule["max_reverse_v"])
    if start == stop or column == "time_s" or edge not in ("rise", "fall") or limit < 0:
        raise ValueError("Expected a voltage ramp, positive window and nonnegative reversal limit")
    error, slew = channel_errors(rule)
    trace, reasons = window(samples, start, stop, gap)
    bounds = rail_bounds(trace, column, error, slew)
    result = dict(column=column, edge=edge, samples=len(trace), max_reverse_v=float(limit),
                  effective_error_v=float(error), status="unconfirmed", incomplete=True,
                  reasons=reasons, reverse_range_v=None, margin_v=None, confirmed_pair_s=None)
    if bounds is None:
        reasons.append("inconsistent_slew:"+column)
        return result
    if len(trace) < 2:
        return result
    if edge == "fall":
        bounds = [(-hi, -lo) for lo, hi in bounds]
    # A prior sample's lower bound minus a later upper bound proves a reversal.
    prior, prior_time = bounds[0][0], trace[0][0]
    proven = possible = Fraction(0)
    peak_before = None
    for i in range(1, len(trace)):
        t = trace[i][0]
        low, high = bounds[i]
        if prior-high > proven:
            proven = prior-high
            result["confirmed_pair_s"] = [float(prior_time), float(t)]
        if low > prior:
            prior, prior_time = low, t
        span = slew*(t-trace[i-1][0])
        left_low, left_high = bounds[i-1]
        # Inside one interval, dropping by D consumes at least D of
        # variation. Reaching the endpoints consumes another D+low-left_high.
        same = min(span, (span+left_high-low)/2)
        trough = (left_low+low-span)/2
        possible = max(possible, same)
        if peak_before is not None:
            possible = max(possible, peak_before-trough)
        peak_here = (left_high+high+span)/2
        peak_before = peak_here if peak_before is None else max(peak_before, peak_here)
    possible = min(possible, slew*(trace[-1][0]-trace[0][0]))
    result.update(reverse_range_v=[float(proven), float(possible)], margin_v=float(limit-possible))
    if proven > limit:
        result["status"] = "over"
    elif possible > limit:
        reasons.append("possible_reversal")
    elif not reasons:
        result["status"] = "within"
    result["incomplete"] = bool(reasons)
    return result


def tracking(samples, rule, gap):
    start, stop = pair(rule["window_s"])
    low, high = pair(rule["limits_v"])
    channels = [rule["positive"], rule["negative"]]
    keys = [name(c["column"]) for c in channels]
    if start == stop or len(set(keys)) != 2 or "time_s" in keys:
        raise ValueError("Expected a positive tracking window and two distinct voltage channels")
    trace, reasons = window(samples, start, stop, gap)
    rails = []
    errors = []
    for c in channels:
        effective, slew = channel_errors(c)
        errors.append(float(effective))
        bounds = rail_bounds(trace, c["column"], effective, slew)
        if bounds is None:
            reasons.append("inconsistent_slew:"+c["column"])
        rails.append((bounds, slew))
    report = dict(positive=keys[0], negative=keys[1], effective_errors_v=errors,
                  samples=len(trace), reasons=reasons, status="unconfirmed", incomplete=True,
                  range_v=None, worst_interval_s=None, margin_v=None, violations=0,
                  first_violation_s=None, limits_v=[float(low), float(high)])
    if not trace or any(bounds is None for bounds, _ in rails):
        return report
    a, b = rails
    failed = [t for (t, _), p, n in zip(trace, a[0], b[0])
              if p[0]-n[1] > high or p[1]-n[0] < low]
    if failed:
        report.update(first_violation_s=float(failed[0]), violations=len(failed), status="over")
    if len(trace) < 2:
        return report
    minimum = maximum = worst = None
    for i in range(len(trace)-1):
        t0, t1 = trace[i][0], trace[i+1][0]
        lower = -peak(a, b, i, t1-t0, -1)
        upper = peak(a, b, i, t1-t0, 1)
        minimum = lower if minimum is None else min(minimum, lower)
        maximum = upper if maximum is None else max(maximum, upper)
        margin = min(lower-low, high-upper)
        if worst is None or margin < worst:
            worst = margin
            report["worst_interval_s"] = [float(t0), float(t1)]
    report.update(range_v=[float(minimum), float(maximum)], margin_v=float(worst),
                  incomplete=bool(reasons))
    if not failed:
        if worst < 0:
            reasons.append("possible_violation")
            report["incomplete"] = True
        if not reasons:
            report["status"] = "within"
    return report


def power_cycle(samples, rule, gap, events=None, crossings=None):
    start, stop = pair(rule["window_s"])
    minimum = number(rule["min_off_s"])
    ppm = number(rule.get("timebase_ppm", 0))
    if stop <= start or minimum <= 0 or not 0 <= ppm < 1_000_000:
        raise ValueError("Expected positive window and minimum off time, valid timebase ppm")
    trace, reasons = window(samples, start, stop, gap)
    rails = rule["rails"]
    columns = [name(c["column"]) for c in rails]
    if not columns or len(set(columns)) != len(columns) or "time_s" in columns:
        raise ValueError("Power cycle needs distinct voltage channels")
    result = dict(columns=columns, min_off_s=float(minimum), reasons=reasons, status="unconfirmed",
                  duration_s=None, guaranteed_window_s=None, possible_window_s=None, margin_s=None)
    edge = None
    if "before_event" in rule:
        ref = name(rule["before_event"])
        if not events or ref not in events or events[ref]["column"] in columns:
            raise ValueError("before_event requires a defined event on a separate control channel")
        edge = crossings[ref]
        result.update(before_event=ref, crossing_s=events[ref]["crossing_s"])
        if events[ref]["status"] != "within" or not edge:
            reasons.append("unconfirmed_control_edge")
        elif edge[0] < start or edge[1] > stop:
            reasons.append("edge_outside_cycle")
    common = [[(start, stop)], [(start, stop)]]
    for c in rails:
        channel = c["column"]
        limit = number(c["below_v"])
        error, slew = channel_errors(c)
        bounds = rail_bounds(trace, channel, error, slew)
        if bounds is None:
            reasons.append("inconsistent_slew:"+channel)
            continue
        if not bounds or min(bounds[0][0], bounds[-1][0]) <= limit:
            reasons.append("cycle_not_bracketed:"+channel)
        for i, guaranteed in enumerate((True, False)):
            common[i] = intersect(common[i], below(trace, bounds, slew, limit, guaranteed))
    if reasons:
        return result
    if edge is None:
        lower, certain = longest(common[0])
        upper, possible = longest(common[1])
    else:
        lower, certain, upper, possible = before_edge(*common, edge)
    lower *= 1-ppm/1_000_000
    upper *= 1+ppm/1_000_000
    result.update(duration_s=[float(lower), float(upper)], guaranteed_window_s=certain,
                  possible_window_s=possible, margin_s=float(lower-minimum))
    if lower >= minimum:
        result["status"] = "within"
    elif upper < minimum:
        result["status"] = "over"
    else:
        reasons.append("off_time_uncertain")
    return result


def valid_before(samples, rule, gap, events, crossings):
    """Require every rail to remain in its voltage window until release."""
    ref = name(rule["before_event"])
    rails = rule["rails"]
    columns = [name(c["column"]) for c in rails]
    if not columns or len(set(columns)) != len(columns) or "time_s" in columns:
        raise ValueError("Expected distinct rail channels")
    if ref not in events or events[ref]["column"] in columns:
        raise ValueError("Expected a separate release event")
    start, stop = pair(rule["window_s"])
    minimum = number(rule["min_valid_s"])
    scale = number(rule.get("timebase_ppm", 0))/1_000_000
    if start >= stop or minimum <= 0 or not 0 <= scale < 1:
        raise ValueError("Check release window, minimum time and timebase error")
    trace, reasons = window(samples, start, stop, gap)
    edge = crossings[ref]
    result = dict(before_event=ref, crossing_s=events[ref]["crossing_s"], columns=columns,
                  min_valid_s=float(minimum), reasons=reasons, status="unconfirmed",
                  duration_s=None, margin_s=None, rails=[])
    if events[ref]["status"] != "within" or not edge:
        reasons.append("unconfirmed_control_edge")
    elif edge[0] < start or edge[1] > stop:
        reasons.append("edge_outside_window")
    elif (edge[0]-start)*(1-scale) < minimum:
        reasons.append("insufficient_pretrigger")
    common = [[(start, stop)], [(start, stop)]]
    for c in rails:
        channel = c["column"]
        low, high = pair(c["limits_v"])
        if low == high:
            raise ValueError("Expected a nonempty voltage band")
        error, slew = channel_errors(c)
        bounds = rail_bounds(trace, channel, error, slew)
        if bounds is None:
            reasons.append("inconsistent_slew:"+channel)
            continue
        inverted = [(-hi, -lo) for lo, hi in bounds]
        runs = []
        for i, guaranteed in enumerate((True, False)):
            under = below(trace, bounds, slew, high, guaranteed, inclusive=True)
            above = below(trace, inverted, slew, -low, guaranteed, inclusive=True)
            runs.append(intersect(under, above))
            common[i] = intersect(common[i], runs[i])
        if not reasons:
            lo, _, hi, _ = before_edge(*runs, edge)
            result["rails"].append(dict(column=channel, limits_v=[float(low), float(high)],
                duration_s=[float(lo*(1-scale)), float(hi*(1+scale))],
                clipped_at_start=bool(runs[1] and runs[1][0][0] == start and runs[1][0][1] >= edge[0])))
    if reasons:
        result["rails"] = []
        return result
    lower, certain, upper, possible = before_edge(*common, edge)
    lower *= 1-scale
    upper *= 1+scale
    result.update(duration_s=[float(lower), float(upper)], guaranteed_window_s=certain,
                  possible_window_s=possible, margin_s=float(lower-minimum),
                  clipped_at_start=bool(common[1] and common[1][0][0] == start and common[1][0][1] >= edge[0]))
    if lower >= minimum:
        result["status"] = "within"
    elif upper < minimum:
        result["status"] = "over"
    else:
        reasons.append("valid_time_uncertain")
    return result


def unique(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate JSON field or event name")
    return values


def analyze(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal, object_pairs_hook=unique)
    specs = cfg.get("events", {})
    rules = cfg.get("delays", [])
    tracks = cfg.get("tracking", [])
    ramps = cfg.get("ramps", [])
    transitions = cfg.get("transitions", [])
    cycles = cfg.get("power_cycles", [])
    releases = cfg.get("valid_before", [])
    gap = number(cfg["max_gap_s"])
    if (not isinstance(specs, dict) or not isinstance(rules, list) or not isinstance(tracks, list)
            or not isinstance(ramps, list) or not isinstance(transitions, list)
            or not isinstance(cycles, list) or not isinstance(releases, list)
            or not (rules or tracks or ramps or transitions or cycles or releases) or gap <= 0):
        raise ValueError("Expected at least one sequence check and positive max_gap_s")
    source = path.parent/name(cfg["csv"])
    columns = {name(s["column"]) for s in specs.values()}
    columns.update(name(rule[key]["column"]) for rule in tracks for key in ("positive", "negative"))
    columns.update(name(rule["column"]) for rule in ramps + transitions)
    for cycle in cycles + releases:
        if not isinstance(cycle["rails"], list):
            raise ValueError("Expected a list of rails")
        columns.update(name(c["column"]) for c in cycle["rails"])
    samples = read_trace(source, columns)
    durations = [transition(samples, rule, gap) for rule in transitions]
    ramp_checks = [ramp(samples, rule, gap) for rule in ramps]
    tracking_checks = [tracking(samples, rule, gap) for rule in tracks]
    events, bounds, checks = {}, {}, []
    for key, spec in specs.items():
        events[name(key)], bounds[key] = event(samples, spec, gap)
    valid_checks = [valid_before(samples, rule, gap, events, bounds) for rule in releases]
    off_checks = [power_cycle(samples, rule, gap, events, bounds) for rule in cycles]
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
    states = [x["status"] for x in [*events.values(), *checks, *tracking_checks, *ramp_checks, *durations, *off_checks, *valid_checks]]
    incomplete = "unconfirmed" in states or any(
        set(e["reasons"])-{"recrossed"} for e in events.values())
    incomplete |= any(t["incomplete"] for t in tracking_checks + ramp_checks)
    criteria = {key: value for key, value in cfg.items() if key != "csv"}
    return dict(criteria=criteria, file=source.name, max_gap_s=float(gap), events=events, delays=checks,
                tracking=tracking_checks, ramps=ramp_checks, transitions=durations, power_cycles=off_checks,
                valid_before=valid_checks,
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
