# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Sweep relative switching time on a terminated S4P and measure threshold displacement."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

from edge import harmonic_grid, loaded, trapezoid
from single_ended import load_network


def crossings(values, threshold, period):
    # The final segment connects the last sample back to t=0.
    above = values >= threshold
    start = np.flatnonzero(above != np.roll(above, -1))
    end = (start+1) % len(values)
    at = ((start + (threshold-values[start])/(values[end]-values[start]))
          * (period/len(values))) % period
    return {key: at[above[end] == rising].tolist() for key, rising in (("rise", True), ("fall", False))}


def displacement(signal, baseline, period):
    shifts = {}
    for edge in ("rise", "fall"):
        if len(signal[edge]) != 1 or len(baseline[edge]) != 1:
            return None
        offset = (signal[edge][0]-baseline[edge][0]+period/2) % period - period/2
        if abs(offset) >= period/2:
            return None
        shifts[edge] = offset
    return shifts


def analyze(path, export, phase_ps=None):
    cfg = json.loads(path.read_text())
    net = load_network(path.parent/cfg["network"])
    ports = cfg["ports"]
    if (net.nports != 4 or sorted(ports) != [1,2,3,4] or any(type(v) is not int for v in ports)
            or net.f[0] != 0 or np.any(abs(net.s[0].imag) > 1e-10)):
        raise ValueError("Use a single-ended four-port with real DC and four distinct port numbers")
    order = np.array(ports)-1
    r, pf = (np.asarray(cfg[k], dtype=float) for k in ("ohm","pf"))
    fundamental, steps = cfg["fundamental_hz"], cfg["phase_steps"]
    threshold = cfg["threshold_mv"]
    advance, delay, tolerance = (cfg[k] for k in ("max_advance_ps","max_delay_ps","max_delta_ps"))
    if (r.shape != (4,) or pf.shape != (4,) or type(steps) is not int or steps < 2
            or not math.isfinite(threshold) or not 0 < fundamental < math.inf
            or not all(0 < x < math.inf for x in r)
            or not all(0 <= x < math.inf for x in (*pf, advance, delay, tolerance))):
        raise ValueError("Check source and load values, frequency, phase steps and timing budgets")
    period = 1e12/fundamental
    k, freq, idx = harmonic_grid(net, fundamental)
    s, z = net.s[idx][:,order][:,:,order], net.z0[0,order].real

    def spectrum(name, port):
        v, duty, rise = (cfg[name][field] for field in ("volts","duty","rise_ps"))
        if not 0 < v < math.inf or not 0 < rise <= period*min(duty, 1-duty):
            raise ValueError("Choose positive swings and edges that fit both pulse intervals")
        return trapezoid(k, v, duty, rise, period)*loaded(s, z, r, pf, freq, port)[:,3]

    quiet = spectrum("victim", 2)
    coupled = spectrum("aggressor", 0)
    n = 1 << (max(2048, 32*(len(k)-1))-1).bit_length()

    def measure(spec):
        wave = np.fft.irfft(spec, n=n, norm="forward")
        if not np.isfinite(wave).all():
            raise ValueError("Nonfinite receiver waveform")
        return crossings(wave, threshold, period)

    half = (len(k)-1)//2+1
    base, reduced = measure(quiet), measure(quiet[:half])
    rows, events, deltas = [], [], []
    ambiguous, missing_half = [], []
    phases = phase_ps if phase_ps is not None else (i*period/steps for i in range(steps))
    for phase in phases:
        if not 0 <= phase < period:
            raise ValueError("Aggressor delay must be inside one period")
        spec = quiet + coupled*np.exp(-2j*np.pi*k*(phase/period))
        observed = measure(spec)
        shift = displacement(observed, base, period)
        coarse = displacement(measure(spec[:half]), reduced, period)
        row = dict(phase_ps=phase, crossings_ps=observed, shift_ps=shift, delta_ps=None)
        if shift is None:
            ambiguous.append(phase)
        else:
            for edge, offset in shift.items():
                events.append(dict(edge=edge, phase_ps=phase, shift_ps=offset,
                                   margin_ps=min(advance+offset, delay-offset)))
            if coarse is None:
                missing_half.append(phase)
            else:
                row["delta_ps"] = max(abs(shift[e]-coarse[e]) for e in shift)
                deltas.append(row["delta_ps"])
        rows.append(row)
    if export:
        if export.resolve() in (path.resolve(), (path.parent/cfg["network"]).resolve()):
            raise ValueError("Choose a separate CSV output")
        export.parent.mkdir(parents=True, exist_ok=True)
        with export.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["phase_ps","rise_count","fall_count","rise_shift_ps","fall_shift_ps","delta_ps"])
            for row in rows:
                edges, offsets = row["crossings_ps"], row["shift_ps"] or {}
                writer.writerow([row["phase_ps"],len(edges["rise"]),len(edges["fall"]),
                                 offsets.get("rise"),offsets.get("fall"),row["delta_ps"]])
    delta = max(deltas, default=None)
    incomplete = bool(ambiguous or missing_half or delta is None or delta > tolerance)
    failed = sum(e["margin_ps"] < 0 for e in events)
    return dict(file=cfg["network"], source_path=str(path.parent/cfg["network"]), config=cfg, period_ps=period, step_ps=period/n,
                frequency_hz=net.f[idx].tolist(), phase_step_ps=period/steps if phase_ps is None else None,
                baseline_ps=base, ambiguous_ps=ambiguous, half_band_missing_ps=missing_half,
                earliest=min(events, key=lambda e:e["shift_ps"], default=None),
                latest=max(events, key=lambda e:e["shift_ps"], default=None),
                worst=min(events, key=lambda e:e["margin_ps"], default=None),
                max_delta_ps=delta, violations=failed, incomplete=incomplete, phases=rows,
                sampled_status="over" if failed else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.config, args.csv)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, IndexError, OSError, ArithmeticError, np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0, "over":1, "unconfirmed":3}[report["sampled_status"]])
