"""Single-pole scope response to a piecewise-linear tip waveform, sampled relative to the edge."""
from bisect import bisect_right
from fractions import Fraction
from itertools import combinations
import csv
import math


def advance(y, start, slope, duration, tau):
    """Exact response to one linear ramp with initial output y."""
    ratio = duration/tau
    decay = -math.expm1(-ratio)
    # Avoid cancellation of the ramp term on short adaptive steps.
    ramp = (duration*ratio*(.5-ratio/6+ratio*ratio/24) if ratio < 1e-4
            else duration-tau*decay)
    return y+(start-y)*decay+slope*ramp


def over_intervals(t0, t1, a, y, slope, tau, knots, limit):
    """Find both polarities on monotone pieces of a filtered ramp after trigger."""
    for (left, low), (right, high) in zip(knots, knots[1:]):
        if t0+right <= 0 or max(abs(low), abs(high)) <= limit:
            continue
        for sign in (1, -1):
            first, last = sign*low > limit, sign*high > limit
            if not first and not last:
                continue
            start, end = left, right
            if first != last:
                lo, hi = left, right
                for _ in range(55):
                    mid = (lo+hi)/2
                    if (sign*advance(y, a, slope, mid, tau) > limit) == first:
                        lo = mid
                    else:
                        hi = mid
                if first:
                    end = (lo+hi)/2
                else:
                    start = (lo+hi)/2
            if t0+end > 0:
                # Keep shared knots exact. Equality with the limit breaks a pulse.
                yield max(0., t0+start), t1 if end == knots[-1][0] else t0+end, first


def coverage(intervals, period, stop):
    """Project time intervals onto one sample period. Endpoints have zero measure."""
    spans = []
    for start, end in intervals:
        if end-start >= period:
            spans = [(0., period)]
            break
        a, b = start % period, end % period
        if a > b:
            spans.extend([(a, period), (0., b)])
        else:
            spans.append((a, b))
    merged = []
    for a, b in sorted(spans):
        if a == b:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    available = min(stop, period)
    width = math.fsum(b-a for a, b in merged)
    return dict(period_ps=period, detected_windows_ps=merged, detected_ps=width,
                below_or_equal_ps=max(0., available-width), no_sample_ps=period-available)


def grid_size(period, resolution):
    tick = Fraction(str(resolution))
    span = Fraction(str(period))/tick
    slots = math.ceil(span)
    # Do not count a rounded copy of the next period as another trigger tick.
    if 1 < slots <= 1024 and math.isclose(float((slots-1)*tick), period, rel_tol=1e-15):
        slots -= 1
    return slots


def grid_offsets(period, count, resolution):
    """Snap evenly spaced targets to distinct hardware ticks in one period."""
    tick = Fraction(str(resolution))
    span = Fraction(str(period))/tick
    slots = grid_size(period, resolution)
    if count > slots:
        return []
    offsets = []
    for i in range(count):
        nearest = math.floor(i*span/count + Fraction(1, 2))
        # Leave a tick for each remaining capture, including on partial grids.
        position = max(i, min(nearest, slots-count+i))
        offsets.append(float(position*tick))
    return offsets


def offset_sets(period, resolution, budget, exhaustive):
    slots = grid_size(period, resolution)
    counts = range(1, min(budget, slots)+1)
    if not exhaustive or budget == 1:
        for count in counts:
            yield grid_offsets(period, count, resolution)
        return
    # Translation of all offsets preserves every phase width. Subtracting
    # the minimum tick also preserves grid alignment on partial periods.
    if sum(math.comb(slots-1, n-1) for n in counts) > 512:
        raise ValueError("Exhaustive search exceeds 512 offset sets. Reduce max_acquisitions or use a coarser step")
    tick = Fraction(str(resolution))
    ticks = [float(i*tick) for i in range(1, slots)]
    for count in counts:
        for rest in combinations(ticks, count-1):
            yield [0., *rest]


def shifted_width(windows, offsets, period):
    """Union of initial phases seen by any of the requested acquisitions."""
    shifted = ((a-x, b-x) for x in offsets for a, b in windows)
    return min(period, coverage(shifted, period, period)["detected_ps"])


def repeat_scan(info, budget, error=0., pulses=None, resolution=None, exhaustive=False):
    """Fold exact uniform offsets or project each hardware offset individually."""
    period = info["period_ps"]
    available = period-info["no_sample_ps"]
    # A single pulse must contain the entire timing uncertainty interval.
    # Shrink before modulo projection so fragments across period boundaries
    # stay connected, while distinct pulses cannot bridge a threshold touch.
    safe = info["detected_windows_ps"]
    if error:
        safe = [(a+error, b-error) for a, b in pulses if b-a > 2*error]
    if resolution is not None:
        safe = coverage(safe, period, period)["detected_windows_ps"]
    trials = []
    if resolution is not None:
        for offsets in offset_sets(period, resolution, budget, exhaustive):
            count = len(offsets)
            step = period/count
            width = shifted_width(info["detected_windows_ps"], offsets, period)
            sampled = shifted_width([(0., available)], offsets, period)
            guarded = shifted_width(safe, offsets, period) if error else width
            trials.append(dict(offset_error_ps=error, offset_step_ps=resolution, offsets_ps=offsets,
                               unprotected_ps=period-guarded, count=count,
                               spacing_ps=step if all(math.isclose(x, i*step, rel_tol=1e-15)
                                                      for i, x in enumerate(offsets)) else None,
                               detected_ps=width, no_sample_ps=period-sampled,
                               below_or_equal_ps=max(0., sampled-width), uncovered_ps=period-width))
        return trials
    for count in range(1, budget+1):
        step = period/count
        folded = coverage(info["detected_windows_ps"], step, step)
        width = folded["detected_ps"]
        # Integrate over all N identical cells, keeping short records separate.
        empty = count*max(0., step-available)
        missed = count*max(0., min(step, available)-width)
        guarded = coverage(safe, step, step)["detected_ps"] if error else width
        residual = count*max(0., step-guarded) if error else empty+missed
        trials.append(dict(offset_error_ps=error, unprotected_ps=residual,
                           offsets_ps=[i*step for i in range(count)],
                           count=count, spacing_ps=step, detected_ps=min(period, count*width),
                           no_sample_ps=empty, below_or_equal_ps=missed, uncovered_ps=empty+missed))
    return trials


def capture_plan(cases):
    """Choose one repeat count per port across all cases with detectable excursions."""
    plans = {}
    for port in ("victim_near", "victim_far"):
        scans = [(case["id"], case["probe_readings"][port]["scope"]["repeat_scan"])
                 for case in cases if "repeat_scan" in
                 (case.get("probe_readings") or {}).get(port, {}).get("scope", {})]
        if not scans:
            continue
        active = [(key, scan) for key, scan in scans if scan[0]["detected_ps"] > 0]
        plan = dict(no_detectable_window=[key for key, scan in scans if not scan[0]["detected_ps"]],
                    evaluated_cases=[key for key, _ in active], recommended=None)
        plans[port] = plan
        if not active:
            continue
        plan["offset_step_ps"] = active[0][1][0].get("offset_step_ps")
        plan["offset_error_ps"] = active[0][1][0]["offset_error_ps"]
        plan["no_protected_window"] = [key for key, scan in active
                                       if scan[0]["unprotected_ps"] >= scan[0]["spacing_ps"]]
        viable = [(key, scan) for key, scan in active if key not in plan["no_protected_window"]]
        options = []
        for i in range(len(active[0][1])):
            key, scan = max(active, key=lambda pair: pair[1][i]["uncovered_ps"])
            protected_key, guarded = max(active, key=lambda pair: pair[1][i]["unprotected_ps"])
            trial = scan[i]
            options.append(dict(count=trial["count"], offsets_ps=trial["offsets_ps"], worst_case=key, spacing_ps=trial["spacing_ps"],
                                viable_worst_ps=max((s[i]["unprotected_ps"] for _, s in viable), default=None),
                                worst_unprotected_ps=guarded[i]["unprotected_ps"],
                                worst_unprotected_case=protected_key,
                                worst_uncovered_ps=trial["uncovered_ps"]))
        plan["candidate_count"] = len(options)
        plan["options"] = options
        if not viable:
            continue
        best = min(options, key=lambda r: (r["viable_worst_ps"], r["count"], r["offsets_ps"]))
        plan["recommended"] = dict(best)
    return plans


def capture(rows, column, scope, limit=None, writer=None, port=None):
    optional = {"exhaustive", "max_acquisitions", "offset_error_ps", "offset_step_ps"}
    required = {"bandwidth_ghz", "sample_gsps", "phases_ps"}
    if not isinstance(scope, dict) or set(scope)-optional != required:
        raise ValueError("Expected bandwidth_ghz, sample_gsps and phases_ps")
    exhaustive = scope.get("exhaustive", False)
    if type(exhaustive) is not bool or (exhaustive and "offset_step_ps" not in scope):
        raise ValueError("exhaustive must be boolean and requires offset_step_ps when enabled")
    resolution = scope.get("offset_step_ps")
    if "offset_step_ps" in scope and (type(resolution) not in (int, float) or
            not 0 < resolution < math.inf or "max_acquisitions" not in scope):
        raise ValueError("offset_step_ps requires max_acquisitions and a positive finite step")
    error = scope.get("offset_error_ps", 0.)
    if (type(error) not in (int, float) or not 0 <= error < math.inf or
            ("offset_error_ps" in scope and "max_acquisitions" not in scope)):
        raise ValueError("offset_error_ps requires max_acquisitions and a finite nonnegative bound")
    budget = scope.get("max_acquisitions", 1)
    if type(budget) is not int or not 1 <= budget <= 32:
        raise ValueError("max_acquisitions must be an integer from 1 to 32")
    if "max_acquisitions" in scope and limit is None and writer is None:
        raise ValueError("Repeat planning requires a victim probe with a noise limit")
    bw, rate, phases = (scope[k] for k in ("bandwidth_ghz", "sample_gsps", "phases_ps"))
    if any(type(x) not in (int, float) or not 0 < x < math.inf for x in (bw, rate)):
        raise ValueError("Expected positive finite scope bandwidth and sample rate")
    tau, period = 1000/(2*math.pi*bw), 1000/rate
    if not all(0 < value < math.inf for value in (tau, period)):
        raise ValueError("Scope time constants must be finite and positive")
    if (not isinstance(phases, list) or not phases or
            any(type(x) not in (int, float) or not 0 <= x < period for x in phases) or
            len(set(phases)) != len(phases)):
        raise ValueError("Use distinct phase offsets in [0, sample period)")
    stop = rows[-1][0]
    if max(phases) > stop or len(phases)*(1+stop/period) > 1000000:
        raise ValueError("Expected 1 to 1000000 scope samples within the observation interval")

    times = [r[0] for r in rows]
    values = [r[column] for r in rows]
    response = [values[0]]
    intervals = []
    peak, at = response[0], times[0]
    for i in range(len(rows)-1):
        a, b = values[i], values[i+1]
        dt = times[i+1]-times[i]
        slope = (b-a)/dt
        y = response[-1]
        knots = [(0., y)]
        # A stationary point occurs where the filtered output meets the input.
        if slope and (y-a)*slope > 0:
            turn = tau*math.log1p((y-a)/(slope*tau))
            if 0 < turn < dt:
                knots.append((turn, a+slope*turn))
                if abs(a+slope*turn) > abs(peak):
                    peak, at = a+slope*turn, times[i]+turn
        result = advance(y, a, slope, dt, tau)
        if limit is not None:
            knots.append((dt, result))
            for start, end, joins in over_intervals(times[i], times[i+1], a, y, slope, tau, knots, limit):
                if joins and intervals and intervals[-1][1] == start:
                    intervals[-1] = (intervals[-1][0], end)
                else:
                    intervals.append((start, end))
        response.append(result)
        if abs(result) > abs(peak):
            peak, at = result, times[i+1]

    scans = []
    for phase in phases:
        best = None
        count = 0
        while True:
            t = phase+count*period
            if t > stop and not math.isclose(t, stop, rel_tol=1e-12):
                break
            t = min(t, stop)
            i = min(len(rows)-2, bisect_right(times, t)-1)
            slope = (values[i+1]-values[i])/(times[i+1]-times[i])
            value = advance(response[i], values[i], slope, t-times[i], tau)
            if writer:
                writer.writerow([port, phase, count, t, value])
            if best is None or abs(value) > abs(best[0]):
                best = value, t
            count += 1
        scans.append(dict(phase_ps=phase, count=count, peak_mv=best[0], peak_ps=best[1]))
    summary = dict(filtered_peak_mv=peak, filtered_peak_ps=at, phases=scans,
                   min_abs_peak_mv=min(abs(r["peak_mv"]) for r in scans),
                   max_abs_peak_mv=max(abs(r["peak_mv"]) for r in scans))
    if limit is not None:
        summary["phase_coverage"] = coverage(intervals, period, stop)
        if "max_acquisitions" in scope:
            summary["repeat_scan"] = repeat_scan(summary["phase_coverage"], budget, error, intervals, resolution, exhaustive)
        summary["filtered_over"] = abs(peak) > limit
        summary["over_phases_ps"] = [s["phase_ps"] for s in scans if abs(s["peak_mv"]) > limit]
    return summary


def write_samples(path, report, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["port", "phase_ps", "index", "time_ps", "scope_mv"])
        index = 6+int("pin_min_v" in report)+2*int("boundary" in report)
        for port in report["probe_readings"]:
            spec = report["model"]["probes"][port]
            if "scope" in spec:
                capture(rows, index, spec["scope"], writer=writer, port=port)
            index += 2
