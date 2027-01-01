# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Cascade ordered two-port Touchstone files on a common real reference impedance."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np
import skrf


MARKER = "! ee-design-skills interpolated_hz "


def interpolated(path, frequencies):
    marked = set()
    with Path(path).open(encoding="latin1") as stream:
        for line in stream:
            if line.startswith(MARKER):
                marked.add(float(line[len(MARKER):]))
    if marked and not marked.issubset(frequencies):
        raise ValueError("Interpolation metadata does not match the Touchstone grid")
    return marked


def load(paths, reverse, ports=None):
    if not paths or not set(reverse) <= set(range(1, len(paths)+1)):
        raise ValueError("Supply stages and valid one-based reverse indices")
    nets = []
    for i, path in enumerate(paths, 1):
        net = skrf.Network(str(path))
        expected = ports[i-1] if ports else 2
        if net.nports != expected or not len(net.f):
            raise ValueError(f"{path}: expected a nonempty {expected}-port")
        if not all(np.isfinite(x).all() for x in (net.s, net.f, net.z0)):
            raise ValueError(f"{path}: nonfinite network data")
        if net.f[0] < 0 or np.any(np.diff(net.f) <= 0):
            raise ValueError(f"{path}: expected strictly increasing nonnegative frequencies")
        if not nets:
            z0 = float(net.z0[0, 0].real)
        if z0 <= 0 or not np.all(net.z0 == z0):
            raise ValueError(f"{path}: use the same constant positive real Z0 on all ports")
        if i in reverse:
            net.flip()
        nets.append(net)
    return nets, z0


def grid(nets, a):
    lo = a.lo if a.lo is not None else min(n.f[0] for n in nets)
    hi = a.hi if a.hi is not None else max(n.f[-1] for n in nets)
    if not np.isfinite([lo, hi]).all() or lo > hi:
        raise ValueError("Expected finite lo <= hi in Hz")
    if any(lo < n.f[0] or hi > n.f[-1] for n in nets):
        raise ValueError("Band not covered by all stages. Specify --lo and --hi inside every sweep")
    points = np.unique(np.concatenate([[lo, hi], *(n.f for n in nets)]))
    return points[(points >= lo) & (points <= hi)]


def loss(s):
    return -20*np.log10(np.maximum(np.abs(s), 1e-15))


def aligned(a):
    if len(a.files) < 2:
        raise ValueError('Supply at least two stages')
    return align_networks(a.files, a.reverse, a)


def align_networks(paths, reverse, a, ports=None):
    nets, z0 = load(paths, reverse, ports)
    f = grid(nets, a)
    stages = []
    selected = []
    for index, net in enumerate(nets, 1):
        inherited = interpolated(paths[index-1], net.f)
        present = np.isin(f, net.f)
        missing = int((~present).sum())
        if missing:
            if not a.interpolate:
                raise ValueError("Grid mismatch. Align measurements or explicitly enable --interpolate")
            net = net.interpolate(f, coords="cart", kind="linear")
        else:
            net = net[np.searchsorted(net.f, f)]
        present &= ~np.isin(f, list(inherited))
        stages.append(dict(file=paths[index-1].name, source_path=str(paths[index-1]),
                           reversed=index in reverse,
                           interpolated=int((~present).sum()), interpolated_hz=f[~present].tolist()))
        selected.append(net)
    return selected, stages, f, z0


def summarize(total, a):
    f = total.f
    if not np.isfinite(total.s).all():
        raise ValueError("Nonfinite cascade result")
    il = loss(total.s[:, 1, 0])
    rl1, rl2 = loss(total.s[:, 0, 0]), loss(total.s[:, 1, 1])
    metrics = {}
    failed = False
    for name, values, limit, sign in [
        ("insertion_loss", il, a.max_il_db, -1),
        ("input_return_loss", rl1, a.min_input_rl_db, 1),
        ("output_return_loss", rl2, a.min_output_rl_db, 1),
    ]:
        i = int(np.argmin(sign * values))
        row = dict(worst_db=float(values[i]), at_hz=float(f[i]), limit_db=limit)
        if limit is not None:
            if not np.isfinite(limit) or abs(limit) >= 300:
                raise ValueError("Expected a finite limit strictly between -300 and 300 dB")
            row.update(margin_db=float(sign*(values[i]-limit)),
                       violations=int(np.sum(sign*(values-limit) < 0)))
            failed |= row["violations"] > 0
        metrics[name] = row
    rated = any(m["limit_db"] is not None for m in metrics.values())
    return dict(**metrics, sampled_status="over" if failed else "within" if rated else "unrated",
                hz=f.tolist(), insertion_loss_db=il.tolist(), input_rl_db=rl1.tolist(),
                output_rl_db=rl2.tolist())


def export(total, a, z0, stages):
    f = total.f
    if a.export:
        if a.export.suffix.lower() != ".s2p" or a.export.resolve() in [p.resolve() for p in a.files]:
            raise ValueError("Choose a separate .s2p output")
        # Write conventional two-port column order S11, S21, S12, S22 in Hz.
        a.export.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=a.export.parent) as folder:
            output = Path(folder, "chain.s2p")
            with output.open("w", encoding="ascii") as stream:
                print("# Hz S RI R", z0, file=stream)
                for freq in sorted({x for stage in stages for x in stage["interpolated_hz"]}):
                    print(MARKER + str(freq), file=stream)
                for freq, s in zip(f, total.s):
                    print(freq, *(v for z in s.T.flat for v in (z.real, z.imag)), file=stream)
            output.replace(a.export)


def analyze(a):
    nets, stages, f, z0 = aligned(a)
    total = None
    summed = np.zeros(len(f))
    correction = np.zeros(len(f))
    for index, net in enumerate(nets, 1):
        summed += loss(net.s[:, 1, 0])
        if total is None:
            total = net
        else:
            denominator = 1 - total.s[:, 1, 1]*net.s[:, 0, 0]
            if np.any(abs(denominator) < 1e-12):
                raise ValueError(f"Singular junction before stage {index}")
            correction += 20*np.log10(abs(denominator))
            total = skrf.network.cascade(total, net)
    peak = int(np.argmax(np.abs(correction)))
    report = dict(z0_ohm=z0, stages=stages, samples=len(f), **summarize(total, a),
                  largest_correction_db=float(correction[peak]), correction_at_hz=float(f[peak]),
                  summed_loss_db=summed.tolist(), mismatch_correction_db=correction.tolist())
    export(total, a, z0, stages)
    return report


def options(p):
    p.add_argument("--lo", type=float, help="Lower band edge in Hz")
    p.add_argument("--hi", type=float, help="Upper band edge in Hz")
    p.add_argument("--interpolate", action="store_true", help="Linear complex interpolation, no extrapolation")
    p.add_argument("--max-il-db", type=float)
    p.add_argument("--min-input-rl-db", type=float)
    p.add_argument("--min-output-rl-db", type=float)
    p.add_argument("--export", type=Path, help="Write combined .s2p")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("files", nargs="+", type=Path, help="S2P stages from source to load")
    p.add_argument("--reverse", type=int, action="append", default=[], help="Flip stage N, one-based")
    options(p)
    args = p.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return int(report["sampled_status"] == "over")
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
