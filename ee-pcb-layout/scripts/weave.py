"""Bound differential skew over unknown registration of a first-harmonic glass weave model."""
import argparse
import cmath
import json
import math
from pathlib import Path


def number(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected finite numeric input")
    return float(x)


def pair(values):
    x, y = values
    return number(x), number(y)


def segments(points):
    path = [pair(p) for p in points]
    rows = [(a, b, math.dist(a, b)) for a, b in zip(path, path[1:])]
    if not rows or any(length <= 0 for _, _, length in rows):
        raise ValueError("Each path needs at least one segment and no repeated adjacent points")
    return rows


def integral(rows, axis, pitch, origin):
    # Midpoint form of the analytic line integral avoids endpoint subtraction near parallelism.
    def project(point):
        return ((point[0]-origin[0])*axis[0] + (point[1]-origin[1])*axis[1])/pitch

    terms = []
    for a, b, length in rows:
        start, end = project(a), project(b)
        half = math.pi*(end-start)
        sinc = math.sin(half)/half if half else 1.
        terms.append(length*sinc*cmath.exp(1j*math.pi*(start+end)))
    return complex(math.fsum(t.real for t in terms), math.fsum(t.imag for t in terms))


def bound(positive, negative, delta_mm, fixed, angle, case):
    base = number(case["base_ps_mm"])
    pitches = pair(case["pitch_mm"])
    amps = pair(case["amplitude_ps_mm"])
    if min(pitches) <= 0 or min(amps) < 0 or sum(amps) >= base:
        raise ValueError("Use positive periods and a positive minimum local delay")
    theta = math.radians(angle-number(case["axis_deg"]))
    c, s = math.cos(theta), math.sin(theta)
    origin = (positive or negative)[0][0]
    axis_ps = []
    for axis, pitch, amp in zip(((c, -s), (s, c)), pitches, amps):
        delta = integral(negative, axis, pitch, origin) - integral(positive, axis, pitch, origin)
        axis_ps.append(amp*abs(delta))
    center = fixed + delta_mm*base
    radius = sum(axis_ps)
    return dict(center_ps=center, axis_ps=axis_ps, radius_ps=radius,
                min_ps=center-radius, max_ps=center+radius, worst_abs_ps=abs(center)+radius)


def analyze(cfg, paths=None):
    if paths is None:
        paths = segments(cfg["positive_mm"]), segments(cfg["negative_mm"])
    positive, negative = paths
    lengths = [math.fsum(row[2] for row in path) for path in (positive, negative)]
    def evaluate(angle, case, fixed):
        return bound(positive, negative, lengths[1]-lengths[0], fixed, angle, case)

    return rank_angles(cfg, lengths, evaluate)


def rank_angles(cfg, lengths, evaluate):
    fixed = number(cfg.get("fixed_n_minus_p_ps", 0))
    limit, reserve = number(cfg["limit_ps"]), number(cfg.get("reserve_ps", 0))
    if min(limit, reserve) < 0 or not cfg["cases"]:
        raise ValueError("Specify at least one case and nonnegative skew limit and reserve")
    installed = number(cfg["installed_deg"])
    candidates = []
    for angle in dict.fromkeys([installed, *map(number, cfg.get("candidate_deg", []))]):
        cases = {name: evaluate(angle, case, fixed)
                 for name, case in cfg["cases"].items()}
        worst = max(cases, key=lambda k: cases[k]["worst_abs_ps"])
        skew = cases[worst]["worst_abs_ps"]
        candidates.append(dict(angle_deg=angle, cases=cases, worst_case=worst, worst_abs_ps=skew,
                               margin_ps=limit-reserve-skew))
    current = candidates[0]
    best = max(candidates, key=lambda row: row["margin_ps"])
    return dict(positive_mm=lengths[0], negative_mm=lengths[1], fixed_n_minus_p_ps=fixed,
                limit_ps=limit, reserve_ps=reserve, installed=current, best=best,
                candidates=candidates, feasible=sum(c["margin_ps"] >= 0 for c in candidates),
                sampled_status="over" if current["margin_ps"] < 0 else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")))
        print(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, KeyError, OSError, TypeError, AttributeError, ArithmeticError) as exc:
        p.error(str(exc))
    return int(report["sampled_status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
