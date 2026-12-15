# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Compute bilateral transducer power gain for specified source and load sweeps."""
import argparse
import json
import math
from pathlib import Path

from cascade import align_networks
from stability import sample


def wave(gamma):
    return dict(real=gamma.real, imag=gamma.imag, magnitude=abs(gamma))


def reflection(a, b, product, termination):
    if not product:
        return wave(a)
    denominator = 1-b*termination
    return wave(a+product*termination/denominator) if denominator else None


def evaluate(f, s, source, load, args):
    a, rev, fwd, b = map(complex, s.flat)
    if abs(source) >= 1 or abs(load) > 1:
        raise ValueError(f"{f} Hz: require |source| < 1 and |load| <= 1")
    product = rev*fwd
    denominator = (1-a*source)*(1-b*load)-product*source*load
    row = dict(hz=float(f), source=wave(source), load=wave(load),
               gamma_in=reflection(a, b, product, load), gamma_out=reflection(b, a, product, source),
               denominator_abs=abs(denominator), unconditional=sample(f, s, 1)["unconditional"],
               gain_linear=None, gain_db=None, matched_db=None, change_db=None, delivered_dbm=None,
               violation=False)
    if fwd:
        row["matched_db"] = 20*math.log10(abs(fwd))
    if not denominator:
        row["reason"] = "Singular terminated two-port"
        return row
    correction = (1-abs(source)**2)*(1-abs(load)**2)/abs(denominator)**2
    row["gain_linear"] = abs(fwd)**2*correction
    if row["gain_linear"]:
        row["change_db"] = 10*math.log10(correction)
        row["gain_db"] = 10*math.log10(row["gain_linear"])
        if args.available_dbm is not None:
            row["delivered_dbm"] = args.available_dbm+row["gain_db"]
    if args.min_gain_db is not None:
        row["violation"] = row["gain_db"] is None or row["gain_db"] < args.min_gain_db
    return row


def analyze(args):
    for value in (args.min_gain_db, args.available_dbm):
        if value is not None and not math.isfinite(value):
            raise ValueError("Expected finite power and gain")
    files = {"device": args.device}
    if args.source:
        files["source"] = args.source
    if args.load:
        files["load"] = args.load
    nets, stages, f, z0 = align_networks(list(files.values()), [], args, [2]+[1]*(len(files)-1))
    inputs = dict(zip(files, stages))
    gamma = {role: net.s[:, 0, 0] for role, net in zip(files, nets) if role != "device"}
    source = gamma.get("source", [0j]*len(f))
    load = gamma.get("load", [0j]*len(f))
    rows = [evaluate(freq, s, complex(gs), complex(gl), args)
            for freq, s, gs, gl in zip(f, nets[0].s, source, load)]
    valid = [r for r in rows if r["gain_linear"] is not None]
    worst = min(valid, key=lambda r: r["gain_linear"], default=None)
    incomplete = len(valid) < len(rows)
    failed = [r["hz"] for r in rows if r["violation"]]
    status = "within" if args.min_gain_db is not None else "unrated"
    return dict(z0_ohm=z0, inputs=inputs, available_dbm=args.available_dbm,
                required_gain_db=args.min_gain_db, minimum_gain_db=worst["gain_db"] if worst else None,
                at_hz=worst["hz"] if worst else None, minimum_delivered_dbm=worst["delivered_dbm"] if worst else None,
                conditional_count=sum(not r["unconditional"] for r in rows),
                violations=len(failed), failed_hz=failed, incomplete=incomplete,
                sampled_status="under" if failed else "unconfirmed" if incomplete else status, points=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("device", type=Path, help="Two-port S2P, port 1 input")
    p.add_argument("--source", type=Path, help="S1P looking into source, default matched")
    p.add_argument("--load", type=Path, help="S1P looking into load, default matched")
    p.add_argument("--lo", type=float, help="Lower band edge in Hz")
    p.add_argument("--hi", type=float, help="Upper band edge in Hz")
    p.add_argument("--interpolate", action="store_true", help="Allow complex linear interpolation")
    p.add_argument("--available-dbm", type=float, help="Available source power at each frequency")
    p.add_argument("--min-gain-db", type=float, help="Minimum transducer power gain")
    try:
        result = analyze(p.parse_args())
        print(json.dumps(result, indent=2, allow_nan=False))
        return {"under": 1, "unconfirmed": 3}.get(result["sampled_status"], 0)
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
