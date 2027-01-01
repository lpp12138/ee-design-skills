# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy"]
# ///
"""Estimate I/Q mismatch from one known signed baseband tone plus DC."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from iq import capture


def estimate(path, cfg):
    meta = None
    if not isinstance(cfg, dict):
        raise ValueError("Expected a configuration object")
    if "sigmf" in cfg:
        from iq_sigmf import read
        data, start, cfg, meta = read(path, cfg)
    else:
        data, start = capture(path)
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
    n = len(data)
    reasons = []
    result = dict(criteria=cfg, samples=n, first_index=start, source_path=str(path),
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture",type=Path)
    parser.add_argument("config",type=Path)
    args = parser.parse_args()
    try:
        result = estimate(args.capture,json.loads(args.config.read_text(encoding="utf-8-sig")))
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, AttributeError,
            np.linalg.LinAlgError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]])
