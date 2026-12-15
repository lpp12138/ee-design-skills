"""Estimate endpoint ADC DNL and INL from a uniform ramp or sine code histogram."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import tempfile


def histogram(a, first, last):
    counts = Counter()
    with a.file.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        headers = rows.fieldnames or []
        if headers.count("code") != 1 or headers.count("count") > 1:
            raise ValueError("Expected code column and optional count column")
        for row in rows:
            try:
                code = int(row["code"])
                count = int(row.get("count", 1))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Line {rows.line_num}: expected integer code and count") from exc
            if not first <= code <= last or count < 0:
                raise ValueError(f"Line {rows.line_num}: check code range and nonnegative count")
            counts[code] += count
    return counts, "count" in headers


def missing_ranges(counts, first, last):
    start = first+1
    for code in sorted(k for k, n in counts.items() if n and first < k < last):
        if start < code:
            yield [start, code-1]
        start = code+1
    if start < last:
        yield [start, last-1]


def levels(counts, first, last, total, stimulus):
    # Normalize the first and last internal transitions to 0 and N-2 LSB.
    span = last-first-1
    hits = total-counts[first]-counts[last]
    if stimulus == "sine":
        lo = -math.cos(math.pi * (counts[first]/total))
        hi = math.cos(math.pi * (counts[last]/total))
        if hi <= lo:
            raise ValueError("Insufficient precision for sine transition range")
        # Minimum ideal bin probability is at the bin nearest the sine midpoint.
        width = (hi-lo)/span
        j = max(0, min(span-1, math.floor(-lo/width)))
        left = lo + j*width
        expected = total*(math.asin(min(1, left+width))-math.asin(max(-1, left)))/math.pi
    else:
        expected = hits/span

    def transition(n):
        if n == 0 or n == hits:
            return 0.0 if n == 0 else float(span)
        if stimulus == "ramp":
            return n*span/hits
        value = -math.cos(math.pi*((counts[first]+n)/total))
        return (value-lo)*span/(hi-lo)

    return transition, expected


def profile(counts, first, last, transition, hits, ramp, full):
    n = 0
    span = last-first-1
    if full:
        codes = range(first+1, last)
    else:
        # Across a zero-hit run DNL is -1 and INL decreases linearly. Its first
        # point and the next populated transition capture both extrema.
        codes = sorted({code for code, count in counts.items() if count and first < code < last}
                       | {lo for lo, hi in missing_ranges(counts, first, last)})
    for code in codes:
        edge = transition(n)
        width = counts[code]
        ideal = code-first-1
        if ramp:
            inl = (n*span - ideal*hits)/hits
            dnl = (width*span - hits)/hits
        else:
            inl = edge-ideal
            dnl = transition(n+width)-edge-1
        yield code, width, edge, inl, dnl
        n += width
    yield last, counts[last], float(span), 0.0, None


def summarize(rows, writer):
    metrics = {"dnl": {}, "inl": {}}
    if writer:
        writer.writerow(["code", "count", "lower_edge_lsb", "inl_lsb", "dnl_lsb"])
    for row in rows:
        if writer:
            writer.writerow(row)
        for name, value in (("dnl", row[4]), ("inl", row[3])):
            if value is None:
                continue
            current = metrics[name]
            for key, sign in (("min", -1), ("max", 1)):
                if key not in current or sign*value > sign*current[key]["lsb"]:
                    current[key] = dict(code=row[0], lsb=value)
    for current in metrics.values():
        worst = max(current.values(), key=lambda v: abs(v["lsb"]))
        current.update(max_abs_lsb=abs(worst["lsb"]), worst_code=worst["code"])
    return metrics


def analyze(a):
    first = -(1 << (a.bits-1)) if a.signed else 0
    last = first+(1 << a.bits)-1
    counts, aggregated = histogram(a, first, last)
    total = sum(counts.values())
    interior = total-counts[first]-counts[last]
    missing = list(missing_ranges(counts, first, last))
    report = dict(file=a.file.name, bits=a.bits, signed=a.signed, stimulus=a.stimulus,
                  samples=total, endpoint_counts=[counts[first], counts[last]],
                  zero_hit_ranges=missing, zero_hit_codes=sum(b-a0+1 for a0, b in missing),
                  min_expected_hits=a.min_expected_hits, expected_hits=None, dnl=None, inl=None,
                  incomplete=True, sampled_status="unconfirmed")
    report["input_format"] = "counts" if aggregated else "samples"
    report["omitted_rows"] = last-first+1-len(counts) if aggregated else None
    if report["omitted_rows"] and not a.sparse:
        report.update(reason="Incomplete count table. Use --sparse only for omitted zero bins",
                      zero_hit_ranges=None, zero_hit_codes=None)
        return report
    if not counts[first] or not counts[last] or not interior:
        report["reason"] = "Both endpoint codes and interior data required"
        return report
    transition, expected = levels(counts, first, last, total, a.stimulus)
    report["expected_hits"] = expected
    if expected < a.min_expected_hits:
        report["reason"] = "Insufficient expected occupancy in the least populated ideal bin"
        return report
    rows = profile(counts, first, last, transition, interior, a.stimulus == "ramp", bool(a.csv))
    if a.csv:
        a.csv.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=a.csv.parent) as folder:
            tmp = Path(folder, "profile.csv")
            with tmp.open("w", newline="") as stream:
                report.update(summarize(rows, csv.writer(stream)))
            tmp.replace(a.csv)
    else:
        report.update(summarize(rows, None))
    failed = []
    for key, limit in (("dnl", a.max_abs_dnl), ("inl", a.max_abs_inl)):
        if limit is not None:
            margin = limit-report[key]["max_abs_lsb"]
            report[key].update(limit_lsb=limit, margin_lsb=margin)
            if margin < 0:
                failed.append(key)
    if a.require_all_codes and missing:
        failed.append("zero_hit_codes")
    rated = a.require_all_codes or a.max_abs_dnl is not None or a.max_abs_inl is not None
    report.update(failed=failed, incomplete=False, require_all_codes=a.require_all_codes,
                  sampled_status="over" if failed else "within" if rated else "unrated")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--bits", required=True, type=int)
    p.add_argument("--sparse", action="store_true", help="In a count table, omitted rows mean zero hits")
    p.add_argument("--signed", action="store_true", help="Signed decimal codes in increasing voltage order")
    p.add_argument("--stimulus", required=True, choices=("ramp", "sine"))
    p.add_argument("--min-expected-hits", type=int, required=True, help="Minimum expected ideal interior bin count")
    p.add_argument("--max-abs-dnl", type=float, help="LSB")
    p.add_argument("--max-abs-inl", type=float, help="LSB")
    p.add_argument("--require-all-codes", action="store_true")
    p.add_argument("--csv", type=Path, help="Export transition and code width estimates")
    a = p.parse_args()
    if a.bits < 2 or a.bits > 32 or a.min_expected_hits < 1:
        p.error("Require 2 to 32 bits and positive minimum expected hits")
    if any(x is not None and not 0 <= x < math.inf for x in (a.max_abs_dnl, a.max_abs_inl)):
        p.error("Limits must be finite and nonnegative")
    if a.csv and (a.csv.suffix.lower() != ".csv" or a.csv.resolve() == a.file.resolve()):
        p.error("Select a separate CSV output")
    try:
        report = analyze(a)
        print(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False))
        return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)
    except (OSError, ArithmeticError, csv.Error, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
