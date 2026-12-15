"""Measure clock TIE, period and cycle-to-cycle jitter from timestamps or scope samples."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path


def read_edges(path, threshold=None, hysteresis=0., falling=False):
    if not math.isfinite(hysteresis) or hysteresis < 0:
        raise ValueError("Use nonnegative hysteresis in volts")
    if threshold is None and hysteresis:
        raise ValueError("Hysteresis requires a waveform threshold")
    if threshold is not None and not math.isfinite(threshold):
        raise ValueError("Specify a finite threshold")
    origin = last = candidate = None
    armed = False
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        waveform = "voltage_v" in (rows.fieldnames or [])
        if waveform != (threshold is not None):
            raise ValueError("Specify --threshold-v exactly when voltage_v is present")
        for row in rows:
            stamp = Decimal(row["time_s"])
            if origin is None:
                origin = stamp
            t = float(stamp-origin)
            if not math.isfinite(t) or (last is not None and t <= last):
                raise ValueError(f"Expected increasing finite time_s at line {rows.line_num}")
            if waveform:
                v = (float(row["voltage_v"])-threshold)*(-1 if falling else 1)
                if not math.isfinite(v):
                    raise ValueError(f"Invalid voltage_v at line {rows.line_num}")
                if v < 0:
                    candidate = None
                    if v <= -hysteresis:
                        armed = True
                elif armed:
                    if prev < 0:
                        candidate = last+(t-last)*(-prev)/(v-prev)
                    if v >= hysteresis and candidate is not None:
                        yield candidate
                        armed = False
                prev = v
            else:
                yield t
            last = t


def stats(values):
    n = len(values)
    mean = math.fsum(values)/n
    index = max(range(n), key=lambda i: abs(values[i]))
    return dict(count=n, mean_ps=mean, rms_ps=math.sqrt(math.fsum(x*x for x in values)/n),
                std_ps=math.sqrt(math.fsum((x-mean)**2 for x in values)/n),
                pp_ps=max(values)-min(values), peak_abs_ps=abs(values[index]), peak_index=index)


def measure(edges, hz):
    if not math.isfinite(hz) or hz <= 0:
        raise ValueError("Specify positive nominal frequency")
    n = len(edges)
    if n < 4:
        raise ValueError("Need at least four qualified edges")
    t = 1/hz
    gaps = [b-a for a,b in zip(edges,edges[1:])]
    suspects = [dict(index=i, periods=g/t) for i,g in enumerate(gaps) if not .5*t < g < 1.5*t]
    report = dict(edge_count=n, nominal_hz=hz, duration_s=edges[-1]-edges[0],
                  suspect_intervals=suspects, sampled_status="partial" if suspects else "unrated")
    if suspects:
        report.update(fitted_hz=None, frequency_error_ppm=None, nominal_tie=None,
                      fitted_tie=None, period_error=None, cycle_delta=None)
        return report
    nominal = [(x-edges[0]-i*t)*1e12 for i,x in enumerate(edges)]
    center = (n-1)/2
    slope = math.fsum((i-center)*x for i,x in enumerate(nominal))/(n*(n*n-1)/12)
    mean = math.fsum(nominal)/n
    fitted = [x-mean-(i-center)*slope for i,x in enumerate(nominal)]
    freq = 1/(t+slope*1e-12)
    report.update(fitted_hz=freq, frequency_error_ppm=(freq/hz-1)*1e6,
                  nominal_tie=stats(nominal), fitted_tie=stats(fitted),
                  period_error=stats([(x-t)*1e12 for x in gaps]),
                  cycle_delta=stats([(b-a)*1e12 for a,b in zip(gaps,gaps[1:])]))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--hz", type=float, required=True)
    parser.add_argument("--threshold-v", type=float)
    parser.add_argument("--hysteresis-v", type=float, default=0., help="Half-width about threshold")
    parser.add_argument("--falling", action="store_true")
    args = parser.parse_args()
    try:
        times = list(read_edges(args.csv, args.threshold_v, args.hysteresis_v, args.falling))
        data = measure(times, args.hz)
        data.update(edge="falling" if args.falling else "rising", threshold_v=args.threshold_v,
                    hysteresis_v=args.hysteresis_v)
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, InvalidOperation, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit(2 if data["suspect_intervals"] else 0)
