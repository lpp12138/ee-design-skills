"""Bracket ADC transition voltages from settled, repeated up/down staircase readings."""
import argparse
from bisect import bisect_left
import csv
from decimal import Decimal
from fractions import Fraction
from itertools import accumulate
import json
import math
from pathlib import Path


def voltage(value):
    v = Decimal(value)
    if not v.is_finite() or not math.isfinite(float(v)):
        raise ValueError("Expected finite voltage")
    return v


def vote_threshold(size, alpha):
    """Smallest strict majority with upper Bin(size, 1/2) tail <= alpha."""
    hits = size//2+1
    if alpha is None:
        return hits
    # Count equiprobable bit strings. Walk from the center to avoid summing
    # thousands of insignificant tail terms or rounding a boundary decision.
    total = 1 << size
    bound = total*alpha.numerator//alpha.denominator
    if bound == 0:
        return None
    middle = math.comb(size, size//2)
    tail = (total-(middle if size%2 == 0 else 0))//2
    term = middle*(size-hits+1)//hits
    while tail > bound:
        tail -= term
        term = term*(size-hits)//(hits+1)
        hits += 1
    return hits


def audit_clock(records, audit):
    tolerance = audit.pop("period_tolerance_s")
    if tolerance is None:
        audit["timing"] = None
        return set()
    cfg = audit["criteria"]
    rate = voltage(str(cfg["conversion_rate_hz"]))
    settle = voltage(str(cfg["settle_s"]))
    tolerance = voltage(tolerance)
    if not 0 <= tolerance*rate < 1:
        raise ValueError("Period tolerance must be nonnegative and smaller than one period")
    target = Decimal(1)/rate
    summary = dict(period_s=float(target), period_tolerance_s=float(tolerance),
                   min_wait_s=None, max_period_error_s=None, elapsed_s=None,
                   intervals=0, rejected_steps=0)
    audit["timing"] = summary
    if not records:
        audit["issues"].append(dict(reason="missing_timestamps"))
        return None
    rejected = set()
    first, previous = None, None
    waits = []
    worst = None
    for key, (start, times) in records.items():
        direction, v = key
        if first is None:
            first = start
        if previous is not None and start <= previous:
            raise ValueError("A new step must start after the previous sample")
        if times[0] < start:
            raise ValueError("Sample precedes its step")
        previous = times[-1]
        wait = times[0]-start
        waits.append(wait)
        info = dict(direction=direction, input_v=float(v), step_s=float(start))
        if wait < settle:
            audit["issues"].append(dict(info, reason="short_settle", wait_s=float(wait)))
            rejected.add(key)
        if len(times) < 2:
            audit["issues"].append(dict(info, reason="no_interval"))
            rejected.add(key)
            continue
        count = 0
        peak = None
        for left, right in zip(times, times[1:]):
            delta = right-left
            if delta <= 0:
                raise ValueError("Sample times must strictly increase")
            error = abs(delta*rate-1)
            summary["intervals"] += 1
            if error > tolerance*rate:
                count += 1
            if peak is None or error > peak[0]:
                peak = error, left, right
        if worst is None or peak[0] > worst:
            worst = peak[0]
        if count:
            audit["issues"].append(dict(info, reason="period", bad_intervals=count,
                                         worst_pair_s=[float(t) for t in peak[1:]],
                                         interval_s=float(peak[2]-peak[1])))
            rejected.add(key)
    summary.update(min_wait_s=float(min(waits)), elapsed_s=float(previous-first),
                   max_period_error_s=float(worst/rate) if worst is not None else None,
                   rejected_steps=len(rejected))
    return rejected


def audit_steps(sweeps, audit, rejected):
    targets = [voltage(str(v)) for v in audit["criteria"]["levels_v"]]
    tolerance = voltage(audit["setpoint_tolerance_v"])
    if tolerance < 0 or any(b-a <= 2*tolerance for a,b in zip(targets, targets[1:])):
        raise ValueError("Setpoint tolerance must be nonnegative and matching intervals disjoint")
    audit["setpoint_tolerance_v"] = float(tolerance)
    issues = audit["issues"]
    count = audit["samples_per_step"]
    for direction, steps in sweeps.items():
        matches = {}
        for v, codes in steps:
            i = bisect_left(targets, v-tolerance)
            if i == len(targets) or targets[i] > v+tolerance:
                issues.append(dict(direction=direction, input_v=float(v), samples=len(codes),
                                   reason="unexpected_voltage"))
            else:
                matches.setdefault(i, []).append((v,codes))
        valid = []
        indices = range(len(targets)) if direction == "up" else reversed(range(len(targets)))
        for i in indices:
            rows = matches.get(i, [])
            if len(rows) == 1 and len(rows[0][1]) == count:
                if rejected is not None and (direction, rows[0][0]) not in rejected:
                    valid.append(rows[0])
                continue
            reason = "missing" if not rows else "ambiguous" if len(rows)>1 else "sample_count"
            issues.append(dict(direction=direction, setpoint_v=float(targets[i]), reason=reason,
                               observed=[dict(input_v=float(v), samples=len(codes)) for v,codes in rows]))
        sweeps[direction] = valid
        audit["accepted_steps"][direction] = len(valid)


def levels(path, low, high, minimum, confidence=None, transitions=1, stats=None, audit=None):
    sweeps = {"up": [], "down": []}
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        basic = ["direction", "input_v", "code"]
        timed = rows.fieldnames == basic+["step_s", "sample_s"]
        if timed and (audit is None or audit["period_tolerance_s"] is None):
            raise ValueError("Timestamped data requires --plan and --period-tolerance-s")
        if not timed and rows.fieldnames != basic:
            raise ValueError("Expected direction,input_v,code with optional step_s,sample_s")
        for row in rows:
            direction = row["direction"]
            v, code = voltage(row["input_v"]), int(row["code"])
            if direction not in sweeps or not low <= code <= high or None in row:
                raise ValueError(f"Check direction, code and row width at line {rows.line_num}")
            if audit is not None and direction == "up" and sweeps["down"]:
                raise ValueError("Expected a complete up sweep followed by down")
            steps = sweeps[direction]
            if not steps or v != steps[-1][0]:
                if steps and (v > steps[-1][0]) != (direction == "up"):
                    raise ValueError(f"Out-of-order input at line {rows.line_num}")
                steps.append((v, []))
            steps[-1][1].append(code)
            if timed:
                start, sample = voltage(row["step_s"]), voltage(row["sample_s"])
                original, times = records.setdefault((direction,v), (start, []))
                if original != start:
                    raise ValueError(f"Inconsistent step timestamp at line {rows.line_num}")
                times.append(sample)
    if not any(sweeps.values()):
        raise ValueError("No ADC records")
    if audit is not None:
        rejected = audit_clock(records, audit)
        settings = audit.pop("pin_settings")
        if settings:
            from staircase_pin import check
            audit["pin"], excluded = check(records, settings, audit["issues"])
            if rejected is not None:
                rejected.update(excluded)
        audit_steps(sweeps, audit, rejected)
        tests = audit["comparisons"]
    else:
        tests = 2*transitions*sum(map(len, sweeps.values()))
    alpha = (1-Fraction(confidence))/tests if confidence is not None else None
    cutoffs = {}
    if stats is not None and alpha is not None:
        ratio = (alpha.denominator+alpha.numerator-1)//alpha.numerator
        stats.update(confidence=float(confidence), comparisons=tests, per_tail_alpha=float(alpha),
                     min_unanimous_samples=max(minimum, (ratio-1).bit_length()), required_votes=cutoffs,
                     sweep_sizes={name: [len(codes) for _, codes in steps] for name, steps in sweeps.items()})
    result = {}
    for direction, steps in sweeps.items():
        usable, sparse, observed = [], [], set()
        for v, codes in steps:
            codes.sort()
            size = len(codes)
            if size >= minimum:
                observed.update(codes)
            if size not in cutoffs:
                cutoffs[size] = vote_threshold(size, alpha)
            votes = cutoffs[size]
            if size < minimum or votes is None:
                item = dict(input_v=float(v), samples=size)
                if alpha is not None:
                    item["reason"] = "below_minimum" if size < minimum else "insufficient_votes"
                sparse.append(item)
            else:
                usable.append((v, codes[size-votes], codes[votes-1], codes, votes))
        if direction == "down":
            usable.reverse()
        # Locate the first supported >= k and last supported < k, even on reversals.
        upper = list(accumulate((s[1] for s in usable), max))
        lower = list(accumulate((s[2] for s in reversed(usable)), min))[::-1]
        result[direction] = usable, upper, lower, sparse, observed
    return result


def bracket(sweep, code, max_step):
    steps, upper, lower, _, _ = sweep
    i, j = bisect_left(lower, code)-1, bisect_left(upper, code)
    if i < 0 or j == len(steps):
        return dict(reason="not_bracketed"), None
    a, b = steps[i][0], steps[j][0]
    reason = "reversal" if i >= j else "coarse" if b-a > max_step else None
    support = {}
    for name, step in (("below", steps[i]), ("above", steps[j])):
        codes, votes = step[3:]
        count = bisect_left(codes, code)
        support[name] = dict(samples=len(codes), required=votes,
                             votes=count if name == "below" else len(codes)-count)
    return dict(below_v=float(a), above_v=float(b), reason=reason, support=support), None if reason else (a, b)


def analyze(args, audit=None):
    if not 2 <= args.bits <= 32 or args.min_samples < 1 or args.max_step_v <= 0:
        raise ValueError("Check ADC bits, minimum repeats and maximum voltage step")
    if args.input_error_v < 0 or args.max_hysteresis_v < 0:
        raise ValueError("Expected nonnegative voltage error and hysteresis limit")
    low = -(1 << (args.bits-1)) if args.signed else 0
    high = low+(1 << args.bits)-1
    first, last = args.transitions or (low+1, high)
    if not low < first <= last <= high or last-first >= 65536:
        raise ValueError("Select at most 65536 internal transition codes with --transitions FIRST LAST")
    confidence = None if args.confidence is None else voltage(args.confidence)
    if confidence is not None and not 0 < float(confidence) < 1:
        raise ValueError("Expected confidence strictly between 0 and 1")
    stats = {}
    sweeps = levels(args.file, low, high, args.min_samples, confidence, last-first+1, stats, audit)
    pin = audit.get("pin") if audit else None
    error_bound = args.input_error_v + (voltage(args.settling_band_v) if pin else 0)
    results, failed, unknown = {}, [], []
    worst = None
    for code in range(first, last+1):
        up, a = bracket(sweeps["up"], code, args.max_step_v)
        down, b = bracket(sweeps["down"], code, args.max_step_v)
        row = dict(up=up, down=down, status="unconfirmed", signed_range_v=None,
                   min_abs_v=None, max_abs_v=None)
        results[code] = row
        if a and b:
            lo = a[0]-b[1]-2*error_bound
            hi = a[1]-b[0]+2*error_bound
            minimum = max(Decimal(0), lo, -hi)
            maximum = max(abs(lo), abs(hi))
            if minimum > args.max_hysteresis_v:
                row["status"] = "over"
                failed.append(code)
            elif maximum <= args.max_hysteresis_v:
                row["status"] = "within"
            row.update(signed_range_v=[float(lo), float(hi)],
                       min_abs_v=float(minimum), max_abs_v=float(maximum))
            if worst is None or maximum > worst[0]:
                worst = maximum, code
        if row["status"] == "unconfirmed":
            unknown.append(code)
    # Only report skipped codes between the observed extrema of each direction.
    candidates = {}
    for direction, sweep in sweeps.items():
        seen = sweep[4]
        candidates[direction] = ([k for k in range(max(first-1, min(seen)+1), min(last+1, max(seen)))
                                  if k not in seen] if seen else [])
    incomplete = bool(unknown or (audit and audit["issues"]))
    over = failed or (pin and pin["outside_windows"])
    return dict(plan_audit=audit, statistics=stats or None, unseen_internal_codes=candidates,
                criteria=dict(bits=args.bits, signed=args.signed, transitions=[first,last],
                              min_samples=args.min_samples, max_step_v=float(args.max_step_v),
                              error_bound_v=float(error_bound), input_error_v=float(args.input_error_v), max_hysteresis_v=float(args.max_hysteresis_v)),
                sparse_steps={d:s[3] for d,s in sweeps.items()}, transitions=results,
                worst_code=worst[1] if worst else None, max_abs_v=float(worst[0]) if worst else None,
                failed=failed, unconfirmed=unknown, incomplete=incomplete,
                sampled_status="over" if over else "unconfirmed" if incomplete else "within")


def bind_plan(args):
    pin_settings = None
    pin_options = [args.pin_waveform, args.pin_window_s, args.settling_band_v, args.pin_max_gap_s]
    if any(value is not None for value in pin_options):
        if any(value is None for value in pin_options) or args.period_tolerance_s is None:
            raise ValueError("Pin checks require waveform, window, settling band, gap and timing checks")
        duration, limit, gap = map(voltage, pin_options[1:])
        if duration <= 0 or gap <= 0 or limit < 0:
            raise ValueError("Expected positive pin window and gap and nonnegative settling band")
        pin_settings = (args.pin_waveform, duration, limit, gap)
    if args.plan is None:
        if args.period_tolerance_s is not None:
            raise ValueError("--period-tolerance-s requires --plan")
        if args.setpoint_tolerance_v is not None or args.bits is None or args.min_samples is None:
            raise ValueError("Supply --bits and --min-samples, or --plan and --setpoint-tolerance-v")
        return None
    if args.setpoint_tolerance_v is None or any(x is not None for x in
            (args.bits, args.transitions, args.confidence, args.min_samples)) or args.signed:
        raise ValueError("With --plan supply --setpoint-tolerance-v and omit standalone sampling settings")
    from staircase_plan import analyze as plan
    source = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    if isinstance(source, dict) and "selected" in source:
        design = plan(source["criteria"])
        if design["selected"] != source["selected"]:
            raise ValueError("Stale or inconsistent staircase plan")
    else:
        design = plan(source)
    if design["selected"] is None:
        raise ValueError("No feasible staircase schedule")
    cfg = design["criteria"]
    args.bits, args.signed = cfg["bits"], cfg["signed"]
    args.transitions = cfg["transitions"]
    args.confidence = str(cfg["confidence"])
    args.min_samples = cfg["min_samples"]
    return dict(pin_settings=pin_settings, criteria=cfg, comparisons=design["comparisons"], accepted_steps={}, issues=[],
                samples_per_step=design["selected"]["samples_per_step"],
                required_votes=design["selected"]["required_votes"],
                setpoint_tolerance_v=args.setpoint_tolerance_v, period_tolerance_s=args.period_tolerance_s)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--plan", type=Path, help="Fixed staircase plan configuration or planner JSON result")
    p.add_argument("--setpoint-tolerance-v", help="Maximum allowed difference between measured and programmed voltage")
    p.add_argument("--pin-waveform", type=Path, help="Synchronized time_s,pin_v trace or ngspice wrdata")
    p.add_argument("--pin-window-s", help="Time before each sample required to be in band")
    p.add_argument("--settling-band-v", help="Maximum absolute deviation from each step voltage")
    p.add_argument("--pin-max-gap-s", help="Maximum waveform interval allowed for interpolation")
    p.add_argument("--period-tolerance-s", help="Require timestamps and check absolute period error in seconds")
    p.add_argument("--bits", type=int)
    p.add_argument("--signed", action="store_true")
    p.add_argument("--transitions", type=int, nargs=2, metavar=("FIRST", "LAST"))
    p.add_argument("--confidence", help="Simultaneous decision confidence, e.g. 0.95")
    p.add_argument("--min-samples", type=int)
    for option in ("max-step-v", "max-hysteresis-v", "input-error-v"):
        p.add_argument("--"+option, required=True)
    a = p.parse_args()
    try:
        for field in ("max_step_v", "max_hysteresis_v", "input_error_v"):
            setattr(a, field, voltage(getattr(a, field)))
        audit = bind_plan(a)
        result = analyze(a, audit)
        print(json.dumps(result, allow_nan=False, indent=2))
        return {"within":0, "over":1, "unconfirmed":3}[result["sampled_status"]]
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
