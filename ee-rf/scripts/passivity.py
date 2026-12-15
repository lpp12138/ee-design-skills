# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Check coherent power gain, reciprocity and losslessness at sampled Touchstone frequencies."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import skrf


def waves(values):
    return [dict(port=i, real=float(v.real), imag=float(v.imag), power=float(abs(v)**2),
                 phase_deg=float(np.angle(v, deg=True)) if abs(v) > 1e-12 else None)
            for i, v in enumerate(values, 1)]


def analyze(args):
    net = skrf.Network(str(args.file))
    if not len(net.f) or not all(np.isfinite(v).all() for v in (net.s, net.z0, net.f)):
        raise ValueError("Expected finite network data")
    if net.f[0] < 0 or np.any(np.diff(net.f) <= 0):
        raise ValueError("Expected increasing nonnegative frequencies")
    if np.any(net.z0.imag != 0) or np.any(net.z0.real <= 0) or np.any(net.z0 != net.z0[0]):
        raise ValueError("Use fixed positive real reference impedances per port")
    if np.any(net.port_modes != "S"):
        raise ValueError("Use the original single-ended port data")
    lo = net.f[0] if args.lo is None else args.lo
    hi = net.f[-1] if args.hi is None else args.hi
    if not net.f[0] <= lo <= hi <= net.f[-1]:
        raise ValueError("Requested band must be inside the measured sweep")
    mask = (net.f >= lo) & (net.f <= hi)
    if not mask.any():
        raise ValueError("No frequency samples in band")
    freq, s = net.f[mask], net.s[mask]
    # Vectors are only needed for the peak. Avoid storing two full sweeps of singular vectors.
    sigma = np.linalg.svd(s, compute_uv=False)
    power = sigma[:, 0]**2
    one_port = np.sum(abs(s)**2, axis=1).max(axis=1)
    lossless = np.maximum(abs(power-1), abs(sigma[:, -1]**2-1))
    reciprocal = np.max(abs(s-s.transpose(0, 2, 1)), axis=(1, 2))
    limits = dict(power_ratio=1+args.power_tolerance, reciprocity=args.max_reciprocity,
                  lossless=args.max_lossless)
    metrics = dict(power_ratio=power, reciprocity=reciprocal, lossless=lossless)
    failures = np.zeros(freq.shape, dtype=bool)
    tests = {}
    for key, values in metrics.items():
        bound = limits[key]
        if bound is not None and (not math.isfinite(bound) or bound < 0):
            raise ValueError("Expected finite nonnegative tolerances")
        i = int(np.argmax(values))
        failed = values > bound if bound is not None else None
        if failed is not None:
            failures |= failed
        tests[key] = dict(maximum=float(values[i]), at_hz=float(freq[i]), limit=bound,
                          violations=int(failed.sum()) if failed is not None else None)
    k = int(np.argmax(power))
    drive = np.linalg.svd(s[k])[2][0].conj()
    # Fix arbitrary overall phase using the strongest input, preserving relative phases.
    pivot = int(np.argmax(abs(drive)))
    drive *= np.exp(-1j*np.angle(drive[pivot]))
    witness = dict(hz=float(freq[k]), reference_port=pivot+1, inputs=waves(drive),
                   outputs=waves(s[k] @ drive), single_port_max=float(one_port[k]))
    result = dict(file=args.file.name, ports=net.nports, z0_ohm=net.z0[0].real.tolist(),
                  samples=len(freq), first_hz=float(freq[0]), last_hz=float(freq[-1]),
                  max_gap_hz=float(np.diff(freq).max()) if len(freq)>1 else None,
                  max_sigma=float(sigma[k, 0]), max_single_port_ratio=float(one_port.max()),
                  raw_excess_samples=int((power > 1).sum()), tests=tests, worst_drive=witness,
                  violations=int(failures.sum()), failed_hz=freq[failures].tolist(),
                  sampled_status="over" if failures.any() else "within")
    if args.trace:
        result["points"] = [dict(hz=float(f), single_port_ratio=float(one_port[j]),
                                 **{key: float(v[j]) for key, v in metrics.items()})
                            for j, f in enumerate(freq)]
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--lo", type=float, help="Lower band edge, Hz")
    p.add_argument("--hi", type=float, help="Upper band edge, Hz")
    p.add_argument("--power-tolerance", type=float, default=1e-12, help="Allowed power ratio excess above 1")
    p.add_argument("--max-reciprocity", type=float, help="Require max |Sij-Sji| at most this value")
    p.add_argument("--max-lossless", type=float, help="Require spectral norm of S^H S - I at most this value")
    p.add_argument("--trace", action="store_true", help="Include per-frequency metrics")
    args = p.parse_args()
    if args.power_tolerance < 0:
        p.error("Expected nonnegative power tolerance")
    try:
        report = analyze(args)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    raise SystemExit(int(bool(report["violations"])))
