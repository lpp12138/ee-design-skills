"""Measure source-synchronous SDR/DDR timing for multiple data lanes on a shared clock."""
import argparse
from bisect import bisect_right, bisect_left
import csv
from decimal import Decimal
import json
import math
from pathlib import Path

from eye import finite


def intervals(times, values, bit, threshold, gap):
    """Continuous valid spans. Never interpolate through missing samples."""
    spans = []
    for a,b,x,y in zip(times,times[1:],values,values[1:]):
        if b-a>gap+1e-9:
            continue
        left,right = (x-threshold,y-threshold) if bit=="1" else (threshold-x,threshold-y)
        if max(left,right)<0:
            continue
        if left<0:
            a = a+(b-a)*left/(left-right)
        elif right<0:
            b = a+(b-a)*left/(left-right)
        if spans and spans[-1][1]==a:
            spans[-1] = spans[-1][0],b
        else:
            spans.append((a,b))
    return spans


def crossing_slots(times, clock, cfg, n, ui, gap):
    level = finite(cfg["clock_v"])
    mode = cfg["mode"]
    first = cfg["first_edge"]
    tolerance = finite(cfg["alignment_ps"])
    if mode not in ("rising","falling","both") or first not in ("rising","falling"):
        raise ValueError("Use rising, falling or both and a valid first edge")
    if mode!="both" and mode!=first:
        raise ValueError("SDR first edge must match mode")
    if not 0<tolerance<ui/2:
        raise ValueError("Alignment must be positive and below half the nominal UI")
    slots = [[] for _ in range(n)]
    for j,(a,b,x,y) in enumerate(zip(times,times[1:],clock,clock[1:])):
        if b-a>gap+1e-9 or not (x<level<=y or x>level>=y):
            continue
        edge = "rising" if x<level else "falling"
        if mode!="both" and mode!=edge:
            continue
        t = a+(b-a)*(level-x)/(y-x)
        i = math.floor(t/ui+.5)
        if 0<=i<n:
            if y==level and (j+2>=len(times) or times[j+2]-b>gap+1e-9
                             or (clock[j+2]-level)*(x-level)>=0):
                edge = "ambiguous"
            slots[i].append((t,edge))
    for i,events in enumerate(slots):
        expected = first if mode!="both" or i%2==0 else ("falling" if first=="rising" else "rising")
        if len(events)!=1:
            yield i,expected,None,"multiple" if events else "missing"
        elif events[0][1]=="ambiguous":
            yield i,expected,None,"ambiguous"
        elif events[0][1]!=expected:
            yield i,expected,None,"polarity"
        elif abs(events[0][0]-i*ui)>tolerance:
            yield i,expected,None,"alignment"
        else:
            yield i,expected,events[0][0],None


def measure(cfg, folder):
    lanes = cfg["lanes"]
    if not isinstance(lanes,dict) or not lanes or cfg["clock_column"] in lanes:
        raise ValueError("Specify distinct clock and data columns")
    n = len(next(iter(lanes.values())))
    if not n or any(not isinstance(s,str) or len(s)!=n or set(s)-set("01") for s in lanes.values()):
        raise ValueError("Use equal-length binary strings for all lanes")
    ui,gap,delay,setup,hold,vil,vih = (finite(cfg[k]) for k in
        ("ui_ps","max_gap_ps","clock_delay_ps","setup_ps","hold_ps","vil_v","vih_v"))
    if not 0<gap<ui or min(setup,hold)<0 or vil>=vih:
        raise ValueError("Check sample gap, UI, timing limits and logic thresholds")
    origin = Decimal(str(cfg["first_s"]))
    times,clock = [],[]
    data = {k:[] for k in lanes}
    with (folder/cfg["waveform"]).open(encoding="utf-8-sig",newline="") as stream:
        for row in csv.DictReader(stream):
            t = finite((Decimal(row["time_s"])-origin)*Decimal("1e12"))
            if times and t<=times[-1]:
                raise ValueError("Expected strictly increasing sample times")
            times.append(t)
            clock.append(finite(row[cfg["clock_column"]]))
            for k in lanes:
                data[k].append(finite(row[k]))
    valid = {(k,bit):intervals(times,data[k],bit,level,gap) for k in lanes
             for bit,level in (("0",vil),("1",vih))}
    checks,skipped = [],[]
    for i,edge,t,reason in crossing_slots(times,clock,cfg,n,ui,gap):
        if reason:
            skipped.append(dict(index=i,reason=reason))
            continue
        sample = t+delay
        left,right = sample-setup,sample+hold
        a,b = bisect_right(times,left)-1,bisect_left(times,right)
        if a<0 or b>=len(times) or any(times[j+1]-times[j]>gap+1e-9 for j in range(a,b)):
            skipped.append(dict(index=i,reason="coverage"))
            continue
        for k,bits in lanes.items():
            bit = bits[i]
            volts = data[k]
            def at(x):
                j = bisect_right(times,x)-1
                if times[j]==x:
                    return volts[j]
                return volts[j]+(x-times[j])*(volts[j+1]-volts[j])/(times[j+1]-times[j])
            points = [at(left),at(right),*volts[a+1:b]]
            margin = min(points)-vih if bit=="1" else vil-max(points)
            spans = valid[k,bit]
            j = bisect_right(spans,(sample,math.inf))-1
            sm = hm = None
            if j>=0 and sample<=spans[j][1]:
                sm,hm = left-spans[j][0],spans[j][1]-right
            checks.append(dict(index=i,lane=k,edge=edge,bit=bit,clock_offset_ps=t-i*ui,
                               sample_error=sm is None,setup_margin_ps=sm,hold_margin_ps=hm,aperture_margin_v=margin))
    def worst(key):
        return min((r for r in checks if r[key] is not None),key=lambda r:r[key],default=None)
    slow,fast,voltage = map(worst,("setup_margin_ps","hold_margin_ps","aperture_margin_v"))
    feasible = None
    if not skipped and all(r["setup_margin_ps"] is not None for r in checks):
        lower,upper = delay-slow["setup_margin_ps"],delay+fast["hold_margin_ps"]
        if lower<=upper:
            feasible = dict(min_ps=lower,max_ps=upper,mid_ps=(lower+upper)/2)
    failed = [r for r in checks if r["aperture_margin_v"]<0]
    return dict(sample_errors=sum(r["sample_error"] for r in checks),checked=len(checks),skipped=skipped,incomplete=bool(skipped),failed=len(failed),
                worst_setup=slow,worst_hold=fast,worst_voltage=voltage,clock_delay_range=feasible,
                checks=checks,sampled_status="over" if failed else ("partial" if skipped else "within"))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    args = p.parse_args()
    try:
        report = measure(json.loads(args.config.read_text()),args.config.parent)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,ArithmeticError,csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit({"within":0,"over":1,"partial":2}[report["sampled_status"]])
