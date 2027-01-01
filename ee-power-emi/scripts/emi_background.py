"""Check paired on/off contrast without subtracting background from the measured spectrum."""
from bisect import bisect_left
from fractions import Fraction
import json
import math

from prescan import number, read_sweep


def inspect(path, cfg, points, frequencies, minimum, budget):
    off = {f: (raw, actual, invalid) for f, raw, actual, invalid in read_sweep(path, cfg, ambient=True)}
    if not off:
        raise ValueError("Empty background acquisition")
    rows, issues = [], []
    for hz in sorted(frequencies):
        if hz not in off:
            issues.append(dict(hz=hz, reason="ambient_missing"))
            continue
        raw, actual, invalid = off[hz]
        point = points.get(hz)
        expected = point.get("observed", {}) if point else {}
        mismatch = [k for k in expected if expected[k] != actual.get(k)]
        if invalid or mismatch:
            issues.append(dict(hz=hz, reason="ambient_settings", fields=sorted(set(invalid+mismatch)),
                               observed=actual, expected=expected))
            continue
        if point is None:
            continue
        contrast = number(point["raw"]-raw)
        row = dict(hz=hz, raw=raw, off_level=number(raw+point["correction_db"]), on_minus_off_db=contrast)
        rows.append(row)
        width = 0
        if budget:
            row["budget"] = budget.at(hz)
            if "reason" in row["budget"]:
                row["status"] = "missing_budget"
                issues.append(dict(row, reason="missing_contrast_budget"))
                continue
            width = row["budget"]["expanded_db"]
        low, high = number(contrast-width), number(contrast+width)
        status = "within" if low >= minimum else "over" if high < minimum else "uncertain"
        row.update(lower_db=low, upper_db=high, status=status)
        if status != "within":
            issues.append(dict(row, reason="ambient_contrast" if status == "over" else "uncertain_contrast"))
    return dict(file=path.name, source_path=str(path), receiver_checked="receiver" in cfg,
                valid_hz=[f for f, (_, _, invalid) in off.items() if not invalid],
                budget=budget.spec if budget else None,
                worst_bound=min((p for p in rows if "lower_db" in p), key=lambda p: p["lower_db"], default=None),
                rows=rows, issues=issues, worst=min(rows, key=lambda p: p["on_minus_off_db"], default=None))


class DifferenceBudget:
    """Interpolate the covariance matrix, projected onto the signed difference."""
    def __init__(self, path, first, second):
        self.spec = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(self.spec, dict) or set(self.spec) != {"k", "max_gap_hz", "knots"}:
            raise ValueError("Expected difference budget k, max_gap_hz and knots")
        self.k = number(self.spec["k"])
        self.gap = number(self.spec["max_gap_hz"])
        knots = self.spec["knots"]
        if self.k <= 0 or self.gap < 0 or not isinstance(knots, list) or not knots:
            raise ValueError("Invalid difference budget coverage factor, gap or knots")
        self.grid, self.variance = [], []
        fields = ("hz", first, second, "rho")
        for knot in knots:
            if not isinstance(knot, dict) or set(knot) != set(fields):
                raise ValueError(f"Expected hz, {first}, {second} and rho at each knot")
            hz, a, b, rho = (number(knot[k]) for k in fields)
            if hz <= 0 or (self.grid and hz <= self.grid[-1]) or min(a, b) < 0 or abs(rho) > 1:
                raise ValueError("Expected increasing positive Hz, nonnegative uncertainties and |rho| <= 1")
            self.grid.append(hz)
            # Preserve exact decimal cancellations and perfect anti-correlation.
            a, b, rho = (Fraction(str(v)) for v in (a, b, rho))
            self.variance.append(a*a+b*b-2*rho*a*b)

    def at(self, hz):
        i = bisect_left(self.grid, hz)
        if i < len(self.grid) and self.grid[i] == hz:
            return dict(bounds_hz=[hz, hz], weight=0, expanded_db=number(self.k*math.sqrt(self.variance[i])))
        if not i or i == len(self.grid):
            return dict(reason="outside_table")
        lo, hi = self.grid[i-1:i+1]
        x, y, f, gap = (Fraction(str(v)) for v in (lo, hi, hz, self.gap))
        if y-x > gap:
            return dict(reason="gap", bounds_hz=[lo, hi])
        t = (f-x)/(y-x)
        sigma = math.sqrt((1-t)*self.variance[i-1]+t*self.variance[i])
        return dict(bounds_hz=[lo, hi], weight=float(t), expanded_db=number(self.k*sigma))


def drift_check(stages, before, after, frequencies, maximum, budget):
    left, right = ({p["hz"]: p["raw"] for p in stages[key]["rows"]}
                   for key in ("before_off", "after_off"))
    rows, unavailable, changed, uncertain, missing = [], [], [], [], []
    for hz in sorted(frequencies):
        if hz not in left or hz not in right:
            unavailable.append(dict(hz=hz, reason="missing_pair"))
            continue
        if before[hz].get("observed") != after[hz].get("observed"):
            unavailable.append(dict(hz=hz, reason="settings"))
            continue
        delta = number(math.fsum((right[hz], -left[hz], after[hz]["correction_db"], -before[hz]["correction_db"])))
        row = dict(hz=hz, delta_db=delta, excess_db=number(abs(delta)-maximum))
        rows.append(row)
        if budget:
            evidence = budget.at(hz)
            row["budget"] = evidence
            if "reason" in evidence:
                row["status"] = "missing_budget"
                missing.append(dict(hz=hz, **evidence))
                continue
            width = evidence["expanded_db"]
        else:
            width = 0
        low = max(0, abs(delta)-width)
        high = number(abs(delta)+width)
        status = "within" if high <= maximum else "over" if low > maximum else "uncertain"
        row.update(status=status, absolute_lower_db=low, absolute_upper_db=high)
        if status == "over":
            changed.append(hz)
        elif status == "uncertain":
            uncertain.append(hz)
    return dict(max_db=maximum, rows=rows, changed_hz=changed, unavailable=unavailable,
                budget=budget.spec if budget else None, missing_budget=missing, uncertain_hz=uncertain,
                worst_bound=max((p for p in rows if "absolute_upper_db" in p),
                                key=lambda p: p["absolute_upper_db"], default=None),
                worst=max(rows, key=lambda p: abs(p["delta_db"]), default=None))


def check(args, cfg, other, before, after, frequencies):
    if (args.ambient_pair is None) != (args.min_on_off_db is None):
        raise ValueError("Use --ambient-pair together with --min-on-off-db")
    if args.max_off_drift_db is not None and (not args.ambient_pair or args.max_off_drift_db < 0):
        raise ValueError("A nonnegative --max-off-drift-db requires --ambient-pair")
    if args.off_budget and args.max_off_drift_db is None:
        raise ValueError("--off-budget requires --max-off-drift-db")
    if args.contrast_budgets and not args.ambient_pair:
        raise ValueError("--contrast-budgets requires --ambient-pair")
    if not args.ambient_pair:
        return None
    if args.min_on_off_db < 0:
        raise ValueError("Specify nonnegative minimum on/off contrast")
    paths = [args.before, args.after, *args.ambient_pair]
    if any(path.samefile(other_path) for i, path in enumerate(paths) for other_path in paths[:i]):
        raise ValueError("Use four distinct on/off acquisitions")
    stages = {}
    for name, path, profile, points, budget_path in zip(
            ("before_off", "after_off"), args.ambient_pair, (cfg, other),
            (before, after), args.contrast_budgets or (None, None)):
        budget = DifferenceBudget(budget_path, "on_db", "off_db") if budget_path else None
        stages[name] = inspect(path, profile, points, frequencies, args.min_on_off_db, budget)
    contrast_hz = {item["hz"] for stage in stages.values() for item in stage["issues"]}
    affected = contrast_hz.copy()
    drift = None
    if args.max_off_drift_db is not None:
        budget = DifferenceBudget(args.off_budget, "before_db", "after_db") if args.off_budget else None
        drift = drift_check(stages, before, after, frequencies, args.max_off_drift_db, budget)
        affected.update(drift["uncertain_hz"])
        affected.update(p["hz"] for p in drift["missing_budget"])
        affected.update(drift["changed_hz"])
        affected.update(p["hz"] for p in drift["unavailable"])
    return dict(min_on_off_db=args.min_on_off_db, stages=stages, contrast_hz=sorted(contrast_hz),
                drift=drift, affected_hz=sorted(affected))
