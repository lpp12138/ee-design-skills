"""Check recorded ADC trigger offsets and both directions of each PWM table boundary."""
import argparse
from bisect import bisect_right
import csv
from decimal import Decimal
import json
from pathlib import Path

from pwm_sense import number


def integer(value):
    v = number(value)
    if v < 0 or v != v.to_integral_value():
        raise ValueError("Expected nonnegative integer")
    return int(v)


def check(table, events, tolerance):
    tolerance = number(tolerance)
    if tolerance < 0:
        raise ValueError("Expected nonnegative tolerance")
    rows = table["rows"]
    targets = table["validated_table"]
    edges = [integer(row["start"]) for row in rows] + [integer(rows[-1]["stop"])]
    for row, a, b in zip(rows, edges, edges[1:]):
        if a >= b or integer(row["stop"]) != b:
            raise ValueError("Expected contiguous increasing bins")
    pairs = {(a, b): 0 for k in edges[1:-1] for a, b in ((k-1, k), (k, k-1))}
    result = dict(required_directions=len(pairs), covered_directions=0, failed_count=0,
                  previous_match_count=0, missing_cycles=0, missing_readings=0,
                  checked_count=0, failures=[], max_abs_error_ticks=None,
                  incomplete=True, sampled_status="unconfirmed")
    if targets is None:
        return dict(result, reason="No validated PWM table")
    if not isinstance(targets, list) or len(targets) != len(rows):
        raise ValueError("Expected one target per bin")
    ticks = [integer(t) for t in targets]
    previous = None
    peak = None
    with events.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if any((reader.fieldnames or []).count(k) != 1 for k in ("cycle", "command_ticks", "trigger_tick")):
            raise ValueError("Expected cycle,command_ticks,trigger_tick")
        for row in reader:
            cycle = integer(row["cycle"])
            cmd = integer(row["command_ticks"])
            if not edges[0] <= cmd < edges[-1]:
                raise ValueError(f"Command outside table at cycle {cycle}")
            target = ticks[bisect_right(edges, cmd)-1]
            reading = row["trigger_tick"]
            if previous is not None:
                prior_cycle, prior_cmd, prior_target, prior_read = previous
                gap = cycle-prior_cycle-1
                if gap < 0:
                    raise ValueError("Expected strictly increasing cycle")
                result["missing_cycles"] += gap
                pair = (prior_cmd, cmd)
                if not gap and prior_read and reading and pair in pairs:
                    pairs[pair] += 1
            if not reading:
                result["missing_readings"] += 1
            else:
                actual = number(reading)
                if actual < 0:
                    raise ValueError("Expected nonnegative trigger_tick")
                error = actual-target
                peak = abs(error) if peak is None else max(peak, abs(error))
                result["checked_count"] += 1
                if abs(error) > tolerance:
                    prior_match = (previous is not None and not gap and
                                   abs(actual-prior_target) <= tolerance)
                    result["previous_match_count"] += int(prior_match)
                    result["failures"].append(dict(cycle=cycle, command_ticks=cmd, target_tick=target,
                                                   trigger_tick=float(actual), error_ticks=float(error),
                                                   previous_match=prior_match))
            previous = cycle, cmd, target, bool(reading)
    failed = len(result["failures"])
    covered = sum(n > 0 for n in pairs.values())
    missing = bool(peak is None or covered < len(pairs) or result["missing_cycles"] or result["missing_readings"])
    return dict(result, covered_directions=covered, failed_count=failed,
                directions=[dict(start=a, end=b, count=n) for (a, b), n in pairs.items()],
                max_abs_error_ticks=float(peak) if peak is not None else None,
                incomplete=missing, sampled_status="over" if failed else "unconfirmed" if missing else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("table", type=Path)
    p.add_argument("events", type=Path)
    p.add_argument("--tolerance-ticks", required=True)
    args = p.parse_args()
    try:
        table = json.loads(args.table.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        result = check(table, args.events, args.tolerance_ticks)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, IndexError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc) or "Check table and events")
    return {"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
