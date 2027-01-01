"""Model two independent open shunt stubs from a backdrill section report."""
import argparse
import heapq
import itertools
import json
import math
from pathlib import Path

C = 299.792458  # mm/ns


def number(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected a finite number")
    return x


class MissingSection(ValueError):
    """The selected pair exists, but one of its two sections is absent."""


def lengths(report, sample, nets):
    sections = report["sections"]
    matches = [p for p in sections["pairs"] if p["sample"] == sample
               and {t["net"] for t in p["targets"]} == set(nets)]
    if len(matches) == 1 and len(set(nets)) == 2 and matches[0].get("status") == "missing":
        raise MissingSection("Missing one or both sections")
    if len(set(nets)) != 2 or len(matches) != 1 or "lines" not in matches[0]:
        raise ValueError("Need one complete, unambiguous measured pair for this sample and nets")
    pair = matches[0]
    legs = []
    for net in nets:
        target, = [t for t in pair["targets"] if t["net"] == net]
        row, = [r for r in sections["rows"] if r["sample"] == sample and r["side"] == pair["side"]
                and r["net"] == net and r["at_mm"] == target["at_mm"]]
        if row["line"] not in pair["lines"]:
            raise ValueError("Section line identity mismatch")
        center, error = number(row["residual_mm"]), number(row["uncertainty_mm"])
        if not 0 <= error <= center:
            raise ValueError("Need nonnegative residual length across the measurement interval")
        legs.append((center, center-error, center+error))
    return legs


def leg(angle, ratio):
    # Write the shunt admittance expression without tan() at a quarter wave.
    c = 2*math.cos(angle)
    y = 1j*ratio*math.sin(angle)
    return c/(c+y), -y/(c+y)


def db(value):
    return 20*math.log10(max(abs(value), 1e-15))


def frequencies(a):
    step = (a.stop_hz-a.start_hz)/(a.points-1)
    for i in range(a.points):
        yield (a.stop_hz if i == a.points-1 else
               a.start_hz + step*i)


def phase(theta, k):
    """Continuous argument of cos(theta) + j*k*sin(theta), including whole turns."""
    turns, angle = divmod(theta, math.tau)
    return turns*math.tau + math.atan2(k*math.sin(angle), math.cos(angle)) % math.tau


def interior_peak(a, legs, grid=None):
    # T = (1 + exp(-2j*phase))/2. Endpoint differences already occur in
    # the corner sweeps. Only an odd half-pi phase difference can beat them.
    k = 25/a.stub_ohm
    for f in frequencies(a) if grid is None else grid:
        if not f:
            continue
        scale = 2*math.pi*f*math.sqrt(a.er)*1e-9/C
        (p0, p1), (m0, m1) = [(phase(lo*scale, k), phase(hi*scale, k)) for _, lo, hi in legs]
        n = math.ceil((p0-m1)/math.pi - .5)
        target = (n+.5)*math.pi
        if target > p1-m0:
            continue
        plus = (max(p0, m0+target) + min(p1, m1+target))/2
        pair = [min(hi, max(lo, phase(phi, 1/k)/scale))
                for phi, (_, lo, hi) in zip((plus, plus-target), legs)]
        return pair
    return None


def band_search(a, legs, value, peak, pair):
    """Bound both phase-difference endpoints between frequencies by linear interpolation."""
    k = 25/a.stub_ohm
    scale = math.tau*math.sqrt(a.er)*1e-9/C
    rates = [(lo*scale, hi*scale) for _, lo, hi in legs]
    curvature = k*abs(k*k-1)/min(1., k*k)**2
    queue = []

    def edges(f):
        (p0, p1), (m0, m1) = [(phase(lo*f, k), phase(hi*f, k)) for lo, hi in rates]
        return p0-m1, p1-m0

    def enqueue(lo, hi, left, right):
        # For g = phi(a*f)-phi(b*f), |g''| <= curvature*(a²+b²).
        def error(x, y):
            return 0 if x == y else curvature*((x*(hi-lo))**2 + (y*(hi-lo))**2)/8

        low = min(left[0], right[0]) - error(rates[0][0], rates[1][1])
        high = max(left[1], right[1]) + error(rates[0][1], rates[1][0])
        if high-low >= math.pi or (math.ceil(low/math.pi-.5)+.5)*math.pi <= high:
            upper = db(.5)
        else:
            upper = db(max(abs(math.sin(low)), abs(math.sin(high)))/2)
        if upper > value:
            heapq.heappush(queue, (-upper, lo, hi, left, right))

    grid = iter(frequencies(a))
    lo = next(grid)
    left = edges(lo)
    for hi in grid:
        right = edges(hi)
        enqueue(lo, hi, left, right)
        lo, left = hi, right
    count = 0
    while queue and count < a.max_splits:
        upper = -queue[0][0]
        # Continue past the requested accuracy if the bound straddles the limit.
        if upper-value <= a.band_tol_db and not value <= a.max_scd_db < upper:
            break
        _, lo, hi, left, right = queue[0]
        mid = (lo+hi)/2
        if not lo < mid < hi:
            break
        heapq.heappop(queue)
        count += 1
        center = edges(mid)
        witness = interior_peak(a, legs, [mid])
        if witness is None:
            i = 0 if abs(math.sin(center[0])) >= abs(math.sin(center[1])) else 1
            witness = [legs[0][1+i], legs[1][2-i]]
        p, m = [leg(scale*mid*x, 2*k)[0] for x in witness]
        actual = db((p-m)/2)
        if actual > value:
            value, peak, pair = actual, mid, witness
        enqueue(lo, mid, left, center)
        enqueue(mid, hi, center, right)
    upper = max(value, -queue[0][0]) if queue else value
    return dict(lower_db=value, upper_db=upper, gap_db=upper-value, splits=count,
                converged=upper-value <= a.band_tol_db, worst_hz=peak, lengths_mm=pair,
                unresolved_limit=value <= a.max_scd_db < upper)


def sweep(a, pair, stream=None, extra=None):
    delay = [length*math.sqrt(a.er)*1e-9/C for length in pair]
    worst, minimum, peak = -math.inf, math.inf, None
    grid = frequencies(a) if extra is None else sorted(set(frequencies(a)) | {extra})
    for f in grid:
        (p, rp), (m, rm) = [leg(2*math.pi*f*t, 50/a.stub_ohm) for t in delay]
        cd, dd = db((p-m)/2), db((p+m)/2)
        if cd > worst:
            worst, peak = cd, f
        minimum = min(minimum, dd)
        if stream:
            for j, row in enumerate(((rp, 0, p, 0), (0, rm, 0, m), (p, 0, rp, 0), (0, m, 0, rm))):
                stream.write((f"{f:.17g} " if j == 0 else "  ") +
                             " ".join(f"{v.real:.17g} {v.imag:.17g}" for v in row) + "\n")
    return dict(lengths_mm=pair, max_scd_db=worst, worst_hz=peak, min_sdd21_db=minimum)


def analyze(a):
    if not (1 <= number(a.er) and number(a.stub_ohm) > 0 and 2 <= a.points <= 100000
            and 0 <= number(a.start_hz) < number(a.stop_hz)
            and -300 <= number(a.max_scd_db) <= 0):
        raise ValueError("Check dielectric, impedance, sweep and conversion limit")
    if (a.stop_hz-a.start_hz)/(a.points-1) <= math.ulp(a.stop_hz):
        raise ValueError("Frequency step too small")
    report = json.loads(a.report.read_text(encoding="utf-8-sig"))
    try:
        legs = lengths(report, a.sample, a.nets)
    except MissingSection as exc:
        return dict(sample=a.sample, nets=a.nets, source_status=report["sampled_status"],
                    sampled_status="over" if report["sampled_status"] == "over" else "unconfirmed",
                    incomplete=True, reason=str(exc), export_case=None, max_scd_db=None, worst_hz=None,
                    band=None, cases=None, five_case_max_scd_db=None)
    cases = {"center": [leg[0] for leg in legs]}
    for left, right in itertools.product((1, 2), repeat=2):
        name = ("low" if left == 1 else "high") + "_" + ("low" if right == 1 else "high")
        cases[name] = [legs[0][left], legs[1][right]]
    results = {key: sweep(a, pair) for key, pair in cases.items()}
    worst = max(results, key=lambda k: results[k]["max_scd_db"])
    value = results[worst]["max_scd_db"]
    corner_max = value
    pair = interior_peak(a, legs)
    if pair is not None:
        interior = sweep(a, pair)
        if abs(interior["max_scd_db"] - db(.5)) > 1e-8:
            raise ValueError("Cannot resolve interior peak at this precision")
        if value < interior["max_scd_db"]:
            worst = "interior"
            cases[worst] = pair
            results[worst] = interior
        value = db(.5)
    band = None
    if a.band_tol_db is not None:
        if number(a.band_tol_db) <= 0 or not 0 <= a.max_splits <= 100000:
            raise ValueError("Expected positive band tolerance and 0 to 100000 splits")
        band = band_search(a, legs, value, results[worst]["worst_hz"], cases[worst])
        if band["lower_db"] > value:
            worst = "adaptive"
            cases[worst] = band["lengths_mm"]
            results[worst] = sweep(a, cases[worst], extra=band["worst_hz"])
            value = band["lower_db"]
    source = report["sampled_status"]
    if source not in ("within", "over", "unconfirmed"):
        raise ValueError("Invalid source report status")
    incomplete = source == "unconfirmed" or bool(report.get("incomplete"))
    if band and (band["unresolved_limit"] or not band["converged"]):
        incomplete = True
    outside = value > a.max_scd_db or source == "over"
    export = worst if a.export_case == "worst" else a.export_case
    if a.touchstone:
        if a.touchstone.suffix.lower() != ".s4p":
            raise ValueError("Expected .s4p output")
        with a.touchstone.open("x", encoding="ascii") as stream:
            stream.write(f"! Ideal independent shunt stubs, {export}, near+ near- far+ far-\n# Hz S RI R 50\n")
            sweep(a, cases[export], stream, band["worst_hz"] if export == "adaptive" else None)
    return dict(band=band, sample=a.sample, nets=a.nets, source_status=source, cases=results,
                er=a.er, stub_ohm=a.stub_ohm, points=a.points, start_hz=a.start_hz, stop_hz=a.stop_hz,
                max_scd_db=value, worst_case=worst, limit_db=a.max_scd_db,
                five_case_max_scd_db=corner_max, worst_hz=results[worst]["worst_hz"],
                export_case=export if a.touchstone else None, incomplete=incomplete,
                sampled_status="over" if outside else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--nets", nargs=2, required=True, metavar=("PLUS", "MINUS"))
    for arg in ("er", "stub-ohm", "start-hz", "stop-hz", "max-scd-db"):
        parser.add_argument("--"+arg, type=float, required=True)
    parser.add_argument("--points", type=int, required=True)
    parser.add_argument("--band-tol-db", type=float, help="Bound continuous-band peak to this dB gap")
    parser.add_argument("--max-splits", type=int, default=10000)
    parser.add_argument("--touchstone", type=Path)
    parser.add_argument("--export-case", choices=("worst", "center", "low_low", "low_high", "high_low", "high_high"),
                        default="center")
    args = parser.parse_args()
    try:
        data = analyze(args)
        print(json.dumps(data, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, OSError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[data["sampled_status"]])
