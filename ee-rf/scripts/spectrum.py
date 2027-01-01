"""Integrate explicit spectral bins for rectangular channel power, ACLR and OBW."""
import argparse
import csv
import json
import math
from pathlib import Path


def number(value):
    if isinstance(value, bool) or not math.isfinite(float(value)):
        raise ValueError(f"Expected finite number: {value}")
    return float(value)


def band(edges):
    if not isinstance(edges, list) or len(edges) != 2:
        raise ValueError("Expected [lower Hz, upper Hz]")
    lo, hi = map(number, edges)
    if not 0 <= lo < hi:
        raise ValueError("Expected nonnegative increasing bin edges")
    return lo, hi


def read_bins(path):
    bins = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames or []
        levels = {"psd_dbm_hz", "power_dbm", "psd_mw_hz"}.intersection(fields)
        if len(fields) != len(set(fields)) or not {"lo_hz", "hi_hz"} <= set(fields) or len(levels) != 1:
            raise ValueError("Expected lo_hz, hi_hz and exactly one of psd_dbm_hz, psd_mw_hz or power_dbm")
        mode = levels.pop()
        for row in reader:
            lo, hi = band([row["lo_hz"], row["hi_hz"]])
            if None in row or (bins and lo < bins[-1][1]):
                raise ValueError(f"Check column count or overlapping bins at {lo} Hz")
            density = number(row[mode]) if mode == "psd_mw_hz" else 10**(number(row[mode])/10)
            if mode == "power_dbm":
                density /= hi-lo
            if number(density) < 0 or (density == 0 and mode != "psd_mw_hz"):
                raise ValueError("Spectral power underflow")
            bins.append((lo, hi, density))
    if not bins:
        raise ValueError("No spectral bins")
    return mode, bins


def integrate(bins, edges, max_bin):
    lo, hi = edges
    cursor = lo
    pieces, gaps, coarse = [], [], []
    for left, right, density in bins:
        a, b = max(lo, left), min(hi, right)
        if b <= a:
            continue
        if a > cursor:
            gaps.append([cursor, a])
        if right-left > max_bin:
            coarse.append([left, right])
        power = number((b-a)*density)
        if power <= 0 and density != 0:
            raise ValueError("Integrated power underflow")
        pieces.append((a, b, power))
        cursor = b
    if cursor < hi:
        gaps.append([cursor, hi])
    total = None if gaps or coarse else math.fsum(p[2] for p in pieces)
    result = dict(edges_hz=edges, bins=len(pieces), gaps_hz=gaps, coarse_bins_hz=coarse,
                  zero_power=total == 0, power_dbm=10*math.log10(total) if total else None)
    return result, pieces


def edge(pieces, tail, reverse=False):
    remaining = tail
    for a, b, power in reversed(pieces) if reverse else pieces:
        if power and remaining <= power:
            offset = (b-a)*(remaining/power)
            return b-offset if reverse else a+offset
        remaining -= power
    raise ValueError("Unable to locate occupied bandwidth edge")


def analyze(path, cfg):
    allowed = {"main_hz", "adjacent_hz", "span_hz", "max_bin_hz", "occupied_percent",
               "min_aclr_db", "max_obw_hz"}
    if not isinstance(cfg, dict) or set(cfg)-allowed:
        raise ValueError("Unknown spectrum configuration field")
    mode, bins = read_bins(path)
    span, main = band(cfg["span_hz"]), band(cfg["main_hz"])
    adjacent = cfg.get("adjacent_hz", {})
    if not isinstance(adjacent, dict) or any(not k.strip() for k in adjacent):
        raise ValueError("Expected named adjacent channels")
    if "min_aclr_db" in cfg and not adjacent:
        raise ValueError("An ACLR target requires at least one adjacent channel")
    channels = {name: band(edges) for name, edges in adjacent.items()}
    ordered = sorted([main, *channels.values()])
    if (ordered[0][0] < span[0] or ordered[-1][1] > span[1] or
            any(a[1] > b[0] for a, b in zip(ordered, ordered[1:]))):
        raise ValueError("Use disjoint channels inside span_hz")
    maximum = number(cfg["max_bin_hz"])
    percent = number(cfg.get("occupied_percent", 99))
    minimum = number(cfg["min_aclr_db"]) if "min_aclr_db" in cfg else None
    width_limit = number(cfg["max_obw_hz"]) if "max_obw_hz" in cfg else None
    if maximum <= 0 or not 0 < percent < 100 or (width_limit is not None and width_limit <= 0):
        raise ValueError("Expected positive bandwidths and occupied_percent between 0 and 100")
    reference, _ = integrate(bins, main, maximum)
    occupied, pieces = integrate(bins, span, maximum)
    occupied.update(percent=percent, low_hz=None, high_hz=None, width_hz=None, margin_hz=None)
    violations = []
    if occupied["power_dbm"] is not None:
        tail = math.fsum(p[2] for p in pieces)*((100-percent)/200)
        left, right = edge(pieces, tail), edge(pieces, tail, True)
        width = right-left
        if not width > 0:
            raise ValueError("OBW below frequency precision")
        occupied.update(low_hz=left, high_hz=right, width_hz=width)
        if width_limit is not None:
            occupied["margin_hz"] = width_limit-width
            if width > width_limit:
                violations.append(dict(metric="obw"))
    results = {}
    ratios = {}
    for name, edges in channels.items():
        row, _ = integrate(bins, edges, maximum)
        row.update(aclr_db=None, relative_dbc=None, margin_db=None)
        if reference["power_dbm"] is not None and row["power_dbm"] is not None:
            aclr = reference["power_dbm"]-row["power_dbm"]
            ratios[name] = aclr
            row.update(aclr_db=aclr, relative_dbc=-aclr)
            if minimum is not None:
                row["margin_db"] = aclr-minimum
                if aclr < minimum:
                    violations.append(dict(metric="aclr", channel=name))
        results[name] = row
    incomplete = (occupied["width_hz"] is None or reference["zero_power"] or
                  any(row["zero_power"] for row in results.values()))
    status = ("over" if violations else "partial" if incomplete else
              "unrated" if minimum is None and width_limit is None else "within")
    return dict(file=path.name, source_path=str(path), input_mode=mode, criteria=cfg,
                bins_hz=[[lo, hi] for lo, hi, _ in bins if hi > span[0] and lo < span[1]],
                main=reference, adjacent=results, occupied=occupied, incomplete=incomplete,
                worst_channel=min(ratios, key=ratios.get, default=None),
                minimum_aclr_db=min(ratios.values(), default=None), violations=violations,
                sampled_status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(args.trace, json.loads(args.profile.read_text(encoding="utf-8-sig")))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return {"within": 0, "unrated": 0, "over": 1, "partial": 3}[result["sampled_status"]]
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
