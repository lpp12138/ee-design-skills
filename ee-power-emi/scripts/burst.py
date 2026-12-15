# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Sweep relative load timing by superposition and verify the worst schedule in ngspice."""
import argparse
import bisect
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from pdn import positive
from transfer import pins


def topology(network):
    nodes = {"0":"0"}
    lines = ["Incremental multi-load PDN", ".options method=gear maxord=2 reltol=1e-7 vntol=1e-10"]
    connected = {"0"}
    links = []
    for i,edge in enumerate(network["branches"]):
        a,b = pins(edge)
        a,b = [nodes.setdefault(v,f"n{len(nodes)}") for v in (a,b)]
        r = positive(edge["r_mohm"])*1e-3
        l = float(edge.get("l_nh",0))*1e-9
        if not 0 <= l < math.inf:
            raise ValueError("Expected nonnegative inductance")
        c = positive(edge["c_uf"])*1e-6 if "c_uf" in edge else None
        if not c:
            links.append({a,b})
        lines.append(f"R{i} {a} {f'r{i}' if l or c else b} {r}")
        if l:
            lines.append(f"L{i} r{i} {f'l{i}' if c else b} {l}")
        if c:
            lines.append(f"C{i} {'l' if l else 'r'}{i} {b} {c}")
    for _ in nodes:
        for link in links:
            if connected & link:
                connected.update(link)
    if connected!=set(nodes.values()):
        raise ValueError("Each circuit node needs a DC path to reference node 0")
    pairs = {name:tuple(nodes[k] for k in pins(port)) for name,port in network["ports"].items()}
    return lines,pairs


def run(base, pairs, pulses, starts, step, stop):
    lines = base.copy()
    for i,(name,start) in enumerate(starts.items()):
        a,b = pairs[name]
        amp,rise,hold,fall = pulses[name]
        # PWL supplies explicit breakpoints at all corners, including delayed events.
        end = start+rise+hold
        knots = [(start,0),(start+rise,1),(end,1),(end+fall,0)]
        if start:
            knots.insert(0,(0,0))
        control = " ".join(f"{time_ns}n {level}" for time_ns,level in knots)
        lines.append(f"Vp{i} p{i} 0 PWL({control})")
        lines.append(f"B{i} {a} {b} I={amp/2}*(1-cos({math.pi}*v(p{i})))")
    def diff(a,b):
        if b=="0":
            return f"v({a})"
        if a=="0":
            return f"-v({b})"
        return f"v({a},{b})"
    lines += [".control","set wr_singlescale","set numdgt=16",
              f"tran {step*1e-9} {stop*1e-9} 0 {step*1e-9}",
              "wrdata burst.dat "+" ".join(diff(a,b) for a,b in pairs.values()),"quit",".endc",".end"]
    deck = "\n".join(lines)+"\n"
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp,"burst.cir").write_text(deck)
        p = subprocess.run(["ngspice","-n","-b","burst.cir"],cwd=tmp,capture_output=True,text=True)
        path = Path(tmp,"burst.dat")
        if p.returncode or not path.exists():
            raise ValueError((p.stderr+p.stdout)[-800:])
        a = np.loadtxt(path,ndmin=2)
    t = a[:,0]*1e9
    if (a.shape[1]!=len(pairs)+1 or not np.isfinite(a).all() or np.any(np.diff(t)<=0)
            or not math.isclose(t[-1],stop,rel_tol=1e-8)):
        raise ValueError("Incomplete transient trace")
    return t,a[:,1:]*1000,deck


def combine(basis, starts, stop):
    # The sum of piecewise-linear traces can only have extrema on their merged knots.
    t = np.unique(np.concatenate([[0.,stop],*(basis[k][0]+v for k,v in starts.items())]))
    t = t[t<=stop]
    y = np.zeros((len(t),basis[next(iter(starts))][1].shape[1]))
    for key,start in starts.items():
        times,values,_ = basis[key]
        for i,col in enumerate(values.T):
            y[:,i] += np.interp(t-start,times,col,left=0.)
    return t,y


def summarize(t,y,limits):
    result = {}
    for (name,limit),v in zip(limits.items(),y.T):
        lo,hi = int(np.argmin(v)),int(np.argmax(v))
        low,high = max(0.,-float(v[lo])),max(0.,float(v[hi]))
        result[name] = dict(droop_mv=low,droop_ns=float(t[lo]) if low else None,
                            overshoot_mv=high,overshoot_ns=float(t[hi]) if high else None,
                            limit_mv=limit,margin_mv=limit-max(low,high))
    return result


def jitter_windows(rows, jitter):
    # Only rate centers whose sampled range covers both jitter endpoints.
    times = [row["offset_ns"] for row in rows]
    windows = []
    for t in times:
        left = bisect.bisect_right(times,t-jitter)-1
        right = bisect.bisect_left(times,t+jitter)
        if left<0 or right==len(times):
            continue
        worst = min(rows[left:right+1],key=lambda r:r["margin_mv"])
        windows.append(dict(center_ns=t,left_ns=times[left],right_ns=times[right],
                            worst_ns=worst["offset_ns"],margin_mv=worst["margin_mv"]))
    return windows


def analyze(path, export):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    network_path = path.parent/cfg["network"]
    network = json.loads(network_path.read_text(encoding="utf-8-sig"))
    base,pairs = topology(network)
    limits = {name:positive(p["limit_mv"]) for name,p in network["ports"].items()}
    shift = cfg["shift_port"]
    pulses,initial = {},{}
    step = positive(cfg["step_ns"])
    tolerance = positive(cfg["tolerance_mv"])
    for name,p in cfg["pulses"].items():
        if name not in pairs:
            raise ValueError(f"Unknown pulse port {name}")
        amp,rise,hold,fall = [positive(p[k]) for k in ("step_a","rise_ns","hold_ns","fall_ns")]
        pulses[name] = amp,rise,hold,fall
        initial[name] = float(p["start_ns"])
        step = min(step,rise/20,fall/20,hold/20)
    offsets = sorted(set(map(float,cfg["offsets_ns"])))
    if not offsets or shift not in initial:
        raise ValueError("Provide offsets and a driven shift port")
    schedules = [dict(initial,**{shift:initial[shift]+x}) for x in offsets]
    if not all(0 <= v < math.inf for row in schedules for v in row.values()):
        raise ValueError("All shifted start times must be finite and nonnegative")
    stop = max(row[k]+sum(pulses[k][1:]) for row in schedules for k in pulses)+positive(cfg["observe_ns"])
    def sweep(dt):
        basis = {k:run(base,pairs,pulses,{k:0},dt,stop) for k in pulses}
        return [summarize(*combine(basis,row,stop),limits) for row in schedules],basis
    coarse,_ = sweep(step)
    fine,basis = sweep(step/2)
    rows = []
    for offset,starts,a,b in zip(offsets,schedules,coarse,fine):
        worst = min(b,key=lambda n:b[n]["margin_mv"])
        change = max(abs(a[n][k]-b[n][k]) for n in b for k in ("droop_mv","overshoot_mv"))
        stable = all((a[n]["margin_mv"]<0)==(b[n]["margin_mv"]<0) for n in b)
        rows.append(dict(offset_ns=offset,starts_ns=starts,ports=b,worst_port=worst,
                         margin_mv=b[worst]["margin_mv"],change_mv=change,stable=stable and change<=tolerance))
    worst = min(rows,key=lambda r:r["margin_mv"])
    best = max(rows,key=lambda r:r["margin_mv"])
    jitter = float(cfg.get("jitter_ns",0))
    if not 0 <= jitter < math.inf:
        raise ValueError("Expected finite nonnegative jitter")
    windows = jitter_windows(rows,jitter)
    choice = max(windows,key=lambda r:r["margin_mv"],default=None)
    starts = worst["starts_ns"]
    t,y,deck = run(base,pairs,pulses,starts,step/2,stop)
    direct = summarize(t,y,limits)
    grid,combined = combine(basis,starts,stop)
    error = max(max(float(np.max(abs(v-np.interp(t,grid,col)))),
                    float(np.max(abs(col-np.interp(grid,t,v))))) for v,col in zip(y.T,combined.T))
    agreement = all((direct[k]["margin_mv"]<0)==(worst["ports"][k]["margin_mv"]<0) for k in limits)
    incomplete = error>tolerance or not agreement or not all(row["stable"] for row in rows)
    if export:
        export.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=export) as tmp:
            Path(tmp,"worst.cir").write_text(deck)
            np.savetxt(Path(tmp,"worst.csv"),np.column_stack([t,y]),delimiter=",",
                       header="time_ns,"+",".join(k+"_mv" for k in pairs),comments="")
            for name in ("worst.cir","worst.csv"):
                (Path(tmp)/name).replace(export/name)
    return dict(jitter_ns=jitter,windows=windows,best_window=choice,
                max_gap_ns=max((b-a for a,b in zip(offsets,offsets[1:])),default=None),
                network=network_path.name,shift_port=shift,step_ns=step/2,stop_ns=stop,
                tolerance_mv=tolerance,worst=worst,best=best,direct=direct,check_error_mv=error,
                schedules=rows,incomplete=incomplete,
                sampled_status="unconfirmed" if incomplete else "over" if worst["margin_mv"]<0 else "within")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--export",type=Path)
    args = p.parse_args()
    try:
        report = analyze(args.config,args.export)
        print(json.dumps(report,indent=2,allow_nan=False,ensure_ascii=False))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,OSError) as exc:
        p.error(str(exc))
    raise SystemExit({"over":1,"unconfirmed":3}.get(report["sampled_status"],0))
