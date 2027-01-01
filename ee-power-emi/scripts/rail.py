"""Analyze sampled supply voltage in a scope CSV. Units: seconds, volts, mV."""
import argparse
import csv
import json
import math
import statistics
import sys
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path


def finite(value):
    try:
        x = Decimal(value)
        if x.is_finite() and math.isfinite(float(x)):
            return x
    except (InvalidOperation, TypeError):
        pass
    raise ValueError(f"Expected finite number, got {value!r}")


def window(a):
    start, end = a.start_s, a.end_s
    first = last = None
    data, pin = [], []
    with a.file.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        header = rows.fieldnames or []
        if (a.time_col == a.voltage_col or len(header)!=len(set(header)) or
                not {a.time_col, a.voltage_col}.issubset(header)):
            raise ValueError("Check --time-col and --voltage-col against the CSV header")
        if a.reset_col is not None and (a.reset_col not in header or a.reset_col in (a.time_col,a.voltage_col)):
            raise ValueError("Specify a distinct RESET voltage column")
        for row in rows:
            if None in row:
                raise ValueError(f"Line {rows.line_num}: extra CSV fields")
            t, v = finite(row[a.time_col]), finite(row[a.voltage_col])
            if last is not None and t <= last:
                raise ValueError(f"Line {rows.line_num}: timestamps must increase")
            if first is None:
                first = t
            last = t
            if (start is None or t >= start) and (end is None or t <= end):
                data.append((t, v))
                if a.reset_col is not None:
                    pin.append((t,finite(row[a.reset_col])))
    if len(data) < 2 or (start is not None and start < first) or (end is not None and end > last):
        raise ValueError("Choose an interval inside the trace with at least two samples")
    return data,pin


def time_statistics(data):
    """Integrate the linear interpolant, centering before squaring to reject DC."""
    span = data[-1][0]-data[0][0]
    ref = data[0][1]
    offset = sum((b-a)*((x-ref)+(y-ref)) for (a,x),(b,y) in zip(data,data[1:]))/(2*span)
    energy = Decimal(0)
    for (a,x),(b,y) in zip(data,data[1:]):
        u, v = (x-ref)-offset, (y-ref)-offset
        energy += (b-a)*(u*u+u*v+v*v)
    return ref+offset, (energy/(3*span)).sqrt()*1000


def excursions(data, threshold, direction, gap, release=None):
    """Measure threshold excursions with optional hysteresis. A clipped event gives a lower bound."""
    # Exact rational crossing times avoid rounding equal durations to opposite
    # sides of a limit when the two edges straddle a decade boundary.
    def crossing(a, b, x, y):
        return Fraction(a)+Fraction(b-a)*Fraction(x)/Fraction(x-y)

    release = threshold if release is None else release
    recovery = direction*(release-threshold)
    unknown_starts = []
    unknown = False
    events = []
    active = None
    last = None
    for t,v in data:
        depth = direction*(v-threshold)
        if last is not None:
            a,prev = last
            if gap is not None and t-a > gap:
                last = active = None
        if last is None:
            unknown = recovery < depth <= 0
            if unknown:
                unknown_starts.append(t)
        if depth > 0:
            if active is None:
                start = Fraction(t) if last is None else crossing(a,t,prev,depth)
                active = dict(start_s=start, clipped_start=last is None or unknown, peak_at_s=t,
                              peak_v=v, excess_mv=depth*1000, clipped_end=True)
                events.append(active)
                unknown = False
            if depth*1000 > active["excess_mv"]:
                active.update(peak_at_s=t, peak_v=v, excess_mv=depth*1000)
            active["end_s"] = t
        elif depth <= recovery:
            unknown = False
            if active is not None:
                active.update(end_s=crossing(a,t,prev-recovery,depth-recovery), clipped_end=False)
                active = None
        elif active is not None:
            active["end_s"] = t
        last = (t,depth)
    for event in events:
        event["duration_s"] = Fraction(event["end_s"])-event["start_s"]
    longest = max(events,key=lambda r:r["duration_s"],default=None)
    return dict(threshold_v=threshold, release_v=release, unknown_starts_s=unknown_starts,
                events=events, count=len(events), longest=longest,
                longest_s=longest["duration_s"] if longest else Fraction(0),
                total_s=math.fsum(r["duration_s"] for r in events),
                clipped=sum(r["clipped_start"] or r["clipped_end"] for r in events))


def reset_timing(out, sense, hold, limit):
    """Ideal OR of comparator faults, followed by qualification and recovery timers."""
    sources = out["excursions"]
    model = out["reset"] = dict(sense_delay_s=sense, reset_hold_s=hold,
                                pulses=[], filtered=[], longest_s=None, count=None,
                                status="unconfirmed")
    if limit is not None:
        out["checks"]["reset_s"] = dict(limit=limit, margin=None, observed_over=False)
    if out["gaps"] or any(r["unknown_starts_s"] or any(e["clipped_start"] for e in r["events"])
                          for r in sources.values()):
        model["reason"] = "gap_or_unknown_start"
        return
    sense, hold, end = map(Fraction,(sense,hold,out["last_s"]))
    faults = []
    for key,source in sources.items():
        for i,e in enumerate(source["events"]):
            faults.append((e["start_s"],Fraction(e["end_s"]),key,i,e["clipped_end"]))
    groups = []
    for start,stop,key,i,clipped in sorted(faults):
        if not groups or start > groups[-1]["end_s"]:
            groups.append(dict(start_s=start,end_s=stop,sources=[],clipped=False))
        group = groups[-1]
        group["sources"].append(dict(direction=key,index=i))
        group["end_s"] = max(group["end_s"],stop)
        group["clipped"] |= clipped
    pulses = model["pulses"]
    for group in groups:
        start,stop = group["start_s"],group["end_s"]
        if pulses and start <= pulses[-1]["end_s"]:
            pulse = pulses[-1]
        elif stop-start < sense:
            if group["clipped"]:
                model["reason"] = "qualification_pending"
            else:
                model["filtered"].append(group)
            continue
        else:
            pulse = dict(start_s=start+sense,faults=[])
            pulses.append(pulse)
        pulse["faults"].append(group)
        pulse["clipped_end"] = group["clipped"] or stop+hold>end
        pulse["end_s"] = end if pulse["clipped_end"] else stop+hold
        pulse["duration_s"] = pulse["end_s"]-pulse["start_s"]
        if pulse["clipped_end"]:
            model["reason"] = "release_pending"
    longest = max((p["duration_s"] for p in pulses), default=Fraction(0))
    model.update(longest_s=longest,count=len(pulses))
    if "reason" in model:
        out["incomplete"] = True
    else:
        model["status"] = "modeled"
    if limit is not None:
        margin = Fraction(limit)-longest
        out["checks"]["reset_s"].update(margin=None if "reason" in model else margin,
                                        observed_over=margin<0)


def pin_widths(out, audit, a):
    measured = audit["measured"]
    for name,value,sign in (("min",a.min_pin_s,1),("max",a.max_pin_s,-1)):
        if value is None:
            continue
        limit = Fraction(value)
        partial = bool(out["gaps"] or measured["clipped"] or not measured["count"])
        worst = None
        for i,event in enumerate(measured["events"]):
            clipped = event["clipped_start"] or event["clipped_end"]
            if clipped and sign==1:
                continue
            margin = sign*(event["duration_s"]-limit)
            if worst is None or margin<worst["margin_s"]:
                worst = dict(index=i,margin_s=margin,lower_bound=clipped,
                             duration_s=event["duration_s"],start_s=event["start_s"])
        failed = worst is not None and worst["margin_s"]<0
        audit.setdefault("widths",{})[name] = dict(limit_s=limit,worst=worst,
            status="outside" if failed else "unconfirmed" if partial else "within")
        out["checks"][name+"_pin_s"] = dict(limit=limit,observed_over=failed,
                                            margin=None if partial else worst["margin_s"])
        out["incomplete"] |= partial


def check_pin(out, pin, a):
    """Compare ordered edges only when both complete pulse counts agree."""
    level = a.reset_threshold_v
    direction = -1 if a.reset_active == "low" else 1
    measured = excursions(pin,level,direction,a.max_gap_s)
    predicted = out.get("reset")
    tol = None if a.reset_tolerance_s is None else Fraction(a.reset_tolerance_s)
    audit = out["reset_pin"] = dict(column=a.reset_col, active=a.reset_active,
        threshold_v=level, tolerance_s=tol, status="unconfirmed", measured=measured,
        edges=[], worst=None)
    for i,(t,v) in enumerate(pin):
        if v == level and (i==0 or i==len(pin)-1 or
                not (pin[i-1][1]<level<pin[i+1][1] or pin[i-1][1]>level>pin[i+1][1])):
            audit.update(reason="ambiguous_threshold",at_s=t)
            out["incomplete"] = True
            return
    pin_widths(out,audit,a)
    if tol is None:
        audit["status"] = "width_only"
        return
    check = out["checks"]["reset_edges"] = dict(limit=tol,margin=None,observed_over=False)
    if predicted["status"] != "modeled" or measured["clipped"] or out["gaps"]:
        audit["reason"] = "incomplete_capture"
        out["incomplete"] = True
        return
    diff = measured["count"]-predicted["count"]
    audit["count_delta"] = diff
    if diff:
        audit["status"] = "extra" if diff>0 else "missing"
        check["observed_over"] = True
        return
    for i,(model,event) in enumerate(zip(predicted["pulses"],measured["events"])):
        for key,name in (("start_s","assert"),("end_s","release")):
            delta = Fraction(event[key])-model[key]
            entry = dict(index=i,edge=name,predicted_s=model[key],measured_s=event[key],
                         delta_s=delta,margin_s=tol-abs(delta))
            audit["edges"].append(entry)
            if audit["worst"] is None or entry["margin_s"] < audit["worst"]["margin_s"]:
                audit["worst"] = entry
    if audit["worst"] is None:
        audit["status"] = "both_idle"
        check["margin"] = None
        check["not_applicable"] = True
        return
    margin = audit["worst"]["margin_s"]
    check.update(margin=margin,observed_over=margin<0)
    audit["status"] = "outside" if margin<0 else "within"


def analyze(a):
    data,pin = window(a)
    times, volts = zip(*data)
    low, high = min(volts), max(volts)
    mean = statistics.mean(volts)
    out = dict(samples=len(data), first_s=times[0], last_s=times[-1],
               max_gap_s=max(y-x for x, y in zip(times, times[1:])),
               min_v=low, min_at_s=times[volts.index(low)],
               max_v=high, max_at_s=times[volts.index(high)], mean_v=mean,
               pkpk_mv=(high-low)*1000, ac_rms_mv=statistics.pstdev(volts)*1000,
               target_v=a.target_v, undershoot_mv=max(0, (a.target_v-low)*1000),
               overshoot_mv=max(0, (high-a.target_v)*1000))
    bounds = (a.start_s if a.start_s is not None else times[0],
              a.end_s if a.end_s is not None else times[-1])
    edges = (bounds[0], *times, bounds[1])
    gaps = []
    if a.max_gap_s is not None:
        gaps = [dict(start_s=x,end_s=y,duration_s=y-x)
                for x,y in zip(edges,edges[1:]) if y-x>a.max_gap_s]
    time_mean, time_rms = (None,None) if gaps else time_statistics(data)
    out.update(time_mean_v=time_mean, time_ac_rms_mv=time_rms, span_s=times[-1]-times[0],
               gap_limit_s=a.max_gap_s, gaps=gaps, incomplete=bool(gaps))
    checks = out["checks"] = {}
    out["excursions"] = {}
    for key,threshold,direction,limit,release in (
            ("below",a.below_v,-1,a.max_below_s,a.below_release_v),
            ("above",a.above_v,1,a.max_above_s,a.above_release_v)):
        if threshold is None:
            continue
        result = excursions(data,threshold,direction,a.max_gap_s,release)
        if release is not None and release!=threshold:
            raw = excursions(data,threshold,direction,a.max_gap_s)
            result["strict"] = {k:raw[k] for k in ("count","longest_s","total_s","clipped")}
        out["excursions"][key] = result
        partial = bool(gaps or result["clipped"] or result["unknown_starts_s"])
        out["incomplete"] |= partial
        if limit is not None:
            margin = Fraction(limit)-result["longest_s"]
            checks[key+"_s"] = dict(limit=limit,margin=None if partial else margin,
                                    observed_over=margin<0)
    if a.sense_delay_s is not None:
        reset_timing(out,a.sense_delay_s,a.reset_hold_s,a.max_reset_s)
    if pin:
        check_pin(out,pin,a)
    if a.max_time_ac_rms_mv is not None:
        checks["time_ac_rms_mv"] = dict(limit=a.max_time_ac_rms_mv,
            margin=None if gaps else a.max_time_ac_rms_mv-time_rms)
    if a.max_pkpk_mv is not None:
        checks["pkpk_mv"] = dict(limit=a.max_pkpk_mv, margin=a.max_pkpk_mv-out["pkpk_mv"])
    if a.band_mv is not None:
        origin = times[0] if a.start_s is None else a.start_s
        index = 0
        for i, v in enumerate(volts):
            if abs(v-a.target_v)*1000 > a.band_mv:
                index = i+1
        entered = times[index] if index < len(times) else None
        held = times[-1]-entered if entered is not None and not gaps else None
        confirmed = held is not None and held >= a.hold_s
        elapsed = entered-origin if confirmed else None
        out.update(origin_s=origin, band_mv=a.band_mv, hold_s=a.hold_s,
                   observed_hold_s=held, settling_s=elapsed)
        if a.max_settle_s is not None:
            margin = None if elapsed is None else a.max_settle_s-elapsed
            late = index > 0 and times[index-1]-origin >= a.max_settle_s
            checks["settling_s"] = dict(limit=a.max_settle_s, margin=margin,
                                        outside_at_or_after_deadline=late)
    status = "within" if checks else "unrated"
    if out["incomplete"] or any(c["margin"] is None and not c.get("not_applicable") for c in checks.values()):
        status = "unconfirmed"
    if any(c.get("outside_at_or_after_deadline") or c.get("observed_over") or
           (c["margin"] is not None and c["margin"] < 0) for c in checks.values()):
        status = "over"
    out.update(checks=checks, sampled_status=status)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--time-col", default="time_s")
    p.add_argument("--voltage-col", default="voltage_v")
    p.add_argument("--reset-col")
    p.add_argument("--reset-active",choices=("low","high"))
    p.add_argument("--reset-threshold-v",type=finite)
    p.add_argument("--reset-tolerance-s",type=finite)
    p.add_argument("--target-v", type=finite, required=True)
    for key in ("start-s", "end-s", "band-mv", "hold-s", "max-settle-s", "max-pkpk-mv",
                "max-gap-s", "max-time-ac-rms-mv", "below-v", "above-v", "max-below-s", "max-above-s",
                "below-release-v", "above-release-v", "sense-delay-s", "reset-hold-s", "max-reset-s",
                "min-pin-s", "max-pin-s"):
        p.add_argument("--"+key, type=finite)
    # Older argparse releases treat a separate negative exponent value as a flag.
    argv = []
    for token in sys.argv[1:]:
        if argv and argv[-1].startswith("--") and "=" not in argv[-1] and token.startswith("-"):
            try:
                finite(token)
            except ValueError:
                pass
            else:
                argv[-1] += "=" + token
                continue
        argv.append(token)
    a = p.parse_args(argv)
    options = (a.reset_col,a.reset_active,a.reset_threshold_v)
    limits = (a.min_pin_s,a.max_pin_s,a.reset_tolerance_s)
    if any(v is not None for v in options+limits):
        if any(v is None for v in options) or not a.reset_col.strip() or a.max_gap_s is None:
            p.error("Specify a RESET column, polarity, threshold and --max-gap-s")
        if all(v is None for v in limits) or any(v is not None and v<0 for v in limits):
            p.error("Specify nonnegative pulse width limits or edge tolerance")
        if a.reset_tolerance_s is not None and a.sense_delay_s is None:
            p.error("Edge comparison requires reset timing")
        if a.min_pin_s is not None and a.max_pin_s is not None and a.min_pin_s>a.max_pin_s:
            p.error("Minimum pulse duration exceeds maximum")
    if (a.band_mv is None) != (a.hold_s is None) or (a.max_settle_s is not None and a.band_mv is None):
        p.error("Settling analysis requires both --band-mv and --hold-s")
    if (a.max_below_s is not None and a.below_v is None) or (a.max_above_s is not None and a.above_v is None):
        p.error("Each duration limit requires its corresponding voltage threshold")
    if a.below_v is not None and a.above_v is not None and a.below_v >= a.above_v:
        p.error("--below-v must be less than --above-v")
    if a.below_release_v is not None and (a.below_v is None or a.below_release_v < a.below_v):
        p.error("--below-release-v requires --below-v and must be at least as high")
    if a.above_release_v is not None and (a.above_v is None or a.above_release_v > a.above_v):
        p.error("--above-release-v requires --above-v and must be at most as high")
    if any(v is not None for v in (a.sense_delay_s,a.reset_hold_s,a.max_reset_s)):
        if a.sense_delay_s is None or a.reset_hold_s is None or (a.below_v is None and a.above_v is None):
            p.error("Reset timing requires --sense-delay-s, --reset-hold-s and a voltage threshold")
        if any(v is not None and v<0 for v in (a.sense_delay_s,a.reset_hold_s,a.max_reset_s)):
            p.error("Reset delays and limits must be nonnegative")
    if a.max_gap_s is not None and a.max_gap_s <= 0:
        p.error("Maximum sampling gap must be positive")
    if a.hold_s is not None and a.hold_s <= 0:
        p.error("Hold time must be positive")
    if any(x is not None and x < 0 for x in (a.band_mv, a.max_settle_s, a.max_pkpk_mv, a.max_time_ac_rms_mv,
                                         a.max_below_s, a.max_above_s)):
        p.error("Band and limits must be nonnegative")
    try:
        report = analyze(a)
        print(json.dumps(report, indent=2, default=float, allow_nan=False))
    except (OSError, ValueError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
