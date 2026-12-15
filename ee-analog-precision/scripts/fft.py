# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Analyze a coherently sampled single-tone ADC record over the first Nyquist band."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np


def positive(text):
    x = float(text)
    if not math.isfinite(x) or x <= 0:
        raise argparse.ArgumentTypeError("Expected a positive finite number")
    return x


def read_samples(a):
    data = []
    with a.file.open(encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        previous = None
        for row in rows:
            if a.index:
                index = int(row[a.index])
                if previous is not None and index != previous + 1:
                    raise ValueError(f"Sample index discontinuity at line {rows.line_num}")
                previous = index
            data.append(float(row[a.column]))
    if len(data) < 4 or not np.isfinite(data).all():
        raise ValueError("Expected at least four finite samples")
    return np.asarray(data)


def folded(k, n):
    return min(k % n, (-k) % n)


def db(a, b):
    return 10*math.log10(a/b) if a > 0 and b > 0 else None


def plan(a):
    n = a.plan_samples
    # Coprime cycles avoid collisions through harmonic order H when N > 2H.
    if a.last_harmonic < 2 or n <= 2*a.last_harmonic+1:
        raise ValueError("Increase N to leave distinct bins for noise and harmonics")
    spacing = a.fs_hz/n
    cycles = a.tone_hz/spacing
    center = math.floor(cycles)
    for offset in range(n):
        candidates = [center-offset, center+1+offset]
        valid = [k for k in candidates if k > 0 and math.gcd(k, n) == 1]
        if valid:
            k = min(valid, key=lambda k: abs(k-cycles))
            return dict(samples=n, fs_hz=a.fs_hz, requested_hz=a.tone_hz, cycles=k,
                        suggested_hz=k*spacing, shift_hz=k*spacing-a.tone_hz,
                        folded_bins=[folded(h*k, n) for h in range(1, a.last_harmonic+1)])


def analyze(a):
    data = read_samples(a)
    n = len(data)
    spacing = a.fs_hz/n
    cycles = a.tone_hz/spacing
    k = round(cycles)
    if abs(cycles-k) > 1e-6:
        raise ValueError(f"Noncoherent tone ({cycles:g} cycles). Adjust source or record length")
    carrier = folded(k, n)
    if carrier == 0 or 2*carrier == n:
        raise ValueError("The tone aliases to DC or Nyquist")
    if not 2 <= a.last_harmonic < n:
        raise ValueError("Highest harmonic order must be between 2 and N-1")
    mean = float(np.mean(data))
    power = abs(np.fft.rfft(data-mean)/n)**2
    power[1:] *= 2
    if n % 2 == 0:
        power[-1] /= 2
    power[0] = 0
    signal = float(power[carrier])
    if not signal or power.argmax() != carrier:
        raise ValueError("Expected the specified tone to be the largest AC bin")
    power[carrier] = 0
    residual = float(power.sum())
    spur = int(power.argmax())
    sfdr = db(signal, float(power[spur]))
    sinad = db(signal, residual)
    harmonics = []
    used = {0, carrier}
    for h in range(2, a.last_harmonic+1):
        pos = folded(h*k, n)
        if pos in used or 2*pos == n:
            raise ValueError(f"H{h} aliases onto DC, Nyquist or an occupied bin. Change the coherent tone")
        used.add(pos)
        harmonics.append(dict(order=h, bin=pos, hz=pos*spacing, dbc=db(float(power[pos]), signal)))
    if len(used) == len(power):
        raise ValueError("No remaining noise bins. Increase record length")
    distortion = float(power[[row["bin"] for row in harmonics]].sum())
    power[list(used)] = 0
    noise = float(power.sum())
    report = dict(file=a.file.name, samples=n, fs_hz=a.fs_hz, input_hz=a.tone_hz,
                  cycles=k, coprime=math.gcd(k, n)==1, bin_hz=spacing, tone_bin=carrier,
                  tone_hz=carrier*spacing, dc=mean, tone_rms=math.sqrt(signal),
                  noise_rms=math.sqrt(noise), snr_db=db(signal, noise), sinad_db=sinad,
                  thd_dbc=db(distortion, signal), sfdr_dbc=sfdr,
                  spur_hz=spur*spacing if sfdr is not None else None, harmonics=harmonics,
                  enob_bits=(sinad-1.76)/6.02 if sinad is not None else None)
    if a.span is not None:
        level = db(signal, a.span**2/8)
        report.update(span=a.span, tone_dbfs=level,
                      normalized_enob_bits=(sinad-level-1.76)/6.02 if sinad is not None else None)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, nargs="?")
    p.add_argument("--plan-samples", type=int, help="Plan a nearby coprime tone for N samples")
    p.add_argument("--fs-hz", type=positive, required=True)
    p.add_argument("--tone-hz", type=positive, required=True, help="Physical input frequency")
    p.add_argument("--column", default="code")
    p.add_argument("--index", help="Optional consecutive integer sample index column")
    p.add_argument("--span", type=positive, help="Peak-to-peak full scale in sample units")
    p.add_argument("--last-harmonic", type=int, default=5)
    options = p.parse_args()
    if (options.file is None) == (options.plan_samples is None):
        p.error("Choose an input CSV or --plan-samples N")
    try:
        result = analyze(options) if options.file else plan(options)
        print(json.dumps(result, allow_nan=False, indent=2))
    except (ValueError, TypeError, OSError, ArithmeticError, KeyError, csv.Error) as exc:
        p.error(str(exc))
