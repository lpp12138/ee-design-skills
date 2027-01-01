"""Review PCB coupon impedance traces against an agreed stack and time gate."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
import json
import math
from pathlib import Path


def number(value, positive=False):
    if isinstance(value, bool):
        raise ValueError("Expected numeric input")
    x = float(value)
    if not math.isfinite(x) or (positive and x <= 0):
        raise ValueError(f"Invalid value {value}")
    return x


def read_trace(path):
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or not {"time_ns", "apparent_ohm"} <= set(fields):
            raise ValueError(f"{path}: expected unique time_ns and apparent_ohm")
        for row in reader:
            t = number(row["time_ns"])
            if None in row or (rows and t <= rows[-1][0]):
                raise ValueError(f"{path}: check row width and strictly increasing time")
            rows.append((t, number(row["apparent_ohm"], True)))
    if len(rows) < 2:
        raise ValueError(f"{path}: need at least two samples")
    return rows


def window(rows, start, stop, max_step):
    if start < rows[0][0] or stop > rows[-1][0]:
        return [], "uncovered_gate"
    points = []
    for (a, x), (b, y) in zip(rows, rows[1:]):
        if a >= stop or b <= start:
            continue
        if b-a > max_step and not math.isclose(b-a, max_step, rel_tol=1e-12):
            return [], "sampling_gap"

        def at(t):
            return (t, x if t == a else y if t == b else x+(y-x)*((t-a)/(b-a)))

        if not points:
            points.append(at(start))
        points.append(at(min(b, stop)))
    return points, None


def review(item, base, layers):
    layer = layers[item["layer"]]
    target = number(layer["target_ohm"], True)
    tol = number(layer["tolerance_ohm"])
    if not isinstance(item["gate_ns"], list):
        raise ValueError("Expected [start, stop] for gate_ns")
    start, stop = map(number, item["gate_ns"])
    step = number(item["max_step_ns"], True)
    rule = item["rule"]
    if tol < 0 or tol >= target or stop <= start or rule not in ("mean", "envelope"):
        raise ValueError("Check tolerance, gate and rule (mean or envelope)")
    uncertainty = number(item.get("uncertainty_ohm", 0))
    if uncertainty < 0:
        raise ValueError("Expected nonnegative uncertainty_ohm")
    path = base / item["csv"]
    rows = read_trace(path)
    points, reason = window(rows, start, stop, step)
    result = dict(uncertainty_ohm=uncertainty, layer=item["layer"], csv=item["csv"], gate_ns=[start, stop],
                  max_step_ns=step, rule=rule, target_ohm=target, tolerance_ohm=tol,
                  extent_ns=[rows[0][0], rows[-1][0]],
                  samples=sum(start <= t <= stop for t, _ in rows))
    if reason or result["samples"] < 2:
        return dict(result, status="partial", reason=reason or "too_few_samples",
                    margin_ohm=None, mean_ohm=None, minimum=None, maximum=None,
                    envelope_margin_ohm=None, guarded_margin_ohm=None)
    origin = points[0][1]
    mean = origin + math.fsum((b-a)*((x-origin)+(y-origin))/2
                              for (a, x), (b, y) in zip(points, points[1:]))/(stop-start)
    low = min(points, key=lambda p: p[1])
    high = max(points, key=lambda p: p[1])
    # Compare decimal instrument readings at inclusive specification boundaries.
    t, limit, u = (Decimal(str(x)) for x in (target, tol, uncertainty))
    envelope = limit-max(abs(Decimal(str(v))-t) for v in (low[1], high[1]))
    margin = limit-abs(Decimal(str(mean))-t) if rule == "mean" else envelope
    if margin >= u:
        status, reason = "within", None
    elif margin < -u:
        status, reason = "over", "outside_limit"
    else:
        status, reason = "partial", "uncertainty_overlap"
    return dict(result, mean_ohm=mean, minimum=dict(ns=low[0], ohm=low[1]),
                maximum=dict(ns=high[0], ohm=high[1]), envelope_margin_ohm=float(envelope),
                margin_ohm=float(margin), guarded_margin_ohm=float(margin-u),
                status=status, reason=reason)


def analyze(plan):
    cfg = json.loads(plan.read_text(encoding="utf-8-sig"))
    stack = plan.parent / cfg["stack"]
    layers = json.loads(stack.read_text(encoding="utf-8-sig"))["layers"]
    coupons = {}
    if not isinstance(cfg["coupons"], list) or not cfg["coupons"]:
        raise ValueError("Expected nonempty coupons list")
    for item in cfg["coupons"]:
        key = item["id"]
        if not isinstance(key, str) or not key.strip() or key.strip() != key or key in coupons:
            raise ValueError(f"Invalid or duplicate coupon ID {key}")
        coupons[key] = review(item, plan.parent, layers)
    counts = Counter(r["status"] for r in coupons.values())
    rated = [key for key, row in coupons.items() if row["margin_ohm"] is not None]
    worst = min(rated, key=lambda key: coupons[key]["margin_ohm"], default=None)
    guarded = min(rated, key=lambda key: coupons[key]["guarded_margin_ohm"], default=None)
    status = "over" if counts["over"] else "partial" if counts["partial"] else "within"
    return dict(stack=cfg["stack"], coupons=coupons, counts=counts, worst_id=worst,
                minimum_margin_ohm=coupons[worst]["margin_ohm"] if worst else None,
                guarded_worst_id=guarded,
                minimum_guarded_margin_ohm=coupons[guarded]["guarded_margin_ohm"] if guarded else None,
                incomplete=bool(counts["partial"]), sampled_status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.plan)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return {"within": 0, "over": 1, "partial": 3}[report["sampled_status"]]
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
