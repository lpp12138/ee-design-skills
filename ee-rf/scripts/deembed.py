# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Remove known two-port fixtures from a measured S2P and check re-embedding."""
import argparse
import json
from pathlib import Path

import numpy as np
import skrf

from cascade import aligned, export, loss, options, summarize


def strip_left(m, a, freq):
    """Solve M = A ** X directly in S, even if X has a transmission zero."""
    p, q, r, s = a.reshape(-1, 4).T
    u, v, w, z = m.reshape(-1, 4).T
    t = u - p
    d = q*r + s*t
    bad = np.flatnonzero((q == 0) | (r == 0) | (abs(d) < 1e-14))
    if bad.size:
        raise ValueError(f"Singular fixture removal at {freq[bad[0]]:g} Hz")
    x = np.stack((t/d, v*r/d, w*q/d, z-s*v*w/d), axis=-1).reshape(m.shape)
    # Complex Jacobian d vec(X)/d vec(M), row-major [11,12,21,22].
    jac = np.zeros((len(m), 4, 4), complex)
    jac[:, 0, 0] = q*r/d**2
    jac[:, 1, 0], jac[:, 1, 1] = -s*v*r/d**2, r/d
    jac[:, 2, 0], jac[:, 2, 2] = -s*w*q/d**2, q/d
    jac[:, 3, 0], jac[:, 3, 1] = s*s*v*w/d**2, -s*w/d
    jac[:, 3, 2], jac[:, 3, 3] = -s*v/d, 1
    return x, jac


def analyze(a):
    nets, stages, f, z0 = aligned(a)
    measured = nets[0]
    left = nets[1] if a.left else None
    right = nets[-1] if a.right else None
    split = None
    if a.thru:
        from skrf.calibration.deembedding import IEEEP370_SE_NZC_2xThru
        if len(f) < 2 or f[0] <= 0 or not np.allclose(f, f[0]*np.arange(1, len(f)+1), rtol=1e-9):
            raise ValueError("2xThru needs a harmonic sweep starting at one frequency step")
        dm = IEEEP370_SE_NZC_2xThru(dummy_2xthru=nets[1], z0=z0)
        left, right = dm.s_side1, dm.s_side2.flipped()
        split = float(abs(skrf.network.cascade(left, right).s-nets[1].s).max())
    dut = measured.copy()
    jac = np.broadcast_to(np.eye(4), (len(f), 4, 4))
    if left is not None:
        dut.s, jac = strip_left(dut.s, left.s, f)
    if right is not None:
        # Reverse both ports and then undo the permutation on both Jacobian axes.
        x, j = strip_left(dut.s[:, ::-1, ::-1], right.s[:, ::-1, ::-1], f)
        dut.s = x[:, ::-1, ::-1]
        jac = j[:, ::-1, ::-1] @ jac
    gain = np.linalg.svd(jac, compute_uv=False)[:, 0]
    reconstructed = dut
    if left is not None:
        reconstructed = skrf.network.cascade(left, reconstructed)
    if right is not None:
        reconstructed = skrf.network.cascade(reconstructed, right)
    residual = abs(reconstructed.s-measured.s).max(axis=(1, 2))
    if not np.isfinite(residual).all() or not np.isfinite(gain).all():
        raise ValueError("Nonfinite residual or measurement sensitivity")
    report = summarize(dut, a)
    if split is not None:
        report["thru_split_max_residual"] = split
    report.update(z0_ohm=z0, samples=len(f), inputs=dict(zip(a.roles, stages)),
                  measured_il_db=loss(measured.s[:, 1, 0]).tolist(),
                  max_residual=float(residual.max()), residual_at_hz=float(f[residual.argmax()]),
                  max_noise_gain=float(gain.max()), noise_gain_at_hz=float(f[gain.argmax()]),
                  noise_gain=gain.tolist(), residual=residual.tolist())
    export(dut, a, z0, stages)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("measured", type=Path, help="Complete measured two-port")
    for side in ("left", "right"):
        p.add_argument("--"+side, type=Path, help="Fixture oriented along the complete path")
        p.add_argument("--flip-"+side, action="store_true", help="Swap fixture ports before removal")
    p.add_argument("--thru", type=Path, help="Estimate both fixtures from a harmonic 2xThru sweep")
    options(p)
    a = p.parse_args()
    a.files, a.roles, a.reverse = [a.measured], ["measured"], []
    for side in ("left", "right"):
        path = getattr(a, side)
        flip = getattr(a, "flip_"+side)
        if path:
            a.files.append(path)
            a.roles.append(side)
            if flip:
                a.reverse.append(len(a.files))
        elif flip:
            p.error(f"--flip-{side} requires --{side}")
    if a.thru:
        if a.left or a.right or a.lo is not None or a.hi is not None or a.interpolate:
            p.error("Use --thru with complete aligned sweeps and no separate fixtures")
        a.files.append(a.thru)
        a.roles.append("thru")
    if len(a.files) == 1:
        p.error("Provide --left, --right or --thru")
    try:
        with np.errstate(divide="raise", invalid="raise", over="raise"):
            report = analyze(a)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return int(report["sampled_status"] == "over")
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
