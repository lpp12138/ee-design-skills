"""Bound sampled band maxima without assuming the peak stays at the same frequency."""
from decimal import Decimal
import math


def peak(points, budget, side):
    key = side+"_level"
    level = max(p[key] for p in points)
    lower = max(p[key]-budget[p["hz"]]["expanded_db"] for p in points)
    upper = max(p[key]+budget[p["hz"]]["expanded_db"] for p in points)
    return dict(level=level, lower=lower, upper=upper,
                hz=[p["hz"] for p in points if p[key] == level],
                possible_hz=[p["hz"] for p in points if p[key]+budget[p["hz"]]["expanded_db"] >= lower])


def band_result(rule, rows, issues, before, after):
    lo, hi, gap, target = rule
    if not 0 < lo < hi or gap <= 0:
        raise ValueError("Peak bands require 0 < start < stop and a positive maximum gap")
    points = [p for p in rows if lo <= p["hz"] <= hi]
    blocked = [i["hz"] for i in issues if lo <= i["hz"] <= hi]
    hz = [p["hz"] for p in points]
    edges = [f for f in (lo, hi) if f not in hz]
    gaps = [[a, b] for a, b in zip(hz, hz[1:])
            if Decimal(str(b))-Decimal(str(a)) > Decimal(str(gap))]
    result = dict(lo_hz=lo, hi_hz=hi, max_gap_hz=gap, min_reduction_db=target,
                  samples=len(hz), missing_edges_hz=edges, gaps_hz=gaps, blocked_hz=blocked)
    if edges or gaps or blocked:
        return dict(result, status="incomplete", before=None, after=None, nominal_shift_hz=None,
                    reduction_db=None, lower_db=None, upper_db=None)
    x = peak(points, before, "before")
    y = peak(points, after, "after")
    # For each i, x_i - max(y) = min_j(x_i - y_j). For j=i use the
    # paired uncertainty. Across frequencies retain separate absolute bounds.
    # The two largest y bounds suffice to exclude i, including tied maxima.
    bounds = []
    for sign, field in ((-1, "lower_db"), (1, "upper_db")):
        largest = sorted(((p["after_level"]-sign*after[p["hz"]]["expanded_db"], p["hz"])
                          for p in points), reverse=True)[:2]
        candidates = []
        for p in points:
            f = p["hz"]
            other = largest[int(largest[0][1] == f)][0]
            absolute = math.fsum((p["before_level"], sign*before[f]["expanded_db"], -other))
            candidates.append(min(p[field], absolute))
        bounds.append(max(candidates))
    low, high = bounds
    reduction = x["level"]-y["level"]
    if not all(map(math.isfinite, (low, high, reduction))):
        raise ValueError("Nonfinite peak range")
    status = "within" if low >= target else "over" if high < target else "uncertain"
    shift = y["hz"][0]-x["hz"][0] if len(x["hz"]) == len(y["hz"]) == 1 else None
    return dict(result, before=x, after=y, nominal_shift_hz=shift,
                reduction_db=reduction, lower_db=low, upper_db=high, status=status)


def margin_result(rule, rows, issues, before, after, reserve):
    """The increase of minimum margin equals the decrease of maximum excess."""
    lo, hi = rule[:2]
    excess = [dict(hz=p["hz"], before_level=-p["before_margin_db"],
                   after_level=-p["after_margin_db"], lower_db=p["lower_db"], upper_db=p["upper_db"])
              for p in rows if lo <= p["hz"] <= hi]
    band = band_result(rule, excess, issues, before, after)
    band["min_gain_db"] = band.pop("min_reduction_db")
    band["gain_db"] = band.pop("reduction_db")
    for side in ("before", "after"):
        extreme = band[side]
        if extreme is None:
            continue
        low, high = -extreme["upper"], -extreme["lower"]
        band[side] = dict(margin_db=-extreme["level"], lower_db=low, upper_db=high,
                          hz=extreme["hz"], possible_hz=extreme["possible_hz"],
                          reserve_status="within" if low >= reserve else "over" if high < reserve else "uncertain")
    return band
