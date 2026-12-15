"""Extract all observed classical margins of a scalar negative-feedback loop (1+L)."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile


def simulate(deck):
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(["ngspice", "-n", "-b", deck.resolve()], cwd=tmp,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        trace = Path(tmp, "trace.dat")
        if result.returncode or not trace.exists() or "Error:" in result.stdout:
            raise ValueError(result.stdout)
        return [line.split() for line in trace.read_text().splitlines() if line.strip()]


def load(args):
    if args.file.suffix.lower() == ".cir":
        rows = simulate(args.file)
    else:
        with args.file.open(encoding="utf-8-sig", newline="") as stream:
            rows = [[row[k] for k in args.columns] for row in csv.DictReader(stream)]
    samples = []
    previous = 0
    for row in rows:
        f, gain, phase = map(float, row)
        if not all(map(math.isfinite, (f, gain, phase))) or f <= previous:
            raise ValueError("Expected finite measurements and increasing positive Hz")
        if args.ratio == "A/B":
            gain, phase = -gain, -phase
        if args.ratio != "L":
            phase += 180
        if samples and not args.unwrapped:
            diff = math.remainder(phase-samples[-1][2], 360)
            if abs(diff) == 180:
                raise ValueError(f"Ambiguous 180 degree interval at {f} Hz: refine or supply unwrapped phase")
            phase = samples[-1][2] + diff
        samples.append((f, gain, phase))
        previous = f
    if len(samples) < 2:
        raise ValueError("Expected at least two measurements")
    return samples


def events(samples, axis, target):
    """Count an exact sample once. Collapse a plateau to its two ends."""
    for i, row in enumerate(samples):
        here = row[axis]
        if here == target:
            before = samples[i-1][axis] if i else None
            after = samples[i+1][axis] if i+1 < len(samples) else None
            if before == target == after:
                continue
            if before == target or after == target:
                direction = "plateau"
            elif before is None or after is None:
                direction = "edge"
            elif (before-target)*(after-target) > 0:
                direction = "touch"
            else:
                direction = "rising" if after > before else "falling"
            yield row[0], row[3-axis], direction
        if i == 0:
            continue
        left = samples[i-1]
        if min(left[axis], here) < target < max(left[axis], here):
            t = (target-left[axis])/(here-left[axis])
            f = left[0] * (row[0]/left[0])**t
            other = left[3-axis] + t*(row[3-axis]-left[3-axis])
            yield f, other, "rising" if here > left[axis] else "falling"


def evaluate(samples, pm_min, gm_min):
    unity, negative = [], []
    for f, phase, direction in events(samples, 1, 0):
        pm = phase % 360 - 180
        unity.append(dict(hz=f, phase_deg=phase, pm_deg=180 if pm == -180 else pm,
                          direction=direction))
    phase = [row[2] for row in samples]
    for k in range(math.ceil((min(phase)-180)/360), math.floor((max(phase)-180)/360)+1):
        target = 180 + 360*k
        for f, gain, direction in events(samples, 2, target):
            negative.append(dict(hz=f, phase_deg=target, gain_db=gain, gm_db=-gain,
                                 direction=direction))
    negative.sort(key=lambda r: r["hz"])
    pm = min((r["pm_deg"] for r in unity), default=None)
    gm = min((r["gm_db"] for r in negative), default=None)
    checks = [(pm, pm_min, unity), (gm, gm_min, negative)]
    requested = [(v, bound, rows) for v, bound, rows in checks if bound is not None]
    status = "unrated"
    if requested:
        status = "within"
        if any(not rows or any(r["direction"] in ("edge", "plateau", "touch") for r in rows)
               for _, _, rows in requested):
            status = "unconfirmed"
        if any(v is not None and v < bound for v, bound, _ in requested):
            status = "below"
    return dict(samples=len(samples), first_hz=samples[0][0], last_hz=samples[-1][0],
                max_frequency_ratio=max(b[0]/a[0] for a, b in zip(samples, samples[1:])),
                unity_gain=unity, negative_real_axis=negative,
                min_pm_deg=pm, min_gm_db=gm, required_pm_deg=pm_min, required_gm_db=gm_min,
                sampled_status=status)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path, help="CSV sweep or ngspice .cir with wrdata")
    p.add_argument("--ratio", choices=["L", "B/A", "A/B"], default="L",
                   help="Input convention when L = -(B/A), default L")
    p.add_argument("--columns", nargs=3, default=["hz", "gain_db", "phase_deg"])
    p.add_argument("--unwrapped", action="store_true", help="Use continuously unwrapped input phase")
    p.add_argument("--min-pm-deg", type=float)
    p.add_argument("--min-gm-db", type=float)
    args = p.parse_args()
    try:
        if any(v is not None and not math.isfinite(v) for v in (args.min_pm_deg, args.min_gm_db)):
            p.error("Limits must be finite")
        report = evaluate(load(args), args.min_pm_deg, args.min_gm_db)
        report.update(file=args.file.name, ratio=args.ratio, phase_input="continuous" if args.unwrapped else "wrapped")
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))
    return {"unconfirmed": 3, "below": 1}.get(report["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
