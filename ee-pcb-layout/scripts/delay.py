"""Estimate delay spread from per-segment routing data. Units: mm and ps."""
import argparse
import csv
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def number(value):
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError(f"Expected number, got {value!r}") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"Expected finite nonnegative value, got {value!r}")
    return result


def read_paths(source):
    rows = csv.DictReader(source)
    required = "net layer length_mm ps_per_mm via_ps package_ps".split()
    if not rows.fieldnames or not set(required).issubset(rows.fieldnames):
        raise ValueError("Required columns: " + ", ".join(required))
    paths = {}
    for row in rows:
        net, layer = ((row[k] or "").strip() for k in required[:2])
        if not net or not layer:
            raise ValueError(f"Line {rows.line_num}: missing net or layer")
        try:
            length, rate, via, package = (number(row[k]) for k in required[2:])
        except ValueError as exc:
            raise ValueError(f"Line {rows.line_num}: {exc}") from exc
        if not rate:
            raise ValueError(f"Line {rows.line_num}: zero ps_per_mm")
        path = paths.setdefault(net, dict(package_ps=package, via_ps=0, layers_ps={}))
        if package != path["package_ps"]:
            raise ValueError(f"Line {rows.line_num}: inconsistent package_ps for {net}")
        layers = path["layers_ps"]
        layers[layer] = layers.get(layer, 0) + length * rate
        path["via_ps"] += via
    if len(paths) < 2:
        raise ValueError("Expected at least two distinct paths")
    return paths


def budget(paths, limit, reserve, reference=None, pcb_only=False):
    if reference is not None and reference not in paths:
        raise ValueError(f"Missing reference {reference}")
    for path in paths.values():
        path["pcb_ps"] = sum(path["layers_ps"].values()) + path["via_ps"]
        path["total_ps"] = path["pcb_ps"] + (0 if pcb_only else path["package_ps"])
    anchor = reference or min(paths, key=lambda n: paths[n]["total_ps"])
    for path in paths.values():
        path["delta_ps"] = path["total_ps"] - paths[anchor]["total_ps"]
        path["margin_ps"] = limit - reserve - abs(path["delta_ps"])
    worst = min((n for n in paths if n != anchor), key=lambda n: paths[n]["margin_ps"])
    margin = paths[worst]["margin_ps"]
    return dict(scope="pcb" if pcb_only else "end_to_end", paths=paths,
                mode="reference" if reference else "spread", anchor=anchor,
                worst=worst, skew_ps=abs(paths[worst]["delta_ps"]), limit_ps=limit,
                reserve_ps=reserve, margin_ps=margin, status="over" if margin < 0 else "within")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--limit-ps", required=True, type=number, help="Allowed absolute skew")
    parser.add_argument("--reserve-ps", default=0, type=number, help="Group uncertainty allowance")
    parser.add_argument("--reference", help="Compare against this net instead of group spread")
    parser.add_argument("--pcb-only", action="store_true", help="Exclude package delay")
    args = parser.parse_args()
    try:
        with args.file.open(encoding="utf-8-sig", newline="") as source:
            report = budget(read_paths(source), args.limit_ps, args.reserve_ps,
                            args.reference, args.pcb_only)
        print(json.dumps(report, default=float, allow_nan=False, indent=2, ensure_ascii=False))
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    return int(report["status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
