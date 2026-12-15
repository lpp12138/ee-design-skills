"""Screen filter output versus converter input impedance at a shared reference plane."""
import argparse
import cmath
import csv
import json
import math
from pathlib import Path

from loop import simulate


def load(path):
    if path.suffix.lower() == ".cir":
        data = simulate(path)
    else:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            data = list(csv.reader(stream))
    if len(data) < 3:
        raise ValueError("Expected column names and at least two frequencies")
    header = data[0]
    if header[0:1] not in (["hz"], ["frequency"]) or len(set(header)) != len(header):
        raise ValueError("Use unique column names with hz first")
    names = [key[:-3] for key in header[1:] if key.endswith("_re")]
    if ("zin" not in names or len(names) < 2 or
            set(header[1:]) != {n+s for n in names for s in ("_re", "_im")}):
        raise ValueError("Expected zin and filter impedance pairs with _re and _im suffixes")
    traces = {name: [] for name in names if name != "zin"}
    previous = 0
    for raw in data[1:]:
        if len(raw) != len(header):
            raise ValueError("Missing or extra impedance columns")
        row = dict(zip(header, map(float, raw)))
        f = row[header[0]]
        if not all(map(math.isfinite, row.values())) or f <= previous:
            raise ValueError("Expected finite data and strictly increasing positive Hz")
        zin = complex(row["zin_re"], row["zin_im"])
        if not zin:
            raise ValueError(f"Zero input impedance at {f} Hz")
        for key, trace in traces.items():
            z = complex(row[key+"_re"], row[key+"_im"])
            trace.append((f, z, zin, z/zin))
        previous = f
    return traces


def describe(point):
    f, z, zin, ratio = point
    distance = abs(1+ratio)
    return dict(hz=f, zout_ohm=abs(z), zin_ohm=abs(zin), ratio_abs=abs(ratio),
                separation_db=-20*math.log10(abs(ratio)) if ratio else None,
                phase_deg=math.degrees(cmath.phase(ratio)) if ratio else None,
                distance=distance, interaction_db=-20*math.log10(distance) if distance else None)


def screen(trace, separation, distance):
    peak = max(trace, key=lambda p: abs(p[3]))
    closest = min(trace, key=lambda p: abs(1+p[3]))
    # Chord check only flags possible gaps. Do not present it as a measured point.
    chord = None
    ranges = []
    count = 0
    active = False
    for i, (f, _, _, ratio) in enumerate(trace):
        gap = abs(1+ratio)
        failed = (abs(ratio) >= 1 or gap < distance or
                  (ratio and -20*math.log10(abs(ratio)) < separation))
        if failed:
            if not active:
                ranges.append(dict(first_hz=f, last_hz=f, samples=0))
            ranges[-1]["last_hz"] = f
            ranges[-1]["samples"] += 1
            count += 1
        active = bool(failed)
        if not i:
            continue
        start, _, _, last = trace[i-1]
        diff = ratio-last
        if diff and min(gap, abs(1+last)) >= distance:
            t = -(((1+last)/diff).real)
            if 0 < t < 1:
                d = abs(1+last+t*diff)
                if d < min(distance, gap, abs(1+last)) and (not chord or d < chord["distance"]):
                    chord = dict(first_hz=start, last_hz=f, distance=d)
    incomplete = chord is not None
    return dict(max_ratio=describe(peak), closest=describe(closest), violations=count,
                failed_ranges=ranges, refine_interval=chord, incomplete=incomplete,
                sampled_status="over" if count else "unconfirmed" if incomplete else "within")


def analyze(args):
    if not math.isfinite(args.min_separation_db) or args.min_separation_db < 0:
        raise ValueError("Expected nonnegative impedance separation in dB")
    if not math.isfinite(args.min_distance) or args.min_distance <= 0:
        raise ValueError("Expected positive minimum distance from -1")
    traces = load(args.file)
    cases = {key: screen(trace, args.min_separation_db, args.min_distance)
             for key, trace in traces.items() if not args.case or key in args.case}
    if args.case and set(args.case) != set(cases):
        raise ValueError(f"Available cases: {list(traces)}")
    trace = next(iter(traces.values()))
    incomplete = any(c["incomplete"] for c in cases.values())
    failed = [key for key, c in cases.items() if c["violations"]]
    return dict(frequency_hz=[r[0] for r in trace], samples=len(trace), first_hz=trace[0][0], last_hz=trace[-1][0],
                max_frequency_ratio=max(b[0]/a[0] for a, b in zip(trace, trace[1:])),
                min_separation_db=args.min_separation_db, min_distance=args.min_distance,
                cases=cases, failed=failed, incomplete=incomplete,
                sampled_status="over" if failed else "unconfirmed" if incomplete else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, help="CSV or ngspice .cir writing a named trace.dat")
    p.add_argument("--case", action="append", help="Select a source impedance, repeatable")
    p.add_argument("--min-separation-db", type=float, required=True)
    p.add_argument("--min-distance", type=float, required=True)
    try:
        result = analyze(p.parse_args())
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return {"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0)
    except (OSError, ValueError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
