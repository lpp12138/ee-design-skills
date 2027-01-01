# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen shared backdrill depths for selected through vias. No machine output."""
import argparse
import csv
import json
import math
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


def analyze(board, stack, plan, baseline=None):
    if set(plan) != {"layer_tolerance_mm", "drill_tolerance_mm", "min_residual_mm",
                     "max_residual_mm", "step_mm", "groups"}:
        raise ValueError("Unexpected or missing plan fields")
    if baseline is None:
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
        if set(group) - {"max_pair_delta_mm"} != {"side", "targets"}:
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
        selected = dict(side=side, targets=rows)
        if "max_pair_delta_mm" in group:
            limit = nm(group["max_pair_delta_mm"])
            if limit < 0 or len(rows) != 2 or rows[0]["net"] == rows[1]["net"]:
                raise ValueError("Pair limit requires two distinct nets and a nonnegative length")
            selected["max_pair_delta_mm"] = limit/SCALE
        output.append(selected)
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
    if "notch" in result:
        maximum = min(maximum, nm(result["notch"]["residual_limit_mm"]))
    error = layer + drill
    windows = []
    for group in result["groups"]:
        bounds = []
        for row in group["targets"]:
            length = nm(row["original_mm"])
            bounds.append(dict(low=length+error-maximum, high=length-error-minimum))
        candidate = window(bounds, step, drill)
        if "max_pair_delta_mm" in group:
            a, b = group["targets"]
            # Common nominal depth cancels. Allow independent extremes at both sites.
            delta = abs(nm(a["original_mm"]) - nm(b["original_mm"])) + 2*error
            slack = nm(group["max_pair_delta_mm"]) - delta
            candidate.update(worst_pair_delta_mm=delta/SCALE, pair_margin_mm=slack/SCALE)
            if slack < 0 and candidate["status"] == "feasible":
                candidate.update(status="infeasible", reason="pair_delta", candidate_mm=None)
                candidate.pop("margin_mm")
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


def audit_run(result, record, samples):
    """Match complete groups by via identity and use recorded setpoints for predictions."""
    def identity(group):
        targets = group["targets"]
        if not isinstance(targets, list) or not targets:
            raise ValueError("Expected a nonempty list of run targets")
        return group["side"], tuple(sorted((location(t), t["must_not_cut"]) for t in targets))

    boards = record["samples"]
    if (not isinstance(boards, list) or not boards or
            any(not isinstance(s, str) or not s or s != s.strip() for s in boards) or
            len(set(boards)) != len(boards) or (samples and set(samples) != set(boards))):
        raise ValueError("Expected unique run sample IDs matching the declared section samples")
    result["recorded_samples"] = boards
    if (set(record) != {"tool", "groups", "samples"} or not isinstance(record["groups"], list)
            or len(record["groups"]) != len(result["groups"])):
        raise ValueError("Provide tool, samples and all recorded depth groups exactly once")
    recorded = {}
    for group in record["groups"]:
        if (set(group) != {"depth_mm", "side", "targets"} or
                any(set(t) != {"net", "at_mm", "must_not_cut"} for t in group["targets"])):
            raise ValueError("Invalid recorded group or target fields")
        depth = nm(group["depth_mm"])
        if depth <= 0:
            raise ValueError("Recorded effective depth must be positive")
        recorded[identity(group)] = depth

    tool = next(t for t in result["tools"] if t["id"] == record["tool"])
    error = nm(result["combined_tolerance_mm"])
    failed = 0
    for group in result["groups"]:
        depth = recorded.pop(identity(group), None)
        if depth is None:
            raise ValueError("Missing, duplicate or changed recorded group")
        lo, hi = nm(group["lower_mm"]), nm(group["upper_mm"])
        reasons = []
        if group.get("pair_margin_mm", 0) < 0:
            reasons.append("pair_delta")
        if depth < lo:
            reasons.append("too_shallow")
        if depth > hi:
            reasons.append("too_deep")
        if depth % nm(tool["step_mm"]):
            reasons.append("off_grid")
        failed += bool(reasons)
        group["recorded"] = dict(depth_mm=depth/SCALE, failures=reasons,
                                 margin_mm=min(depth-lo, hi-depth)/SCALE)
        for row in group["targets"]:
            residual = nm(row["original_mm"]) - depth
            row["residual_range_mm"] = [(residual-error)/SCALE, (residual+error)/SCALE]
    result.update(recorded_group_failures=failed, recommended_tool=None,
                  scope="recorded_depth_and_radial_screen")
    if failed:
        result["sampled_status"] = "over"


def constrain_notch(result, baseline, plan, allowance):
    extra = nm(Decimal(allowance))
    if extra < 0:
        raise ValueError("Post-drill extra length must be nonnegative")
    # Round the electrical ceiling down to the same nm grid used by depth planning.
    ceiling = math.floor(baseline["max_corner_length_mm"] * SCALE) - extra
    result["notch"] = dict(min_notch_ghz=baseline["min_notch_ghz"],
                           before_ghz=baseline["lowest_corner_ghz"], extra_mm=extra/SCALE,
                           residual_limit_mm=min(ceiling, nm(plan["max_residual_mm"]))/SCALE)
    depths(result, plan, write=True)


def project_notch(result, baseline, stack):
    report = result["notch"]
    result["process_status"] = result["sampled_status"]
    result["scope"] = result["scope"].removesuffix("_only") + "_with_configured_net_notch"
    unknown = [dict(net=v["net"], at_mm=v["at_mm"], reason=v["reason"])
               for v in baseline["vias"] if v["status"] == "unconfirmed"]
    report.update(missing_vias=baseline["missing_vias"], unresolved=unknown)
    result["incomplete"] = baseline["incomplete"] or result.get("incomplete", False)
    if result["process_status"] != "within":
        report.update(status="not_evaluated", after_ghz=None)
        return
    selected = {(location(r), g["side"]): r["residual_range_mm"][1]
                for g in result["groups"] for r in g["targets"]}
    er = stack.get("max_effective_er", stack["effective_er"])
    ends = []
    for via in baseline["vias"]:
        for stub in via["stubs"]:
            key = location(via), stub["side"]
            if key in selected:
                length = (nm(selected[key]) + nm(report["extra_mm"]))/SCALE
                frequency = stubs.C/(4*length*math.sqrt(er))
            else:
                length = stub["length_mm"] + stack.get("extra_length_mm", 0)
                frequency = stub["lower_ghz"]
            ends.append(dict(net=via["net"], at_mm=via["at_mm"], side=stub["side"],
                             modified=key in selected, corner_length_mm=length,
                             before_ghz=stub["lower_ghz"], after_ghz=frequency,
                             margin_ghz=frequency-report["min_notch_ghz"]))
    ends.sort(key=lambda e: e["after_ghz"])
    failures = sum(e["margin_ghz"] < 0 for e in ends)
    status = "over" if failures else "unconfirmed" if result["incomplete"] else "within"
    report.update(status=status, after_ghz=ends[0]["after_ghz"], violating_ends=failures, ends=ends)
    result["sampled_status"] = status
    if status != "within" and "recommended_tool" in result:
        result["recommended_tool"] = None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("board", "stack", "plan"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--radial", type=Path, help="Single tool or tool catalog with XY allowances (JSON)")
    parser.add_argument("--notch-extra-mm", help="Enable notch constraint with additional post-drill length in mm")
    parser.add_argument("--run-record", type=Path, help="Recorded tool ID and effective depths by group")
    parser.add_argument("--sections", type=Path, help="CSV of measured residuals and absolute uncertainties")
    parser.add_argument("--sample", action="append", help="Expected board ID, repeat for every sampled board")
    args = parser.parse_args()
    if args.run_record and not args.radial:
        parser.error("--run-record requires --radial with a tool catalog")
    if bool(args.sections) != bool(args.sample):
        parser.error("Use --sections together with one or more --sample IDs")
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        stack = json.loads(args.stack.read_text(encoding="utf-8-sig"))
        baseline = stubs.analyze(board, stack)
        result = analyze(board, stack, plan, baseline)
        if args.notch_extra_mm is not None:
            constrain_notch(result, baseline, plan, args.notch_extra_mm)
        if args.radial:
            from backdrill_radial import screen
            record = None
            if args.run_record:
                record = json.loads(args.run_record.read_text(encoding="utf-8-sig"), parse_float=Decimal)
                if not isinstance(record, dict) or not isinstance(record.get("tool"), str):
                    raise ValueError("Expected run record with tool ID")
            spec = json.loads(args.radial.read_text(encoding="utf-8-sig"), parse_float=Decimal)
            screen(board, result, spec, nm, plan, depths, record["tool"] if record else None)
            if record:
                audit_run(result, record, args.sample)
        if args.notch_extra_mm is not None:
            project_notch(result, baseline, stack)
        if args.sections:
            from backdrill_sections import review
            review(result, plan, args.sections, args.sample, nm, location)
        print(json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, csv.Error, OSError, KeyError, TypeError, IndexError, ArithmeticError, AssertionError,
            AttributeError, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
