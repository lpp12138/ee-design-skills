"""Generate reciprocal S4P samples for two symmetric lossless coupled lines."""
import argparse
import math


def mode(hz, impedance, delay_ps, reference):
    theta = 2*math.pi*hz*delay_ps*1e-12
    ratio = impedance/reference
    sine = 1j*math.sin(theta)
    divisor = 2*math.cos(theta) + sine*(ratio+1/ratio)
    return sine*(ratio-1/ratio)/divisor, 2/divisor


def matrix(hz, even, odd, reference):
    re, te = mode(hz, *even, reference)
    ro, to = mode(hz, *odd, reference)
    r, t, n, f = (re+ro)/2, (te+to)/2, (re-ro)/2, (te-to)/2
    return ((r,t,n,f), (t,r,f,n), (n,f,r,t), (f,n,t,r))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("even", "odd"):
        p.add_argument("--"+key, type=float, nargs=2, required=True, metavar=("OHM", "DELAY_PS"))
    p.add_argument("--reference", type=float, default=50)
    p.add_argument("--stop-hz", type=float, required=True)
    p.add_argument("--steps", type=int, required=True, help="Number of intervals from DC")
    args = p.parse_args()
    if args.steps < 1 or not all(0 < x < math.inf for x in (*args.even, *args.odd, args.reference, args.stop_hz)):
        p.error("Expected positive impedances, delays, stop frequency and step count")
    print(f"! Synthetic symmetric lines, ports A-near A-far B-near B-far, even/odd [ohm, ps] {args.even} {args.odd}")
    print(f"# Hz S RI R {args.reference}")
    for i in range(args.steps+1):
        hz = args.stop_hz*i/args.steps
        for j, row in enumerate(matrix(hz, args.even, args.odd, args.reference)):
            print(f"{hz:.16g}" if not j else " ", *(f"{v.real:.15g} {v.imag:.15g}" for v in row))
