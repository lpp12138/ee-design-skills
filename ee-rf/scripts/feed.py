# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Move a measured one-port reflection through a known feed and bound measurement error."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from cascade import align_networks
from transducer import wave


def rl(magnitude):
    return -20*math.log10(max(magnitude,1e-15))


def evaluate(hz, measured, fixture, radius, limit):
    a, rev, fwd, b = map(complex,fixture.flat)
    product = rev*fwd
    offset = measured-a
    den = product+b*offset
    row = dict(hz=float(hz),input_gamma=wave(measured),input_rl_db=rl(abs(measured)))
    if not product or abs(den) <= radius*abs(b):
        return dict(row,status="unconfirmed",reason="zero transmission" if not product else "inverse pole in error disk")
    load = offset/den
    # Map the complex disk exactly. The inverse is (offset + e)/(den + b*e).
    scale = (abs(den)-radius*abs(b))*(abs(den)+radius*abs(b))
    center = (offset*den.conjugate()-radius**2*b.conjugate())/scale
    uncertainty = radius*abs(product)/scale
    lower,upper = max(0,abs(center)-uncertainty),abs(center)+uncertainty
    if not 1-b*load:
        return dict(row,status="unconfirmed",reason="singular reconstruction")
    check = a+product*load/(1-b*load)
    row.update(gamma=wave(load),load_rl_db=rl(abs(load)),residual=abs(check-measured),
               noise_gain=abs(product)/abs(den)**2,center=wave(center),radius=uncertainty,
               min_rl_db=rl(upper),max_rl_db=rl(lower))
    if abs(load) > 1+1e-12:
        return dict(row,status="unconfirmed",reason="nominal reflection exceeds passive range")
    if row["max_rl_db"] < limit:
        row["status"]="over"
    elif row["min_rl_db"] >= limit:
        row["status"]="within"
    else:
        row.update(status="unconfirmed",reason="return loss interval crosses limit")
    return row


def analyze(args):
    if not 0 <= args.min_rl_db < 300 or not math.isfinite(args.error) or args.error < 0:
        raise ValueError("Expected 0 <= return loss limit < 300 dB and nonnegative absolute error")
    files = [args.measured,args.fixture]
    nets,inputs,f,z0 = align_networks(files,[2] if args.flip else [],args,[1,2])
    rows = [evaluate(hz,complex(g),s,args.error,args.min_rl_db)
            for hz,g,s in zip(f,nets[0].s[:,0,0],nets[1].s)]
    valid = [r for r in rows if "gamma" in r and r["gamma"]["magnitude"] <= 1+1e-12]
    uncertain = [r["hz"] for r in rows if r["status"]=="unconfirmed"]
    failed = [r["hz"] for r in rows if r["status"]=="over"]
    exported = None
    if args.export and len(valid)==len(rows):
        if args.export.resolve() in [p.resolve() for p in files] or args.export.suffix.lower()!=".s1p":
            raise ValueError("Choose a separate .s1p output")
        args.export.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.export.parent) as tmp:
            path = Path(tmp)/"plane.s1p"
            with path.open("w",encoding="ascii") as out:
                print("! Nominal feed removal only. See JSON for uncertainty.",file=out)
                print("# Hz S RI R",z0,file=out)
                for r in rows:
                    print(r["hz"],r["gamma"]["real"],r["gamma"]["imag"],file=out)
            path.replace(args.export)
            exported = str(args.export)
    return dict(z0_ohm=z0,exported=exported,inputs=dict(zip(("measured","fixture"),inputs)),
                frequency_hz=[r["hz"] for r in valid],points=rows,error=args.error,
                min_required_db=args.min_rl_db,unconfirmed_hz=uncertain,failed_hz=failed,
                worst_input_db=min(r["input_rl_db"] for r in rows),
                worst_nominal_db=min((r["load_rl_db"] for r in valid),default=None),
                worst_lower_db=min((r["min_rl_db"] for r in valid),default=None),
                max_noise_gain=max((r["noise_gain"] for r in valid),default=None),
                max_residual=max((r["residual"] for r in valid),default=None),
                incomplete=bool(uncertain),sampled_status="over" if failed else "unconfirmed" if uncertain else "within")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("measured",type=Path)
    p.add_argument("fixture",type=Path)
    p.add_argument("--flip",action="store_true")
    p.add_argument("--min-rl-db",type=float,required=True)
    p.add_argument("--error",type=float,default=0,help="Absolute radius in complex reflection coefficient")
    p.add_argument("--lo",type=float)
    p.add_argument("--hi",type=float)
    p.add_argument("--interpolate",action="store_true")
    p.add_argument("--export",type=Path)
    args=p.parse_args()
    try:
        data=analyze(args)
        print(json.dumps(data,indent=2,allow_nan=False))
    except (ValueError,TypeError,IndexError,OSError,ArithmeticError) as exc:
        p.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[data["sampled_status"]])
