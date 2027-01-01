# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Screen sampled small-signal two-port stability and worst passive terminations."""
import argparse
import cmath
import json
import math
from pathlib import Path

from cascade import load


def response(a, b, product):
    # Map the passive termination disk through (a - delta*g)/(1 - b*g).
    # A pole on or inside the disk prevents a finite bound.
    if not product:
        return dict(max_abs=abs(a), termination_deg=None)
    if abs(b) >= 1:
        return None
    scale = 1-abs(b)**2
    center = a+product*b.conjugate()/scale
    radius = abs(product)/scale
    # Invert q=(gamma-conj(b))/(1-b*gamma) without subtracting nearly equal waves.
    q = (center/abs(center) if center else 1)*(product.conjugate()/abs(product))
    gamma = (q+b.conjugate())/(1+b*q)
    return dict(max_abs=abs(center)+radius, termination_deg=math.degrees(cmath.phase(gamma)))


def sample(freq, s, minimum):
    a, reverse, forward, b = map(complex, s.flat)
    product = reverse*forward
    delta = a*b-product
    mag = abs(product)
    k = (1-abs(a)**2-abs(b)**2+abs(delta)**2)/(2*mag) if mag else None

    def mu(x, y):
        denominator = abs(y-x.conjugate()*delta)+mag
        return (1-abs(x)**2)/denominator if denominator else None

    mu1, mu2 = mu(a, b), mu(b, a)
    if not product:
        # Avoid cancellation at a perfectly reflecting port.
        mu1 = 1/abs(b) if b and abs(a) < 1 else None
        mu2 = 1/abs(a) if a and abs(b) < 1 else None
    stable = (abs(a) < 1 and abs(b) < 1 and
              (not product or (k > 1 and abs(delta) < 1 and mu1 > 1 and mu2 > 1)))
    factors = [v for v in (mu1, mu2) if v is not None]
    worst = min(factors, default=None)
    return dict(hz=float(freq), k=k, delta_abs=abs(delta), mu=mu1, mu_prime=mu2,
                min_mu=worst, unconditional=stable, passed=stable and (worst is None or worst >= minimum),
                input=response(a, b, product), output=response(b, a, product))


def bounded(s, source, load):
    """Check the terminated denominator over two origin-centered reflection disks."""
    a, rev, fwd, b = map(complex, s.flat)
    product = rev*fwd
    # Substitute Gamma = radius * unit_disk in each port reflection.
    pin = response(a, b*load, product*load)
    pout = response(b, a*source, product*source)
    rin = source*pin["max_abs"] if pin else None
    rout = load*pout["max_abs"] if pout else None
    result = dict(input=pin, output=pout, source_loop_max=rin, load_loop_max=rout,
                  passed=False, singular_pair=None)
    if abs(load*b) >= 1:
        gs, gl = 0j, 1/b
    elif abs(source*a) >= 1:
        gs, gl = 1/a, 0j
    elif rin >= 1:
        gl = cmath.rect(load,math.radians(pin["termination_deg"] or 0))
        gs = 1/(a+product*gl/(1-b*gl))
    elif rout >= 1:
        gs = cmath.rect(source,math.radians(pout["termination_deg"] or 0))
        gl = 1/(b+product*gs/(1-a*gs))
    else:
        result["passed"] = True
        return result
    result["singular_pair"] = dict(source_ri=[gs.real,gs.imag], load_ri=[gl.real,gl.imag],
                                   residual_abs=abs((1-a*gs)*(1-b*gl)-product*gs*gl))
    return result


def analyze(args):
    (network,), z0 = load([args.file], [])
    lo = network.f[0] if args.lo is None else args.lo
    hi = network.f[-1] if args.hi is None else args.hi
    if not network.f[0] <= lo <= hi <= network.f[-1]:
        raise ValueError("Specify a covered band in Hz")
    if not math.isfinite(args.min_mu) or args.min_mu < 1:
        raise ValueError("Expected --min-mu >= 1")
    radii = (args.source_max,args.load_max)
    if radii != (None,None) and not all(v is not None and 0 <= v <= 1 for v in radii):
        raise ValueError("Provide both source and load reflection bounds from 0 to 1")
    rows = []
    for f, s in zip(network.f,network.s):
        if lo <= f <= hi:
            row = sample(f,s,args.min_mu)
            if args.source_max is not None:
                row["bounded"] = bounded(s,*radii)
            rows.append(row)
    if not rows:
        raise ValueError("No samples in band")
    worst = min((r for r in rows if r["min_mu"] is not None), key=lambda r: r["min_mu"], default=None)
    failed = [r["hz"] for r in rows if not r["passed"]]
    report = dict(z0_ohm=z0, required_mu=args.min_mu, samples=len(rows),
                minimum_mu=worst["min_mu"] if worst else None, at_hz=worst["hz"] if worst else None,
                conditional_count=sum(not r["unconditional"] for r in rows), violations=len(failed),
                failed_hz=failed, sampled_status="over" if failed else "within", points=rows)
    if args.source_max is not None:
        unsafe = [r["hz"] for r in rows if not r["bounded"]["passed"]]
        report["bounded"] = dict(source_max=args.source_max,load_max=args.load_max,
                                 failed_hz=unsafe, violations=len(unsafe))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--lo", type=float, help="Lower frequency in Hz")
    parser.add_argument("--hi", type=float, help="Upper frequency in Hz")
    parser.add_argument("--min-mu", type=float, default=1, help="Additional floor on both mu factors")
    parser.add_argument("--source-max",type=float,help="Maximum source reflection magnitude")
    parser.add_argument("--load-max",type=float,help="Maximum load reflection magnitude")
    try:
        result = analyze(parser.parse_args())
        print(json.dumps(result, indent=2, allow_nan=False))
        return int(bool(result["violations"]))
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
