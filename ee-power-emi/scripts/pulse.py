"""Simulate one raised-cosine load pulse on each lumped PDN in a pdn.py CSV."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile

from pdn import positive, read_cases


def netlist(branches, a, step):
    lines = ["Incremental PDN response, zero initial disturbance",
             ".options method=gear maxord=2 reltol=1e-6 abstol=1e-12 vntol=1e-9"]
    for i, (n, r, l, c) in enumerate(branches.values(), 1):
        # n independent identical series branches in parallel.
        lines.append(f"R{i} bus " + (f"r{i}" if l or c else "0") + f" {r/n}")
        if l:
            lines.append(f"L{i} r{i} " + (f"l{i}" if c else "0") + f" {l/n}")
        if c:
            node = f"l{i}" if l else f"r{i}"
            lines.append(f"C{i} {node} 0 {n*c}")
    # Each ramp has zero slope at both endpoints, even on an inductive feed.
    rise = f"min(time/{a.rise_ns*1e-9},1)"
    fall = f"min(max((time-{a.release})/{a.fall_ns*1e-9},0),1)"
    lines += ["Vsense bus sense 0", f"Bload sense 0 I={a.step_a/2}*(cos({math.pi}*{fall})-cos({math.pi}*{rise}))",
              ".control", "set wr_singlescale", "set numdgt=16",
              f"tran {step} {a.stop} 0 {step}", "wrdata trace.dat v(bus) i(Vsense)",
              "quit", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def simulate(deck, stop):
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "pulse.cir").write_text(deck)
        run = subprocess.run(["ngspice", "-n", "-b", "pulse.cir"], cwd=tmp,
                             capture_output=True, text=True)
        trace = Path(tmp, "trace.dat")
        if run.returncode or not trace.exists():
            raise ValueError((run.stderr or run.stdout)[-1200:])
        samples = []
        with trace.open() as stream:
            for line in stream:
                t, v, current = map(float, line.split())
                if not all(map(math.isfinite, (t, v, current))) or (samples and t <= samples[-1][0]):
                    raise ValueError("Invalid transient trace")
                samples.append((t, v * 1000, current))
        if len(samples) < 2 or not math.isclose(samples[-1][0], stop, rel_tol=1e-8):
            raise ValueError("Incomplete transient: " + run.stderr[-500:])
        return samples


def peaks(trace):
    tmin, low, _ = min(trace, key=lambda p: p[1])
    tmax, high, _ = max(trace, key=lambda p: p[1])
    return dict(droop_mv=max(0, -low), droop_at_s=tmin if low < 0 else None,
                overshoot_mv=max(0, high), overshoot_at_s=tmax if high > 0 else None, samples=len(trace))


def evaluate(branches, a, prefix):
    if not any(c is None for n, r, l, c in branches.values()):
        return dict(status="unconfirmed", reason="Missing DC feed")
    coarse = peaks(simulate(netlist(branches, a, a.step), a.stop))
    deck = netlist(branches, a, a.step/2)
    trace = simulate(deck, a.stop)
    result = peaks(trace)
    keys = ("droop_mv", "overshoot_mv")
    delta = max(abs(result[k]-coarse[k]) for k in keys)
    margin = min(getattr(a, k)-result[k] for k in keys)
    same_side = all((coarse[k] > getattr(a, k)) == (result[k] > getattr(a, k)) for k in keys)
    stable = delta <= a.tolerance_mv and same_side
    status = ("over" if margin < 0 else "within") if stable else "unconfirmed"
    result["loading"] = peaks([row for row in trace if row[0] < a.release])
    result["unloading"] = peaks([row for row in trace if row[0] >= a.release])
    result["peak_current_a"] = max(row[2] for row in trace)
    result.update(coarse=coarse, peak_change_mv=delta, margin_mv=margin, status=status)
    if prefix:
        prefix.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=prefix.parent) as tmp:
            out = Path(tmp, "trace")
            out.write_text(deck)
            out.replace(prefix.with_suffix(".cir"))
            with out.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["time_s", "voltage_v", "delta_current_a"])
                writer.writerows((t, a.rail_v+dv/1000, current) for t, dv, current in trace)
            out.replace(prefix.with_suffix(".csv"))
        result["export_prefix"] = str(prefix)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    for option in ("rail-v", "step-a", "rise-ns", "hold-us", "fall-ns", "observe-us",
                   "droop-mv", "overshoot-mv", "max-step-ns"):
        p.add_argument("--"+option, type=positive, required=True)
    p.add_argument("--tolerance-mv", type=positive, default=0.01)
    p.add_argument("--export-dir", type=Path, help="Write fine-step .cir and rail-compatible .csv")
    a = p.parse_args()
    a.release = a.rise_ns*1e-9 + a.hold_us*1e-6
    a.stop = a.release + a.fall_ns*1e-9 + a.observe_us*1e-6
    a.step = min(a.max_step_ns*1e-9, a.rise_ns*1e-9/20, a.fall_ns*1e-9/20,
                 a.hold_us*1e-6/20, a.observe_us*1e-6/20)
    try:
        cases = read_cases(a.csv)
        results = {}
        for i, (name, branches) in enumerate(cases.items(), 1):
            prefix = a.export_dir / f"pulse-{i}" if a.export_dir else None
            if prefix and prefix.with_suffix(".csv").resolve() == a.csv.resolve():
                raise ValueError("Export would overwrite the input CSV")
            results[name] = evaluate(branches, a, prefix)
        statuses = {row["status"] for row in results.values()}
        incomplete = "unconfirmed" in statuses
        status = "over" if "over" in statuses else "unconfirmed" if incomplete else "within"
        report = dict(cases=results, sampled_status=status, incomplete=incomplete,
                      coarse_step_s=a.step, fine_step_s=a.step/2, release_s=a.release, stop_s=a.stop,
                      settings={k: v for k, v in vars(a).items() if isinstance(v, float) and k not in ("step", "stop", "release")})
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
        return {"within": 0, "over": 1, "unconfirmed": 3}[status]
    except (ValueError, ArithmeticError, OSError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
