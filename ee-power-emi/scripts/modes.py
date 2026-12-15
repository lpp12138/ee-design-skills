# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Separate per-line CM and DM tone amplitudes from synchronous LISN voltage traces."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

import numpy as np


def read(path, window):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        keys = ("time_s", "v1_v", "v2_v")
        if any((rows.fieldnames or []).count(k) != 1 for k in keys):
            raise ValueError("Require unique time_s,v1_v,v2_v columns")
        data = np.array([[float(row[key]) for key in keys] for row in rows])
    n = len(data)
    if n < 8 or not np.isfinite(data).all():
        raise ValueError("Provide at least eight finite simultaneous samples")
    t, x, y = data.T
    dt = (t[-1]-t[0])/(n-1)
    if dt <= 0 or not np.allclose(np.diff(t), dt, rtol=1e-5, atol=0):
        raise ValueError("Expected uniform, strictly increasing timestamps")
    w = np.hanning(n+1)[:-1] if window == "hann" else np.ones(n)
    fs = 1/dt
    # Exclude DC and Nyquist. A bin-centered real sine has RMS = sqrt(2)*|X|/sum(w).
    freq = np.arange(1, (n+1)//2) * (fs/n)

    def transform(v):
        return np.fft.rfft((v-v.mean())*w)[1:(n+1)//2]*(np.sqrt(2)/w.sum())

    return n, float(fs), float(fs*np.sum(w*w)/w.sum()**2), freq, transform(x), transform(y)


def dbuv(v):
    # A finite reporting floor keeps exact cancellation representable in JSON.
    return 20*np.log10(np.maximum(abs(v)*1e6, 1e-15))


def analyze(a):
    n, fs, enbw, f, x, y = read(a.capture, a.window)
    if not 0 < a.lo <= a.hi <= fs/2*(1+1e-12):
        raise ValueError("Choose 0 < lo <= hi <= Nyquist in Hz")
    band = (f >= a.lo*(1-1e-12)) & (f <= a.hi*(1+1e-12))
    if not band.any():
        raise ValueError("No non-DC, non-Nyquist FFT bins in this band")
    valid = band.copy()
    correction = np.ones_like(x)
    if a.calibration:
        cn, cfs, _, _, ref1, ref2 = read(a.calibration, a.window)
        if cn != n or not np.isclose(fs, cfs, rtol=1e-9, atol=0):
            raise ValueError("Calibration must match sample rate and record length")
        valid &= (dbuv(ref1) >= a.cal_min_dbuv) & (dbuv(ref2) >= a.cal_min_dbuv)
        correction[valid] = ref1[valid]/ref2[valid]
    y = y*correction
    cm, dm = (x+y)/2, (x-y)/2
    table = {"v1_dbuv": dbuv(x), "v2_dbuv": dbuv(y),
             "cm_dbuv": dbuv(cm), "dm_dbuv": dbuv(dm)}
    skipped = int((band & ~valid).sum())
    report = dict(frequency_hz=f[valid].tolist(), samples=n, fs_hz=fs, bin_hz=fs/n, enbw_hz=enbw, window=a.window,
                  lo_hz=a.lo, hi_hz=a.hi, analyzed_bins=int(valid.sum()), skipped_bins=skipped,
                  calibration=a.calibration.name if a.calibration else None,
                  cal_min_dbuv=a.cal_min_dbuv, incomplete=bool(skipped))
    failed = False
    for name, limit in (("cm", a.max_cm_dbuv), ("dm", a.max_dm_dbuv)):
        if not valid.any():
            report[name] = None
            continue
        values = table[name+"_dbuv"]
        i = int(np.argmax(np.where(valid, values, -np.inf)))
        peak = {k: float(v[i]) for k, v in table.items()}
        peak.update(hz=float(f[i]), peak_dbuv=float(values[i]), limit_dbuv=limit,
                    correction_db=float(20*np.log10(abs(correction[i]))),
                    correction_deg=float(np.angle(correction[i], deg=True)))
        if limit is not None:
            peak.update(margin_db=float(limit-values[i]), over_bins=int((valid & (values > limit)).sum()))
            failed |= peak["over_bins"] > 0
        report[name] = peak
    rated = a.max_cm_dbuv is not None or a.max_dm_dbuv is not None
    report["sampled_status"] = ("over" if failed else "unconfirmed" if skipped
                                else "within" if rated else "unrated")
    if a.csv:
        a.csv.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=a.csv.parent) as tmp:
            path = Path(tmp, "spectrum.csv")
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["hz", "status", *table, "correction_db", "correction_deg",
                                 "v1_re_v", "v1_im_v", "v2_re_v", "v2_im_v"])
                for i in np.flatnonzero(band):
                    if not valid[i]:
                        writer.writerow([f[i], "uncalibrated", *[""]*10])
                    else:
                        writer.writerow([f[i], "ok", *(v[i] for v in table.values()),
                                         20*np.log10(abs(correction[i])), np.angle(correction[i], deg=True),
                                         x[i].real, x[i].imag, y[i].real, y[i].imag])
            path.replace(a.csv)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("capture", type=Path)
    p.add_argument("--lo", type=float, required=True, help="First frequency in Hz")
    p.add_argument("--hi", type=float, required=True, help="Last frequency in Hz")
    p.add_argument("--window", choices=("hann", "rect"), default="hann")
    p.add_argument("--calibration", type=Path, help="Both channels driven by the same broadband signal")
    p.add_argument("--cal-min-dbuv", type=float, help="Minimum usable level on both calibration channels")
    p.add_argument("--max-cm-dbuv", type=float)
    p.add_argument("--max-dm-dbuv", type=float)
    p.add_argument("--csv", type=Path)
    a = p.parse_args()
    if (a.calibration is None) != (a.cal_min_dbuv is None):
        p.error("Supply --calibration and --cal-min-dbuv together")
    for limit in (a.cal_min_dbuv, a.max_cm_dbuv, a.max_dm_dbuv):
        if limit is not None and not -300 < limit < np.inf:
            p.error("Choose finite thresholds above the -300 dBµV display floor")
    if a.csv and (a.csv.suffix.lower() != ".csv" or
                  any(a.csv.resolve() == src.resolve() for src in (a.capture, a.calibration) if src)):
        p.error("Choose a separate CSV output")
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            report = analyze(a)
        print(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False))
        return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)
    except (OSError, TypeError, ValueError, csv.Error, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
