# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy","scikit-rf"]
# ///
"""Compare lossy matching networks at nominal values and independent tolerance extremes."""
import argparse
import itertools
import json
import math
from pathlib import Path

from cascade import load
import match_bounds


def number(x, positive=False):
    if type(x) not in (float,int) or not math.isfinite(x) or x<0 or (positive and not x):
        raise ValueError("Expected a nonnegative finite parameter or positive component value")
    return x


def impedance(part, value, w):
    r = number(part["esr_ohm"])
    if part["kind"][1]=="L":
        winding = complex(r,w*value*1e-9)
        return winding/(1+1j*w*number(part.get("parallel_pf",0))*1e-12*winding)
    return complex(r,w*number(part.get("series_nh",0))*1e-9-1/(w*value*1e-12))


def evaluate(hz, gamma, center, radius, z0, parts, values, limits):
    # Normalize the wave incident on the load to one. I is current times Z0.
    v,i = 1+gamma,1-gamma
    dv,di = 1.,-1.
    losses, reversed_parts = [], []
    for index,(part,value) in enumerate(zip(parts,values)):
        z = impedance(part,value,math.tau*hz)/z0
        if (z.imag if part["kind"][1]=="L" else -z.imag) <= 0:
            reversed_parts.append(index)
        if part["kind"][0]=="S":
            losses.append(z.real*abs(i)**2)
            v += z*i
            dv += z*di
        else:
            y = 1/z
            losses.append(y.real*abs(v)**2)
            i += y*v
            di += y*dv
    incident = abs((v+i)/2)**2
    reflection = (v-i)/(v+i)
    reflected = abs(reflection)**2
    delivered = max(0,1-abs(gamma)**2)/incident
    absorbed = [p/incident for p in losses]
    dissipated = math.fsum(absorbed)
    rl = -20*math.log10(max(1e-15,abs(reflection)))
    if radius:
        b,d = (dv+di)/2,(dv-di)/2
        interval = match_bounds.bounds((v+i)/2-b*gamma,b,(v-i)/2-d*gamma,d,center,radius)
    else:
        interval = dict(min_rl_db=rl,max_rl_db=rl,min_delivered_pct=100*delivered,
                        max_delivered_pct=100*delivered,conservative=False)
    failed, uncertain = [], []
    for label,metric in (("return_loss","rl_db"),("delivered","delivered_pct")):
        if interval["max_"+metric]<limits["min_"+metric]:
            failed.append(label)
        elif interval["min_"+metric]<limits["min_"+metric]:
            uncertain.append(label)
    if reversed_parts and limits["require_reactance"]:
        failed.append("reactance")
    return dict(hz=hz,values=values,rl_db=rl,gamma_real=reflection.real,gamma_imag=reflection.imag,
                reflected_pct=100*reflected,delivered_pct=100*delivered,dissipated_pct=100*dissipated,
                component_pct=[100*x for x in absorbed],reactance_changed=reversed_parts,
                balance_error=abs(1-reflected-delivered-dissipated),failed=failed,uncertain=uncertain,**interval)


def candidate(parts, samples, z0, limits):
    choices = []
    for part in parts:
        if part["kind"] not in ("SL","PL","SC","PC"):
            raise ValueError("Use SL, PL, SC or PC in load-to-source order")
        value = number(part["value"],True)
        tol = number(part["tolerance_pct"])/100
        if tol>=1:
            raise ValueError("Tolerance must be below 100 percent")
        choices.append(sorted({value,value*(1-tol),value*(1+tol)}))
    points = [evaluate(*sample,z0,parts,values,limits)
              for values in itertools.product(*choices) for sample in samples]
    failed = any(p["failed"] for p in points)
    incomplete = any(p["uncertain"] for p in points)
    return dict(load_to_source=parts,points=points,meets=not failed and not incomplete,
                status="over" if failed else "unconfirmed" if incomplete else "within",
                incomplete=incomplete,
                return_bound=min(points,key=lambda p:p["min_rl_db"]),
                delivery_bound=min(points,key=lambda p:p["min_delivered_pct"]),
                worst_return=min(points,key=lambda p:p["rl_db"]),
                worst_delivery=min(points,key=lambda p:p["delivered_pct"]),
                worst_dissipation=max(points,key=lambda p:p["dissipated_pct"]),
                max_balance_error=max(p["balance_error"] for p in points))


def analyze(path, override=None, feed=None):
    cfg = json.loads(path.read_text())
    source = feed or override or path.parent/cfg["load"]
    if feed:
        samples,z0 = match_bounds.samples(json.loads(feed.read_text()))
    else:
        (net,),z0 = load([source],[],[1])
        samples = [(float(f),complex(g),complex(g),0.) for f,g in zip(net.f,net.s[:,0,0])]
    if any(f<=0 or abs(g)>1+1e-12 for f,g,_,_ in samples):
        raise ValueError("Use positive frequencies and a passive load")
    if (number(cfg["min_rl_db"])>=300 or number(cfg["min_delivered_pct"])>100
            or type(cfg["require_reactance"]) is not bool):
        raise ValueError("Check return loss limit, delivery percentage and reactance requirement")
    options = {name:candidate(parts,samples,z0,cfg) for name,parts in cfg["candidates"].items()}
    current = options[cfg["installed"]]
    good = [name for name,c in options.items() if c["meets"]]
    return dict(file=source.name,source_path=str(source),z0_ohm=z0,frequency_hz=[row[0] for row in samples],
                feed_bounds=bool(feed),incomplete=current["incomplete"],
                baseline=candidate([],samples,z0,cfg),candidates=options,installed=current,
                recommended=max(good,key=lambda name:options[name]["delivery_bound"]["min_delivered_pct"],default=None),
                sampled_status=current["status"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    inputs=p.add_mutually_exclusive_group()
    inputs.add_argument("--feed-report",type=Path,help="Use feed.py JSON including complex uncertainty disks")
    inputs.add_argument("--load",type=Path,help="Override the configured S1P with a new feed-point sweep")
    args=p.parse_args()
    try:
        result=analyze(args.config,args.load,args.feed_report)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,KeyError,IndexError,TypeError,ArithmeticError,AttributeError,OSError) as exc:
        p.error(str(exc))
    raise SystemExit({"over":1,"within":0,"unconfirmed":3}[result["sampled_status"]])
