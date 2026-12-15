"""Integrate one-sided analog noise folding into an ideal sampled real baseband."""
import argparse
from bisect import bisect_right
import csv
import json
import math
from pathlib import Path

from noise import checked, integrate


def spectrum(path):
    frequencies, psd = [], []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            f = checked(float(row["hz"]))
            if frequencies and f <= frequencies[-1]:
                raise ValueError("Expected increasing spectrum frequencies")
            frequencies.append(f)
            psd.append((checked(float(row["nv_sqrt_hz"]))*1e-9)**2)
    if len(psd) < 2:
        raise ValueError("Supply at least two spectral density samples")

    def area(lo, hi, density, scale):
        # Integrate linear power between knots. Clip each segment to the image.
        i = bisect_right(frequencies, lo)-1
        pieces = []
        while i < len(psd)-1 and frequencies[i] < hi:
            a, b = frequencies[i:i+2]
            left, right = max(a, lo), min(b, hi)
            t = ((left-a)+(right-a))/(2*(b-a))
            pieces.append((right-left)*((1-t)*psd[i]+t*psd[i+1]))
            i += 1
        return math.fsum(pieces)

    return (frequencies[0], frequencies[-1]), {"spectrum": area}


def model(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    lo, hi = cfg["band_hz"]
    if checked(lo, True) >= checked(hi, True) or not cfg["sources"]:
        raise ValueError("Expected positive ordered model band and at least one source")

    def integrator(source):
        def area(left, right, density, scale):
            terms = integrate(dict(cfg, band_hz=[left, right]), source, density*scale, min_steps=4*scale)
            terms.pop("signal_bw")
            return math.fsum(terms.values())
        return area

    return (lo, hi), {k: integrator(src) for k, src in cfg["sources"].items()}


def images(rate, band, coverage):
    low, high = band
    yield 1, low, high
    # Positive-frequency images. Adjacent intervals share at most a boundary.
    for k in range(1, math.floor((coverage[1]+high)/rate)+1):
        for zone, start, stop in ((2*k, k*rate-high, k*rate-low),
                                  (2*k+1, k*rate+low, k*rate+high)):
            stop = min(stop, coverage[1])
            if start < stop:
                yield zone, start, stop


def evaluate(area, rate, band, coverage, density, limit):
    rows = []
    for zone, lo, hi in images(rate, band, coverage):
        power = area(lo, hi, density, 2)
        rows.append(dict(zone=zone, band_hz=[lo, hi], variance_uv2=power*1e12,
                         coarse_uv2=area(lo, hi, density, 1)*1e12))
    base = rows[0]["variance_uv2"]
    folded = math.fsum(r["variance_uv2"] for r in rows[1:])
    total = math.sqrt(base+folded)
    coarse = math.sqrt(math.fsum(r.pop("coarse_uv2") for r in rows))
    changed = limit is not None and ((total > limit) != (coarse > limit))
    largest = max(rows[1:], key=lambda r: r["variance_uv2"], default=None)
    return dict(sample_hz=rate, direct_rms_uv=math.sqrt(base), folded_rms_uv=math.sqrt(folded),
                total_rms_uv=total, folded_variance_fraction=folded/(base+folded) if total else None,
                increase_db=10*math.log10(1+folded/base) if base else None,
                largest_image=largest, intervals=rows, refinement_change_uv=abs(total-coarse),
                margin_uv=limit-total if limit is not None else None,
                sampled_status=("unrated" if limit is None else "unconfirmed" if changed else
                                "over" if total > limit else "within"))


def analyze(args):
    coverage, sources = spectrum(args.file) if args.file.suffix.lower() == ".csv" else model(args.file)
    lo, hi = map(checked, args.band_hz)
    if not coverage[0] <= lo < hi <= coverage[1]:
        raise ValueError("Target band must lie inside the analog input data")
    if any(checked(rate, True) < 2*hi for rate in args.sample_hz):
        raise ValueError("Target band extends beyond Nyquist")
    if args.max_rms_uv is not None:
        checked(args.max_rms_uv)
    density = checked(args.points_per_decade, True)
    cases = {}
    states = set()
    for name, area in sources.items():
        rows = [evaluate(area, rate, (lo, hi), coverage, density, args.max_rms_uv)
                for rate in args.sample_hz]
        cases[name] = rows
        states.update(row["sampled_status"] for row in rows)
    status = next(s for s in ("over", "unconfirmed", "within", "unrated") if s in states)
    return dict(analog_hz=coverage, digital_hz=[lo, hi], max_rms_uv=args.max_rms_uv,
                cases=cases, sampled_status=status, incomplete="unconfirmed" in states)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, help="Driver noise JSON or one-sided ADC input density CSV")
    p.add_argument("--sample-hz", type=float, nargs="+", required=True)
    p.add_argument("--band-hz", type=float, nargs=2, required=True)
    p.add_argument("--max-rms-uv", type=float)
    p.add_argument("--points-per-decade", type=int, default=100)
    try:
        report = analyze(p.parse_args())
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, OSError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
