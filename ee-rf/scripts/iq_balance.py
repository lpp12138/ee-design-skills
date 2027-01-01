# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Estimate I/Q mismatch from one known signed baseband tone plus DC."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from iq import capture


def load(path, cfg):
    meta = None
    if not isinstance(cfg, dict):
        raise ValueError("Expected a configuration object")
    if "sigmf" in cfg:
        from iq_sigmf import read
        data, start, cfg, meta = read(path, cfg)
    else:
        data, start = capture(path)
    validate(cfg)
    return data, start, cfg, meta


def validate(cfg):
    if set(cfg)-{"sigmf"} != {"sample_rate_hz", "center_hz", "offset_hz", "min_irr_db",
                            "min_tone_v", "max_residual_pct", "ratio_error_pct"}:
        raise ValueError("Check IQ balance configuration fields")
    for key, value in cfg.items():
        if key != "sigmf" and (type(value) not in (int,float) or not math.isfinite(value)
                               or (key == "ratio_error_pct" and value < 0)
                               or (key not in ("offset_hz","ratio_error_pct") and value <= 0)):
            raise ValueError(f"Invalid {key}")
    fs, fc, f = cfg["sample_rate_hz"], cfg["center_hz"], cfg["offset_hz"]
    if cfg["min_irr_db"] >= 280:
        raise ValueError("IRR requirement exceeds numerical resolution")
    if not 0 < abs(f) < fs/2 or fc <= abs(f):
        raise ValueError("Require a nonzero offset inside Nyquist and positive RF frequencies")


def fit(path, data, start, cfg, meta):
    fs, fc, f = cfg["sample_rate_hz"], cfg["center_hz"], cfg["offset_hz"]
    n = len(data)
    reasons = []
    result = dict(criteria=cfg, samples=n, first_index=start, source_path=str(path),
                  irr_db=None, phase_error_deg=None, q_over_i_db=None,
                  desired_hz=fc+f, image_hz=fc-f, reasons=reasons,
                  incomplete=True, sampled_status="unconfirmed")
    if meta:
        result["sigmf"] = meta
        if meta["rail_samples"]:
            reasons.append("rail_samples")
    if n < 8 or min(abs(f), fs/2-abs(f))*n/fs < 2:
        reasons.append("insufficient_cycles")
        return result

    theta = (2*math.pi*f/fs)*np.arange(n)
    basis = np.column_stack((np.ones(n), np.cos(theta), np.sin(theta)))
    raw = np.column_stack((data.real, data.imag))
    coef, _, rank, singular = np.linalg.lstsq(basis, raw, rcond=None)
    if rank < 3:
        reasons.append("rank")
        return result
    # I = Re(A exp(jwt)), Q = Re(B exp(jwt)); ideal B = -jA.
    a, b = coef[1] - 1j*coef[2]
    desired, image = abs(a+1j*b)/2, abs(a-1j*b)/2
    error = float(np.linalg.norm(raw-basis@coef)/math.sqrt(n))
    result.update(dc_i_v=float(coef[0,0]), dc_q_v=float(coef[0,1]),
                  tone_v=float(desired), image_v=float(image), residual_v=error,
                  condition=float(singular[0]/singular[-1]))
    if desired < cfg["min_tone_v"]:
        reasons.append("weak_desired")
        return result
    residual = 100*error/desired
    if residual > cfg["max_residual_pct"]:
        reasons.append("residual")
    ratio = image/desired
    irr = None if ratio < 1e-14 else -20*math.log10(ratio)
    result.update(image_pct=float(100*ratio), irr_db=irr, residual_pct=float(residual))
    if min(abs(a),abs(b)) > 1e-14*desired:
        relative = 1j*b/a
        result.update(q_over_i_db=20*math.log10(abs(relative)),
                      phase_error_deg=float(np.angle(relative,deg=True)))
    else:
        result.update(q_over_i_db=None, phase_error_deg=None)
    # The supplied bound is on the calibrated complex image/desired
    # ratio, in percent of the desired amplitude, not on power or dB.
    limit = 100*10**(-cfg["min_irr_db"]/20)
    low = max(0., float(100*ratio)-cfg["ratio_error_pct"])
    high = float(100*ratio)+cfg["ratio_error_pct"]
    result.update(limit_pct=limit, lower_pct=low, upper_pct=high)
    if not reasons:
        if math.isclose(high,limit,rel_tol=1e-11) or high < limit:
            result.update(incomplete=False, sampled_status="within")
        elif low > limit and not math.isclose(low,limit,rel_tol=1e-11):
            result.update(incomplete=False, sampled_status="over")
        else:
            reasons.append("uncertainty")
    return result


def estimate(path, cfg):
    return fit(path, *load(path, cfg))


def settings(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def verify(path, cfg, calibration, max_condition, output):
    ref, config = calibration
    training = load(ref, settings(config))
    return apply(path, load(path, cfg), ref, training, fit(ref, *training), max_condition, output)


def apply(path, record, ref, training, cal, max_condition, output=None):
    train, first, original, source = training
    data, start, cfg, meta = record
    if not math.isfinite(max_condition) or max_condition < 1:
        raise ValueError("Require a finite matrix condition limit >= 1")
    if any(cfg[k] != original[k] for k in ("sample_rate_hz", "center_hz")):
        raise ValueError("Require the same center frequency and sample rate")
    if meta and source and meta["channel"] != source["channel"]:
        raise ValueError("Calibration and verification must use the same channel")
    left = Path(source["dataset"]) if source else ref
    right = Path(meta["dataset"]) if meta else path
    overlap = first < start+len(data) and start < first+len(train)
    if (left.samefile(right) and overlap) or np.array_equal(train, data):
        raise ValueError("Require an independent verification record")
    before = fit(path, data, start, cfg, meta)
    criteria = dict(verification=cfg, calibration=original, max_condition=max_condition,
                    calibration_sha256=hashlib.sha256(train.astype("<c16",copy=False).tobytes()).hexdigest())
    result = dict(criteria=criteria, calibration=cal, before=before, after=None,
                  samples=len(data), first_index=start, source_path=str(path),
                  incomplete=True, sampled_status="unconfirmed", reasons=[])
    if meta:
        result["sigmf"] = meta
    for label, row in (("calibration", cal), ("verification", before)):
        for reason in row["reasons"]:
            if reason != "uncertainty":
                result["reasons"].append(label+"_"+reason)
    if result["reasons"]:
        return result
    if cal["q_over_i_db"] is None:
        result["reasons"].append("missing_quadrature")
        return result
    gain = 10**(cal["q_over_i_db"]/20)
    phase = math.radians(cal["phase_error_deg"])
    # Reference the I path. Qmeas = gain*(sin(phase)*I + cos(phase)*Q).
    forward = np.array([[1.,0.],[gain*math.sin(phase),gain*math.cos(phase)]])
    condition = float(np.linalg.cond(forward))
    if not math.isfinite(condition) or condition > max_condition or np.linalg.det(forward) <= 0:
        result["reasons"].append("ill_conditioned_or_reversed")
        return result
    inverse = np.linalg.inv(forward)
    dc = [cal["dc_i_v"],cal["dc_q_v"]]
    result["correction"] = dict(matrix=inverse.tolist(), subtract_v=dc, condition=condition)
    corrected = (np.column_stack((data.real,data.imag))-dc) @ inverse.T
    after = fit(path, corrected[:,0]+1j*corrected[:,1], start, cfg, meta)
    result.update(after=after, reasons=after["reasons"], incomplete=after["incomplete"],
                  sampled_status=after["sampled_status"])
    if output and after["sampled_status"] == "within":
        with output.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["index","i_v","q_v"])
            writer.writerows((n,i,q) for n,(i,q) in enumerate(corrected,start))
        result["corrected_csv"] = str(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    parser.add_argument("config",type=Path)
    parser.add_argument("--calibration", type=Path, nargs=2, metavar=("CAPTURE","CONFIG"))
    parser.add_argument("--max-condition", type=float)
    parser.add_argument("--corrected-csv", type=Path, help="New CSV for a passing independent verification")
    args = parser.parse_args()
    if bool(args.calibration) != (args.max_condition is not None) or (args.corrected_csv and not args.calibration):
        parser.error("Pair --calibration with --max-condition before exporting corrected samples")
    try:
        cfg = settings(args.config)
        result = (verify(args.capture, cfg, args.calibration, args.max_condition, args.corrected_csv)
                  if args.calibration else estimate(args.capture, cfg))
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, AttributeError,
            np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]])
