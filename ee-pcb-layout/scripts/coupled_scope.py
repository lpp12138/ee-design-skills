"""Single-pole scope response to a piecewise-linear tip waveform, sampled relative to the edge."""
from bisect import bisect_right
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


def over_intervals(t0, a, y, slope, tau, knots, limit):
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
                yield max(0., t0+start), t0+end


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


def capture(rows, column, scope, limit=None, writer=None, port=None):
    if not isinstance(scope, dict) or set(scope) != {"bandwidth_ghz", "sample_gsps", "phases_ps"}:
        raise ValueError("Expected bandwidth_ghz, sample_gsps and phases_ps")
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
            intervals.extend(over_intervals(times[i], a, y, slope, tau, knots, limit))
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
