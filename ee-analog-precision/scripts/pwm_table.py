"""Select and independently check ADC timing by commanded PWM width."""
import argparse
from bisect import bisect_right
import csv
from decimal import Decimal
import json
from pathlib import Path

from pwm_sense import analyze, choose_tick, intersect
from pwm_validate import distinct_captures


def build(cfg, selection, checks):
    distinct_captures(selection, checks)
    edges = cfg["command_edges_ticks"]
    minimum = cfg["min_per_bin"]
    if (not isinstance(edges, list) or len(edges) < 2 or
            any(type(v) is not int or v < 0 for v in edges) or
            any(a >= b for a, b in zip(edges, edges[1:])) or
            type(minimum) is not int or minimum < 1):
        raise ValueError("Expected increasing nonnegative integer edges and positive min_per_bin")
    rows = [dict(start=a, stop=b, selected_pulses=0, checked_pulses=0, common_ticks=None,
                 locked_tick=None, validated_tick=None, failed_count=None,
                 min_margin_ns=None, worst=None, select_commands=set(), check_commands=set()) for a, b in zip(edges, edges[1:])]
    records = []

    def lookup(command):
        slot = bisect_right(edges, command)-1
        if not 0 <= slot < len(rows):
            raise ValueError(f"Command {command} outside table range")
        return slot, rows[slot]["locked_tick"]

    def pulses(paths, phase):
        for path in paths:
            capture = analyze(path, cfg, validation=True, lookup=lookup)
            records.append(dict(phase=phase, **{k: capture[k] for k in (
                "file", "pulse_count", "gap_count", "discarded_pulses", "incomplete")}))
            for index, pulse in enumerate(capture["pulses"], 1):
                row = rows[pulse["slot"]]
                row[phase+"_commands"].add(pulse["command_ticks"])
                yield row, pulse, path.name, index

    shared = None
    for row, pulse, _, _ in pulses(selection, "select"):
        row["selected_pulses"] += 1
        ticks = pulse["ticks"]
        previous = row["common_ticks"]
        row["common_ticks"] = ticks if previous is None else intersect(previous, ticks)
        shared = ticks if shared is None else intersect(shared, ticks)

    # A gap may hide a pulse of any commanded width.
    selection_gap = any(r["incomplete"] for r in records)
    for row in rows:
        if not selection_gap and row["selected_pulses"] >= minimum:
            row["locked_tick"] = choose_tick(row["common_ticks"])
            if row["locked_tick"] is not None:
                row["failed_count"] = 0

    for row, pulse, name, index in pulses(checks, "check"):
        if row["locked_tick"] is None:
            continue
        row["checked_pulses"] += 1
        margin = pulse["margin_ns"]
        if margin is None or margin < 0:
            row["failed_count"] += 1
        prior = row["min_margin_ns"]
        if row["worst"] is None or (prior is not None and (margin is None or margin < prior)):
            row["worst"] = dict(file=name, pulse=index, command_ticks=pulse["command_ticks"],
                                start_ns=pulse["start_ns"], duration_ns=pulse["duration_ns"])
            row["min_margin_ns"] = margin

    incomplete = missing = any(r["incomplete"] for r in records)
    over = False
    for row in rows:
        for key in ("select_commands", "check_commands"):
            row[key] = sorted(row[key])
        short = missing or min(row["selected_pulses"], row["checked_pulses"]) < minimum
        incomplete |= short
        if row["common_ticks"] == [] or row["failed_count"]:
            row["sampled_status"] = "over"
            over = True
        elif short:
            row["sampled_status"] = "unconfirmed"
        else:
            row["sampled_status"] = "within"
            row["validated_tick"] = row["locked_tick"]
    table = [r["validated_tick"] for r in rows]
    return dict(rows=rows, records=records, fixed_common_ticks=shared,
                validated_table=table if None not in table else None,
                validated_bins=sum(t is not None for t in table), bin_count=len(rows),
                failed_count=sum(r["failed_count"] or 0 for r in rows),
                incomplete=incomplete,
                sampled_status="over" if over else "unconfirmed" if incomplete else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--select", type=Path, required=True, action="append")
    p.add_argument("--check", type=Path, required=True, action="append")
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        result = build(cfg, args.select, args.check)
        print(json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False))
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError, csv.Error) as exc:
        p.error(str(exc) or "Check capture and configuration")
    return {"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
