"""Fit shared and local thermal resistances from steady-state measurements."""
import argparse
import csv
import json
import math
from pathlib import Path


def read_cases(path):
    cases = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for line, row in enumerate(csv.DictReader(stream), 2):
            name, split, kind = (row[k].strip() for k in ("case", "split", "kind"))
            if not name or split not in ("fit", "check") or kind not in ("segment", "arc", "via"):
                raise ValueError(f"Row {line}: invalid case, split or kind")
            vals = [float(row[k]) for k in ("ambient_c", "board_c", "total_mw", "loss_mw", "copper_c")]
            ambient, board, total, loss, copper = vals
            if not all(map(math.isfinite, vals)) or not 0 <= loss <= total:
                raise ValueError(f"Row {line}: expected finite readings and 0 <= loss_mw <= total_mw")
            common = (split, ambient, board, total)
            known, samples = cases.setdefault(name, (common, []))
            if common != known:
                raise ValueError(f"Row {line}: conflicting split or board measurements for {name}")
            samples.append((kind, loss, copper, line))
    return cases


def estimate(points):
    # One observation per case for the board, one per probe for the local rise.
    levels = sorted({x for x, y in points if x > 0})
    if len(levels) < 2:
        return None
    slope = math.fsum(x*y for x, y in points)/math.fsum(x*x for x, y in points)
    errors = [y-x*slope for x, y in points]
    return dict(k_w=1000*slope, fit_count=len(points), power_range_mw=[levels[0], levels[-1]],
                residuals_c=errors, fit_rmse_c=math.sqrt(math.fsum(e*e for e in errors)/len(errors)))


def calibrate(path, required=()):
    cases = read_cases(path)
    points = {"board": [], **{kind: [] for kind in required}}
    checked = set()
    for (split, ambient, board, total), samples in cases.values():
        if split == "fit":
            points["board"].append((total, board-ambient))
        for kind, loss, copper, line in samples:
            points.setdefault(kind, [])
            if split == "fit":
                points[kind].append((loss, copper-board))
            elif loss > 0:
                checked.add(kind)
    fits = {key: estimate(data) for key, data in points.items()}
    issues = []
    for key, fit in fits.items():
        if fit is None:
            issues.append(f"{key}: need at least two distinct positive fit powers")
        elif fit["k_w"] < 0:
            issues.append(f"{key}: negative thermal resistance")
        if key != "board" and key not in checked:
            issues.append(f"{key}: missing positive-power check")
    result = dict(fits=fits, issues=issues, checks=[], max_error_c=None, incomplete=bool(issues),
                  sampled_status="unconfirmed" if issues else "unrated")
    if issues:
        return result

    def record(name, kind, power, predicted, observed, line):
        lo, hi = fits[kind]["power_range_mw"]
        result["checks"].append(dict(case=name, kind=kind, line=line, predicted_c=predicted,
                                     measured_c=observed, error_c=observed-predicted,
                                     extrapolated=not lo <= power <= hi or not board_in_range))

    for name, ((split, ambient, board, total), samples) in cases.items():
        if split == "check":
            low, high = fits["board"]["power_range_mw"]
            board_in_range = low <= total <= high
            base = ambient + total*fits["board"]["k_w"]/1000
            record(name, "board", total, base, board, samples[0][3])
            for kind, loss, copper, line in samples:
                record(name, kind, loss, base+loss*fits[kind]["k_w"]/1000, copper, line)
    result["max_error_c"] = max(abs(r["error_c"]) for r in result["checks"])
    result["board_k_w"] = fits["board"]["k_w"]
    result["local_k_w"] = {k: f["k_w"] for k, f in fits.items() if k != "board"}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path)
    args = parser.parse_args()
    try:
        result = calibrate(args.measurements)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 3 if result["incomplete"] else 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
