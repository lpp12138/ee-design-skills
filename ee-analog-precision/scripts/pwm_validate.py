"""Lock an ADC trigger on training records and evaluate it on held-out PWM pulses."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path

from pwm_sense import analyze, choose_tick, intersect, number


def distinct_captures(selection, checks):
    seen = set()
    for path in [*selection, *checks]:
        info = path.stat()
        identity = (info.st_dev, info.st_ino)
        if identity in seen:
            raise ValueError(f"Use each capture once, duplicated input: {path.name}")
        seen.add(identity)


def validate(cfg, selection, checks):
    distinct_captures(selection, checks)
    rows = []
    common = None
    incomplete = False
    for path in selection:
        result = analyze(path, cfg)
        rows.append({k: result[k] for k in ("file", "pulse_count", "gap_count", "discarded_pulses",
                                           "common_ticks", "incomplete", "failed_count")})
        incomplete |= result["incomplete"]
        if not result["pulse_count"]:
            continue
        choices = result["common_ticks"]
        common = choices if common is None else intersect(common, choices)
    locked = None if incomplete else choose_tick(common)
    tick = number(cfg["tick_ns"])
    data = dict(selection=rows, selection_ticks=common or [],
                installed_tick=cfg["installed_tick"], locked_tick=locked,
                locked_delay_ns=float(tick*locked) if locked is not None else None,
                validated_tick=None, checks=[], failed_count=None, checked_pulses=0,
                worst=None, min_margin_ns=None, incomplete=incomplete)
    if locked is None:
        conflict = common == []
        data.update(sampled_status="over" if conflict else "unconfirmed",
                    reason="No shared start tick" if conflict else "Incomplete selection data")
        return data

    # No selection or retuning is allowed from the holdout records.
    fixed = dict(cfg, installed_tick=locked)
    data["failed_count"] = 0
    for index, path in enumerate(checks, 1):
        result = analyze(path, fixed, validation=True)
        data["incomplete"] |= result["incomplete"]
        data["failed_count"] += result["failed_count"]
        data["checked_pulses"] += result["pulse_count"]
        data["checks"].append({k: result[k] for k in (
            "file", "gap_count", "discarded_pulses", "leading_partial", "trailing_partial",
            "pulse_count", "failed_pulses", "incomplete", "sampled_status", "pulses")})
        for position, pulse in enumerate(result["pulses"], 1):
            margin = pulse["margin_ns"]
            worst = data["worst"]
            if worst is None or (worst["margin_ns"] is not None and
                                 (margin is None or margin < worst["margin_ns"])):
                data["worst"] = dict(check=index, file=path.name, pulse=position,
                                     start_ns=pulse["start_ns"], margin_ns=margin,
                                     interval_ns=pulse["interval_ns"])
                data["min_margin_ns"] = margin
    status = "over" if data["failed_count"] else "unconfirmed" if data["incomplete"] else "within"
    if status == "within":
        data["validated_tick"] = locked
    data["sampled_status"] = status
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--select", type=Path, required=True, action="append", help="Selection CSV, repeatable")
    p.add_argument("--check", type=Path, required=True, action="append", help="Held-out CSV, repeatable")
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        result = validate(cfg, args.select, args.check)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError, csv.Error) as exc:
        p.error(str(exc) or "Check waveform and configuration")
    return {"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
