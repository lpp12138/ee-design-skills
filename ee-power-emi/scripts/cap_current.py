# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Evaluate capacitor branch ripple RMS and ESR loss from uniformly sampled current."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np


def columns(path, keys, minimum):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        if any((rows.fieldnames or []).count(key) != 1 for key in keys):
            raise ValueError(f"{path.name}: require unique {', '.join(keys)} columns")
        values = np.array([[float(row[key]) for key in keys] for row in rows])
    if len(values) < minimum or not np.isfinite(values).all():
        raise ValueError(f"{path.name}: require at least {minimum} finite samples")
    return values.T


def spectrum(time, current):
    n = len(time)
    dt = (time[-1] - time[0]) / (n - 1)
    if dt <= 0 or not np.allclose(np.diff(time), dt, rtol=1e-5, atol=0):
        raise ValueError("Expected uniformly spaced, strictly increasing timestamps")
    shifted = current - current[0]
    mean = shifted.mean()
    dc = float(current[0] + mean)
    ac = shifted - mean
    freq = np.fft.rfftfreq(n, dt)[1:]
    # Parseval on a rectangular record. DC was removed, Nyquist is unpaired for even n.
    square = 2 * np.abs(np.fft.rfft(ac)[1:] / n)**2
    if n % 2 == 0:
        square[-1] *= .5
    return dc, float(np.sqrt(np.mean(ac**2))), freq, square


def analyze(a):
    time, current = columns(a.trace, ("time_s", "current_a"), 8)
    dc, rms, freq, square = spectrum(time, current)
    if a.esr_table:
        hz, esr = columns(a.esr_table, ("hz", "esr_mohm"), 2)
        if hz[0] <= 0 or np.any(np.diff(hz) <= 0) or np.any(esr < 0):
            raise ValueError("ESR table needs increasing positive frequencies and nonnegative ESR")
        resistance = np.interp(np.log(freq), np.log(hz), esr, left=np.nan, right=np.nan)
        # An endpoint rounded by timestamp arithmetic still represents that same bin.
        for k in (0, -1):
            resistance[np.isclose(freq, hz[k], rtol=1e-12, atol=0)] = esr[k]
    else:
        resistance = np.full_like(freq, a.esr_mohm)
    covered = np.isfinite(resistance)
    missing = float(np.sqrt(square[~covered].sum()))
    loss = square * np.where(covered, resistance, 0)
    known = float(loss.sum())
    # Suppress FFT roundoff on mathematically empty bins, relative to the AC signal.
    incomplete = missing > rms * 1e-12
    limits = dict(ac_rms_a=a.max_rms_a, abs_dc_a=a.max_abs_dc_a, loss_mw=a.max_loss_mw)
    values = dict(ac_rms_a=rms, abs_dc_a=abs(dc), loss_mw=known)
    exceeded = [key for key, limit in limits.items() if limit is not None and values[key] > limit]
    status = ("over" if exceeded else "unconfirmed" if incomplete else
              "within" if any(v is not None for v in limits.values()) else "unrated")
    top = []
    for k in np.argsort(-loss)[:a.top]:
        if loss[k] <= known * 1e-24:
            break
        top.append(dict(hz=float(freq[k]), rms_a=float(np.sqrt(square[k])),
                        esr_mohm=float(resistance[k]), loss_mw=float(loss[k])))
    return dict(file=a.trace.name, samples=len(time), sample_hz=float(freq[0]*len(time)),
                bin_hz=float(freq[0]), dc_a=dc, ac_rms_a=rms, peak_abs_a=float(np.max(abs(current))),
                spectral_rms_a=float(np.sqrt(square.sum())), missing_rms_a=missing,
                esr_table=a.esr_table.name if a.esr_table else None, esr_mohm=a.esr_mohm,
                known_loss_mw=known, loss_mw=None if incomplete else known, top_loss_bins=top,
                limits=limits, exceeded=exceeded, incomplete=incomplete, sampled_status=status)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path, help="Uniform time_s,current_a CSV, omit repeated endpoint")
    model = p.add_mutually_exclusive_group(required=True)
    model.add_argument("--esr-mohm", type=float)
    model.add_argument("--esr-table", type=Path, help="hz,esr_mohm CSV, linear ESR versus log frequency")
    p.add_argument("--max-rms-a", type=float)
    p.add_argument("--max-abs-dc-a", type=float)
    p.add_argument("--max-loss-mw", type=float)
    p.add_argument("--top", type=int, default=8, help="Number of largest covered loss bins")
    a = p.parse_args()
    for v in (a.esr_mohm, a.max_rms_a, a.max_abs_dc_a, a.max_loss_mw):
        if v is not None and (not math.isfinite(v) or v < 0):
            p.error("Use finite nonnegative ESR and limits")
    if a.top < 1:
        p.error("--top must be positive")
    try:
        with np.errstate(invalid="raise", over="raise", divide="raise"):
            data = analyze(a)
        print(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, TypeError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    return {"over": 1, "unconfirmed": 3}.get(data["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
