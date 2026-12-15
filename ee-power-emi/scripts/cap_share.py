# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Resolve ripple current sharing in parallel RLC banks using the measured current spectrum."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

from cap_current import columns, spectrum
from decap import analyze as choose, equivalent, nonnegative
from pdn import positive


def solve(model, counts, case, freq, square, include_feed, shared_scale):
    omega = 2 * np.pi * freq
    admittance = {}
    resistance = {}
    if include_feed:
        if "feed" not in model:
            raise ValueError("--include-feed requires a feed with r_mohm and l_nh")
        feed = model["feed"]
        resistance["feed"] = positive(feed["r_mohm"])
        admittance["feed"] = 1 / (resistance["feed"]*1e-3 + 1j*omega*nonnegative(feed["l_nh"])*1e-9)
    for key, count in counts.items():
        if not count:
            continue
        _, r, l, c = equivalent(model["banks"][key], case, count, shared_scale)
        resistance[key] = r * 1000
        admittance[key] = 1 / (r + 1j*(omega*l - 1/(omega*c)))
    z = 1 / sum(admittance.values())
    voltage_sq = square * abs(z)**2
    rail = float(np.sqrt(voltage_sq.sum()) * 1000)
    active = float((square * z.real).sum() * 1000)
    banks = {}
    failed = []
    rated = False
    feed_loss = feed_rms = 0.
    for key, y in admittance.items():
        transfer = z * y
        current_sq = square * abs(transfer)**2
        rms = float(np.sqrt(current_sq.sum()))
        loss = rms**2 * resistance[key]
        if key == "feed":
            feed_loss, feed_rms = loss, rms
            continue
        count = counts[key]
        bank = model["banks"][key]
        row = dict(count=count, bank_rms_a=rms, bank_loss_mw=loss,
                   part_rms_a=rms/count, part_loss_mw=loss/count)
        if rms:
            k = int(np.argmax(current_sq))
            row["dominant"] = dict(hz=float(freq[k]), bank_rms_a=float(np.sqrt(current_sq[k])),
                                   ratio=float(abs(transfer[k])), phase_deg=float(np.angle(transfer[k], deg=True)))
        for metric in ("part_rms_a", "part_loss_mw"):
            if "max_"+metric in bank:
                rated = True
                margin = nonnegative(bank["max_"+metric]) - row[metric]
                row[metric+"_margin"] = margin
                if margin < 0:
                    failed.append(f"{key}.{metric}")
        banks[key] = row
    total = sum(row["bank_loss_mw"] for row in banks.values())
    return dict(banks=banks, rail_rms_mv=rail, cap_loss_mw=total, feed_loss_mw=feed_loss,
                feed_rms_a=feed_rms, input_real_mw=active, balance_error_mw=active-feed_loss-total,
                exceeded=failed, rated=rated)


def analyze(args):
    time, current = columns(args.trace, ("time_s", "current_a"), 8)
    dc, rms, freq, square = spectrum(time, current)
    model = json.loads(args.config.read_text(encoding="utf-8-sig"))
    scale = nonnegative(args.shared_scale)
    selection = None
    if args.select:
        report = choose(model, args.ppd, scale)
        counts = report["best"]["counts"]
        selection = dict(peak_mohm=report["best"]["peak_mohm"], target_mohm=report["target_mohm"],
                         sampled_status=report["sampled_status"])
    else:
        counts = model.get("population")
        if counts is None:
            raise ValueError("Provide population or use --select with a decap configuration")
    if (set(counts) != set(model["banks"]) or not model["cases"] or "feed" in counts or
            any(type(n) is not int or n < 0 for n in counts.values()) or (not any(counts.values()) and not args.include_feed)):
        raise ValueError("Use named cases and nonnegative integer counts for every bank, install at least one or include the feed")
    cases = {name: solve(model, counts, case, freq, square, args.include_feed, scale)
             for name, case in model["cases"].items()}
    over = any(c["exceeded"] for c in cases.values()) or bool(selection and selection["sampled_status"] == "over")
    rated = any(c["rated"] for c in cases.values())
    return dict(file=args.trace.name, config=args.config.name, population=counts, selection=selection,
                include_feed=args.include_feed, shared_scale=scale, dc_a=dc, input_ac_rms_a=rms,
                cases=cases, worst_loss_case=max(cases, key=lambda k: cases[k]["cap_loss_mw"]),
                sampled_status="over" if over else "within" if rated else "unrated")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path, help="Uniform time_s,current_a CSV")
    p.add_argument("config", type=Path)
    p.add_argument("--select", action="store_true", help="Use decap.py selection instead of installed population")
    p.add_argument("--ppd", type=int, default=100, help="Grid points per decade for --select")
    p.add_argument("--shared-scale", type=float, default=1)
    p.add_argument("--include-feed", action="store_true", help="Trace is load current, include upstream R-L feed")
    args = p.parse_args()
    try:
        with np.errstate(invalid="raise", over="raise", divide="raise"):
            report = analyze(args)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    return int(report["sampled_status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
