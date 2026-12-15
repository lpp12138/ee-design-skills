"""Sweep parallel series-RLC branches at one load node, using SI units internally."""
import argparse
import csv
import json
import math
from pathlib import Path


def positive(value):
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        raise ValueError(f"expected positive finite value, got {value!r}")
    return x


def read_cases(path):
    cases = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        fields = "case branch count r_mohm l_nh c_uf".split()
        if not set(fields).issubset(rows.fieldnames or []):
            raise ValueError("Required columns: " + ", ".join(fields))
        for row in rows:
            try:
                name, branch = (row[k].strip() for k in fields[:2])
                case = cases.setdefault(name, {})
                count = int(row["count"])
                if not name or not branch or branch in case or count < 1:
                    raise ValueError("Check case, unique branch name and count")
                r = positive(row["r_mohm"]) / 1000
                l = float(row["l_nh"]) * 1e-9
                if not math.isfinite(l) or l < 0:
                    raise ValueError("Expected nonnegative inductance")
                c = row["c_uf"].strip()
                case[branch] = (count, r, l, positive(c)*1e-6 if c else None)
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValueError(f"Line {rows.line_num}: {exc}") from exc
    if not cases:
        raise ValueError("No PDN cases")
    return cases


def complex_impedance(branches, f):
    w = 2*math.pi*f
    admittance = sum(n / complex(r, w*l - (1/(w*c) if c else 0))
                     for n, r, l, c in branches.values())
    return 1/admittance


def impedance(branches, f):
    return abs(complex_impedance(branches, f))


def sweep(branches, frequencies, target):
    z = [impedance(branches, f) for f in frequencies]
    peak = max(z)
    return dict(peak_ohm=peak, peak_hz=frequencies[z.index(peak)],
                margin_ohm=target-peak, over_samples=sum(v > target for v in z),
                status="over" if peak > target else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("--droop-mv", type=positive, required=True)
    p.add_argument("--step-a", type=positive, required=True)
    p.add_argument("--lo", type=positive, default=1e3)
    p.add_argument("--hi", type=positive, default=1e8)
    p.add_argument("--ppd", type=int, default=200, help="minimum samples per decade")
    a = p.parse_args()
    if a.hi <= a.lo or a.ppd < 1:
        p.error("Expected hi > lo and ppd >= 1")
    try:
        cases = read_cases(a.csv)
        target = a.droop_mv / 1000 / a.step_a
        ratio = a.hi / a.lo
        steps = max(1, math.ceil(math.log10(ratio)*a.ppd))
        frequencies = [a.lo * ratio**(i/steps) for i in range(steps)] + [a.hi]
        results = {k: sweep(v, frequencies, target) for k, v in cases.items()}
        worst = max(results, key=lambda k: results[k]["peak_ohm"])
        print(json.dumps(dict(target_ohm=target, samples=len(frequencies), lo_hz=a.lo,
                              hi_hz=a.hi, worst_case=worst, cases=results),
                         indent=2, allow_nan=False, ensure_ascii=False))
        return int(results[worst]["status"] == "over")
    except (ValueError, ArithmeticError, OSError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
