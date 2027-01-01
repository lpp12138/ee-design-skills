# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen shared backdrill depths for selected through vias. No machine output."""
import argparse
import json
from decimal import Decimal
from pathlib import Path

import sexpdata
import stubs

SCALE = 1_000_000


def nm(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError("Expected numeric millimetres")
    value = Decimal(str(value))
    if not value.is_finite() or abs(value) > 1_000_000 or value.as_tuple().exponent < -6:
        raise ValueError("Expected finite mm within ±1000000 with at most six decimal places")
    return int(value * SCALE)


def location(row):
    xy = row["at_mm"]
    if not isinstance(xy, list) or len(xy) != 2 or not isinstance(row["net"], str):
        raise ValueError("Expected net and [x,y] coordinate")
    return row["net"], nm(xy[0]), nm(xy[1])


def window(rows, step, drill):
    # Require positive engagement even at the shallowest drill corner.
    low = max(drill + 1, max(row["low"] for row in rows))
    high = min(row["high"] for row in rows)
    first, last = (low + step - 1) // step, high // step
    result = dict(lower_mm=low/SCALE, upper_mm=high/SCALE,
                  grid_count=max(0, last-first+1), candidate_mm=None)
    if first > last:
        return dict(result, status="infeasible",
                    reason="empty_window" if low > high else "off_grid")
    # Nearest grid point to the interval midpoint, prefer shallower at ties.
    depth = ((low + high + step - 1) // (2 * step)) * step
    return dict(result, status="feasible", candidate_mm=depth/SCALE,
                margin_mm=min(depth-low, high-depth)/SCALE)


def analyze(board, stack, plan):
    if set(plan) != {"layer_tolerance_mm", "drill_tolerance_mm", "min_residual_mm",
                     "max_residual_mm", "step_mm", "groups"}:
        raise ValueError("Unexpected or missing plan fields")
    baseline = stubs.analyze(board, stack)
    vias = {}
    for via in baseline["vias"]:
        vias.setdefault(location(via), []).append(via)
    z = {k: nm(v) for k, v in stack["depth_mm"].items()}
    groups = plan["groups"]
    if not isinstance(groups, list) or not groups:
        raise ValueError("Provide at least one depth group")
    seen, output = set(), []
    for group in groups:
        if set(group) != {"side", "targets"}:
            raise ValueError("Expected side and targets")
        side, targets = group["side"], group["targets"]
        if side not in ("top", "bottom") or not isinstance(targets, list) or not targets:
            raise ValueError("Expected top or bottom and nonempty targets")
        rows = []
        for target in targets:
            if set(target) != {"net", "at_mm", "must_not_cut"}:
                raise ValueError("Expected net, at_mm and must_not_cut")
            key = location(target)
            if (side, key) in seen:
                raise ValueError(f"Repeated via end {key} {side}")
            seen.add((side, key))
            matches = vias.get(key, [])
            if len(matches) != 1 or matches[0]["span"] != ["F.Cu", "B.Cu"]:
                raise ValueError(f"Expected one selected through via at {key}")
            stub = next((s for s in matches[0]["stubs"] if s["side"] == side), None)
            if not stub or stub["from_layer"] != target["must_not_cut"]:
                raise ValueError(f"Cannot confirm stub and protected layer at {key} {side}")
            length = abs(z[stub["to_layer"]] - z[stub["from_layer"]])
            rows.append(dict(net=key[0], at_mm=matches[0]["at_mm"], must_not_cut=stub["from_layer"],
                             original_mm=length/SCALE))
        output.append(dict(side=side, targets=rows))
    result = dict(groups=output, baseline_status=baseline["sampled_status"],
                  baseline_violations=baseline["violations"], scope="selected_depth_windows_only")
    depths(result, plan, write=True)
    return result


def depths(result, plan, write=False):
    """Evaluate one process against the same selected sites. Only publish the chosen settings."""
    layer, drill, minimum, maximum, step = [nm(plan[key]) for key in (
        "layer_tolerance_mm", "drill_tolerance_mm", "min_residual_mm", "max_residual_mm", "step_mm")]
    if min(layer, drill) < 0 or not 0 < minimum <= maximum or step <= 0:
        raise ValueError("Check tolerances, positive residual limits and positive grid step")
    error = layer + drill
    windows = []
    for group in result["groups"]:
        bounds = []
        for row in group["targets"]:
            length = nm(row["original_mm"])
            bounds.append(dict(low=length+error-maximum, high=length-error-minimum))
        candidate = window(bounds, step, drill)
        windows.append(candidate)
        if write:
            for key in ("reason", "margin_mm"):
                group.pop(key, None)
            group.update(candidate)
            for row, bound in zip(group["targets"], bounds):
                lo, hi = bound["low"], bound["high"]
                row["depth_bounds_mm"] = [lo/SCALE, hi/SCALE]
                row.pop("residual_range_mm", None)
                if candidate["candidate_mm"] is not None:
                    depth = nm(candidate["candidate_mm"])
                    row["residual_range_mm"] = [(hi+minimum-depth)/SCALE, (lo+maximum-depth)/SCALE]
    if write:
        failures = sum(w["status"] == "infeasible" for w in windows)
        result.update(sampled_status="over" if failures else "within", infeasible_groups=failures,
                      combined_tolerance_mm=error/SCALE)
    return windows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("board", "stack", "plan"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--radial", type=Path, help="Single tool or tool catalog with XY allowances (JSON)")
    args = parser.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        result = analyze(board, json.loads(args.stack.read_text(encoding="utf-8-sig")), plan)
        if args.radial:
            from backdrill_radial import screen
            screen(board, result, json.loads(args.radial.read_text(encoding="utf-8-sig"), parse_float=Decimal), nm, plan, depths)
        print(json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, IndexError, ArithmeticError, AssertionError,
            AttributeError, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
