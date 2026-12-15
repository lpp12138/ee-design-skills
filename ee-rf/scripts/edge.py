# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Periodic trapezoidal crosstalk through a resistively terminated single-ended S4P."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

from single_ended import load_network


def loaded(s, z, r):
    # a = gamma*b + drive, b = S*a. Solve for all re-reflections.
    gamma = (r-z)/(r+z)
    drive = np.zeros((len(s),4,1))
    drive[:,0,0] = math.sqrt(z[0])/(r[0]+z[0])
    a = np.linalg.solve(np.eye(4)-gamma[:,None]*s, drive)
    return (a+s@a)[:,:,0]*np.sqrt(z)


def duration(values, limit, step):
    """Integrate piecewise linear time above a threshold including period wrap."""
    end = np.roll(values, -1)
    high = values > limit
    crosses = high != (end > limit)
    partial = (np.maximum(values,end)[crosses]-limit)/abs(end-values)[crosses]
    return float((np.sum(high & (end > limit))+np.sum(partial))*step)


def analyze(args):
    net = load_network(args.file)
    if net.nports != 4 or sorted(args.ports) != [1,2,3,4]:
        raise ValueError("Expected four ports ordered drive, through, near, far")
    r = np.asarray(args.ohm)
    if not all(0 < x < math.inf for x in (*r, args.volts, args.rise_ps, args.max_mv,
                                           args.max_delta_mv, args.fundamental_hz)):
        raise ValueError("Expected finite positive resistances, swing, rise, limits and frequency")
    if net.f[0] != 0 or len(net.f) < 3 or np.any(abs(net.s[0].imag) > 1e-10):
        raise ValueError("Expected a real DC sample and at least two harmonics")
    fundamental = args.fundamental_hz
    period = 1e12/fundamental
    if args.sample_ps is not None and not 0 <= args.sample_ps < period:
        raise ValueError("Sample time must be inside the pulse period")
    width = args.duty*period
    if not 0 < args.duty < 1 or args.rise_ps > min(width, period-width):
        raise ValueError("Rise and fall must fit inside the high and low intervals")
    ratio = net.f[-1]/fundamental
    count = round(ratio) if math.isclose(ratio, round(ratio), rel_tol=1e-10) else math.floor(ratio)
    if not 2 <= count < len(net.f):
        raise ValueError("Sweep must cover at least two harmonics and contain every harmonic")
    k = np.arange(count+1)
    freq = k*fundamental
    idx = np.searchsorted(net.f, freq).clip(max=len(net.f)-1)
    idx -= (abs(net.f[idx-1]-freq) < abs(net.f[idx]-freq)).astype(int)
    if not np.allclose(net.f[idx], freq, rtol=1e-10, atol=0):
        raise ValueError("Missing harmonic samples, sweep at multiples of the pulse frequency")
    order = np.array(args.ports)-1
    z = net.z0[0,order].real
    response = loaded(net.s[idx][:,order][:,:,order], z, r)
    # Convolve a rectangle with a unit-area ramp kernel. t=0 starts the rising edge.
    ramp = args.rise_ps/period
    source = (args.volts*1000*args.duty*np.sinc(k*args.duty)*np.sinc(k*ramp)
              *np.exp(-1j*np.pi*k*(args.duty+ramp)))
    modes = source[:,None]*np.column_stack((np.ones(len(k)), response))
    n = 1 << (max(2048, 32*count)-1).bit_length()
    full = np.fft.irfft(modes, n=n, axis=0, norm="forward")
    half = np.fft.irfft(modes[:count//2+1], n=n, axis=0, norm="forward")
    if not np.isfinite(full).all():
        raise ValueError("Nonfinite loaded response")
    times = np.arange(n)*(period/n)
    labels = ("source", "drive", "through", "near", "far")
    # Evaluate the Fourier series directly at the requested sampling instant.
    if args.sample_ps is not None:
        phase = np.exp(2j*np.pi*k*args.sample_ps/period)
        sampled = (2*(phase @ modes)-modes[0]).real
    metrics = {}
    for name, values, reduced in zip(labels, full.T, half.T):
        lo, hi = int(np.argmin(values)), int(np.argmax(values))
        metrics[name] = dict(min_mv=float(values[lo]), min_ps=float(times[lo]),
                             max_mv=float(values[hi]), max_ps=float(times[hi]),
                             peak_mv=float(np.max(abs(values))),
                             delta_mv=float(np.max(abs(values-reduced))))
        if args.sample_ps is not None:
            metrics[name]["sample_mv"] = float(sampled[labels.index(name)])
        if name in ("near","far"):
            metrics[name]["above_ps"] = duration(values, args.max_mv, period/n)
            metrics[name]["below_ps"] = duration(-values, args.max_mv, period/n)
    worst = max(metrics[key]["peak_mv"] for key in ("near","far"))
    delta = max(metrics[key]["delta_mv"] for key in ("near","far"))
    incomplete = delta > args.max_delta_mv
    if args.csv:
        if args.csv.exists() and args.csv.samefile(args.file):
            raise ValueError("Choose a separate file for the waveform")
        with args.csv.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["time_ps", *(key+"_mv" for key in labels)])
            writer.writerows(np.column_stack((times, full)))
    return dict(file=args.file.name, ports=args.ports, reference_ohm=z.tolist(), termination_ohm=args.ohm,
                source_v=args.volts, rise_ps=args.rise_ps, duty=args.duty, period_ps=period,
                fundamental_hz=fundamental, harmonics=count, top_hz=float(freq[-1]), step_ps=period/n,
                signals=metrics, sample_ps=args.sample_ps, worst_mv=worst, max_mv=args.max_mv, margin_mv=args.max_mv-worst,
                delta_mv=delta, max_delta_mv=args.max_delta_mv, incomplete=incomplete,
                sampled_status="over" if worst > args.max_mv else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--ports", type=int, nargs=4, required=True, metavar=("DRIVE","THRU","NEAR","FAR"))
    p.add_argument("--ohm", type=float, nargs=4, required=True, metavar=("SOURCE","THRU","NEAR","FAR"))
    p.add_argument("--volts", type=float, required=True, help="Open-circuit source swing")
    p.add_argument("--rise-ps", type=float, required=True, help="Linear 0-100 percent rise and fall time")
    p.add_argument("--fundamental-hz", type=float, required=True)
    p.add_argument("--duty", type=float, default=.5, help="Fraction between half-amplitude crossings")
    p.add_argument("--max-mv", type=float, required=True, help="Absolute victim voltage limit")
    p.add_argument("--max-delta-mv", type=float, required=True, help="Allowed half-band vs full-band victim change")
    p.add_argument("--sample-ps", type=float, help="Sample relative to start of rise, in one period")
    p.add_argument("--csv", type=Path)
    args = p.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, TypeError, OSError, IndexError, KeyError, ArithmeticError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0))
