"""Select a fixed capacitor population across bias and layout cases."""
import argparse
import csv
from itertools import product
import json
import math
from pathlib import Path
import tempfile

from pdn import impedance, positive


def nonnegative(v):
    x = float(v)
    if not 0 <= x < math.inf:
        raise ValueError("Expected a nonnegative finite value")
    return x


def capacitance(curve, voltage):
    points = [(nonnegative(v), positive(c)) for v,c in curve]
    spans = list(zip(points, points[1:]))
    if not spans or any(a >= b for (a,_),(b,_) in spans):
        raise ValueError("Expected increasing bias voltages with capacitance in uF")
    for (a,x),(b,y) in spans:
        if a <= voltage <= b:
            return x+(y-x)*(voltage-a)/(b-a)
    raise ValueError(f"Bias {voltage} V outside measured curve")


def equivalent(bank, case, count, shared_scale):
    c = capacitance(bank["bias_curve_v_uf"], nonnegative(case["bias_v"]))*positive(case["c_scale"])
    esr = positive(bank["esr_mohm"])*positive(case["esr_scale"])
    mount = positive(case["mount_scale"])
    # One branch per bank: the common connection carries the entire bank current.
    l = (nonnegative(bank["esl_nh"])+nonnegative(bank["mount_nh"])*mount)/count
    l += nonnegative(bank["shared_nh"])*mount*shared_scale
    return (1, esr/count*1e-3, l*1e-9, c*count*1e-6)


def seeds(branches):
    # Between lossless series resonances, solve sum(C/(1-w²LC)) - 1/(w²Lf) = 0.
    # These cancellation points seed the finite-ESR search even for very narrow peaks.
    lf = branches["feed"][2]
    caps = [(l,c) for _,_,l,c in branches.values() if c]
    poles = sorted({1/(l*c) for l,c in caps if l})
    if lf:
        poles.insert(0,0.)
    direct = sum(c for l,c in caps if not l)
    if direct and poles:
        inverse_l = sum(1/l for l,c in caps if l) + (1/lf if lf else 0)
        poles.append(poles[-1]+inverse_l/direct)
    for left,right in zip(poles,poles[1:]):
        for _ in range(65):
            x = (left+right)/2
            if not left < x < right or any(x*l*c == 1 for l,c in caps):
                break
            value = sum(c/(1-x*l*c) for l,c in caps) - (1/(x*lf) if lf else 0)
            if value > 0:
                right = x
            else:
                left = x
        yield math.sqrt(x)/(2*math.pi)


def peaks(branches, grid):
    f = sorted(set(grid).union(x for x in seeds(branches) if grid[0] < x < grid[-1]))
    z = [impedance(branches,x) for x in f]
    candidates = [(z[0],f[0]),(z[-1],f[-1])]
    local = []
    for i in range(1,len(f)-1):
        if z[i-1] <= z[i] >= z[i+1] and (z[i-1] < z[i] or z[i+1] < z[i]):
            left,right = f[i-1], f[i+1]
            best = (z[i],f[i])
            for _ in range(50):
                a,b = (2*left+right)/3,(left+2*right)/3
                za,zb = impedance(branches,a),impedance(branches,b)
                best = max(best,(za,a),(zb,b))
                if za < zb:
                    left = a
                else:
                    right = b
            local.append(best)
    peak,hz = max(candidates+local)
    return dict(peak_mohm=peak*1000, peak_hz=hz,
                interior_peaks=[dict(hz=x,mohm=y*1000) for y,x in sorted(local,reverse=True)])


def analyze(spec, ppd, shared_scale):
    shared_scale = nonnegative(shared_scale)
    lo,hi = positive(spec["lo_hz"]),positive(spec["hi_hz"])
    target = positive(spec["droop_mv"])/positive(spec["step_a"])
    banks,cases,feed = spec["banks"],spec["cases"],spec["feed"]
    cap = spec["max_parts"]
    if not banks or not cases or "feed" in banks or not all([*banks,*cases]):
        raise ValueError("Provide named banks and cases, reserving feed for the supply")
    if hi <= lo or ppd < 1 or type(cap) is not int or cap < 0:
        raise ValueError("Check frequency range, points per decade and part budget")
    n = max(1,math.ceil(math.log10(hi/lo)*ppd))
    grid = [lo*(hi/lo)**(i/n) for i in range(n)]+[hi]
    choices = []
    for bank in banks.values():
        counts = bank["counts"]
        if not counts or any(type(k) is not int or k<0 for k in counts):
            raise ValueError("Use nonnegative integer part counts")
        choices.append(sorted(set(counts)))
    supply = (1,positive(feed["r_mohm"])*1e-3,nonnegative(feed["l_nh"])*1e-9,None)
    rows = []
    for counts in product(*choices):
        if sum(counts)>cap:
            continue
        parts = dict(zip(banks,counts))
        cost = sum(nonnegative(banks[k]["cost"])*v for k,v in parts.items())
        results = {}
        for name,case in cases.items():
            branches = {"feed":supply}
            for key,count in parts.items():
                if count:
                    branches[key] = equivalent(banks[key],case,count,shared_scale)
            result = peaks(branches,grid)
            result["branches"] = {k:dict(r_mohm=r*1e3,l_nh=l*1e9,c_uf=c*1e6 if c else None)
                                  for k,(_,r,l,c) in branches.items()}
            results[name] = result
        worst = max(results,key=lambda k:results[k]["peak_mohm"])
        peak = results[worst]["peak_mohm"]
        rows.append(dict(counts=parts, parts=sum(counts), cost=cost, worst_case=worst,
                         peak_mohm=peak, margin_mohm=target-peak, cases=results))
    if not rows:
        raise ValueError("No permitted population fits max_parts")
    rows.sort(key=lambda x:(x["cost"],x["parts"],x["peak_mohm"]))
    feasible = [row for row in rows if row["margin_mohm"]>=0]
    best = feasible[0] if feasible else min(rows,key=lambda x:x["peak_mohm"])
    return dict(shared_scale=shared_scale,lo_hz=lo,hi_hz=hi,ppd=ppd,target_mohm=target,evaluated=len(rows),
                feasible=len(feasible),best=best,candidates=rows,
                sampled_status="within" if feasible else "over")


def export(path, row):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out = Path(tmp)/"branches.csv"
        with out.open("w",encoding="utf-8",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["case","branch","count","r_mohm","l_nh","c_uf"])
            for case,data in row["cases"].items():
                for key,b in data["branches"].items():
                    writer.writerow([case,key,1,b["r_mohm"],b["l_nh"],b["c_uf"]])
        out.replace(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--ppd",type=int,default=100)
    p.add_argument("--shared-scale",type=float,default=1,help="Scale only the common inductance of each bank")
    p.add_argument("--export",type=Path,help="Write selected equivalent branches for pdn.py and pulse.py")
    p.add_argument("--all",action="store_true",help="Include all candidate results")
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")),args.ppd,args.shared_scale)
        if not args.all:
            del report["candidates"]
        if args.export:
            if args.export.exists() and args.export.samefile(args.config):
                raise ValueError("Use a separate output file")
            export(args.export,report["best"])
        print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,OSError,ArithmeticError,AttributeError) as exc:
        p.error(str(exc))
    raise SystemExit(int(not report["feasible"]))
