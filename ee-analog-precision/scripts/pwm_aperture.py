"""Check measured ADC trigger edges against current-sense acquisition windows."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path

from pwm_sense import analyze


def measure(path, cfg):
    data = analyze(path, cfg, measured=True)
    missing, multiple, failed = [], [], []
    worst = None
    count = 0
    for i, pulse in enumerate(data["pulses"], 1):
        events = pulse["events"]
        if not events:
            missing.append(i)
        elif len(events) > 1:
            multiple.append(i)
        for j, event in enumerate(events, 1):
            count += 1
            margin = event["margin_ns"]
            if margin is None or margin < 0:
                failed.append(dict(pulse=i, event=j))
            if worst is None or (worst["margin_ns"] is not None and
                                 (margin is None or margin < worst["margin_ns"])):
                worst = dict(pulse=i, event=j, **event)
    violation = bool(missing or multiple or failed or data["outside_ns"])
    return dict(data, trigger_count=count, outside_count=len(data["outside_ns"]),
                missing_count=len(missing), missing_pulses=missing,
                multiple_count=len(multiple), multiple_pulses=multiple,
                failed_count=len(failed), failed_events=failed, worst=worst,
                min_margin_ns=worst["margin_ns"] if worst else None,
                sampled_status="over" if violation else "unconfirmed" if data["incomplete"] else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        result = measure(args.trace, cfg)
        print(json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc) or "Check waveform and configuration")
    return {"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
