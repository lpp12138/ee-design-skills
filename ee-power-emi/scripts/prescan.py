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


def receiver_check(cfg):
    if "receiver" not in cfg:
        return {}, {}
    spec = cfg["receiver"]
    fields = {"detector", "rbw_hz", "dwell_ms"}
    if not isinstance(spec, dict) or set(spec) != {"columns", "detector", "rbw_hz", "min_dwell_ms"}:
        raise ValueError("Expected receiver columns, detector, rbw_hz and min_dwell_ms")
    columns = spec["columns"]
    if not isinstance(columns, dict) or set(columns) != fields:
        raise ValueError("Receiver columns must include detector, rbw_hz and dwell_ms")
    detector = spec["detector"]
    rbw, dwell = number(spec["rbw_hz"]), number(spec["min_dwell_ms"])
    if not isinstance(detector, str) or not detector.strip() or min(rbw, dwell) <= 0:
        raise ValueError("Expected a detector label and positive RBW and dwell")
    return columns, dict(detector=detector.strip(), rbw_hz=rbw, dwell_ms=dwell)


def receiver_row(row, columns, expected):
    actual, issues = {}, []
    for field, column in columns.items():
        raw = (row[column] or "").strip()
        value = raw
        if field != "detector":
            value = number(raw) if raw else None
        actual[field] = value
        if field == "dwell_ms":
            match = value is not None and value >= expected[field]
        else:
            match = value == expected[field]
        if not match:
            issues.append(field)
    return actual, issues


def read_sweep(path, cfg):
    columns, expected = receiver_check(cfg)
    required = [cfg["frequency"], cfg["reading"], *columns.values()]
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
            yield f, number(row[cfg["reading"]]), *receiver_row(row, columns, expected)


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
    return report, points


def check_ambient(report, points, path, headroom):
    """Keep the powered trace intact and test background against the reserved limit."""
    cfg = report["profile"]
    rows = {f: (raw, actual, issues) for f, raw, actual, issues in read_sweep(path, cfg)}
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
        mismatch = [k for k, value in actual.items() if value != point["observed"][k]]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sweep", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--reserve-db", type=number, default=0)
    parser.add_argument("--ambient", type=Path, help="DUT-off CSV acquired with the same settings")
    parser.add_argument("--ambient-headroom-db", type=number, help="Required background clearance below reserved limit")
    parser.add_argument("--svg", type=Path, help="Plot sampled levels and background checks")
    parser.add_argument("--csv", type=Path, help="Write rated rows for check.py emi")
    a = parser.parse_args()
    if a.reserve_db < 0:
        parser.error("Expected nonnegative reserve")
    try:
        cfg = json.loads(a.profile.read_text(encoding="utf-8-sig"))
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
        if a.svg:
            if a.svg.suffix.lower() != ".svg":
                parser.error("Expected .svg output")
            inputs.append(a.svg)
        if a.csv:
            inputs.append(a.csv)
        if len(set(p.resolve() for p in inputs)) != len(inputs):
            parser.error("Use separate input and output paths")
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
    except (TypeError, ValueError, OSError, KeyError, AttributeError, csv.Error) as exc:
        parser.error(str(exc))
    return 2 if report["sampled_status"] == "partial" else int(bool(report["below_reserve"]))


def export_rows(path, cfg, points):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Hz", "level_"+cfg["unit"], "limit_"+cfg["unit"]])
        writer.writerows((p["hz"], p["level"], p["limit"]) for p in points)


if __name__ == "__main__":
    raise SystemExit(main())
