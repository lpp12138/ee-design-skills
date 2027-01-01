# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Estimate two-sided RF spectral density from contiguous complex voltage samples."""
import argparse
import csv
import json
import math
from pathlib import Path
import tempfile

import numpy as np


def positive(value):
    if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
        raise ValueError("Expected a finite positive value")
    return float(value)


def capture(path):
    values = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["index", "i_v", "q_v"]:
            raise ValueError("Expected index,i_v,q_v in volts")
        for row in rows:
            idx = int(row["index"])
            if not values:
                start = idx
            if idx != start+len(values) or None in row:
                raise ValueError(f"Missing, repeated or malformed sample at {idx}")
            values.append(complex(float(row["i_v"]), float(row["q_v"])))
    if not values or not np.isfinite(values).all():
        raise ValueError("Expected finite I/Q samples")
    return np.asarray(values), start


def estimate(path, cfg):
    sigmf = None
    if not isinstance(cfg, dict):
        raise ValueError("Expected IQ configuration")
    if "sigmf" in cfg:
        from iq_sigmf import read
        data, start, cfg, sigmf = read(path, cfg)
    else:
        data, start = capture(path)
    if set(cfg)-{"sigmf"} != {"center_hz", "sample_rate_hz", "impedance_ohm",
            "voltage", "window", "segment_samples", "overlap_samples"}:
        raise ValueError("Check IQ configuration fields")
    fc, fs, z = (positive(cfg[k]) for k in ("center_hz", "sample_rate_hz", "impedance_ohm"))
    n, overlap = cfg["segment_samples"], cfg["overlap_samples"]
    if fc < fs/2 or type(n) is not int or n < 4 or type(overlap) is not int or not 0 <= overlap < n:
        raise ValueError("Check center, segment length and overlap")
    if cfg["voltage"] not in ("rms", "peak") or cfg["window"] not in ("rect", "hann"):
        raise ValueError("Specify rms or peak voltage and rect or hann window")
    hop = n-overlap
    if len(data) < n or (len(data)-n) % hop:
        raise ValueError("Capture must contain complete frames without a discarded tail")
    frames = 1+(len(data)-n)//hop
    w = np.ones(n) if cfg["window"] == "rect" else np.hanning(n+1)[:-1]
    energy = float(w@w)
    scale = 1000/(z*(2 if cfg["voltage"] == "peak" else 1))
    psd = np.zeros(n)
    weighted = 0.
    for k in range(0, len(data)-n+1, hop):
        frame = data[k:k+n]*w
        psd += abs(np.fft.fft(frame))**2
        weighted += float(np.vdot(frame, frame).real)
    weighted *= scale/(frames*energy)
    psd = np.fft.fftshift(psd)*scale/(frames*fs*energy)
    df = fs/n
    total = positive(psd.sum()*df)
    if not math.isclose(total, weighted, rel_tol=1e-10):
        raise ValueError("Windowed time and frequency power disagree")
    # An even FFT has one Nyquist bin shared by the two outer half intervals.
    edges = [fc-fs/2, *(fc+(i+.5)*df for i in range(-(n//2), n//2)), fc+fs/2]
    levels = np.append(psd, psd[0]) if n%2 == 0 else psd
    if any(a >= b for a, b in zip(edges, edges[1:])) or not np.isfinite(edges).all():
        raise ValueError("RF bin edges cannot be represented at this precision")
    rows = list(zip(edges[:-1], edges[1:], levels, strict=True))
    exported = math.fsum((b-a)*p for a,b,p in rows)
    if len(rows) != len(levels) or not math.isclose(exported, total, rel_tol=1e-8):
        raise ValueError("RF edge rounding compromises power integration")
    raw = positive(np.mean(abs(data)**2)*scale)
    peak = fc+(int(np.argmax(psd))-n//2)*df
    report = dict(criteria=cfg, source_path=str(path), first_index=start, samples=len(data),
                  frames=frames, bin_hz=df, enbw_hz=fs*energy/float(w.sum())**2,
                  peak_hz=peak, raw_power_dbm=10*math.log10(raw), power_dbm=10*math.log10(total),
                  weighted_power_mw=weighted, exported_power_mw=exported,
                  relative_power_error=abs(exported-weighted)/weighted, sampled_status="within")
    if sigmf:
        report["sigmf"] = sigmf
        if sigmf["rail_samples"]:
            report.update(sampled_status="partial", incomplete=True)
    return report, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("config", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            report, rows = estimate(args.trace, cfg)
        text = json.dumps(report, indent=2, allow_nan=False)
        if args.csv:
            inputs = [args.trace, args.config]
            if "sigmf" in report:
                inputs.append(Path(report["sigmf"]["dataset"]))
            if any(args.csv.resolve() == p.resolve() for p in inputs):
                raise ValueError("Choose a separate PSD output")
            with tempfile.TemporaryDirectory(dir=args.csv.parent) as tmp:
                staged = Path(tmp)/"spectrum.csv"
                with staged.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["lo_hz", "hi_hz", "psd_mw_hz"])
                    writer.writerows(rows)
                staged.replace(args.csv)
        print(text)
        return 3 if report.get("incomplete") else 0
    except (ValueError, TypeError, KeyError, OSError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
