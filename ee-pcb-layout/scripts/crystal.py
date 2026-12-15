"""Compare paired Pierce crystal load capacitors at independent PCB and BOM corners."""
import argparse
import itertools
import json
import math
from pathlib import Path


def number(x, allow_zero=False):
    v = float(x)
    if not math.isfinite(v) or v < 0 or (v == 0 and not allow_zero):
        raise ValueError("Expected finite physical parameters in the documented range")
    return v


def interval(pair):
    lo, hi = pair
    if number(lo, True) > number(hi, True):
        raise ValueError("Enter parasitic bounds from minimum to maximum")
    return float(lo), float(hi)


def analyze(cfg):
    f, rated, c0, cm, esr, gm, limit, gain = (number(cfg[key]) for key in
        ("frequency_hz", "rated_load_pf", "shunt_pf", "motional_ff", "esr_max_ohm",
         "gm_min_ms", "limit_ppm", "min_gain"))
    cm /= 1000  # fF to pF
    tol = number(cfg["cap_tolerance_pct"], True)/100
    if tol >= 1:
        raise ValueError("Capacitor tolerance must be below 100 percent")
    fixed = sum(number(cfg[k], True) for k in ("initial_ppm", "temperature_ppm", "aging_ppm"))
    pa, pb, cross = (interval(cfg[k]) for k in ("pin_a_pf", "pin_b_pf", "mutual_pf"))
    fs = f/math.sqrt(1+cm/(c0+rated))
    installed = number(cfg["installed_pf"])

    def corner(a, b, m):
        load = a*b/(a+b)+m
        freq = fs*math.sqrt(1+cm/(c0+load))
        # Low-loss Pierce approximation, keeping unequal terminal capacitances.
        factor = (a+b)**2/(a*b)
        critical = esr*(math.tau*freq*(c0+load)*1e-12)**2*factor*1000
        return dict(a_pf=a, b_pf=b, mutual_pf=m, load_pf=load, frequency_hz=freq,
                    pull_ppm=(freq/f-1)*1e6, gmcrit_ms=critical, gain=gm/critical)

    def evaluate(cap):
        a = (cap*(1-tol)+pa[0], cap*(1+tol)+pa[1])
        b = (cap*(1-tol)+pb[0], cap*(1+tol)+pb[1])
        nominal = corner(sum(a)/2, sum(b)/2, sum(cross)/2)
        rows = [corner(*c) for c in itertools.product(a, b, cross)]
        low, high = rows[0], rows[-1]
        weakest = min(rows, key=lambda r:r["gain"])
        lower, upper = high["pull_ppm"]-fixed, low["pull_ppm"]+fixed
        margin = limit-max(abs(lower), abs(upper))
        headroom = weakest["gain"]-gain
        return dict(cap_pf=cap, nominal=nominal, min_load=low, max_load=high,
                    worst_start=weakest, lower_ppm=lower, upper_ppm=upper,
                    margin_ppm=margin, gain_margin=headroom, meets=margin>=0 and headroom>0)

    choices = sorted({installed, *map(number, cfg["candidates_pf"])})
    results = [evaluate(cap) for cap in choices]
    current = next(r for r in results if r["cap_pf"] == installed)
    best = max((r for r in results if r["meets"]),
               key=lambda r:(r["margin_ppm"], r["gain_margin"]), default=None)
    return dict(series_hz=fs, fixed_ppm=fixed, installed=current, recommended=best,
                candidates=results, sampled_status="within" if current["meets"] else "over")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(json.loads(args.config.read_text(encoding="utf-8")))
        print(json.dumps(result, allow_nan=False, indent=2))
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError) as exc:
        parser.error(str(exc))
    raise SystemExit(int(result["sampled_status"] == "over"))
