# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Compare remote DC sensing with local AC feedback in a voltage follower."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from numpy.polynomial import Polynomial as Poly

import isolation
from noise import checked


def power(poly):
    """Return |P(jw)|² as a polynomial in w²."""
    even = Poly(poly.coef[::2])(-Poly([0, 1]))
    odd = Poly(poly.coef[1::2])(-Poly([0, 1]))
    return even*even + Poly([0, 1])*odd*odd


def loop(cfg, iso, pf):
    gain, ft, f2, ro, rl, rf, cf = (checked(cfg[k], True) for k in
        ("dc_gain", "gbw_hz", "second_pole_hz", "output_ohm", "load_ohm", "rf_ohm", "cf_pf"))
    # Normalize frequency to ft before solving. The Rf/Cf branch also carries load current.
    s = Poly([0., math.tau*ft])
    y = 1/rl + s*(pf*1e-12)
    rc = s*(rf*cf*1e-12)
    q = 1+rc+s*(iso*cf*1e-12)
    d = (1+ro*y)*q + iso*(1+rc)*y
    n = gain*(q + iso*rc*y)
    den = d*Poly([1,gain])*Poly([1,ft/f2])
    if n(0) <= den(0):
        raise ValueError("DC loop gain must exceed unity")
    points = []
    for root in (power(den)-power(n)).roots():
        if root.real <= 0 or abs(root.imag) > 1e-8*root.real:
            continue
        w = math.sqrt(root.real)
        phase = (np.angle(n(1j*w))-np.angle(d(1j*w))
                 -math.atan(w*gain)-math.atan(w*ft/f2))
        points.append(dict(crossover_hz=w*ft, phase_deg=180+math.degrees(phase)))
    if not points:
        raise ValueError("Unity crossover unresolved")
    poles = (den+n).roots()*math.tau*ft
    final = gain/(den(0)+gain)
    return dict(load_pf=pf, crossings=points, **min(points,key=lambda x:x["phase_deg"]),
                stable=bool(max(poles.real)<0), max_pole_real_per_s=float(max(poles.real)),
                final_gain=float(final), dc_error_pct=float(100*(1-final)))


def analyze(cfg):
    values = sorted({checked(cfg["installed_cf_pf"], True),
                     *(checked(v, True) for v in cfg["candidates_cf_pf"])})
    results = []
    for cf in values:
        setup = dict(cfg, feedback="dual", cf_pf=cf, installed_ohm=cfg["iso_ohm"], candidates_ohm=[])
        row = isolation.analyze(setup, loop)["installed"]
        settled = [c["settle_ns"] for c in row["cases"]]
        peaks = [c["overshoot_pct"] for c in row["cases"]]
        row.update(cf_pf=cf, worst_settle_ns=max(settled) if None not in settled else None,
                   worst_overshoot_pct=max(peaks) if None not in peaks else None)
        results.append(row)
    current = next(r for r in results if r["cf_pf"] == cfg["installed_cf_pf"])
    return dict(rf_ohm=cfg["rf_ohm"], installed=current, candidates=results,
                recommended=min((r for r in results if r["meets"]),
                                key=lambda r:r["worst_settle_ns"], default=None),
                sampled_status="within" if current["meets"] else "over")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        data = analyze(json.loads(args.config.read_text()))
        print(json.dumps(data, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    raise SystemExit(int(data["sampled_status"] == "over"))
