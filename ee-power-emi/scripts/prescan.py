"""Apply signed receiver corrections and user-supplied EMI limits to a CSV sweep."""
import argparse
from bisect import bisect_left
import csv
import json
import math
import tempfile
from pathlib import Path


def number(value):
    if isinstance(value, bool):
        raise ValueError("Expected a number")
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"Expected finite value, got {value}")
    return x


def factor(data):
    if not isinstance(data, list):
        return lambda f: number(data)
    points = [(number(f), number(y)) for f, y in data]
    if not points or points[0][0] <= 0 or any(a[0] >= b[0] for a, b in zip(points, points[1:])):
        raise ValueError("Calibration frequencies must increase from positive Hz")

    def interpolate(f):
        i = bisect_left(points, (f,))
        if i < len(points) and points[i][0] == f:
            return points[i][1]
        if not i or i == len(points):
            return None
        x0, y0 = points[i-1]
        x1, y1 = points[i]
        return y0 + (y1-y0)*(f-x0)/(x1-x0)
    return interpolate


def band(row):
    lo, hi, left, right, axis = row
    lo, hi, left, right = map(number, (lo, hi, left, right))
    if not 0 < lo < hi or axis not in ("linear", "log"):
        raise ValueError(f"Invalid limit segment {row}")

    def limit(f):
        if not lo <= f <= hi:
            return None
        if f in (lo, hi):
            return left if f == lo else right
        t = (f-lo)/(hi-lo) if axis == "linear" else math.log(f/lo)/math.log(hi/lo)
        return left + t*(right-left)
    return limit


def receiver_check(cfg, repeat=False):
    if "receiver" not in cfg:
        return {}, {}
    spec = cfg["receiver"]
    fields = {"detector", "rbw_hz", "dwell_ms"}
    keys = {"columns", "detector", "rbw_hz", "min_dwell_ms"}
    if isinstance(spec, dict) and "status" in spec:
        keys.add("status")
        fields.add("status")
        if not isinstance(spec["status"],str) or not spec["status"].strip():
            raise ValueError("Expected a nonempty valid receiver status")
    if not isinstance(spec, dict) or set(spec) != keys:
        raise ValueError("Expected receiver columns, detector, rbw_hz and min_dwell_ms")
    columns = spec["columns"]
    if not isinstance(columns, dict) or set(columns) != fields:
        raise ValueError("Receiver columns must include detector, rbw_hz and dwell_ms")
    detector = spec["detector"]
    rbw, dwell = number(spec["rbw_hz"]), number(spec["min_dwell_ms"])
    if not isinstance(detector, str) or not detector.strip() or min(rbw, dwell) <= 0:
        raise ValueError("Expected a detector label and positive RBW and dwell")
    expected = dict(detector=detector.strip(), rbw_hz=rbw, dwell_ms=dwell)
    if "status" in spec:
        expected["status"] = spec["status"].strip()
    if "attenuation_check" in cfg:
        check = cfg["attenuation_check"]
        base, high, tolerance = (number(check[k]) for k in ("base_db","repeat_db","max_delta_db"))
        if base < 0 or high <= base or tolerance < 0:
            raise ValueError("Expected increasing nonnegative internal attenuation and nonnegative tolerance")
        columns = dict(columns, attenuation_db=check["column"])
        expected["attenuation_db"] = high if repeat else base
    return columns, expected


def receiver_row(row, columns, expected):
    actual, issues = {}, []
    for field, column in columns.items():
        raw = (row[column] or "").strip()
        value = raw
        if field not in ("detector","status"):
            value = number(raw) if raw else None
        actual[field] = value
        if field == "dwell_ms":
            match = value is not None and value >= expected[field]
        else:
            match = value == expected[field]
        if not match:
            issues.append(field)
    return actual, issues


def read_sweep(path, cfg, repeat=False, ambient=False):
    columns, expected = receiver_check(cfg, repeat)
    required = [cfg["frequency"], cfg["reading"], *columns.values()]
    check = cfg.get("attenuation_check",{})
    floor = not ambient and "floor_column" in check
    if floor:
        required.append(check["floor_column"])
        if number(check["min_clearance_db"]) < 0:
            raise ValueError("Expected nonnegative floor clearance")
    if len(set(required)) != len(required) or any(not isinstance(x, str) or not x.strip() for x in required):
        raise ValueError("Expected distinct, nonempty CSV column names")
    scale = number(cfg["scale_hz"])
    if scale <= 0:
        raise ValueError("scale_hz must be positive")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for _ in range(cfg.get("skip", 0)):
            stream.readline()
        rows = csv.DictReader(stream, delimiter=cfg.get("delimiter", ","))
        header = rows.fieldnames or []
        if len(header) != len(set(header)) or not set(required) <= set(header):
            raise ValueError("Missing or duplicate CSV columns")
        last = 0
        for row in rows:
            if None in row:
                raise ValueError("Unexpected extra CSV fields")
            f = number(number(row[cfg["frequency"]])*scale)
            if f <= last:
                raise ValueError(f"Expected increasing positive frequency at {f} Hz")
            last = f
            actual, issues = receiver_row(row, columns, expected)
            if "status" in issues:
                # An instrument may display a nonnumeric overload token. Keep it
                # for diagnosis without treating it as a usable voltage.
                actual["display"] = row[cfg["reading"]]
                yield f, None, actual, issues
                continue
            if floor:
                raw = (row[check["floor_column"]] or "").strip()
                actual["floor_dbuv"] = number(raw) if raw else None
            yield f, number(row[cfg["reading"]]), actual, issues


def analyze(path, cfg, reserve):
    signs = dict(antenna_factor=1, cable_loss=1, attenuator_loss=1,
                 preamp_gain=-1, transducer_correction=1)
    corrections = {k: (signs[k], factor(v)) for k, v in cfg["corrections"].items()}
    if cfg["unit"] not in ("dBuV", "dBuV/m"):
        raise ValueError("Choose dBuV or dBuV/m as the corrected unit")
    if "antenna_factor" in corrections and cfg["unit"] != "dBuV/m":
        raise ValueError("Antenna correction requires dBuV/m")
    limits = [band(row) for row in cfg["limits"]]
    points, missing, clusters = [], [], []
    active = None
    rejected = 0
    for f, raw, actual, issues in read_sweep(path, cfg):
        factors = {k: fn(f) for k, (_, fn) in corrections.items()}
        values = [v for fn in limits if (v := fn(f)) is not None]
        absent = [k for k, v in factors.items() if v is None]
        if not values:
            absent.append("limit")
        if absent or issues:
            entry = dict(hz=f, missing=absent)
            if issues:
                entry.update(receiver_issues=issues, observed=actual, raw=raw)
                rejected += 1
            missing.append(entry)
            active = None
            continue
        terms = {k: corrections[k][0]*v for k, v in factors.items()}
        shift = math.fsum(terms.values())
        level, limit = raw + shift, min(values)
        point = dict(hz=f, raw=raw, signed_terms_db=terms, correction_db=shift, level=level,
                     limit=limit, margin_db=limit-level, remaining_db=limit-level-reserve)
        if actual:
            point["observed"] = actual
        points.append(point)
        if point["remaining_db"] >= 0:
            active = None
            continue
        if active is None:
            active = dict(start_hz=f, peak=point, samples=0)
            clusters.append(active)
        active["end_hz"] = f
        active["samples"] += 1
        if point["remaining_db"] < active["peak"]["remaining_db"]:
            active["peak"] = point
    if not points and not missing:
        raise ValueError("No samples")
    clusters.sort(key=lambda group: group["peak"]["remaining_db"])
    report = dict(frequency_hz=[p["hz"] for p in points], setup=cfg["setup"], file=path.name, unit=cfg["unit"],
                  profile=cfg, receiver_rejected=rejected,
                  reserve_db=reserve, evaluated=len(points), unrated=missing,
                  worst=min(points, key=lambda p: p["margin_db"], default=None),
                  above_limit=sum(p["margin_db"] < 0 for p in points),
                  below_reserve=sum(p["remaining_db"] < 0 for p in points),
                  retest=clusters,
                  sampled_status="partial" if missing else "over" if clusters else "within")
    if "uncertainty" in cfg:
        from prescan_uncertainty import assess
        sensitivities = {"reading": 1, **{key: sign for key, (sign, _) in corrections.items()}}
        budget = assess(points, cfg["uncertainty"], sensitivities, factor, number)
        report["uncertainty"] = budget
        if budget["pending"]:
            report["sampled_status"] = "partial"
    if "receiver" in cfg:
        report["receiver_dwell_ms"] = [p["observed"]["dwell_ms"] for p in points]
    if "status" in cfg.get("receiver",{}):
        report["invalid_status_hz"] = [p["hz"] for p in missing if "status" in p.get("receiver_issues",[])]
    return report, points


def check_ambient(report, points, path, headroom):
    """Keep the powered trace intact and test background against the reserved limit."""
    cfg = report["profile"]
    rows = {f: (raw, actual, issues) for f, raw, actual, issues in read_sweep(path, cfg, ambient=True)}
    if not rows:
        raise ValueError("No ambient samples")
    valid = [f for f, (_, _, issues) in rows.items() if not issues]
    problems, paired = [], []
    worst = None
    for point in points:
        f = point["hz"]
        if f not in rows:
            problems.append(dict(hz=f, reason="ambient_missing"))
            continue
        raw, actual, issues = rows[f]
        mismatch = [k for k, value in actual.items() if k in point["observed"] and value != point["observed"][k]]
        if issues or mismatch:
            problems.append(dict(hz=f, reason="ambient_settings", observed=actual,
                                 expected=point["observed"], fields=sorted(set(issues + mismatch))))
            continue
        level = number(raw + point["correction_db"])
        threshold = point["limit"] - report["reserve_db"] - headroom
        item = dict(hz=f, level=level, raw=raw, threshold=threshold,
                    margin_db=threshold-level, on_level=point["level"],
                    on_minus_off_db=point["raw"]-raw)
        paired.append(item)
        if worst is None or item["margin_db"] < worst["margin_db"]:
            worst = item
        if item["margin_db"] < 0:
            problems.append(dict(item, reason="ambient_high"))
    report["ambient"] = dict(file=path.name, source_path=str(path), headroom_db=headroom,
                             valid_hz=valid, worst=worst, issues=problems,
                             receiver_checked="receiver" in cfg)
    if problems:
        report["sampled_status"] = "partial"
    return paired


def load_floor(path, cfg, repeat):
    rows = {f:(raw,actual,issues) for f,raw,actual,issues in read_sweep(path,cfg,repeat=repeat)}
    if not rows:
        raise ValueError("Empty noise floor sweep")
    return rows, dict(file=path.name, source_path=str(path), valid_hz=[], issues=[])


def paired_floor(entry, f, settings):
    rows, meta = entry
    if f not in rows:
        meta["issues"].append(dict(hz=f,reason="floor_missing"))
        return None
    raw, actual, issues = rows[f]
    mismatch = {k for k,v in actual.items() if k in settings and settings[k] != v}
    if issues or mismatch:
        meta["issues"].append(dict(hz=f,reason="floor_settings",raw=raw,observed=actual,
                                   fields=sorted(mismatch.union(issues))))
        return None
    meta["valid_hz"].append(f)
    return raw


def check_attenuation(report, points, path, noise_floors=None):
    """Compare input-referred readings. Internal attenuation is already compensated."""
    cfg = report["profile"]
    tolerance = number(cfg["attenuation_check"]["max_delta_db"])
    rows = {f:(raw,actual,issues) for f,raw,actual,issues in read_sweep(path,cfg,repeat=True)}
    if not rows:
        raise ValueError("Empty attenuation repeat")
    floors = {stage:load_floor(source,cfg,stage=="repeat")
              for stage,source in zip(("base","repeat"),noise_floors or [])}
    problems, valid, pairs = [], [], []
    worst = None
    for point in points:
        f = point["hz"]
        if f not in rows:
            problems.append(dict(hz=f,reason="attenuation_missing"))
            continue
        raw, actual, issues = rows[f]
        if actual["dwell_ms"] != point["observed"]["dwell_ms"]:
            issues.append("dwell_ms")
        if issues:
            problems.append(dict(hz=f,reason="attenuation_settings",observed=actual,repeat_raw=raw,
                                 fields=sorted(set(issues))))
            continue
        evidence = {}
        if floors or "floor_dbuv" in actual:
            minimum = number(cfg["attenuation_check"]["min_clearance_db"])
            fields = []
            for stage, reading, settings in (("base",point["raw"],point["observed"]),("repeat",raw,actual)):
                floor = paired_floor(floors[stage],f,settings) if floors else settings["floor_dbuv"]
                clearance = number(reading-floor) if floor is not None else None
                evidence[stage+"_floor_dbuv"] = floor
                evidence[stage+"_clearance_db"] = clearance
                if clearance is None or clearance < minimum:
                    fields.append(stage)
            if fields:
                problems.append(dict(hz=f,reason="attenuation_floor",fields=fields,observed=actual,
                                     repeat_raw=raw,base_raw=point["raw"],**evidence))
                continue
        valid.append(f)
        delta = number(raw-point["raw"])
        pair = dict(hz=f,base_raw=point["raw"],repeat_raw=raw,delta_db=delta,
                    margin_db=tolerance-abs(delta),**evidence)
        pairs.append(pair)
        if worst is None or pair["margin_db"] < worst["margin_db"]:
            worst = pair
        if pair["margin_db"] < 0:
            problems.append(dict(pair,reason="attenuation_shift"))
    report["attenuation"] = dict(pairs=pairs,file=path.name,source_path=str(path),valid_hz=valid,
                                 issues=problems,worst=worst)
    if floors:
        report["attenuation"]["floors"] = {stage+"_floor":meta for stage,(_,meta) in floors.items()}
    if problems:
        report["sampled_status"] = "partial"


def export_attenuation(path, report, points):
    """Write paired evidence separately from the powered trace used by check.py."""
    data = report["attenuation"]
    pairs = {p["hz"]:p for p in data["pairs"]}
    issues = {p["hz"]:p for p in data["issues"]}
    cfg = report["profile"]["attenuation_check"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        floor_keys = ["base_floor_dbuv","base_clearance_db","repeat_floor_dbuv","repeat_clearance_db"] if "min_clearance_db" in cfg else []
        writer.writerow(["Hz","base_att_db","observed_repeat_att_db","base_raw_dBuV",
                         "repeat_raw_dBuV","delta_db","max_delta_db","margin_db","status","fields",*floor_keys])
        for point in points:
            f = point["hz"]
            pair, issue = pairs.get(f,{}), issues.get(f,{})
            actual = cfg["repeat_db"] if pair else issue.get("observed",{}).get("attenuation_db")
            writer.writerow([f,number(cfg["base_db"]),number(actual) if actual is not None else None,
                             point["raw"],pair.get("repeat_raw",issue.get("repeat_raw")),pair.get("delta_db"),
                             number(cfg["max_delta_db"]),pair.get("margin_db"),issue.get("reason","within"),
                             ",".join(issue.get("fields",[])),*((pair or issue).get(k) for k in floor_keys)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sweep", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--reserve-db", type=number, default=0)
    parser.add_argument("--attenuation-repeat", type=Path, help="Repeat at higher internal attenuation")
    parser.add_argument("--noise-floors", nargs=2, type=Path, metavar=("BASE","REPEAT"),
                        help="Independent input-referred noise sweeps for the two attenuation settings")
    parser.add_argument("--attenuation-csv", type=Path, help="Write paired receiver readings and exceptions")
    parser.add_argument("--ambient", type=Path, help="DUT-off CSV acquired with the same settings")
    parser.add_argument("--ambient-headroom-db", type=number, help="Required background clearance below reserved limit")
    parser.add_argument("--budget-csv", type=Path, help="Write every frequency and uncertainty interval")
    parser.add_argument("--svg", type=Path, help="Plot sampled levels, background and internal attenuation checks")
    parser.add_argument("--csv", type=Path, help="Write rated rows for check.py emi")
    a = parser.parse_args()
    if a.reserve_db < 0:
        parser.error("Expected nonnegative reserve")
    try:
        cfg = json.loads(a.profile.read_text(encoding="utf-8-sig"))
        if ("attenuation_check" in cfg) != bool(a.attenuation_repeat):
            parser.error("Specify attenuation_check and --attenuation-repeat together")
        if a.attenuation_repeat and "receiver" not in cfg:
            parser.error("Attenuation comparison requires receiver settings")
        check = cfg.get("attenuation_check",{})
        if a.noise_floors or "min_clearance_db" in check or "floor_column" in check:
            if bool(a.noise_floors) == ("floor_column" in check) or "min_clearance_db" not in check:
                parser.error("Provide min_clearance_db with exactly one of floor_column or --noise-floors")
            if number(check["min_clearance_db"]) < 0:
                parser.error("Expected nonnegative floor clearance")
        report, points = analyze(a.sweep, cfg, a.reserve_db)
        report["source_path"] = str(a.sweep)
        inputs = [a.sweep, a.profile]
        if (a.ambient is None) != (a.ambient_headroom_db is None):
            parser.error("Specify --ambient and --ambient-headroom-db together")
        paired = []
        if a.ambient:
            if a.ambient_headroom_db < 0 or a.ambient.samefile(a.sweep):
                parser.error("Use a separate ambient acquisition and nonnegative headroom")
            inputs.append(a.ambient)
            paired = check_ambient(report, points, a.ambient, a.ambient_headroom_db)
        if a.attenuation_repeat:
            if any(a.attenuation_repeat.samefile(p) for p in inputs):
                parser.error("Use an independent repeat capture")
            inputs.append(a.attenuation_repeat)
            for floor in a.noise_floors or []:
                if any(floor.samefile(p) for p in inputs):
                    parser.error("Use independent noise floor captures")
                inputs.append(floor)
            check_attenuation(report,points,a.attenuation_repeat,a.noise_floors)
        if a.svg:
            if a.svg.suffix.lower() != ".svg":
                parser.error("Expected .svg output")
            inputs.append(a.svg)
        if a.attenuation_csv:
            if not a.attenuation_repeat or a.attenuation_csv.suffix.lower() != ".csv":
                parser.error("Use --attenuation-csv with a repeat sweep and .csv output")
            inputs.append(a.attenuation_csv)
        if a.budget_csv:
            if "uncertainty" not in report or a.budget_csv.suffix.lower() != ".csv":
                parser.error("Use --budget-csv with an uncertainty budget and .csv output")
            inputs.append(a.budget_csv)
        if a.csv:
            inputs.append(a.csv)
        if len(set(p.resolve() for p in inputs)) != len(inputs):
            parser.error("Use separate input and output paths")
        if a.budget_csv:
            from prescan_uncertainty import export_budget
            with tempfile.TemporaryDirectory(dir=a.budget_csv.parent) as temp:
                output = Path(temp)/"budget.csv"
                export_budget(output, report, points)
                output.replace(a.budget_csv)
        if a.attenuation_csv:
            with tempfile.TemporaryDirectory(dir=a.attenuation_csv.parent) as temp:
                output = Path(temp)/"paired.csv"
                export_attenuation(output,report,points)
                output.replace(a.attenuation_csv)
        if a.svg:
            from prescan_plot import svg
            drawing = svg(report, points, paired)
            with tempfile.TemporaryDirectory(dir=a.svg.parent) as temp:
                output = Path(temp)/"plot.svg"
                output.write_text(drawing, encoding="utf-8")
                output.replace(a.svg)
        if a.csv:
            with tempfile.TemporaryDirectory(dir=a.csv.parent) as temp:
                output = Path(temp) / "points.csv"
                export_rows(output, cfg, points)
                output.replace(a.csv)
            report["csv_rows"] = len(points)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (TypeError, ValueError, OSError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))
    return 2 if report["sampled_status"] == "partial" else int(bool(report["below_reserve"]))


def export_rows(path, cfg, points):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Hz", "level_"+cfg["unit"], "limit_"+cfg["unit"]])
        writer.writerows((p["hz"], p["level"], p["limit"]) for p in points)


if __name__ == "__main__":
    raise SystemExit(main())
