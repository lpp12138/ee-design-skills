"""Fold a known NRZ pattern and measure receiver margins on piecewise-linear traces."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from decimal import Decimal
import json
import math
from pathlib import Path


def finite(x):
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("Expected finite scope values and settings")
    return x


def traces(cfg, folder):
    bits = cfg["bits"]
    if not isinstance(bits,str) or set(bits) != {"0","1"}:
        raise ValueError("Provide an aligned binary string containing both levels")
    start = Decimal(str(cfg["start_s"]))
    rate = finite(cfg["rate_bps"])
    gap = finite(cfg["max_gap_ui"])
    if rate<=0 or not 0<gap<=1:
        raise ValueError("Check data rate and maximum sample gap")
    times, volts = [], []
    with (folder/cfg["waveform"]).open(encoding="utf-8-sig",newline="") as stream:
        for row in csv.DictReader(stream):
            t = finite((Decimal(row["time_s"])-start)*Decimal(str(rate)))
            if times and t<=times[-1]:
                raise ValueError("Expected increasing sample times")
            times.append(t)
            volts.append(finite(row["voltage_v"]))
    return fold(bits,times,volts,gap)


def fold(bits,times,volts,gap):
    # Extend coverage only at the record boundaries. Snapping internal
    # samples can collapse consecutive adaptive ngspice time steps.
    if len(times)>=2:
        if 0<times[0]<=1e-12:
            times[0] = 0.
        if 0<len(bits)-times[-1]<=1e-12:
            times[-1] = float(len(bits))
    rows, skipped = [], []
    for i,bit in enumerate(bits):
        a,b = bisect_right(times,i)-1, bisect_left(times,i+1)
        if a<0 or b>=len(times) or any(times[j+1]-times[j]>gap+1e-12 for j in range(a,b)):
            skipped.append(i)
            continue
        left = volts[a]+(i-times[a])*(volts[a+1]-volts[a])/(times[a+1]-times[a])
        right = volts[b]+(i+1-times[b])*(volts[b]-volts[b-1])/(times[b]-times[b-1])
        points = [(0.,left)]+[(times[j]-i,volts[j]) for j in range(a+1,b)]+[(1.,right)]
        rows.append((i,int(bit),points))
    return rows,skipped


def value(points, t):
    for (a,x),(b,y) in zip(points,points[1:]):
        if t<=b:
            return x+(y-x)*(t-a)/(b-a)
    return points[-1][1]


def windows(rows,vil,vih):
    # Merge invalid phase ranges across all bits. Re-crossings split the eye.
    bad = []
    for _,bit,points in rows:
        for (a,x),(b,y) in zip(points,points[1:]):
            left,right = (x-vih,y-vih) if bit else (vil-x,vil-y)
            if min(left,right)>=0:
                continue
            if max(left,right)>0:
                cross = a+(b-a)*left/(left-right)
                if left<0:
                    b = cross
                else:
                    a = cross
            bad.append((a,b))
    out = []
    cursor = 0.
    for a,b in sorted(bad):
        if cursor<a:
            out.append((cursor,a))
        cursor = max(cursor,b)
    if cursor<1:
        out.append((cursor,1.))
    return out


def analyze(cfg, rows, skipped):
    ui = 1e12/finite(cfg["rate_bps"])
    vil,vih = finite(cfg["vil_v"]),finite(cfg["vih_v"])
    phase = finite(cfg["sample_ui"])
    setup,hold = finite(cfg["setup_ps"])/ui,finite(cfg["hold_ps"])/ui
    if vil>=vih or min(setup,hold)<0 or not setup<=phase<=1-hold:
        raise ValueError("Require VIL < VIH and a sampling aperture inside one UI")
    result = dict(ui_ps=ui,observed=len(rows),skipped=skipped,incomplete=bool(skipped),
                  sample_ui=phase,eye_height_v=None,eye_width_ps=None,aperture_margin_v=None,
                  setup_margin_ps=None,hold_margin_ps=None,sample_margin_v=None,best_sample_ui=None,windows_ui=[],sampled_status="partial")
    if not rows:
        return result
    center = {0:[],1:[]}
    margins = []
    for i,bit,points in rows:
        center[bit].append(value(points,phase))
        samples = [(t,value(points,t)) for t in (phase-setup,phase+hold)]
        samples.extend((t,v) for t,v in points if phase-setup<t<phase+hold)
        margins.extend((v-vih if bit else vil-v,i,t,v) for t,v in samples)
    margin,i,t,v = min(margins)
    result.update(aperture_margin_v=margin,worst=dict(bit_index=i,phase_ui=t,voltage_v=v))
    if center[0] and center[1]:
        high,low = min(center[1]),max(center[0])
        spans = windows(rows,vil,vih)
        left,right = max(spans,key=lambda pair:pair[1]-pair[0],default=(0.,0.))
        best = (left+setup+right-hold)/2 if right-left>=setup+hold and spans else None
        for a,b in spans:
            if a<=phase<=b:
                result.update(setup_margin_ps=(phase-a-setup)*ui,hold_margin_ps=(b-phase-hold)*ui)
        if skipped:
            best = None
        result.update(low_max_v=low,high_min_v=high,eye_height_v=high-low,
                      sample_margin_v=min(high-vih,vil-low),windows_ui=spans,
                      eye_width_ps=(right-left)*ui,best_sample_ui=best)
    result["sampled_status"] = "over" if margin<0 else ("partial" if skipped else "within")
    return result


def plot(path, cfg, rows, report):
    if not rows:
        raise ValueError("No complete intervals available to plot")
    vil,vih = float(cfg["vil_v"]),float(cfg["vih_v"])
    phase = report["sample_ui"]
    left = phase-float(cfg["setup_ps"])/report["ui_ps"]
    right = phase+float(cfg["hold_ps"])/report["ui_ps"]
    data = [v for _,_,points in rows for _,v in points]+[vil,vih]
    lo,hi = min(data),max(data)
    def x(t):
        return 78+640*t
    def y(v):
        return 340-240*(v-lo)/(hi-lo)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="422" viewBox="0 0 760 422">',
           '<rect width="760" height="422" fill="#f8fafc"/><g font-family="Arial,sans-serif" fill="#193349">']
    def label(a,b,s,size=13,anchor="start"):
        svg.append(f'<text x="{a}" y="{b}" font-size="{size}" text-anchor="{anchor}">{s}</text>')
    label(30,34,"NRZ receiver eye",22)
    label(721,33,f'{len(rows)} observed UI   /   {len(report["skipped"])} skipped',14,"end")
    label(30,61,"Blue: expected 1    Orange: expected 0    Shading: sampling aperture",14)
    svg.append(f'<rect x="{x(left)}" width="{x(right)-x(left)}" y="84" height="272" fill="#dde7f1"/>')
    for t in (0,.25,.5,.75,1):
        svg.append(f'<path d="M{x(t)} 84v272" stroke="#c1ccd8"/>')
        label(x(t),379,f"{t:g}",13,"middle")
    for limit in (vil,vih):
        svg.append(f'<path d="M78 {y(limit)}h640" stroke="#52637b" stroke-dasharray="5 4"/>')
        label(70,y(limit)+4,f"{limit:.3g} V",13,"end")
    for _,bit,points in rows:
        color = "#106497" if bit else "#af4811"
        pts = " ".join(f"{x(t):.2f},{y(v):.2f}" for t,v in points)
        svg.append(f'<polyline points="{pts}" stroke="{color}" stroke-width="1.7" opacity=".7" fill="none"/>')
    svg.append(f'<path d="M{x(phase)} 84v272" stroke="#1b3147" stroke-width="2"/>')
    for a,b in report["windows_ui"]:
        svg.append(f'<path d="M{x(a)} 355H{x(b)}" stroke="#08826c" stroke-width="5"/>')
    label(398,406,"Phase (UI)    /    Green: common valid intervals",14,"middle")
    path.write_text("\n".join(svg+["</g></svg>\n"]),encoding="utf-8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    parser.add_argument("--svg",type=Path)
    args = parser.parse_args()
    try:
        cfg = json.loads(args.config.read_text())
        rows,skipped = traces(cfg,args.config.parent)
        result = analyze(cfg,rows,skipped)
        if args.svg and rows:
            plot(args.svg,cfg,rows,result)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,TypeError,KeyError,ArithmeticError,OSError,csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"partial":2}[result["sampled_status"]])
