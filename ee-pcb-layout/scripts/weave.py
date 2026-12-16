"""Bound differential skew over unknown registration of a first-harmonic glass weave model."""
import argparse
import cmath
import heapq
import json
import math
from pathlib import Path

from weave_panel import panel
from weave_plot import export_svg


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
    if paths is None and "pairs" in cfg:
        return panel(cfg, analyze)
    if paths is None:
        paths = segments(cfg["positive_mm"]), segments(cfg["negative_mm"])
    positive, negative = paths
    lengths = [math.fsum(row[2] for row in path) for path in (positive, negative)]
    def evaluate(angle, case, fixed):
        return bound(positive, negative, lengths[1]-lengths[0], fixed, angle, case)

    return rank_angles(cfg, lengths, evaluate, lambda case: curvature(positive, negative, case))


def curvature(positive, negative, case):
    # Translation changes the phase of both legs equally, so choose a central origin
    # to tighten the bound on the angular second derivative of their phasor difference.
    rows = [*positive, *negative]
    points = [p for a, b, _ in rows for p in (a, b)]
    origin = tuple((min(values)+max(values))/2 for values in zip(*points))
    radial = [(length, max(math.dist(a, origin), math.dist(b, origin))) for a, b, length in rows]
    total = 0.
    for pitch, amp in zip(pair(case["pitch_mm"]), pair(case["amplitude_ps_mm"])):
        if pitch <= 0 or amp < 0:
            raise ValueError("Expected positive pitch and nonnegative amplitude")
        k = math.tau/pitch
        total += amp*math.fsum(length*(k*r+(k*r)**2) for length, r in radial)
    return total


def window(angle, tolerance, precision, max_samples, budget, evaluate, bounds):
    queue = []
    winner = None
    samples = 0

    def sample(at):
        nonlocal winner, samples
        cases = evaluate(at)
        worst = max(cases, key=lambda k: cases[k]["worst_abs_ps"])
        values = {k: row["worst_abs_ps"] for k, row in cases.items()}
        if winner is None or values[worst] > winner[0]:
            winner = (values[worst], at, worst, cases)
        samples += 1
        return values

    def push(left, right, a, b):
        # Bound each complex phasor's linear interpolation error BEFORE taking
        # absolute values. The norm of its linear interpolant is convex.
        factor = math.radians(right-left)**2/8
        upper = max(max(a[k], b[k])+factor*bounds[k] for k in a)
        heapq.heappush(queue, (-upper, left, right, a, b))

    low, high = angle-tolerance, angle+tolerance
    if not low < angle < high:
        raise ValueError("Angle tolerance too small to resolve at this angle")
    center = sample(angle)
    push(low, angle, sample(low), center)
    push(angle, high, center, sample(high))
    while samples < max_samples and -queue[0][0]-winner[0] > precision:
        _, left, right, a, b = queue[0]
        mid = (left+right)/2
        if not left < mid < right:
            break
        heapq.heappop(queue)
        row = sample(mid)
        push(left, mid, a, row)
        push(mid, right, row, b)
    lower, witness, worst, cases = winner
    upper = max(lower, -queue[0][0])
    status = "over" if lower > budget else "within" if upper <= budget else "unconfirmed"
    details = dict(min_deg=low, max_deg=high, witness_deg=witness, samples=samples,
                   nominal_ps=max(center.values()), lower_ps=lower, upper_ps=upper, gap_ps=upper-lower,
                   margin_lower_ps=budget-upper, margin_upper_ps=budget-lower,
                   converged=upper-lower <= precision, status=status)
    return dict(angle_deg=angle, cases=cases, worst_case=worst, worst_abs_ps=upper,
                margin_ps=None if status == "unconfirmed" else budget-upper, window=details)


def rank_angles(cfg, lengths, evaluate, curvature_fn):
    fixed = number(cfg.get("fixed_n_minus_p_ps", 0))
    limit, reserve = number(cfg["limit_ps"]), number(cfg.get("reserve_ps", 0))
    if min(limit, reserve) < 0 or not cfg["cases"]:
        raise ValueError("Specify at least one case and nonnegative skew limit and reserve")
    installed = number(cfg["installed_deg"])
    tolerance = number(cfg.get("angle_tolerance_deg", 0))
    precision = number(cfg.get("angle_precision_ps", .005))
    cap = cfg.get("angle_max_samples", 4097)
    if tolerance < 0 or precision <= 0 or type(cap) is not int or cap < 3:
        raise ValueError("Use nonnegative tolerance, positive precision and at least 3 samples")
    bounds = {k: curvature_fn(case) for k, case in cfg["cases"].items()} if tolerance else {}

    def at(angle):
        return {name: evaluate(angle, case, fixed) for name, case in cfg["cases"].items()}

    candidates = []
    for angle in dict.fromkeys([installed, *map(number, cfg.get("candidate_deg", []))]):
        if tolerance:
            candidates.append(window(angle, tolerance, precision, cap, limit-reserve, at, bounds))
            continue
        cases = at(angle)
        worst = max(cases, key=lambda k: cases[k]["worst_abs_ps"])
        skew = cases[worst]["worst_abs_ps"]
        candidates.append(dict(angle_deg=angle, cases=cases, worst_case=worst, worst_abs_ps=skew,
                               margin_ps=limit-reserve-skew))
    current = candidates[0]
    best = min(candidates, key=lambda row: row["worst_abs_ps"])
    status = current["window"]["status"] if tolerance else ("over" if current["margin_ps"] < 0 else "within")
    return dict(positive_mm=lengths[0], negative_mm=lengths[1], fixed_n_minus_p_ps=fixed,
                limit_ps=limit, reserve_ps=reserve, installed=current, best=best,
                candidates=candidates, feasible=sum(c["worst_abs_ps"] <= limit-reserve for c in candidates),
                sampled_status=status)


def angle_options(parser):
    parser.add_argument("--angle-tolerance-deg", type=float, help="Symmetric panel rotation tolerance")
    parser.add_argument("--angle-precision-ps", type=float, help="Requested bound gap in ps")
    parser.add_argument("--angle-max-samples", type=int, help="Evaluation budget per candidate")


def read_config(args):
    cfg = json.loads(args.config.read_text(encoding="utf-8-sig"))
    for key in ("angle_tolerance_deg", "angle_precision_ps", "angle_max_samples"):
        if getattr(args, key) is not None:
            cfg[key] = getattr(args, key)
    return cfg


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    angle_options(p)
    p.add_argument("--svg", type=Path, help="Export an angle and skew margin chart")
    args = p.parse_args()
    try:
        report = analyze(read_config(args))
        export_svg(args.svg, report, args.config)
        print(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, KeyError, OSError, TypeError, AttributeError, ArithmeticError) as exc:
        p.error(str(exc))
    return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
