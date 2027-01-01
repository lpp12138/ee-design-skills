"""Validate source-side DC connection waveforms before driving ngspice."""
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
import math


def prepare(case, directory, traces, validate):
    if not isinstance(case, dict) or "source_trace" not in case:
        return case
    if "source_v" in case or "rise_us" in case:
        raise ValueError("Use either a linear ramp or source_trace")
    spec = case["source_trace"]
    validate(spec, "max_gap_ns settled_us settled_span_v", ("csv",))
    if not isinstance(spec["csv"], str) or not spec["csv"].strip():
        raise ValueError("Expected source_trace.csv path")
    path = directory / spec["csv"]
    raw = path.read_bytes()
    reader = csv.reader(StringIO(raw.decode("utf-8-sig")), strict=True)
    if next(reader, None) != ["time_s", "source_v"]:
        raise ValueError("Expected time_s,source_v header")
    points = []
    max_gap = Decimal(0)
    allowed = Decimal(str(spec["max_gap_ns"]))
    for row in reader:
        try:
            t, v = map(Decimal, row)
        except (ValueError, InvalidOperation) as exc:
            raise ValueError(f"Invalid source trace at row {reader.line_num}") from exc
        if not all(math.isfinite(float(x)) for x in (t, v)) or v < 0:
            raise ValueError("Require finite time and nonnegative finite source voltage")
        if not points:
            if t or v:
                raise ValueError("Source trace must start at zero seconds and zero volts")
        else:
            gap = (t-points[-1][0])*10**9
            if float(t) <= float(points[-1][0]) or gap > allowed:
                raise ValueError(f"Non-increasing time or excessive gap at row {reader.line_num}")
            max_gap = max(max_gap, gap)
        points.append((t,v))
        if len(points) > 20000:
            raise ValueError("Source trace exceeds 20000 samples")
    if len(points) < 3 or not points[-1][1]:
        raise ValueError("Need at least three samples and a positive final voltage")
    end, final = points[-1]
    begin = end - Decimal(str(spec["settled_us"]))*Decimal("1e-6")
    tail = [v for t,v in points if t >= begin]
    if begin <= 0 or len(tail) < 2:
        raise ValueError("Insufficient coverage for the final source plateau")
    # Include the interpolated left endpoint even if it lies between samples.
    i = len(points)-len(tail)
    t0, v0 = points[i-1]
    t1, v1 = points[i]
    tail.append(v0+(v1-v0)*(begin-t0)/(t1-t0))
    span = max(tail)-min(tail)
    if span > Decimal(str(spec["settled_span_v"])):
        raise ValueError("Source trace has not settled in the specified final window")
    digest = sha256(raw).hexdigest()
    traces[digest] = [(float(t),float(v)) for t,v in points]
    info = dict(spec, sha256=digest, samples=len(points), observed_gap_ns=float(max_gap),
                end_s=float(end), final_v=float(final), observed_span_v=float(span),
                maximum_v=float(max(v for t,v in points)))
    return dict(case, source_trace=info, source_v=float(final), rise_us=float(end*10**6))
