# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Fit a three-term one-port error model and validate it on separate standards."""
import argparse
from itertools import combinations
import json
import math
from pathlib import Path
import tempfile

import numpy as np

from cascade import load
from feed import rl
from transducer import wave
from standard import generate


def repeatability(group, values, reference):
    n = len(values)
    center = sum(values)/n
    row = dict(check=group["check"], count=n, min_connections=group["minimum"],
               limit=group["limit"], center=wave(center), bias=abs(center-reference),
               span=None, std=None, files=[], incomplete=n < group["minimum"])
    row["connections"] = [dict(file=name, gamma=wave(g), error=abs(g-reference))
                          for name, g in zip(group["files"], values)]
    if n > 1:
        i, j = max(combinations(range(n), 2), key=lambda pair: abs(values[pair[0]]-values[pair[1]]))
        row.update(span=abs(values[i]-values[j]),
                   std=math.sqrt(math.fsum(abs(g-center)**2 for g in values)/(n-1)),
                   files=[group["files"][i], group["files"][j]])
    row["over"] = row["span"] is not None and row["span"] > row["limit"]
    return row


def solve(hz, values, count, tolerance, limit, max_condition, groups):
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
    if groups:
        stats = [repeatability(group, [corrected[j] for j in group["indices"]],
                               complex(models[group["indices"][0]])) for group in groups]
        row["repeatability"] = stats
        if any(r["over"] for r in stats):
            return dict(row, reason="connection_span", status="over")
    if row["max_check_error"] > tolerance:
        return dict(row, reason="check_error", status="over")
    if groups and any(r["incomplete"] for r in stats):
        return dict(row, reason="insufficient_connections")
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
    columns, measured, models = ["dut"], [paths[0]], {}
    for role, pairs in (("standard", standards), ("check", checks)):
        for j, pair in enumerate(pairs, 1):
            prefix = f"{role}_{j}_"
            if ("ideal" in pair) == ("model" in pair):
                raise ValueError("Choose one of ideal S1P or model")
            if "model" in pair:
                models[prefix+"ideal"] = pair["model"]
            else:
                paths.append(path.parent/pair["ideal"])
                names.append(prefix+"ideal")
            columns.extend((prefix+"ideal", prefix+"measured"))
            paths.append(path.parent/pair["measured"])
            measured.append(paths[-1])
            names.append(prefix+"measured")
    # Remates share the same reference, including model-based definitions.
    groups = []
    for j, check in enumerate(checks, 1):
        if not {"remates", "max_span", "min_connections"}.intersection(check):
            continue
        extras = check.get("remates", [])
        minimum, span = check.get("min_connections", 2), check["max_span"]
        if (not isinstance(extras, list) or type(minimum) is not int or minimum < 2
                or type(span) not in (float, int) or not np.isfinite(span) or span < 0):
            raise ValueError("Check remates, min_connections and max_span")
        index = len(standards)+j-1
        group = dict(check=j, minimum=minimum, limit=span, indices=[index], files=[check["measured"]])
        groups.append(group)
        for k, name in enumerate(extras, 2):
            group["indices"].append(len(columns)//2)
            group["files"].append(name)
            columns.extend([columns[2*index+1], f"check_{j}_connection_{k}"])
            paths.append(path.parent/name)
            measured.append(paths[-1])
            names.append(f"check_{j}_connection_{k}")
    if len({(p.stat().st_dev, p.stat().st_ino) for p in measured}) != len(measured):
        raise ValueError("Use distinct measurement records for the standards, checks and DUT")
    nets, z0 = load(paths, [], [1]*len(paths))
    freqs = nets[0].f
    if any(not np.array_equal(n.f, freqs) for n in nets):
        raise ValueError("Use identical frequency grids, without interpolation")
    data = {name: net.s[:, 0, 0] for name, net in zip(names, nets)}
    for name, model in models.items():
        data[name] = list(generate(model, freqs, z0))
    traces = np.column_stack([data[k] for k in columns])
    points = [solve(f, values, len(standards), tol, limit, bound, groups)
              for f, values in zip(freqs, traces)]
    pairs = [dict(hz=r["hz"], check=g["check"], files=g["files"], span=g["span"],
                  limit=g["limit"], margin=g["limit"]-g["span"])
             for r in points for g in r.get("repeatability", []) if g["span"] is not None]
    worst = max(pairs, key=lambda pair: pair["span"], default=None)
    tightest = min(pairs, key=lambda pair: pair["margin"], default=None)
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
    criteria = dict(max_error=tol, min_rl_db=limit, max_condition=bound,
                    connections=[dict(check=g["check"], min_connections=g["minimum"],
                                      max_span=g["limit"]) for g in groups])
    # Save the actual definitions on the sweep, independent of where the files live.
    references = {name: [[float(g.real), float(g.imag)] for g in data[name]]
                  for name in names if name.endswith("_ideal")}
    return dict(models=models, criteria=criteria, references=references,
                worst_pair=worst, worst_margin_pair=tightest, max_span=worst["span"] if worst else None,
                points=points, z0_ohm=z0, frequency_hz=[r["hz"] for r in valid],
                inputs={k: dict(file=p.name, source_path=str(p), interpolated_hz=[]) for k, p in zip(names, paths)},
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
