"""Plan frequency or PCB coupon measurements from project reports without rerunning any tool."""
import argparse
from bisect import bisect_left, bisect_right
from fractions import Fraction
import csv
import json
import math
from pathlib import Path
import tempfile

from retest_iq import write_iq
from sweep import hz_decimal, missing_targets, valid


def separate(row):
    grid = row["coverage"]
    tool, data = row["spec"]["tool"], row["data"]
    if tool == "prescan" and ("ambient" in data or "attenuation" in data):
        stages = {"input": data}
        stages.update({k:data[k] for k in ("ambient","attenuation") if k in data})
        stages.update(data.get("attenuation",{}).get("floors",{}))
    elif tool == "emi_change":
        stages = {k: data[k] for k in ("before", "after")}
        stages.update((data.get("background") or {}).get("stages", {}))
    elif tool == "cascade":
        stages = {str(i): stage for i, stage in enumerate(data["stages"], 1)}
    elif tool in ("deembed", "transducer", "feed", "osl") or (tool=="match_loss" and "inputs" in data):
        stages = data["inputs"]
    else:
        args = row["spec"].get("args", [])
        fallback = args[0] if args and "input_from" not in row["spec"] else ""
        file = data.get("file", fallback)
        source = data.get("source_path")
        if source is None and file and "input_from" not in row["spec"]:
            matches = [arg for arg in args if Path(arg).name == file]
            if len(matches) == 1:
                source = matches[0]
        stages = {"input": {"file": file, "source_path": source or file}}
    return {name: (stage.get("file", ""), stage.get("source_path", ""),
                   set(grid["interpolated_hz"].get(name, [])))
            for name, stage in stages.items()}


def direct(row):
    grid = row["coverage"]
    absent = {f for values in grid["interpolated_hz"].values() for f in values}
    return set(grid["hz"])-absent


def fill_gap(start, stop, limit):
    """Emit distinct replayable numeric samples or identify a resolution limit."""
    left, right, step = map(hz_decimal, (start, stop, limit))
    if right-left > step and right-hz_decimal(math.nextafter(float(stop), -math.inf)) > step:
        yield None, "frequency_resolution"
        return
    while right-left > step:
        count = math.ceil((right-left)/step)
        point = float(left+(right-left)/count)
        # Round toward the previous sample if the nearest float exceeds the gap.
        if hz_decimal(point)-left > step:
            point = math.nextafter(point, -math.inf)
        candidate = hz_decimal(point)
        if candidate <= left:
            point = math.nextafter(float(left), math.inf)
            candidate = hz_decimal(point)
        if not left < candidate < right or candidate-left > step:
            yield None, "frequency_resolution"
            return
        yield point, "gap"
        left = candidate


def exact(value):
    return Fraction(str(value))


def grid_targets(anchors, targets, tolerance, step, lower, upper, origin=0):
    """Match ordered windows to the earliest unused anchor or instrument tick."""
    origin = exact(origin)
    upper = exact(upper) if upper!=math.inf else upper
    known = sorted(map(exact,anchors))
    tol = exact(tolerance)
    last = None
    extra = set()
    for target in sorted(set(targets)):
        lo,hi = exact(target)-tol,exact(target)+tol
        i = bisect_left(known,lo)
        tick = math.ceil((max(lo,exact(lower),origin)-origin)/step)
        if last is not None:
            i = max(i,bisect_right(known,last))
            tick = max(tick,(last-origin)//step+1)
        candidate = origin+tick*step
        if i<len(known) and known[i]<=hi and (known[i]<=candidate or candidate>upper):
            last = known[i]
        elif candidate<=hi and candidate<=upper:
            value = float(candidate)
            if not math.isfinite(value) or exact(value)!=candidate:
                return None
            extra.add(value)
            last = candidate
        else:
            return None
    # Prefer already measured frequencies where replacement preserves coverage.
    if not known:
        return extra
    for f in sorted(extra,reverse=True):
        if not missing_targets(sorted(anchors | (extra-{f})),targets,tolerance):
            extra.remove(f)
    return extra


def gap_ticks(start,stop,limit,step,origin,ceiling):
    """Return the first and last needed ticks, stride and count, or None if infeasible."""
    left,right,bound = map(exact,(start,stop,limit))
    if right-left<=bound:
        return (0,0,0,0)
    origin = exact(origin)
    first = origin+((left+bound-origin)//step)*step
    last = origin+((right-origin)//step)*step
    if ceiling!=math.inf:
        last = min(last,origin+((exact(ceiling)-origin)//step)*step)
    first = min(first,last)
    stride = (bound//step)*step
    if first<origin or first<=left or right-last>bound or (not stride and right-first>bound):
        return None
    count = 1 + (math.ceil((right-first-bound)/stride) if right-first>bound else 0)
    return first,last,stride,count


def grid_gap(start,stop,limit,step,origin=0,ceiling=math.inf):
    """Advance by the furthest reachable tick without exceeding the gap."""
    ticks = gap_ticks(start,stop,limit,step,origin,ceiling)
    if ticks is None:
        yield None,"instrument_resolution"
        return
    first,last,stride,count = ticks
    for index in range(count):
        point = min(last,first+index*stride)
        if exact(float(point))!=point:
            yield None,"instrument_resolution"
            return
        yield float(point),"gap"


def additions(rows, step=None, origin=0, ceiling=math.inf):
    # A comparison requires the same points in every input of both revisions.
    all_hz = set().union(*(row["coverage"]["hz"] for row in rows))
    anchors = all_hz.copy() if len(rows) > 1 else direct(rows[0])
    unrated = [point for row in rows if row["spec"].get("tool") == "prescan"
               for point in row["data"]["unrated"]]
    rejected = {point["hz"] for point in unrated if point.get("receiver_issues")}
    # A recorded point awaiting a calibration table needs no new acquisition.
    anchors.update(point["hz"] for point in unrated)
    paired_hz = {p["hz"] for row in rows if row["spec"].get("tool") == "emi_change"
                 for p in row["data"]["issues"]}
    paired_hz.update(f for row in rows if row["spec"].get("tool") == "emi_change"
                     for f in (row["data"].get("background") or {}).get("affected_hz", []))
    anchors.update(paired_hz)
    ambient = {p["hz"] for row in rows if row["spec"].get("tool") == "prescan"
               for p in row["data"].get("ambient", {}).get("issues", [])}
    repeated = {p["hz"] for row in rows if row["spec"].get("tool") == "prescan"
                for p in row["data"].get("attenuation", {}).get("issues", [])}
    # Recompute the shared plan from measured points and constraints. A point
    # already present on the other revision can split a wide gap for both.
    edges, prior_failures, limits = set(), set(), []
    lower, upper = 0, math.inf
    stability = rows[0]["spec"].get("tool") == "stability"
    if stability:
        for row in rows:
            data = row["data"]
            prior_failures.update(data.get("failed_hz",[]))
            prior_failures.update(data.get("bounded",{}).get("failed_hz",[]))
            audit = data.get("coverage",{})
            args = row["spec"].get("args",[])
            options = {arg.split("=",1)[0] for arg in args}
            if "--max-gap-hz" in options and audit.get("limit_hz") is None:
                yield None,"missing_stability_coverage"
                return
            if not audit:
                if {"--lo","--hi"} & options and len(rows)>1:
                    yield None,"missing_stability_coverage"
                    return
                continue
            lo,hi = audit["lo_hz"],audit["hi_hz"]
            if not valid(lo) or not valid(hi) or lo>hi:
                raise ValueError("Invalid stability band")
            if "--lo" in options:
                lower = max(lower,lo)
            if "--hi" in options:
                upper = min(upper,hi)
            limit = audit.get("limit_hz")
            if limit is not None:
                if not valid(limit) or not limit:
                    raise ValueError("Invalid stability frequency interval")
                edges.update((lo,hi))
                limits.append(limit)
        anchors.update(edges)
    bands = [b for row in rows if row["spec"].get("tool") == "emi_change"
             for field in ("peak_bands", "margin_bands") for b in row["data"].get(field, [])]
    for band in bands:
        lo, hi, spacing = (band[k] for k in ("lo_hz", "hi_hz", "max_gap_hz"))
        if not all(map(valid, (lo, hi, spacing))) or not 0 < lo < hi or not spacing:
            raise ValueError("Invalid EMI peak band")
        edges.update((lo, hi))
    anchors.update(edges)
    required = set()
    for row in rows:
        rule = row["spec"].get("sweep", {})
        targets = rule.get("required_hz", [])
        tol = rule.get("tolerance_hz", 0)
        if step is None:
            required.update(missing_targets(sorted(anchors), targets, tol))
        elif missing_targets(sorted(anchors|required),targets,tol):
            points = grid_targets(anchors|required,targets,tol,step,lower,min(upper,ceiling),origin)
            if points is None:
                yield None,"instrument_target"
                return
            required.update(points)
        if "max_gap_hz" in rule:
            limits.append(rule["max_gap_hz"])
    anchors.update(required)
    limit = min(limits, default=None)
    if stability and any(not lower<=f<=upper for f in anchors):
        yield None,"incompatible_stability_band"
        return
    def interval_limit(a, b):
        return min((rule["max_gap_hz"] for rule in bands
                    if rule["lo_hz"] <= a and b <= rule["hi_hz"]), default=math.inf)

    ordered = sorted(anchors)
    if (stability or step is not None or bands) and (limit or bands):
        extra = 0
        for a, b in zip(ordered, ordered[1:]):
            spacing = min(limit or math.inf, interval_limit(a, b))
            if spacing == math.inf:
                continue
            if step is None:
                extra += math.ceil((hz_decimal(b)-hz_decimal(a))/hz_decimal(spacing))-1
            else:
                ticks = gap_ticks(a,b,spacing,step,origin,ceiling)
                if ticks is None:
                    yield None,"instrument_resolution"
                    return
                extra += ticks[-1]
        if extra > 100000:
            yield None,"use_segmented_sweep"
            return
    previous = None
    for f in ordered:
        if previous is not None and (limit or bands):
            spacing = min(limit or math.inf, interval_limit(previous, f))
            if spacing != math.inf:
                if step is None:
                    yield from fill_gap(previous, f, spacing)
                else:
                    yield from grid_gap(previous,f,spacing,step,origin,ceiling)
        if f in prior_failures and len(rows)>1:
            yield f, "peer_failure"
        elif f in edges:
            yield f, "band_edge"
        elif f in paired_hz:
            yield f, "align"
        elif f in rejected:
            yield f, "receiver_settings"
        elif f in ambient:
            yield f, "ambient"
        elif f in repeated:
            yield f, "attenuation"
        elif f in required:
            yield f, "required"
        elif len(rows) > 1:
            yield f, "align"
        previous = f
    if limit is not None and len(anchors) < 2 and (
            not edges or any("max_gap_hz" in r["spec"].get("sweep",{}) for r in rows)):
        yield None, "need_band_edges"


def load(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {r["spec"]["id"]: r for r in data["results"]}


def shared_grid(first, second):
    """First common tick and repeat interval on an exact integer frequency scale."""
    step_a,start_a,end_a = first
    step_b,start_b,end_b = second
    values = list(map(exact,(step_a,start_a,step_b,start_b)))
    scale = math.lcm(*(x.denominator for x in values))
    a,x,b,y = (int(v*scale) for v in values)
    divisor = math.gcd(a,b)
    if (y-x)%divisor:
        return None
    period = math.lcm(a,b)
    offset = ((y-x)//divisor * pow(a//divisor,-1,b//divisor)) % (b//divisor)
    first_tick = x+a*offset
    first_tick += max(0,(max(x,y)-first_tick+period-1)//period)*period
    start = Fraction(first_tick,scale)
    stop = min(end_a,end_b)
    if start>stop:
        return None
    return Fraction(period,scale),start,stop


def describe_grid(grid):
    if grid is None:
        return None
    step,start,stop = grid
    return dict(start_hz=float(start),step_hz=float(step),
                stop_hz=None if stop==math.inf else float(stop))


def change_plan(data):
    requests, review = {}, []
    for issue in data["issues"]:
        tasks = {}
        manual = issue.get("reason") == "settings" or "cross_table" in issue
        for stage in ("before", "after"):
            detail = issue[stage]
            if detail == "absent":
                tasks[stage] = "align"
            elif detail and not issue.get("reason"):
                invalid = detail.get("receiver_issues", [])
                if invalid:
                    tasks[stage] = "receiver_status" if "status" in invalid else "receiver_settings"
                if not invalid or detail.get("missing"):
                    manual = True
        requests[issue["hz"]] = tasks
        if manual:
            review.append(issue)
    for stage, meta in (data.get("background") or {}).get("stages", {}).items():
        for issue in meta["issues"]:
            tasks = requests.setdefault(issue["hz"], {})
            if issue["reason"] in ("uncertain_contrast", "missing_contrast_budget"):
                review.append(dict(issue, stage=stage))
                continue
            why = "receiver_status" if "status" in issue.get("fields", []) else issue["reason"]
            tasks[stage] = why
            if why == "ambient_contrast":
                tasks[stage.removesuffix("_off")] = why
    drift = (data.get("background") or {}).get("drift") or {}
    for hz in drift.get("uncertain_hz", []):
        requests.setdefault(hz, {})
        review.append(dict(hz=hz, reason="uncertain_drift"))
    for missing in drift.get("missing_budget", []):
        requests.setdefault(missing["hz"], {})
        review.append(dict(hz=missing["hz"], reason="missing_off_budget", evidence=missing))
    for hz in drift.get("changed_hz", []):
        tasks = requests.setdefault(hz, {})
        for stage in ("before", "after", "before_off", "after_off"):
            tasks.setdefault(stage, "ambient_drift")
    return requests, review


def write_plan(paths, stream, step=None, origin=0, ceiling=math.inf, peer=None):
    primary = (step,origin,ceiling)
    instruments = [primary,peer or primary]
    common = shared_grid(primary,peer) if peer else primary
    # An empty interval still permits alignment to points already acquired on one side.
    planning = common if common else (Fraction(1),1,0)
    reports = [load(path) for path in paths]
    keys = dict.fromkeys(key for report in reports for key in report)
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["check_id", "report", "stage", "file", "hz", "reason", "source_path"])
    counts, unresolved, calibration_issues = {}, {}, {}
    uncertainty_issues, change_issues = {}, {}
    for key in keys:
        rows = [report[key] for report in reports if key in report]
        if any(r["spec"]["tool"] == "iq_sweep" for r in rows):
            unresolved[key] = "use_iq_mode"
            continue
        for path, report in zip(paths, reports):
            entry = report.get(key, {})
            if entry.get("spec", {}).get("tool") != "prescan":
                continue
            budget = entry.get("data", {}).get("uncertainty", {})
            if budget.get("pending"):
                unresolved[key] = "review_uncertainty"
                uncertainty_issues.setdefault(key, []).append(dict(
                    report=str(path), missing=budget["missing"], uncertain_hz=budget["uncertain_hz"]))
        if not any("coverage" in r or "sweep" in r["spec"] for r in rows):
            continue
        if (len(rows) != len(reports) or any("coverage" not in r for r in rows)
                or len({r["spec"]["tool"] for r in rows}) > 1):
            unresolved[key] = "missing_or_incompatible_grid"
            continue
        if rows[0]["spec"]["tool"] == "prescan":
            if any(p["missing"] for row in rows for p in row["data"]["unrated"]):
                unresolved[key] = "missing_correction_or_limit"
        if rows[0]["spec"]["tool"] == "osl":
            for i, row in enumerate(rows):
                points = row["data"]["points"]
                rejected = [p for p in points if "gamma" not in p]
                if not rejected:
                    continue
                # Plan grid additions on acquired frequencies. A failed check
                # requires diagnosis, not another copy of every standard file.
                rows[i] = dict(row, coverage=dict(row["coverage"], hz=[p["hz"] for p in points]))
                unresolved[key] = "invalid_calibration"
                for point in rejected:
                    pairs = [r["files"] for r in point.get("repeatability", []) if r["over"]]
                    calibration_issues.setdefault(key, []).append(dict(
                        report=str(paths[i]), hz=point["hz"], reason=point["reason"], pairs=pairs))
        stages = [separate(row) for row in rows]
        seen = [set(row["coverage"]["hz"]) for row in rows]
        if rows[0]["spec"]["tool"] == "prescan":
            for present, row in zip(seen, rows):
                present.update(p["hz"] for p in row["data"]["unrated"] if not p.get("receiver_issues"))
        paired = []
        for path, row in zip(paths, rows):
            changes = {}
            if row["spec"]["tool"] == "emi_change":
                data = row["data"]
                changes, review = change_plan(data)
                uncertain_bands = [b for b in data.get("peak_bands", []) if b["status"] == "uncertain"]
                uncertain_margins = [b for b in data.get("margin_bands", []) if b["status"] == "uncertain"]
                reserve = data.get("after_reserve_check", {})
                reserve_hz = reserve["uncertain_hz"] if reserve.get("required") else []
                if review or data["uncertain_hz"] or uncertain_bands or uncertain_margins or reserve_hz:
                    unresolved[key] = "review_emi_change"
                    change_issues.setdefault(key, []).append(dict(
                        report=str(path), issues=review, uncertain_hz=data["uncertain_hz"],
                        uncertain_bands=uncertain_bands, uncertain_margins=uncertain_margins,
                        after_reserve_uncertain_hz=reserve_hz))
            background = row["data"].get("ambient", {}) if row["spec"]["tool"] == "prescan" else {}
            repeat = row["data"].get("attenuation", {}) if row["spec"]["tool"] == "prescan" else {}
            floors = {stage:(set(meta["valid_hz"]),{p["hz"]:p["reason"] for p in meta["issues"]})
                      for stage,meta in repeat.get("floors",{}).items()}
            insufficient = {p["hz"] for p in repeat.get("issues",[]) if p["reason"]=="attenuation_floor"
                            and any(p.get(stage+"_clearance_db") is not None for stage in p["fields"])}
            flagged = {"input":set(row["data"].get("invalid_status_hz",[]))}
            for stage,meta in (("ambient",background),("attenuation",repeat),*repeat.get("floors",{}).items()):
                flagged[stage] = {p["hz"] for p in meta.get("issues",[]) if "status" in p.get("fields",[])}
            known_off = {stage: set(meta["valid_hz"]) for stage, meta in
                         (row["data"].get("background") or {}).get("stages", {}).items()
                         } if row["spec"]["tool"] == "emi_change" else {}
            paired.append((set(background.get("valid_hz", [])),
                           {p["hz"]: p["reason"] for p in background.get("issues", [])},
                           set(repeat.get("valid_hz", [])),
                           {p["hz"]: p["reason"] for p in repeat.get("issues", [])},floors,insufficient,flagged,changes,known_off))
        counts[key] = 0
        for f, reason in additions(rows,*planning):
            if f is None:
                if not common and reason in ("instrument_resolution","instrument_target"):
                    reason = "no_common_frequency"
                unresolved[key] = reason
                continue
            for path, inputs, present, instrument, metadata in zip(paths, stages, seen, instruments, paired):
                off, issues, valid, shifts, floors, insufficient, flagged, changes, known_off = metadata
                pitch,first,last = instrument
                invalid_floor = any(f in bad for _,bad in floors.values())
                low_floor_margin = shifts.get(f) == "attenuation_floor" and (not invalid_floor or f in insufficient)
                for stage, (file, source, interpolated) in inputs.items():
                    why = reason
                    if f in changes:
                        if stage not in changes[f]:
                            continue
                        why = changes[f][stage]
                    elif f in known_off.get(stage, ()):
                        continue
                    elif stage in floors:
                        known,bad = floors[stage]
                        if f in bad:
                            why = bad[f]
                        elif low_floor_margin:
                            why = "attenuation_floor"
                        elif f in known or f in present:
                            continue
                        else:
                            why = "floor_missing"
                    elif stage == "ambient" and "input" in inputs:
                        if f in off and f not in issues:
                            continue
                        why = issues.get(f, "ambient_missing")
                    elif stage == "attenuation" and "input" in inputs:
                        if (invalid_floor and not low_floor_margin) or (f in valid and f not in shifts):
                            continue
                        why = shifts.get(f, "attenuation_missing")
                    elif shifts.get(f) == "attenuation_shift" or low_floor_margin:
                        why = shifts[f]
                    elif issues.get(f) == "ambient_high":
                        why = "ambient_high"
                    elif f in present and f not in interpolated:
                        continue
                    elif reason == "ambient":
                        why = "align"
                    if f in flagged.get(stage,()):
                        why = "receiver_status"
                    if pitch is not None and (not first<=exact(f)<=last or (exact(f)-first)%pitch):
                        unresolved[key] = "instrument_anchor"
                        continue
                    writer.writerow([key, str(path), stage, file, f, why, source])
                    counts[key] += 1
    summary = dict(requests=sum(counts.values()), by_check=counts, unresolved=unresolved)
    if step is not None:
        summary["instrument"] = describe_grid(primary)
    if peer:
        summary.update(peer_instrument=describe_grid(peer),common_instrument=describe_grid(common))
    if change_issues:
        summary["change_issues"] = change_issues
    if uncertainty_issues:
        summary["uncertainty_issues"] = uncertainty_issues
    if calibration_issues:
        summary["calibration_issues"] = calibration_issues
    return summary


def write_coupons(path, stream):
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["check_id", "coupon_id", "reason", "plan", "source_path", "layer",
                     "start_ns", "stop_ns", "max_step_ns", "rule", "target_ohm",
                     "tolerance_ohm", "uncertainty_ohm", "margin_ohm", "guarded_margin_ohm"])
    counts, unresolved = {}, {}
    for key, row in load(path).items():
        if row["spec"]["tool"] != "coupon":
            continue
        counts[key] = 0
        if row["status"] == "error" or not row.get("data", {}).get("coupons"):
            unresolved[key] = "invalid_coupon_check"
            continue
        plan = Path(row["spec"]["args"][0])
        for name, item in row["data"]["coupons"].items():
            if item["status"] == "within":
                continue
            if item["status"] not in ("over", "partial"):
                raise ValueError(f"Unexpected coupon status for {name}")
            reason = item.get("reason") or "outside_limit"
            writer.writerow([key, name, reason, plan, plan.parent/item["csv"], item["layer"],
                             *item["gate_ns"], item["max_step_ns"], item["rule"],
                             item["target_ohm"], item["tolerance_ohm"], item.get("uncertainty_ohm", 0),
                             item["margin_ohm"], item.get("guarded_margin_ohm", item["margin_ohm"])])
            counts[key] += 1
        if not counts[key] and row["status"] != "within":
            unresolved[key] = "check_project_criteria"
    if not counts:
        raise ValueError("No coupon checks in this report")
    return dict(requests=sum(counts.values()), by_check=counts, unresolved=unresolved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--iq", action="store_true", help="List I/Q tone and calibration requests")
    mode.add_argument("--coupons", action="store_true", help="List out-of-limit or unresolved coupons")
    mode.add_argument("--align-with", type=Path, help="Also request a shared direct grid for a second report")
    for prefix in ("frequency","peer-frequency"):
        parser.add_argument("--"+prefix+"-step-hz",type=float,help="Spacing between available instrument frequencies")
        parser.add_argument("--"+prefix+"-start-hz",type=float,help="First available instrument frequency (default 0)")
        parser.add_argument("--"+prefix+"-stop-hz",type=float,help="Inclusive upper tuning bound")
    parser.add_argument("--out", type=Path, required=True, help="CSV of requested points by input")
    args = parser.parse_args()

    def instrument(step,start,stop):
        if step is None:
            if start is not None or stop is not None:
                parser.error("Instrument bounds require a frequency step")
            return None
        if not 0<step<math.inf or args.coupons or args.iq:
            parser.error("Use a positive finite instrument step for frequency plans only")
        start = 0 if start is None else start
        if not valid(start) or (stop is not None and (not valid(stop) or stop<start)):
            parser.error("Specify finite nonnegative ordered frequency bounds")
        return exact(step),exact(start),math.inf if stop is None else exact(stop)

    primary = instrument(args.frequency_step_hz,args.frequency_start_hz,args.frequency_stop_hz)
    peer = instrument(args.peer_frequency_step_hz,args.peer_frequency_start_hz,args.peer_frequency_stop_hz)
    if peer and (not args.align_with or not primary):
        parser.error("Peer frequency settings require --align-with and --frequency-step-hz")
    paths = [args.report] + ([args.align_with] if args.align_with else [])
    try:
        if len(paths) == 2 and paths[0].resolve() == paths[1].resolve():
            raise ValueError("Use two different reports for alignment")
        if args.out.resolve() in {p.resolve() for p in paths}:
            raise ValueError("Use a separate CSV output")
        if (args.coupons or args.iq) and args.out.exists():
            raise ValueError("Choose an unused CSV path for retest requests")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            staged = Path(tmp)/"requests.csv"
            with staged.open("w", newline="", encoding="utf-8") as stream:
                if args.iq:
                    summary = write_iq(load(args.report), stream, fill_gap)
                else:
                    summary = write_coupons(args.report, stream) if args.coupons else write_plan(paths, stream, *(primary or (None,0,math.inf)), peer=peer)
            staged.replace(args.out)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, ensure_ascii=False))
    return 3 if summary["unresolved"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
