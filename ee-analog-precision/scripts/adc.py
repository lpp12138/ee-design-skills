"""Estimate single-pole SAR settling and input-referred errors."""
import argparse
import json
import math


def magnitude(value):
    x = float(value)
    if not math.isfinite(x) or x < 0:
        raise argparse.ArgumentTypeError("expected a finite, nonnegative magnitude")
    return x


def estimate(a):
    step = a.span_v if a.step_v is None else a.step_v
    lsb = a.span_v * 1e6 / (2 ** a.bits)
    tau = a.r_ohm * a.c_pf / 1000
    allowance = a.budget_lsb * lsb - math.fsum(a.bound_uv)
    step_uv = step * 1e6
    residual = step_uv * math.exp(-a.acq_ns / tau)
    required = None
    if step_uv <= allowance:
        required = 0.0
    elif allowance > 0:
        required = tau * math.log(step_uv / allowance)
    total = math.fsum(a.bound_uv + [residual])
    noise = math.hypot(*a.noise_uv) if a.noise_uv else None
    return dict(model="single_pole", inputs=vars(a), effective_step_v=step,
                lsb_uv=lsb, tau_ns=tau, settling_allowance_uv=allowance,
                required_ns=required, residual_uv=residual, residual_lsb=residual / lsb,
                worst_case_uv=total, worst_case_lsb=total / lsb,
                margin_uv=allowance - residual,
                noise_rms_uv=noise, noise_rms_lsb=None if noise is None else noise / lsb,
                deterministic_status="within" if required is not None and a.acq_ns >= required else "over")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bits", type=int, required=True)
    for key in ("span-v", "r-ohm", "c-pf", "acq-ns"):
        p.add_argument("--" + key, type=magnitude, required=True)
    p.add_argument("--step-v", type=magnitude, help="absolute voltage step, defaults to full span")
    p.add_argument("--budget-lsb", type=magnitude, default=0.5, help="total deterministic budget")
    p.add_argument("--bound-uv", type=magnitude, action="append", default=[],
                   help="repeat for each additional input-referred worst-case error")
    p.add_argument("--noise-uv", type=magnitude, action="append", default=[],
                   help="repeat for independent RMS noise terms, reported separately")
    a = p.parse_args()
    if a.bits < 1 or not all((a.span_v, a.r_ohm, a.c_pf, a.budget_lsb)):
        p.error("bits, span, R, C and budget must be positive")
    try:
        result = estimate(a)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ArithmeticError, ValueError) as exc:
        p.error(str(exc))
    return int(result["deterministic_status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
