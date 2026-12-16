"""Intersect valid ADC acquisition start ticks across captured PWM pulses."""
import argparse
import csv
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
from pathlib import Path

D = Decimal


def number(x):
    if isinstance(x, bool):
        raise ValueError("Expected a finite decimal")
    v = D(str(x))
    if not v.is_finite():
        raise ValueError("Expected a finite decimal")
    return v


def capture(path, cfg, commands=False):
    origin = previous = None
    required = ("time_s", "pwm_v", "output_v", "reference_a")
    if commands:
        required += ("command_ticks",)
    direction = {"high": 1, "low": -1}[cfg["active"]]
    threshold, zero, scale = (number(cfg[k]) for k in ("threshold_v", "zero_v", "v_per_a"))
    if not scale:
        raise ValueError("v_per_a cannot be zero")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if any((reader.fieldnames or []).count(k) != 1 for k in required):
            raise ValueError("Require unique " + ",".join(required))
        for line, row in enumerate(reader, 2):
            t, pwm, out, ref = (number(row[k]) for k in required[:4])
            command = None
            if commands:
                command = number(row["command_ticks"])
                if command < 0 or command != command.to_integral_value():
                    raise ValueError(f"Expected integer command_ticks at line {line}")
                command = int(command)
            if previous is not None and t <= previous:
                raise ValueError(f"Expected strictly increasing time_s at line {line}")
            if origin is None:
                origin = t
            previous = t
            yield (t-origin)*D("1e9"), direction*(pwm-threshold), out, ((out-zero)/scale-ref)*1000, command


def clip(a, b, low, high, left, right):
    if left == right:
        return (a, b) if low <= left <= high else None
    u, v = sorted(((low-left)/(right-left), (high-left)/(right-left)))
    a, b = max(a, u), min(b, v)
    return (a, b) if a <= b else None


def merge(rows, left, right):
    if rows and left <= rows[-1][1]:
        rows[-1][1] = max(right, rows[-1][1])
    else:
        rows.append([left, right])


def intersect(one, two):
    out = []
    i = j = 0
    while i < len(one) and j < len(two):
        a, b = one[i]
        c, d = two[j]
        if max(a, c) <= min(b, d):
            out.append([max(a, c), min(b, d)])
        if b < d:
            i += 1
        else:
            j += 1
    return out


def choose_tick(common):
    best = max(common, key=lambda row: row[1]-row[0], default=None)
    return (best[0]+best[1])//2 if best else None


def analyze(path, cfg, *, validation=False, lookup=None):
    tick, width, jitter, gap, limit = (number(cfg[k]) for k in
        ("tick_ns", "acquisition_ns", "jitter_ns", "max_gap_ns", "max_error_ma"))
    latency = number(cfg.get("trigger_latency_ns", 0))
    lo, hi = map(number, cfg["output_range_v"])
    installed, minimum = cfg["installed_tick"], cfg["min_pulses"]
    if (min(tick, width, gap) <= 0 or min(jitter, limit, latency) < 0 or lo >= hi or
            type(installed) is not int or installed < 0 or type(minimum) is not int or minimum < 1):
        raise ValueError("Check timing, error limits, output range, pulse count and installed_tick")
    pulses, violations = [], []
    common = previous = start = None
    gaps = discarded = 0
    leading_partial = False
    target = installed
    for sample in capture(path, cfg, lookup is not None):
        if previous is None:
            leading_partial = sample[1] >= 0
            previous = sample
            continue
        t0, g0, v0, e0, _ = previous
        t1, g1, v1, e1, command = previous = sample
        dt = t1-t0
        missing = dt > gap
        gaps += int(missing)
        if g0 < 0 <= g1:
            if lookup is not None:
                active_command = command
                slot, target = lookup(command)
            start = t0+dt*(-g0/(g1-g0))
            windows = []
            broken = False
        if start is None:
            continue
        if lookup is not None and g1 >= 0 and command != active_command:
            raise ValueError("command_ticks changed within a PWM pulse")
        broken |= missing
        if not broken:
            good = clip(0, 1, lo, hi, v0, v1)
            if good:
                good = clip(*good, -limit, limit, e0, e1)
            if good:
                left = max(start, t0+dt*good[0])
                right = t0+dt*good[1]
                if g1 < 0:
                    right = min(right, t0+dt*(-g0/(g1-g0)))
                if left <= right:
                    merge(windows, left-start, right-start)
        if g1 >= 0:
            continue
        end = t0+dt*(-g0/(g1-g0))
        if broken:
            discarded += 1
        else:
            valid = []
            for left, right in windows:
                first = max(0, int(((left+jitter-latency)/tick).to_integral_value(rounding=ROUND_CEILING)))
                last = int(((right-width-jitter-latency)/tick).to_integral_value(rounding=ROUND_FLOOR))
                if first <= last:
                    valid.append([first, last])
            if target is not None and not any(a <= target <= b for a, b in valid):
                violations.append(len(pulses)+1)
            pulse = dict(start_ns=float(start), duration_ns=float(end-start), ticks=valid)
            if lookup is not None:
                pulse.update(command_ticks=active_command, slot=slot)
            if validation and target is not None:
                # A signed distance to the nearest admissible start interval, before quantization.
                t = tick*target + latency
                margins = [(min(t-jitter-a, b-t-width-jitter), a, b) for a, b in windows]
                pulse.update(margin_ns=None, interval_ns=None)
                if margins:
                    margin, a, b = max(margins)
                    pulse.update(margin_ns=float(margin), interval_ns=[float(a), float(b)])
            pulses.append(pulse)
            common = valid if common is None else intersect(common, valid)
        start = None
    if previous is None:
        raise ValueError("No waveform data")
    incomplete = bool(gaps or len(pulses) < minimum)
    status = "over" if violations else "unconfirmed" if incomplete else "within"
    selected = None if validation or incomplete else choose_tick(common or [])
    return dict(file=path.name, active=cfg["active"], pulse_count=len(pulses), pulses=pulses,
                gap_count=gaps, discarded_pulses=discarded, incomplete=incomplete,
                leading_partial=leading_partial, trailing_partial=start is not None,
                trigger_latency_ns=float(latency),
                installed_tick=installed, installed_delay_ns=float(installed*tick),
                installed_acquisition_ns=float(installed*tick+latency),
                failed_pulses=violations, failed_count=len(violations), common_ticks=common or [],
                tick_count=sum(b-a+1 for a, b in common or []), recommended_tick=selected,
                recommended_delay_ns=float(selected*tick) if selected is not None else None,
                recommended_acquisition_ns=float(selected*tick+latency) if selected is not None else None,
                sampled_status=status)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"), parse_float=D)
        data = analyze(args.trace, cfg)
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError, csv.Error) as exc:
        p.error(str(exc) or "Check waveform and configuration")
    return {"within": 0, "over": 1, "unconfirmed": 3}[data["sampled_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
