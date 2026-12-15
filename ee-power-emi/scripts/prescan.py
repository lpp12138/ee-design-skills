"""Apply signed receiver corrections and user-supplied EMI limits to a CSV sweep."""
import argparse
from bisect import bisect_left
import csv
import json
import math
import tempfile
from pathlib import Path


def number(value):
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


def read_sweep(path, cfg):
    scale = number(cfg["scale_hz"])
    if scale <= 0:
        raise ValueError("scale_hz must be positive")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for _ in range(cfg.get("skip", 0)):
            stream.readline()
        rows = csv.DictReader(stream, delimiter=cfg.get("delimiter", ","))
        last = 0
        for row in rows:
            f = number(number(row[cfg["frequency"]])*scale)
            if f <= last:
                raise ValueError(f"Expected increasing positive frequency at {f} Hz")
            last = f
            yield f, number(row[cfg["reading"]])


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
    for f, raw in read_sweep(path, cfg):
        factors = {k: fn(f) for k, (_, fn) in corrections.items()}
        values = [v for fn in limits if (v := fn(f)) is not None]
        absent = [k for k, v in factors.items() if v is None]
        if not values:
            absent.append("limit")
        if absent:
            missing.append(dict(hz=f, missing=absent))
            active = None
            continue
        terms = {k: corrections[k][0]*v for k, v in factors.items()}
        shift = math.fsum(terms.values())
        level, limit = raw + shift, min(values)
        point = dict(hz=f, raw=raw, signed_terms_db=terms, correction_db=shift, level=level,
                     limit=limit, margin_db=limit-level, remaining_db=limit-level-reserve)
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
                  reserve_db=reserve, evaluated=len(points), unrated=missing,
                  worst=min(points, key=lambda p: p["margin_db"], default=None),
                  above_limit=sum(p["margin_db"] < 0 for p in points),
                  below_reserve=sum(p["remaining_db"] < 0 for p in points),
                  retest=clusters,
                  sampled_status="partial" if missing else "over" if clusters else "within")
    return report, points


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sweep", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--reserve-db", type=number, default=0)
    parser.add_argument("--csv", type=Path, help="Write rated rows for check.py emi")
    a = parser.parse_args()
    if a.reserve_db < 0:
        parser.error("Expected nonnegative reserve")
    try:
        cfg = json.loads(a.profile.read_text(encoding="utf-8-sig"))
        report, points = analyze(a.sweep, cfg, a.reserve_db)
        if a.csv:
            if a.csv.resolve() in (a.sweep.resolve(), a.profile.resolve()):
                parser.error("Output would overwrite an input file")
            with tempfile.TemporaryDirectory(dir=a.csv.parent) as temp:
                output = Path(temp) / "points.csv"
                export_rows(output, cfg, points)
                output.replace(a.csv)
            report["csv_rows"] = len(points)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (TypeError, ValueError, OSError, KeyError, AttributeError, csv.Error) as exc:
        parser.error(str(exc))
    return 2 if report["unrated"] else int(bool(report["below_reserve"]))


def export_rows(path, cfg, points):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Hz", "level_"+cfg["unit"], "limit_"+cfg["unit"]])
        writer.writerows((p["hz"], p["level"], p["limit"]) for p in points)


if __name__ == "__main__":
    raise SystemExit(main())
