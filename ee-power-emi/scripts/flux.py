"""Measure winding inductance in matching current bins on rising and falling ramps."""
import argparse
import csv
import json
import math
from pathlib import Path

from inductor import Flux, scalar
from switching import capture, channel, finite


def ramp(data, bounds, lag, sign, cfg):
    t, v, i = data
    lo, hi = [finite(x)*1e9 for x in bounds]
    if lo >= hi:
        raise ValueError("Time windows must increase")
    voltage = channel(t,v,lo,hi)
    current = channel(t,i,lo+lag,hi+lag)
    if not voltage or not current:
        return None, "outside_trace"
    if max(voltage[0], current[0]) > cfg["max_gap_ns"]*(1+1e-10):
        return None, "sampling_gap"
    # Use current samples only to locate bin edges. Voltage may have different knots.
    knots = [lo+lag, *current[2], hi+lag]
    points = [(ts-lag,current[1](ts)) for ts in knots]
    if any(sign*(b[1]-a[1]) < 0 for a,b in zip(points,points[1:])):
        return None, "current_reversal"
    return (points, voltage, current), None


def edge(points, target):
    exact = [t for t,i in points if i == target]
    if len(exact)>1:
        return None
    if exact:
        return exact[0]
    for (a,i),(b,j) in zip(points,points[1:]):
        if min(i,j) < target < max(i,j):
            return a+(b-a)*(target-i)/(j-i)
    return None


def measure(trace, low, high, lag, resistance):
    points, voltage, current = trace
    a, b = edge(points, low), edge(points, high)
    if a is None or b is None:
        return dict(reason="missing_or_ambiguous_endpoint")
    start, stop = sorted((a,b))
    knots = sorted({start,stop,*(t for t in voltage[2] if start<t<stop),
                    *(t-lag for t in current[2] if start<t-lag<stop)})
    values = [voltage[1](t)-resistance*current[1](t+lag) for t in knots]
    area = math.fsum((y-x)*(u+v)/2 for x,y,u,v in
                     zip(knots,knots[1:],values,values[1:]))/1000
    value = area/((high-low) if a<b else (low-high))
    if value <= 0:
        return dict(reason="nonpositive_inductance", flux_uvs=area)
    return dict(start_ns=start, end_ns=stop, flux_uvs=area, uh=value)


def analyze(path):
    cfg = json.loads(path.read_text())
    bins = [scalar(x,0,True) for x in cfg["edges_a"]]
    if len(bins)<2 or any(b<=a for a,b in zip(bins,bins[1:])):
        raise ValueError("Current bin edges must increase")
    scalar(cfg["max_gap_ns"])
    resistance = scalar(cfg["hot_mohm"],0,True)/1000
    lag = finite(cfg.get("current_lag_ns",0))
    floor = scalar(cfg["min_uh"])
    spread = scalar(cfg["max_split_pct"],0,True)
    model = None
    if "model" in cfg:
        ref = json.loads((path.parent/cfg["model"]).read_text())
        model = Flux(ref["parts"][cfg.get("part",ref["installed"])]["incremental_uh"])
        tolerance = scalar(cfg["max_error_pct"],0,True)
    times, volts, amps = capture(path.parent,dict(v_col="winding_v",i_col="current_a") | cfg)
    voff = finite(cfg.get("offset_mv",0))/1000
    ioff = finite(cfg.get("offset_ma",0))/1000
    data = times, [x-voff for x in volts], [x-ioff for x in amps]
    rows, readings, errors, splits, missing, failures = [], [], [], [], [], []
    for idx,windows in enumerate(cfg["cycles"]):
        traces = {name:ramp(data,windows[name+"_s"],lag,sign,cfg)
                  for name,sign in (("rise",1),("fall",-1))}
        for low, high in zip(bins,bins[1:]):
            key = dict(cycle=idx,low_a=low,high_a=high)
            row = dict(key)
            if model:
                if high > model.points[-1][0]:
                    missing.append(dict(key,reason="outside_model"))
                else:
                    row["expected_uh"] = (model.linkage(high)-model.linkage(low))/(high-low)
            for name,(trace,reason) in traces.items():
                obs = dict(reason=reason) if reason else measure(trace,low,high,lag,resistance)
                row[name] = obs
                event = dict(key,ramp=name)
                if "reason" in obs:
                    missing.append(dict(event,reason=obs["reason"]))
                    continue
                readings.append(dict(event,uh=obs["uh"]))
                if obs["uh"] < floor:
                    failures.append(dict(event,reason="inductance"))
                if "expected_uh" in row:
                    error = 100*abs(obs["uh"]/row["expected_uh"]-1)
                    errors.append(error)
                    obs["error_pct"] = error
                    if error > tolerance:
                        failures.append(dict(event,reason="model"))
            if "uh" in row["rise"] and "uh" in row["fall"]:
                a,b = row["rise"]["uh"],row["fall"]["uh"]
                row["split_pct"] = 200*abs(a-b)/(a+b)
                splits.append(row["split_pct"])
                if row["split_pct"] > spread:
                    failures.append(dict(key,reason="split"))
            rows.append(row)
    if not rows:
        raise ValueError("Provide at least one cycle")
    return dict(bins=rows,minimum=min(readings,key=lambda x:x["uh"],default=None),
                max_error_pct=max(errors,default=None),max_split_pct=max(splits,default=None),
                failures=failures,missing=missing,incomplete=bool(missing),
                sampled_status="over" if failures else "unconfirmed" if missing else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(result := analyze(args.config), indent=2, allow_nan=False))
    except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,OSError,csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]])
