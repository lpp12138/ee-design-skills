# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Fit a three-term one-port error model and validate it on separate standards."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np

from cascade import load
from feed import rl
from transducer import wave


def solve(hz, values, count, tolerance, limit, max_condition):
    raw = complex(values[0])
    models, readings = values[1::2], values[2::2]
    x, y = models[:count], readings[:count]
    row = dict(hz=float(hz), raw=wave(raw), raw_rl_db=rl(abs(raw)), status="unconfirmed")
    # m = D + T*g/(1-S*g) gives (T-D*S)*g + D + S*m*g = m.
    matrix = np.column_stack((x, np.ones_like(x), x*y))
    coeff, _, rank, singular = np.linalg.lstsq(matrix, y, rcond=None)
    if rank < 3:
        return dict(row, reason="rank_deficient")
    condition = float(singular[0]/singular[-1])
    row["condition"] = condition
    if condition > max_condition:
        return dict(row, reason="ill_conditioned")
    a, direct, source = map(complex, coeff)
    tracking = a+direct*source
    row.update(directivity=wave(direct), source_match=wave(source), tracking=wave(tracking))

    def invert(m):
        den = a+source*m
        if abs(den) <= np.finfo(float).eps*(abs(a)+abs(source*m)) or not tracking:
            return None
        return (m-direct)/den

    corrected = [invert(complex(m)) for m in readings]
    if None in corrected:
        return dict(row, reason="singular_standard")
    errors = [float(abs(g-ref)) for g, ref in zip(corrected, models)]
    row.update(max_fit_error=max(errors[:count]), check_errors=errors[count:],
               max_check_error=max(errors[count:]))
    if row["max_check_error"] > tolerance:
        return dict(row, reason="check_error", status="over")
    gamma = invert(raw)
    if gamma is None:
        return dict(row, reason="singular_dut")
    loss = rl(abs(gamma))
    return dict(row, gamma=wave(gamma), rl_db=loss, status="over" if loss < limit else "within")


def analyze(path, export):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    standards, checks = config["standards"], config["checks"]
    if not isinstance(standards, list) or len(standards) < 3 or not isinstance(checks, list) or not checks:
        raise ValueError("Supply at least three standards and one independent verification pair")
    tol, limit = config["max_error"], config["min_rl_db"]
    bound = config.get("max_condition", 1e8)
    if (not all(type(v) in (float, int) and np.isfinite(v) for v in (tol, limit, bound))
            or tol < 0 or not 0 <= limit < 300 or bound < 1):
        raise ValueError("Check max_error, min_rl_db and max_condition")
    paths = [path.parent/config["measured"]]
    names = ["dut"]
    for role, pairs in (("standard", standards), ("check", checks)):
        for j, pair in enumerate(pairs, 1):
            for key in ("ideal", "measured"):
                paths.append(path.parent/pair[key])
                names.append(f"{role}_{j}_{key}")
    measured = [paths[0], *paths[2::2]]
    if len({(p.stat().st_dev, p.stat().st_ino) for p in measured}) != len(measured):
        raise ValueError("Use distinct measurement records for the standards, checks and DUT")
    nets, z0 = load(paths, [], [1]*len(paths))
    freqs = nets[0].f
    if any(not np.array_equal(n.f, freqs) for n in nets):
        raise ValueError("Use identical frequency grids, without interpolation")
    points = [solve(f, values, len(standards), tol, limit, bound)
              for f, values in zip(freqs, np.column_stack([n.s[:, 0, 0] for n in nets]))]
    valid = [r for r in points if "gamma" in r]
    incomplete = len(valid) != len(points)
    failed = [r["hz"] for r in points if r["status"] == "over"]
    output = None
    if export:
        if export.suffix.lower() != ".s1p" or (export.exists() and any(export.samefile(p) for p in paths)):
            raise ValueError("Choose a separate .s1p output")
        if not incomplete:
            export.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=export.parent) as folder:
                tmp = Path(folder)/"corrected.s1p"
                with tmp.open("w", encoding="ascii") as out:
                    print("! Nominal one-port correction. See JSON for check residuals.", file=out)
                    print("# Hz S RI R", z0, file=out)
                    for r in points:
                        print(r["hz"], r["gamma"]["real"], r["gamma"]["imag"], file=out)
                tmp.replace(export)
            output = str(export)
    return dict(points=points, z0_ohm=z0, frequency_hz=[r["hz"] for r in valid],
                inputs={k: dict(file=p.name, interpolated_hz=[]) for k, p in zip(names, paths)},
                max_check_error=max((r["max_check_error"] for r in points if "max_check_error" in r), default=None),
                max_fit_error=max((r["max_fit_error"] for r in points if "max_fit_error" in r), default=None),
                worst_raw_db=min(r["raw_rl_db"] for r in points),
                worst_corrected_db=min((r["rl_db"] for r in valid), default=None),
                failed_hz=failed, exported=output, incomplete=incomplete,
                sampled_status="over" if failed else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(args.config, args.export)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, TypeError, ArithmeticError, OSError, KeyError, IndexError, AttributeError,
            np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
