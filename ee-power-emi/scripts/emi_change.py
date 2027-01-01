"""Compare two EMI sweeps at identical frequencies under an explicit shared error model."""
import argparse
import csv
import json
import math
from fractions import Fraction
from pathlib import Path

from emi_background import check as check_background
from emi_peaks import band_result, margin_result
from prescan import analyze, number, receiver_check
from prescan_uncertainty import CorrelationTable, combine, correlations, validate_psd


def independent_sigma(spec, shared):
    components = spec["components"]
    names = {c["id"] for c in components}
    if not shared <= names:
        raise ValueError(f"Unknown shared components: {sorted(shared-names)}")
    entries = [(c["id"], None, c.get("group"), None) for c in components]
    groups = {}
    for name, _, group, _ in entries:
        if group:
            groups.setdefault(group, set()).add(name in shared)
    if any(len(flags) > 1 for flags in groups.values()):
        raise ValueError("Do not split a correlated group across shared and independent errors")
    fixed = correlations(entries, spec["correlations"], number) if "correlations" in spec else {}
    table = (CorrelationTable(spec["correlation_table"], entries, number)
             if "correlation_table" in spec else None)
    for matrix in table.matrices if table else [fixed]:
        for (left, right), rho in matrix.items():
            if rho and (left in shared) != (right in shared):
                raise ValueError(f"Cannot split correlated components {left} and {right}")

    def sigma(row):
        terms = row["signed_standard_db"]
        if table or fixed:
            pairs = table.at(row["hz"])[0] if table else fixed
            return combine({k: 0 if k in shared else x for k, x in terms.items()}, pairs)[0]
        blocks = {}
        for name, _, group, _ in entries:
            if name not in shared:
                blocks.setdefault((group, None if group else name), []).append(terms[name])
        return math.hypot(*(math.fsum(block) for block in blocks.values()))

    return sigma


def cross_pairs(entries, rows, parse_number):
    # C need not be symmetric or PSD on its own. Validate the full block matrix below.
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty list of cross-acquisition correlations")
    left, right = entries
    pairs = {}
    for pair in rows:
        if not isinstance(pair, list) or len(pair) != 3:
            raise ValueError("Expected [before_id, after_id, rho]")
        a, b, rho = pair
        if (a not in left or b not in right or (a, b) in pairs
                or type(rho) not in (int, float) or abs(parse_number(rho)) > 1):
            raise ValueError(f"Invalid cross-acquisition correlation {pair}")
        pairs[a, b] = Fraction(str(rho))
    return pairs


def within_model(spec):
    entries = [(c["id"], None, c.get("group"), None) for c in spec["components"]]
    if "correlation_table" in spec:
        return CorrelationTable(spec["correlation_table"], entries, number), None
    if "correlations" in spec:
        return None, correlations(entries, spec["correlations"], number)
    return None, {(a, b): Fraction(1) for i, (a, _, group, _) in enumerate(entries)
                  for b, _, other, _ in entries[:i] if group and group == other}


def joint_sigma(spec, revised, cross):
    """Check every boundary of the piecewise-linear joint matrix, including unsampled knots."""
    models = [within_model(s) for s in (spec, revised)]
    names = [{c["id"] for c in s["components"]} for s in (spec, revised)]
    cross_table = None
    if isinstance(cross, dict):
        cross_table = CorrelationTable(cross, names, number, cross_pairs)
    else:
        constant = cross_pairs(names, cross, number)

    def joint(hz):
        across, evidence = cross_table.at(hz) if cross_table else (constant, None)
        if across is None:
            return None, evidence
        pairs = {}
        for side, (table, fixed) in zip(("before:", "after:"), models):
            within = table.at(hz)[0] if table else fixed
            if within is None:
                return None, evidence
            pairs.update({(side+a, side+b): rho for (a, b), rho in within.items()})
        pairs.update({("before:"+a, "after:"+b): rho for (a, b), rho in across.items()})
        if evidence is not None:
            evidence["pairs"] = [[a, b, float(rho)] for (a, b), rho in across.items()]
        return pairs, evidence

    knots = {hz for table, _ in models if table for hz in table.hz}
    if cross_table:
        knots.update(cross_table.hz)
    for hz in sorted(knots) or [None]:
        pairs, _ = joint(hz)
        if pairs is not None:
            try:
                validate_psd(pairs)
            except ValueError as exc:
                if hz is None:
                    raise
                raise ValueError(f"At {hz} Hz: {exc}") from exc

    def sigma(before, after):
        pairs, evidence = joint(before["hz"])
        if pairs is None:
            return None, evidence
        terms = {"before:"+k: v for k, v in before["signed_standard_db"].items()}
        terms.update({"after:"+k: -v for k, v in after["signed_standard_db"].items()})
        return combine(terms, pairs)[0], evidence

    return sigma, cross_table


def indexed(path, cfg, reserve):
    report, points = analyze(path, cfg, reserve)
    budget = report["uncertainty"]
    rows = {r["hz"]: r for r in budget["rows"]}
    missing = {r["hz"]: r for r in budget["missing"]}
    readings = {p["hz"]: p for p in points}
    errors = {r["hz"]: r for r in report["unrated"]}
    for hz, p in readings.items():
        if hz not in rows:
            errors[hz] = dict(missing_budget=missing[hz])
    summary = dict(file=path.name, source_path=str(path), nominal_above=report["above_limit"],
                   nominal_below_reserve=report["below_reserve"], reserve_over=budget["over"],
                   reserve_pending=budget["pending"]+len(report["unrated"]))
    return readings, rows, errors, summary


def reserve_check(after, budget, frequencies, required):
    """Keep absolute evidence even if the baseline or cross calibration is missing."""
    points = []
    for hz, row in budget.items():
        low, high = row["remaining_range_db"]
        points.append(dict(hz=hz, after_level=after[hz]["level"], limit=after[hz]["limit"],
                           after_margin_db=after[hz]["margin_db"], after_reserve=row["status"],
                           after_remaining_lower_db=low, after_remaining_upper_db=high))
    failed = [p["hz"] for p in points if p["after_reserve"] == "over"]
    uncertain = [p["hz"] for p in points if p["after_reserve"] == "uncertain"]
    unavailable = sorted(frequencies-budget.keys())
    return dict(required=required, evaluated=len(points), failed_hz=failed, uncertain_hz=uncertain,
                unavailable_hz=unavailable, rows=points,
                worst=min(points, key=lambda p: p["after_remaining_lower_db"], default=None),
                status="over" if failed else "uncertain" if uncertain or unavailable else "within")


def compare(a):
    if a.before.samefile(a.after):
        raise ValueError("Need separate before and after acquisitions")
    cfg = json.loads(a.profile.read_text(encoding="utf-8-sig"))
    other = json.loads(a.after_profile.read_text(encoding="utf-8-sig")) if a.after_profile else cfg
    for profile in (cfg, other):
        if "uncertainty" not in profile or "attenuation_check" in profile:
            raise ValueError("Use uncertainty profiles without an attenuation repeat")
    for field in ("setup", "unit", "limits"):
        if cfg[field] != other[field]:
            raise ValueError(f"Profiles disagree on {field}")
    if receiver_check(cfg)[1] != receiver_check(other)[1]:
        raise ValueError("Use matching receiver requirements")
    spec, updated = cfg["uncertainty"], other["uncertainty"]
    if number(spec["k"]) != number(updated["k"]):
        raise ValueError("Use the same coverage factor for both acquisitions")
    shared = set(a.shared or [])
    if len(shared) != len(a.shared or []) or a.reserve_db < 0:
        raise ValueError("Expected unique component IDs and nonnegative reserve")
    before, u0, missing0, base = indexed(a.before, cfg, a.reserve_db)
    after, u1, missing1, revised = indexed(a.after, other, a.reserve_db)
    cross = cross_table = None
    if a.cross_correlations:
        cross = json.loads(a.cross_correlations.read_text(encoding="utf-8-sig"))
        difference, cross_table = joint_sigma(spec, updated, cross)
    elif a.independent:
        def difference(x, y):
            return math.hypot(x["combined_db"], y["combined_db"]), None
    else:
        if spec != updated:
            raise ValueError("Use explicit cross correlations for different uncertainty budgets")
        sigma = independent_sigma(spec, shared)

        def difference(x, y):
            return math.hypot(sigma(x), sigma(y)), None
    rows, issues = [], []
    frequencies = before.keys() | after.keys() | missing0.keys() | missing1.keys()
    background = check_background(a, cfg, other, before, after, frequencies)
    reserve = reserve_check(after, u1, frequencies, a.require_after_reserve)
    for f in sorted(frequencies):
        if f not in u0 or f not in u1:
            issues.append(dict(hz=f, before=missing0.get(f, "absent" if f not in before else None),
                               after=missing1.get(f, "absent" if f not in after else None)))
            continue
        x, y = before[f], after[f]
        if x.get("observed") != y.get("observed"):
            issues.append(dict(hz=f, reason="settings", before=x["observed"], after=y["observed"]))
            continue
        delta = number(math.fsum((x["raw"], -y["raw"], x["correction_db"], -y["correction_db"])))
        standard, evidence = difference(u0[f], u1[f])
        if standard is None:
            issues.append(dict(hz=f, reason="cross_table", before=None, after=None,
                               cross_table=evidence))
            continue
        expanded = number(number(spec["k"])*standard)
        low, high = number(delta-expanded), number(delta+expanded)
        status = "within" if low >= a.min_reduction_db else "over" if high < a.min_reduction_db else "uncertain"
        rows.append(dict(hz=f, before_raw=x["raw"], after_raw=y["raw"],
                         before_correction_db=x["correction_db"], after_correction_db=y["correction_db"],
                         before_level=x["level"], after_level=y["level"],
                         limit=x["limit"], before_margin_db=x["margin_db"], after_margin_db=y["margin_db"],
                         before_reserve=u0[f]["status"], after_reserve=u1[f]["status"],
                         reduction_db=delta, expanded_db=expanded, lower_db=low, upper_db=high,
                         status=status, dwell_ms=x.get("observed", {}).get("dwell_ms")))
        if evidence is not None:
            rows[-1]["cross_table"] = evidence
    if cross_table:
        for issue in issues:
            if "cross_table" not in issue:
                matrix, evidence = cross_table.at(issue["hz"])
                if matrix is None:
                    issue["cross_table"] = evidence
    failed = [r["hz"] for r in rows if r["status"] == "over"]
    uncertain = [r["hz"] for r in rows if r["status"] == "uncertain"]
    bands = [band_result(rule, rows, issues, u0, u1) for rule in a.peak_band]
    margins = [margin_result(rule, rows, issues, u0, u1, a.reserve_db) for rule in a.margin_band]
    violations = len(failed) + sum(b["status"] == "over" for b in bands+margins)
    pending = bool(issues or uncertain or any(b["status"] in ("incomplete", "uncertain") for b in bands+margins))
    if background:
        affected = set(background["affected_hz"])
        pending |= bool(affected)
        for row in rows:
            row["background_review"] = row["hz"] in affected
        for band in bands+margins:
            band["background_review_hz"] = [f for f in background["affected_hz"]
                                            if band["lo_hz"] <= f <= band["hi_hz"]]
    if reserve["required"]:
        violations += len(reserve["failed_hz"])
        pending |= bool(reserve["uncertain_hz"] or reserve["unavailable_hz"])
    return dict(background=background, after_reserve_check=reserve, before=base, after=revised, profile=cfg, after_profile=other if a.after_profile else None,
                cross_correlations=cross, shared=sorted(shared), unit=cfg["unit"],
                reserve_db=a.reserve_db, min_reduction_db=a.min_reduction_db, compared=len(rows),
                rows=rows, issues=issues, failed_hz=failed, uncertain_hz=uncertain,
                frequency_hz=[r["hz"] for r in rows], receiver_dwell_ms=[r["dwell_ms"] for r in rows],
                worst=min(rows, key=lambda r: r["lower_db"], default=None),
                peak_bands=bands, margin_bands=margins, violations=violations, incomplete=pending,
                sampled_status="over" if violations else "unconfirmed" if pending else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "profile"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--after-profile", type=Path, help="Separate calibration and budget for the revised sweep")
    parser.add_argument("--min-reduction-db", type=number, required=True)
    parser.add_argument("--peak-band", type=number, nargs=4, action="append", default=[],
                        metavar=("START_HZ", "STOP_HZ", "MAX_GAP_HZ", "MIN_DB"),
                        help="Also require reduction of the sampled band maximum, repeatable")
    parser.add_argument("--margin-band", type=number, nargs=4, action="append", default=[],
                        metavar=("START_HZ", "STOP_HZ", "MAX_GAP_HZ", "MIN_GAIN_DB"),
                        help="Also require improvement of the minimum sampled limit margin, repeatable")
    parser.add_argument("--reserve-db", type=number, default=0)
    parser.add_argument("--require-after-reserve", action="store_true",
                        help="Also require the revised sweep to meet the absolute reserve including uncertainty")
    parser.add_argument("--ambient-pair", nargs=2, type=Path, metavar=("BEFORE_OFF", "AFTER_OFF"))
    parser.add_argument("--min-on-off-db", type=number, help="Minimum powered minus background reading in dB")
    parser.add_argument("--contrast-budgets", nargs=2, type=Path, metavar=("BEFORE_JSON", "AFTER_JSON"),
                        help="Separate on/off uncertainty budgets for the two revisions")
    parser.add_argument("--max-off-drift-db", type=number, help="Maximum absolute change in corrected off levels")
    parser.add_argument("--off-budget", type=Path, help="Frequency-dependent uncertainty of the two corrected off levels")
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--shared", action="append", help="Component ID identical across both sweeps, repeatable")
    model.add_argument("--cross-correlations", type=Path, help="JSON rows [before_id, after_id, rho] or frequency table")
    model.add_argument("--independent", action="store_true", help="All errors independent between acquisitions")
    parser.add_argument("--svg", type=Path, help="Plot up to 25 lowest reduction bounds")
    parser.add_argument("--csv", type=Path, help="Export all frequencies and unresolved issues")
    args = parser.parse_args()
    try:
        data = compare(args)
        if args.svg or args.csv:
            from emi_change_export import export
            export(args, data)
        print(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(data["sampled_status"], 0))
