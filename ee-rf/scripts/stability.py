# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Screen sampled small-signal two-port stability and worst passive terminations."""
import argparse
import cmath
import json
import math
import tempfile
from pathlib import Path
from fractions import Fraction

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


def boundary(a, b, product, fixed, current, mapped):
    """First singular radius at this port, holding the opposite disk fixed."""
    if abs(fixed*b) >= 1:
        return dict(status="blocked", critical_abs=0., critical_rl_db=None,
                    variable_ri=[0.,0.], fixed_ri=[(1/b).real,(1/b).imag])
    peak = mapped["max_abs"]
    if peak < 1:
        return dict(status="all_passive", critical_abs=None, critical_rl_db=None)
    opposite = (cmath.rect(fixed,math.radians(mapped["termination_deg"]))
                if mapped["termination_deg"] is not None else 0j)
    variable = 1/(a+product*opposite/(1-b*opposite))
    critical = 1/peak
    return dict(status="strict", critical_abs=critical, critical_rl_db=20*math.log10(peak),
                radius_margin=critical-current, variable_ri=[variable.real,variable.imag],
                fixed_ri=[opposite.real,opposite.imag])


def limiting_boundary(rows, key):
    candidates = ((r["hz"],r["bounded"][key]) for r in rows)
    limiting = min(((hz,b) for hz,b in candidates if b["critical_abs"] is not None),
                   key=lambda item:item[1]["critical_abs"],default=None)
    if limiting is None:
        return dict(status="all_passive",critical_abs=None,critical_rl_db=None,at_hz=None)
    return dict(limiting[1],at_hz=limiting[0])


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
                  source_boundary=boundary(a,b,product,load,source,pin),
                  load_boundary=boundary(b,a,product,source,load,pout),
                  passed=False, singular_pair=None)
    src, dst = result["source_boundary"], result["load_boundary"]
    if src["critical_abs"] is not None and source >= src["critical_abs"]:
        gs, gl = complex(*src["variable_ri"]), complex(*src["fixed_ri"])
    elif dst["critical_abs"] is not None and load >= dst["critical_abs"]:
        gl, gs = complex(*dst["variable_ri"]), complex(*dst["fixed_ri"])
    else:
        result["passed"] = True
        return result
    result["singular_pair"] = dict(source_ri=[gs.real,gs.imag], load_ri=[gl.real,gl.imag],
                                   residual_abs=abs((1-a*gs)*(1-b*gl)-product*gs*gl))
    return result


def joint_boundary(s, source, load, current):
    """First common return-loss degradation, with each radius capped at unity."""
    def radius(r, db):
        if not r or db == 0:
            return r
        return 10**min(0., math.log10(r)+db/20)

    def evaluate(db):
        rs,rl = radius(source,db),radius(load,db)
        return rs,rl,bounded(s,rs,rl)

    if current["passed"]:
        # At the upper endpoint every originally nonzero radius is one.
        lo = 0.
        hi = max((-20*math.log10(r) for r in (source,load) if r),default=0.)+1
        if evaluate(hi)[2]["passed"]:
            return dict(status="no_crossing", margin_db=None)
    else:
        hi = 0.
        lo = -1.
        while not evaluate(lo)[2]["passed"]:
            lo *= 2
    # Nested disks give a monotone feasibility test. Keep both endpoints.
    for _ in range(64):
        mid = (lo+hi)/2
        if hi-lo <= 1e-13 or mid == lo or mid == hi:
            break
        if evaluate(mid)[2]["passed"]:
            lo = mid
        else:
            hi = mid
    rs,rl,result = evaluate(hi)
    return dict(status="strict", margin_db=hi, last_pass_db=lo,
                source_abs=rs,load_abs=rl,singular_pair=result["singular_pair"])


def sweep_audit(rows, lo, hi, limit):
    """Summarize measured failures and plan additional points without interpolation."""
    if limit is not None and not 0 < limit < math.inf:
        raise ValueError("--max-gap-hz must be finite and positive")
    hz = [r["hz"] for r in rows]
    plan = []
    widest = 0.
    for i,(a,b) in enumerate(zip(hz,hz[1:])):
        widest = max(widest,b-a)
        if limit is None:
            continue
        intervals = math.ceil((Fraction(str(b))-Fraction(str(a)))/Fraction(str(limit)))
        if intervals>1:
            plan.append(dict(start_hz=a,stop_hz=b,additional_points=intervals-1,
                             intervals=intervals,after_index=i))
    missing = sorted({lo,hi}-{hz[0],hz[-1]})
    if limit is not None:
        for a,b,edge in ((lo,hz[0],"lower"),(hz[-1],hi,"upper")):
            if a<b:
                n = math.ceil((Fraction(str(b))-Fraction(str(a)))/Fraction(str(limit)))
                plan.append(dict(start_hz=a,stop_hz=b,additional_points=n,intervals=n,edge=edge))
    plan.sort(key=lambda r:r["start_hz"])
    additional = sum(p["additional_points"] for p in plan)
    proposed = None
    if additional <= 1000:
        proposed = []
        for segment in plan:
            start,stop = (Fraction(str(segment[k])) for k in ("start_hz","stop_hz"))
            n = segment["intervals"]
            first = 0 if segment.get("edge")=="lower" else 1
            until = n+1 if segment.get("edge")=="upper" else n
            proposed.extend(float(start+(stop-start)*i/n) for i in range(first,until))
        if len(set(proposed)) != additional or set(proposed).intersection(hz):
            raise ValueError("Requested resweep exceeds representable frequency resolution")
    breaks = {p["after_index"] for p in plan if "after_index" in p}
    groups = []
    criteria = {"conditional":lambda r:not r["unconditional"],
                "mu_floor":lambda r:r["unconditional"] and not r["passed"],
                "bounded":lambda r:"bounded" in r and not r["bounded"]["passed"]}
    for name,failed in criteria.items():
        group = None
        for i,row in enumerate(rows):
            if not failed(row):
                group = None
                continue
            if group is None or i-1 in breaks:
                group = dict(reason=name,first_index=i,start_hz=hz[i],
                             previous_hz=hz[i-1] if i else None)
                groups.append(group)
            group.update(last_index=i,stop_hz=hz[i],count=i-group["first_index"]+1,
                         next_hz=hz[i+1] if i+1<len(hz) else None)
    return dict(lo_hz=lo,hi_hz=hi,max_gap_hz=widest if len(hz)>1 else None,
                limit_hz=limit,missing_edges_hz=missing,segments=plan,
                additional_points=additional,proposed_hz=proposed,failure_groups=groups)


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
                row["bounded"]["joint"] = joint_boundary(s,*radii,row["bounded"])
            rows.append(row)
    if not rows:
        raise ValueError("No samples in band")
    worst = min((r for r in rows if r["min_mu"] is not None), key=lambda r: r["min_mu"], default=None)
    failed = [r["hz"] for r in rows if not r["passed"]]
    report = dict(file=str(args.file),z0_ohm=z0, required_mu=args.min_mu, samples=len(rows),
                minimum_mu=worst["min_mu"] if worst else None, at_hz=worst["hz"] if worst else None,
                conditional_count=sum(not r["unconditional"] for r in rows), violations=len(failed),
                failed_hz=failed, sampled_status="over" if failed else "within", points=rows)
    audit = sweep_audit(rows,float(lo),float(hi),args.max_gap_hz)
    report.update(coverage=audit,incomplete=bool(audit["segments"]))
    if report["incomplete"] and not failed:
        report["sampled_status"] = "unconfirmed"
    if args.source_max is not None:
        unsafe = [r["hz"] for r in rows if not r["bounded"]["passed"]]
        limits = [dict(r["bounded"]["joint"],at_hz=r["hz"]) for r in rows
                  if r["bounded"]["joint"]["margin_db"] is not None]
        joint = min(limits,key=lambda x:x["margin_db"],
                    default=dict(status="no_crossing",margin_db=None,at_hz=None))
        report["bounded"] = dict(joint=joint,source_max=args.source_max,load_max=args.load_max,
                                 source_boundary=limiting_boundary(rows,"source_boundary"),
                                 load_boundary=limiting_boundary(rows,"load_boundary"),
                                 failed_hz=unsafe, violations=len(unsafe))
    if args.svg:
        from stability_plot import envelope
        samples = []
        for f,s in zip(network.f,network.s):
            if lo <= f <= hi:
                a,rev,fwd,b = map(complex,s.flat)
                samples.append((float(f),a,b,rev*fwd))
        report["bounded"]["grid"] = envelope(samples,boundary,response)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--lo", type=float, help="Lower frequency in Hz")
    parser.add_argument("--hi", type=float, help="Upper frequency in Hz")
    parser.add_argument("--max-gap-hz",type=float,help="Require measured band edges and limit adjacent spacing")
    parser.add_argument("--min-mu", type=float, default=1, help="Additional floor on both mu factors")
    parser.add_argument("--source-max",type=float,help="Maximum source reflection magnitude")
    parser.add_argument("--load-max",type=float,help="Maximum load reflection magnitude")
    parser.add_argument("--svg",type=Path,help="Draw the bounded source/load feasibility grid")
    args = parser.parse_args()
    if args.svg and (args.source_max is None or args.load_max is None or args.svg.suffix.lower() != ".svg"
                     or args.svg.resolve() == args.file.resolve()):
        parser.error("Use a separate .svg output with both reflection bounds")
    try:
        result = analyze(args)
        payload = json.dumps(result,indent=2,allow_nan=False)
        if args.svg:
            from stability_plot import svg
            with tempfile.TemporaryDirectory(dir=args.svg.parent) as tmp:
                path = Path(tmp)/"bounds.svg"
                path.write_text(svg(result),encoding="utf-8")
                path.replace(args.svg)
        print(payload)
        return {"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]]
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
