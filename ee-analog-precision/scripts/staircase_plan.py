"""Plan fixed ADC staircase replicate counts for a specified one-sided detection power."""
import argparse
import csv
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
import json
from pathlib import Path
import tempfile

from staircase import voltage, vote_threshold


def candidates(alpha, probability, maximum):
    """Advance both binomial tails, accounting for each jump of the critical count."""
    ratio = (alpha.denominator+alpha.numerator-1)//alpha.numerator
    start = (ratio-1).bit_length()
    if start > maximum:
        return
    k = start
    # Under p=1/2, tail and mass count strings with >= k and exactly k-1 hits.
    tail, mass, denominator = 1, start, 1 << start
    p = probability
    q = 1-p
    power = p**start
    boundary = start*q*p**(start-1)
    for n in range(start, maximum+1):
        yield n, k, power, tail/denominator
        denominator *= 2
        next_tail = 2*tail+mass
        if next_tail*alpha.denominator > denominator*alpha.numerator:
            # Threshold increases by one. Lose k-hit sequences followed by a miss.
            mass = mass*(n+1)//k
            tail = next_tail-mass
            power -= boundary*p*(n-k+1)/k
            boundary = boundary*p*(n+1)/k
            k += 1
        else:
            tail = next_tail
            mass = mass*(n+1)//(n+2-k)
            power += p*boundary
            boundary = boundary*q*(n+1)/(n+2-k)


def integer(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f"Expected positive integer {name}")
    return value


def analyze(cfg):
    required = {"bits", "signed", "transitions", "levels_v", "confidence", "side_probability",
                "target_power", "max_samples", "min_samples", "settle_s", "conversion_rate_hz"}
    if not isinstance(cfg, dict) or set(cfg) != required:
        raise ValueError("Check staircase plan fields")
    bits = integer(cfg["bits"], "bits")
    if not 2 <= bits <= 32 or type(cfg["signed"]) is not bool:
        raise ValueError("Expected 2 to 32 bits and Boolean signed")
    low = -(1 << (bits-1)) if cfg["signed"] else 0
    first, last = cfg["transitions"]
    if (type(first) is not int or type(last) is not int or not low < first <= last < low+(1 << bits)
            or last-first >= 65536):
        raise ValueError("Invalid transition range")
    levels = [voltage(str(v)) for v in cfg["levels_v"]]
    if not isinstance(cfg["levels_v"], list) or len(levels)<2 or any(a>=b for a,b in zip(levels,levels[1:])):
        raise ValueError("Specify increasing levels_v for the outward sweep")
    minimum, maximum = (integer(cfg[k], k) for k in ("min_samples","max_samples"))
    c, p, target, delay, rate = (voltage(str(cfg[k])) for k in
        ("confidence", "side_probability", "target_power", "settle_s", "conversion_rate_hz"))
    if not 0 < float(c) < 1 or not Decimal(".5") < p <= 1 or not 0 < target < 1:
        raise ValueError("Expected 0 < confidence and power < 1 and 0.5 < side_probability <= 1")
    if minimum > maximum or delay < 0 or rate <= 0:
        raise ValueError("Check repeat bounds, settling time and conversion rate")
    steps = 2*len(levels)
    comparisons = 2*steps*(last-first+1)
    alpha = (1-Fraction(c))/comparisons
    ratio = (alpha.denominator+alpha.numerator-1)//alpha.numerator
    report = dict(criteria=cfg, comparisons=comparisons, per_tail_alpha=float(alpha),
                  min_unanimous_samples=max(minimum, (ratio-1).bit_length()), steps=steps,
                  selected=None, best_tested=None, sampled_status="over")
    best = None
    with localcontext() as context:
        context.prec = 60
        for n, k, power, false_alarm in candidates(alpha, p, maximum):
            if n < minimum or (best is not None and power <= best):
                continue
            best = power
            row = dict(samples_per_step=n, required_votes=k, detection_power=float(power),
                       null_tail=false_alarm, total_samples=n*steps,
                       duration_s=float(steps*(delay+n/rate)))
            report["best_tested"] = row
            if power >= target:
                if vote_threshold(n, alpha) != k:
                    raise ArithmeticError("Staircase cutoff mismatch")
                report.update(selected=row, sampled_status="within")
                break
    return report


def write_schedule(path, report):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp)/"steps.csv"
        with stage.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["direction","setpoint_v","settle_s","samples","required_votes"])
            row, cfg = report["selected"], report["criteria"]
            levels = cfg["levels_v"]
            for direction, values in (("up", levels), ("down", reversed(levels))):
                for value in values:
                    writer.writerow([direction,value,cfg["settle_s"],row["samples_per_step"],row["required_votes"]])
        stage.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--csv", type=Path, help="New schedule path, only written for a feasible plan")
    args = parser.parse_args()
    try:
        if args.csv and args.csv.exists():
            raise ValueError("Choose an unused schedule path")
        report = analyze(json.loads(args.plan.read_text(encoding="utf-8-sig")))
        text = json.dumps(report, allow_nan=False, indent=2)
        if args.csv and report["selected"]:
            write_schedule(args.csv, report)
        print(text)
        return int(report["selected"] is None)
    except (TypeError, KeyError, ValueError, InvalidOperation, ArithmeticError, OSError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
