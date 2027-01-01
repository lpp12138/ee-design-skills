"""Check sampled ADC pin voltage over pre-sample intervals without filling trace gaps."""
from bisect import bisect_left, bisect_right
import csv
from decimal import Decimal
import math


def read_waveform(path):
    times, values = [], []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = stream.readline().strip()
        if header == "time_s,pin_v":
            rows = csv.reader(stream)
        elif header.split() == ["time", "v(pin)"]:
            rows = (line.split() for line in stream)
        else:
            raise ValueError("Expected time_s,pin_v or ngspice time v(pin)")
        for t, v in rows:
            t, v = Decimal(t), Decimal(v)
            if not math.isfinite(float(t)) or not math.isfinite(float(v)) or (times and t <= times[-1]):
                raise ValueError("Expected finite pin readings and strictly increasing time")
            times.append(t)
            values.append(v)
    if len(times) < 2:
        raise ValueError("Need at least two pin waveform points")
    return times, values


def window(times, values, left, right, target, max_gap):
    """Use raw samples and interpolated endpoints of adequately covered intervals."""
    first = bisect_left(times, left)
    stop = bisect_right(times, right)
    gaps = []
    if left < times[0] or right > times[-1]:
        gaps.append("outside_trace")
    points = [(times[k], values[k]) for k in range(first, stop)]
    for k in range(max(0, first-1), min(stop, len(times)-1)):
        a, b = times[k], times[k+1]
        if a >= right or b <= left:
            continue
        if b-a > max_gap:
            if "sampling_gap" not in gaps:
                gaps.append("sampling_gap")
            continue
        for t in (left, right):
            if a < t < b:
                points.append((t, values[k]+(values[k+1]-values[k])*(t-a)/(b-a)))
    worst = max(points, key=lambda point: abs(point[1]-target), default=None)
    return worst, gaps


def check(records, settings, issues):
    path, duration, limit, max_gap = settings
    times, values = read_waveform(path)
    rejected = set()
    peak, worst = None, None
    failures = missing = total = 0
    for key, (start, samples) in records.items():
        direction, target = key
        for sample in samples:
            total += 1
            left = sample-duration
            if left < start:
                point, gaps = None, ["before_step"]
            else:
                point, gaps = window(times, values, left, sample, target, max_gap)
            detail = dict(direction=direction, input_v=float(target), sample_s=float(sample),
                          window_start_s=float(left))
            if point:
                t, v = point
                error = abs(v-target)
                detail.update(at_s=float(t), pin_v=float(v), error_v=float(error),
                              margin_v=float(limit-error))
                if peak is None or error > peak:
                    peak, worst = error, detail
                if error > limit:
                    failures += 1
                    rejected.add(key)
                    issues.append(dict(detail, reason="pin_outside_band"))
            if gaps:
                missing += 1
                rejected.add(key)
                issues.append(dict(detail, reason="pin_coverage", gaps=gaps))
    summary = dict(source_path=str(path), window_s=float(duration), band_v=float(limit),
                   max_gap_s=float(max_gap), windows=total, outside_windows=failures,
                   incomplete_windows=missing, rejected_steps=len(rejected), worst=worst)
    return summary, rejected
