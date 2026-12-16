# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "sexpdata"]
# ///
"""Fit transverse glass-weave delay modulation from offset straight-pair coupons."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

from weave import analyze as predict, pair
from weave_plot import export_svg


def read(path):
    samples = {"x": [], "y": []}
    fields = ("axis", "split", "length_mm", "p_mm", "n_mm", "skew_ps")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if any((reader.fieldnames or []).count(k) != 1 for k in fields):
            raise ValueError("Require unique columns " + ",".join(fields))
        for line, row in enumerate(reader, 2):
            axis, split = (row[k].strip() for k in fields[:2])
            if axis not in samples or split not in ("fit", "check"):
                raise ValueError(f"Row {line}: expected x or y, fit or check")
            length, p, n, skew = values = [float(row[k]) for k in fields[2:]]
            if not all(map(math.isfinite, values)) or length <= 0:
                raise ValueError(f"Row {line}: use finite values and positive length")
            samples[axis].append((line, split, length, p, n, skew))
    return samples


def design(length, p, n, pitch):
    # Trig differences in midpoint form. An integer pitch spacing gives no sensitivity.
    separation = math.remainder(n-p, pitch)
    delta = math.pi*separation/pitch
    center = math.tau*math.remainder(p, pitch)/pitch + delta
    scale = 2*length*math.sin(delta)
    return [1., -scale*math.sin(center), scale*math.cos(center)]


def fit(rows, pitch):
    if pitch <= 0:
        raise ValueError("Use positive pitches")
    training = [r for r in rows if r[1] == "fit"]
    checks = [r for r in rows if r[1] == "check"]
    report = dict(pitch_mm=pitch, fit_count=len(training), check_count=len(checks),
                  rank=0, amplitude_ps_mm=None, offset_ps=None, max_check_error_ps=None)
    if not training:
        return dict(report, issue="No fit data")
    # Normalize by a physical length rather than column norms: near-blind spacings
    # should remain visible in the singular values even if all samples are similar.
    length_scale = max(r[2] for r in training)
    x = np.array([design(*r[2:5], pitch) for r in training])
    x[:, 1:] /= length_scale
    y = np.array([r[5] for r in training])
    beta, _, rank, singular = np.linalg.lstsq(x, y, rcond=1e-12)
    report.update(rank=int(rank), singular_values=singular.tolist(), length_scale_mm=length_scale)
    if rank < 3:
        return dict(report, issue="Need independent offsets and sensitivity to both quadratures")
    residual = y - x @ beta
    offset, a, b = beta / [1, length_scale, length_scale]
    report.update(offset_ps=float(offset), amplitude_ps_mm=math.hypot(a, b),
                  phase_deg=math.degrees(math.atan2(-b, a)),
                  condition=float(singular[0]/singular[-1]),
                  fit_rms_ps=float(np.sqrt(np.mean(residual**2))), checks=[])
    sensitive = 0
    for line, _, length, p, n, observed in checks:
        _, u, v = design(length, p, n, pitch)
        if math.hypot(u, v) > 1e-12*length:
            sensitive += 1
        prediction = float(offset + a*u + b*v)
        report["checks"].append(dict(line=line, predicted_ps=prediction, observed_ps=observed,
                                     error_ps=observed-prediction))
    report["sensitive_checks"] = sensitive
    if checks:
        report["max_check_error_ps"] = max(abs(r["error_ps"]) for r in report["checks"])
    if not sensitive:
        report["issue"] = "No held-out data sensitive to modulation"
    return report


def target(cfg, name, selected, layer):
    if selected is not None:
        if selected not in cfg.get("pairs", {}):
            raise ValueError(f"Unknown pair: {selected}")
        scope = {**cfg, **cfg["pairs"][selected]}
        affected = [selected]
    else:
        scope = cfg
        affected = [key for key, spec in cfg.get("pairs", {}).items() if "cases" not in spec]
        if "pairs" in cfg and not affected:
            raise ValueError("No pair inherits panel cases. Select an explicit --pair")
    case = scope["cases"][name]
    if "layers" in case:
        if layer not in case["layers"]:
            raise ValueError("Choose a modeled --layer for the coupon")
        material = case["layers"][layer]
    else:
        if layer is not None and layer != scope.get("layer"):
            raise ValueError("Coupon layer differs from the selected configuration")
        material = case

    def apply(updated):
        changed = dict(case, layers={**case["layers"], layer: updated}) if "layers" in case else updated
        cases = {**scope["cases"], name: changed}
        if selected is None:
            return dict(cfg, cases=cases)
        override = dict(cfg["pairs"][selected], cases=cases)
        return dict(cfg, pairs={**cfg["pairs"], selected: override})

    return material, affected, apply


def analyze(cfg, samples, name, limit, selected=None, layer=None, board=None):
    case, affected, apply = target(cfg, name, selected, layer)
    pitches = pair(case["pitch_mm"])
    axes = {k: fit(samples[k], pitch) for k, pitch in zip("xy", pitches)}
    errors = [row["max_check_error_ps"] for row in axes.values() if row["max_check_error_ps"] is not None]
    incomplete = any("issue" in row for row in axes.values())
    over = bool(errors and max(errors) > limit)
    status = "over" if over else "unconfirmed" if incomplete else "within"
    result = dict(case=name, axes=axes, incomplete=incomplete, sampled_status=status,
                  max_error_ps=limit, max_check_error_ps=max(errors, default=None), prediction=None)
    if "pairs" in cfg:
        result.update(target_pairs=affected, applied_pairs=[])
    if layer is not None:
        result["layer"] = layer
    if all(row["rank"] == 3 for row in axes.values()):
        # Only the calibrated amplitude transfers. Phase and fixture offsets belong to the coupons.
        updated = dict(case, amplitude_ps_mm=[axes[k]["amplitude_ps_mm"] for k in "xy"])
        result["calibrated_case"] = updated
        if status == "within":
            calibrated = apply(updated)
            if board is None:
                result["prediction"] = predict(calibrated)
            else:
                from kicad_weave import evaluate
                result["prediction"] = evaluate(board, calibrated)
            if "pairs" in cfg:
                result["applied_pairs"] = affected
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("coupons", type=Path)
    p.add_argument("--pair", help="Calibrate one named pair, preserving other panel cases")
    p.add_argument("--layer", help="Copper layer for a multilayer case")
    p.add_argument("--board", type=Path, help="Read centerlines from this KiCad PCB")
    p.add_argument("--svg", type=Path, help="Export a chart when the calibration passes")
    p.add_argument("--case", required=True, help="Case in weave.json to calibrate")
    p.add_argument("--max-error-ps", required=True, type=float, help="Maximum absolute held-out residual")
    a = p.parse_args()
    if not 0 <= a.max_error_ps < math.inf:
        p.error("Use a finite nonnegative error limit")
    try:
        cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
        board = None
        sources = [a.config, a.coupons]
        if a.board:
            import sexpdata
            sources.append(a.board)
            try:
                board = sexpdata.loads(a.board.read_text(encoding="utf-8-sig"))
            except (AssertionError, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
                raise ValueError("Expected a KiCad board") from exc
        report = analyze(cfg, read(a.coupons), a.case, a.max_error_ps, a.pair, a.layer, board)
        if report["prediction"] is not None:
            export_svg(a.svg, report["prediction"], *sources)
        elif a.svg:
            print("No validated prediction. SVG left unchanged.", file=sys.stderr)
        print(json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False))
    except (ValueError, ArithmeticError, KeyError, IndexError, TypeError, AttributeError, OSError, csv.Error,
            np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    return {"within": 0, "unconfirmed": 3, "over": 1}[report["sampled_status"]]


if __name__ == "__main__":
    raise SystemExit(main())
