"""Check active-low CS SPI frames at the receiver pins using sampled voltage traces."""
import argparse
from bisect import bisect_right
import csv
import json
import math
from pathlib import Path

from eye import finite
from strobe import intervals


def edges(times, volts, level, first, stop):
    """Interpolate within a continuous run with unambiguous crossings."""
    result = []
    for i in range(first, stop-1):
        x, y = volts[i], volts[i+1]
        if x < level <= y or x > level >= y:
            a, b = times[i], times[i+1]
            result.append((a+(b-a)*(level-x)/(y-x), y>x))
    return result


def windows(columns, gap, cs, clk, issues):
    """Keep complete CS pairs, without inferring any state across a break."""
    times, select, clock = (columns[k] for k in ("time_ns","CS","SCLK"))
    cuts = [0]
    for i in range(1,len(times)):
        if times[i]-times[i-1] > gap+1e-9:
            issues.append(dict(reason="sample_gap",at_ns=times[i-1],end_ns=times[i]))
            cuts.append(i)
    cuts.append(len(times))
    runs = []
    for begin,end in zip(cuts,cuts[1:]):
        first = begin
        for i in range(begin,end):
            for volts,level,label in ((select,cs,"cs"),(clock,clk,"clock")):
                if volts[i] != level:
                    continue
                if (first < i < end-1 and
                        (volts[i-1] < level < volts[i+1] or volts[i-1] > level > volts[i+1])):
                    continue
                issues.append(dict(reason=label+"_ambiguous",at_ns=times[i]))
                if first<i:
                    runs.append((first,i))
                first = i+1
                break
        if first<end:
            runs.append((first,end))
    for segment,(first,stop) in enumerate(runs):
        # A crossing adjacent to a break on the other trace lacks a second side.
        while first<stop and (select[stop-1]==cs or clock[stop-1]==clk):
            stop -= 1
        if first==stop:
            continue
        gates = edges(times,select,cs,first,stop)
        if select[first]<cs:
            issues.append(dict(reason="capture_boundary",at_ns=times[first],side="start"))
            gates = gates[1:]
        if select[stop-1]<cs:
            issues.append(dict(reason="capture_boundary",at_ns=times[stop-1],side="end"))
            gates = gates[:-1]
        clocks = edges(times,clock,clk,first,stop)
        for i in range(0,len(gates),2):
            yield (segment, gates[i][0], gates[i+1][0], gates[i-1][0] if i else None,
                   clocks, clock[first]>clk)


TIMING_KEYS = {"cs_setup", "cs_hold", "cs_inactive", "clock_high", "clock_low", "period"}


def number(value):
    if type(value) not in (int, float):
        raise ValueError("Expected a numeric SPI setting")
    return finite(value)


def timing_limits(cfg):
    limits = cfg.get("min_ns", {})
    if not isinstance(limits, dict) or set(limits) - TIMING_KEYS:
        raise ValueError("Unknown SPI min_ns check or invalid object")
    if any(number(v) < 0 for v in limits.values()):
        raise ValueError("Negative SPI minimum interval")
    for name in ("cs_setup", "cs_hold"):
        key = name + "_edge"
        if key in cfg and (name not in limits or cfg[key] not in ("toggle", "sample")):
            raise ValueError(f"Specify {name} and choose toggle or sample for {key}")
    return limits


def measure(report, frame, key, a, b):
    timing = report["timing"]
    if key not in timing:
        return
    row = timing[key]
    duration = finite(b - a)
    margin = duration - row["min_ns"]
    row["checked"] += 1
    if margin < -1e-9:
        row["failed"] += 1
        report["timing_failed"] += 1
    if row["worst"] is None or margin < row["worst"]["margin_ns"]:
        row["worst"] = dict(frame=frame, start_ns=a, end_ns=b, duration_ns=duration, margin_ns=margin)


def expectation(cfg, lanes, width):
    if "expected_frames" not in cfg:
        return None
    plan = cfg["expected_frames"]
    if not isinstance(plan, list) or not plan:
        raise ValueError("expected_frames must be a nonempty array")
    required = 0
    for frame in plan:
        if not isinstance(frame, dict) or not frame or set(frame) - set(lanes):
            raise ValueError("Expected frame must name one or more configured data lanes")
        for pattern in frame.values():
            if not isinstance(pattern, str) or len(pattern) != width or set(pattern) - set("01x"):
                raise ValueError("Each expected bit string must use 0, 1 or x and match bits_per_frame")
            required += width - pattern.count("x")
    return dict(expected_frames=len(plan), observed_frames=None, required=required,
                checked=0, mismatches=[], status="unconfirmed")


def compare_frames(report, plan):
    audit = report["expectation"]
    if audit is None:
        return False
    frames = report["frames"]
    audit["observed_frames"] = len(frames)
    if len(frames) != len(plan):
        # Without alignment, a missing transaction could shift all later bits.
        audit["status"] = "count_mismatch"
        return True
    for frame, patterns in zip(frames, plan):
        for check in frame["checks"]:
            lane, index = check["lane"], check["index"]
            if lane not in patterns or patterns[lane][index] == "x" or check["bit"] == "?":
                continue
            audit["checked"] += 1
            if patterns[lane][index] != check["bit"]:
                audit["mismatches"].append(dict(frame=frame["index"], lane=lane, index=index,
                    at_ns=check["at_ns"], expected=patterns[lane][index], observed=check["bit"]))
    if audit["checked"] < audit["required"]:
        report["issues"].append(dict(reason="unresolved_bits", count=audit["required"]-audit["checked"]))
    if audit["mismatches"]:
        audit["status"] = "bit_mismatch"
        return True
    if audit["checked"] == audit["required"]:
        audit["status"] = "match"
    return False


def analyze(cfg, folder, traces=None):
    if not isinstance(cfg, dict):
        raise ValueError("Expected SPI configuration object")
    limits = timing_limits(cfg)
    mode, width = cfg["mode"], cfg["bits_per_frame"]
    if type(mode) is not int or mode not in range(4) or type(width) is not int or width < 1:
        raise ValueError("Specify mode 0..3 and positive integer bits_per_frame")
    gap,clk,cs,vil,vih,su,hold = (number(cfg[k]) for k in
        ("max_gap_ns","clock_v","cs_v","vil_v","vih_v","setup_ns","hold_ns"))
    if gap<=0 or vil>=vih or min(su,hold)<0:
        raise ValueError("Check sample gap, logic thresholds and timing limits")
    lanes = cfg["lanes"]
    if not isinstance(lanes,list) or not lanes or any(not isinstance(k,str) or not k.strip() for k in lanes):
        raise ValueError("Specify data lane column names")
    audit = expectation(cfg, lanes, width)
    keys = ["time_ns","CS","SCLK",*lanes]
    columns = {k:[] for k in keys}
    with (folder/cfg["waveform"]).open(encoding="utf-8-sig",newline="") as stream:
        reader = csv.DictReader(stream)
        header = reader.fieldnames or []
        if len(columns)!=len(keys) or len(set(header))!=len(header) or not set(keys)<=set(header):
            raise ValueError("Missing or duplicate columns")
        for row in reader:
            if None in row:
                raise ValueError("Extra CSV fields")
            for k in keys:
                columns[k].append(finite(row[k]))
    times = columns["time_ns"]
    if len(times)<2 or any(a>=b for a,b in zip(times,times[1:])):
        raise ValueError("Expected increasing time_ns samples")
    if traces is not None:
        traces.update(columns)
    criteria = {k:v for k,v in cfg.items() if k!="waveform"}
    timing = {k:dict(min_ns=v, checked=0, failed=0, worst=None) for k,v in limits.items()}
    report = dict(expectation=audit, timing=timing, timing_failed=0, criteria=criteria,file=cfg["waveform"],frames=[],issues=[],checked=0,failed=0,
                  worst_setup=None,worst_hold=None,incomplete=True,sampled_status="unconfirmed")
    issues = report["issues"]
    capture_issues = []
    pairs = windows(columns,gap,cs,clk,capture_issues)
    valid = {(k,bit):intervals(times,columns[k],bit,level,gap)
             for k in lanes for bit,level in (("0",vil),("1",vih))}
    idle = mode >= 2
    rising = mode in (0,3)
    for idx,(segment,start,end,previous,clocks,initial) in enumerate(pairs):
        frame = dict(index=idx,segment=segment,start_ns=start,end_ns=end,checks=[],bits={k:"" for k in lanes})
        report["frames"].append(frame)
        if previous is not None:
            measure(report, idx, "cs_inactive", previous, start)
        i = bisect_right(clocks,(start,True))
        j = bisect_right(clocks,(end,True))
        events = clocks[i:j]
        frame["clock_edges"] = len(events)
        if (i and clocks[i-1][0]==start) or any(t in (start,end) for t,_ in events):
            issues.append(dict(frame=idx,reason="cs_clock_coincident"))
            continue
        state = clocks[i-1][1] if i else initial
        if state!=idle or len(events)!=2*width:
            issues.append(dict(frame=idx,reason="idle_polarity" if state!=idle else "clock_count"))
            continue
        samples = events[mode%2::2]
        first = samples if cfg.get("cs_setup_edge") == "sample" else events
        last = samples if cfg.get("cs_hold_edge") == "sample" else events
        measure(report, idx, "cs_setup", start, first[0][0])
        measure(report, idx, "cs_hold", last[-1][0], end)
        for (a,high),(b,_) in zip(events, events[1:]):
            measure(report, idx, "clock_high" if high else "clock_low", a, b)
        for (a,_),(b,_) in zip(samples, samples[1:]):
            measure(report, idx, "period", a, b)
        for bit_index,(t,direction) in enumerate(samples):
            if direction!=rising:
                raise ValueError("Unexpected clock polarity")
            for k in lanes:
                bit,sm,hm = "?",None,None
                for value in ("0","1"):
                    spans = valid[k,value]
                    n = bisect_right(spans,(t,math.inf))-1
                    if n>=0 and t<=spans[n][1]:
                        bit = value
                        sm = t-max(start,spans[n][0])-su
                        hm = min(end,spans[n][1])-t-hold
                        break
                fail = bit=="?" or min(sm,hm)<-1e-9
                check = dict(frame=idx,index=bit_index,lane=k,at_ns=t,bit=bit,
                             setup_margin_ns=sm,hold_margin_ns=hm,failed=fail)
                frame["bits"][k] += bit
                frame["checks"].append(check)
                report["checked"] += 1
                report["failed"] += int(fail)
                for key in ("setup","hold"):
                    metric = key+"_margin_ns"
                    old = report["worst_"+key]
                    if check[metric] is not None and (old is None or check[metric]<old[metric]):
                        report["worst_"+key] = check
    issues[:0] = capture_issues
    report["capture_complete"] = not capture_issues and bool(report["frames"])
    if not report["frames"]:
        if not issues:
            issues.append(dict(reason="no_frames"))
        return report
    for key,row in timing.items():
        if not row["checked"]:
            issues.append(dict(reason="no_interval", metric=key))
    mismatch = report["capture_complete"] and compare_frames(report, cfg.get("expected_frames"))
    failed = mismatch or report["failed"] or report["timing_failed"]
    report.update(incomplete=bool(issues),sampled_status="over" if failed else
                  "unconfirmed" if issues else "within")
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    parser.add_argument("--svg",type=Path,help="Create a new waveform SVG")
    parser.add_argument("--frame",type=int,help="One-based frame to draw, defaults to a problem frame")
    args = parser.parse_args()
    if args.frame is not None and args.svg is None:
        parser.error("--frame requires --svg")
    try:
        traces = {}
        result = analyze(json.loads(args.config.read_text()),args.config.parent,traces)
        if args.svg:
            from spi_plot import svg
            drawing = svg(result,traces,args.frame)
            with args.svg.open("x",encoding="utf-8") as stream:
                stream.write(drawing)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,ArithmeticError,csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]])
