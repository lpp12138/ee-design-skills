"""Compare two EMI sweeps at identical frequencies under an explicit shared error model."""
import argparse
import csv
import json
import math
from pathlib import Path

from prescan import analyze, number
from prescan_uncertainty import CorrelationTable, combine, correlations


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


def joint_sigma(spec, cross):
    """Order joint errors as [before, after] and propagate with opposite signs."""
    if not isinstance(cross, list) or not cross:
        raise ValueError("Expected a nonempty list of cross-acquisition correlations")
    components = spec["components"]
    entries = [(side+c["id"], None, None, None)
               for side in ("before:", "after:") for c in components]
    across = []
    for pair in cross:
        if not isinstance(pair, list) or len(pair) != 3:
            raise ValueError("Expected [before_id, after_id, rho]")
        a, b, rho = pair
        across.append(["before:"+a, "after:"+b, rho])

    def joint(within):
        return across + [[side+a, side+b, rho] for side in ("before:", "after:")
                         for a, b, rho in within]

    if "correlation_table" in spec:
        grid = spec["correlation_table"]
        knots = [dict(hz=k["hz"], pairs=joint(k["pairs"])) for k in grid["knots"]]
        table = CorrelationTable(dict(grid, knots=knots), entries, number)
    else:
        within = list(spec.get("correlations", []))
        for i, a in enumerate(components):
            if a.get("group"):
                within.extend([a["id"], b["id"], 1] for b in components[:i]
                              if a["group"] == b.get("group"))
        fixed = correlations(entries, joint(within), number)
        table = None

    def sigma(before, after):
        pairs = table.at(before["hz"])[0] if table else fixed
        terms = {"before:"+k: v for k, v in before["signed_standard_db"].items()}
        terms.update({"after:"+k: -v for k, v in after["signed_standard_db"].items()})
        return combine(terms, pairs)[0]

    return sigma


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


def compare(a):
    if a.before.samefile(a.after):
        raise ValueError("Need separate before and after acquisitions")
    cfg = json.loads(a.profile.read_text(encoding="utf-8-sig"))
    if "uncertainty" not in cfg or "attenuation_check" in cfg:
        raise ValueError("Use a common uncertainty profile without an attenuation repeat")
    shared = set(a.shared or [])
    if len(shared) != len(a.shared or []) or a.reserve_db < 0:
        raise ValueError("Expected unique component IDs and nonnegative reserve")
    before, u0, missing0, base = indexed(a.before, cfg, a.reserve_db)
    after, u1, missing1, revised = indexed(a.after, cfg, a.reserve_db)
    spec = cfg["uncertainty"]
    cross = None
    if a.cross_correlations:
        cross = json.loads(a.cross_correlations.read_text(encoding="utf-8-sig"))
        difference = joint_sigma(spec, cross)
    else:
        sigma = independent_sigma(spec, shared)

        def difference(x, y):
            return math.hypot(sigma(x), sigma(y))
    rows, issues = [], []
    for f in sorted(before.keys() | after.keys() | missing0.keys() | missing1.keys()):
        if f not in u0 or f not in u1:
            issues.append(dict(hz=f, before=missing0.get(f, "absent" if f not in before else None),
                               after=missing1.get(f, "absent" if f not in after else None)))
            continue
        x, y = before[f], after[f]
        if x.get("observed") != y.get("observed"):
            issues.append(dict(hz=f, reason="settings", before=x["observed"], after=y["observed"]))
            continue
        delta = number(x["raw"]-y["raw"])
        expanded = number(number(spec["k"])*difference(u0[f], u1[f]))
        low, high = number(delta-expanded), number(delta+expanded)
        status = "within" if low >= a.min_reduction_db else "over" if high < a.min_reduction_db else "uncertain"
        rows.append(dict(hz=f, before_level=x["level"], after_level=y["level"],
                         before_reserve=u0[f]["status"], after_reserve=u1[f]["status"],
                         reduction_db=delta, expanded_db=expanded, lower_db=low, upper_db=high,
                         status=status, dwell_ms=x.get("observed", {}).get("dwell_ms")))
    failed = [r["hz"] for r in rows if r["status"] == "over"]
    uncertain = [r["hz"] for r in rows if r["status"] == "uncertain"]
    pending = bool(issues or uncertain)
    return dict(before=base, after=revised, profile=cfg, cross_correlations=cross, shared=sorted(shared), unit=cfg["unit"],
                reserve_db=a.reserve_db, min_reduction_db=a.min_reduction_db, compared=len(rows),
                rows=rows, issues=issues, failed_hz=failed, uncertain_hz=uncertain,
                frequency_hz=[r["hz"] for r in rows], receiver_dwell_ms=[r["dwell_ms"] for r in rows],
                worst=min(rows, key=lambda r: r["lower_db"], default=None),
                violations=len(failed), incomplete=pending,
                sampled_status="over" if failed else "unconfirmed" if pending else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "profile"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--min-reduction-db", type=number, required=True)
    parser.add_argument("--reserve-db", type=number, default=0)
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--shared", action="append", help="Component ID identical across both sweeps, repeatable")
    model.add_argument("--cross-correlations", type=Path, help="JSON rows [before_id, after_id, rho]")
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
