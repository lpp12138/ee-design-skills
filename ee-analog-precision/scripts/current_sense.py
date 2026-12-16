"""Bound steady-state bidirectional current-sense error including shunt self-heating."""
import argparse
from itertools import product
import json
import math
from pathlib import Path


def finite(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected finite number")
    return float(x)


def magnitude(x):
    v = finite(x)
    if v < 0:
        raise ValueError("Expected nonnegative magnitude")
    return v


def span(values):
    low, high = map(finite, values)
    if low >= high:
        raise ValueError("Expected increasing limits")
    return low, high


class ThermalLimit(ValueError):
    """The proposed operating point exceeds the steady-state model."""


def thermal(r25, current, ambient, spec):
    alpha = finite(spec["tcr_ppm_c"])*1e-6
    theta = magnitude(spec["theta_c_w"])
    denominator = 1 - r25*alpha*theta*current**2
    if denominator <= 0:
        raise ThermalLimit("No stable positive linear thermal equilibrium")
    resistance = r25*(1+alpha*(ambient-25))/denominator
    if resistance <= 0:
        raise ThermalLimit("Shunt resistance outside linear TCR model")
    loss = current**2*resistance
    return dict(r_mohm=resistance*1e3, shunt_c=ambient+theta*loss, loss_mw=loss*1e3)


def endpoints(values):
    return [min(values), max(values)]


def margin(interval, limits):
    lo, hi = span(limits)
    return min(interval[0]-lo, hi-interval[-1])


def evaluate(case, part, shunt, amp, adc):
    current, ambient, cm = (finite(case[k]) for k in ("current_a", "ambient_c", "common_v"))
    delta = abs(finite(case.get("amplifier_c", ambient))-25)
    r = magnitude(part["r_mohm"])*1e-3
    pickup = finite(part["pickup_uohm"])*1e-6
    tol = magnitude(shunt["tolerance_pct"])*.01
    gain = magnitude(amp["gain"])
    gain_err = magnitude(amp["gain_error_pct"])*.01 + magnitude(amp["gain_drift_ppm_c"])*delta*1e-6
    if min(r, gain) <= 0 or max(tol, gain_err) >= 1:
        raise ValueError("Require positive resistance and gain, with relative errors below one")
    ref = finite(amp["reference_v"])
    ref_err = magnitude(amp["reference_error_mv"])*1e-3
    cm_err = abs(cm-finite(amp["test_common_v"]))*10**(-magnitude(amp["min_cmrr_db"])/20)
    offset = (magnitude(amp["offset_uv"]) + delta*magnitude(amp["offset_drift_uv_c"]))*1e-6 + cm_err
    adc_lo, adc_hi = span(adc["input_v"])
    bits = adc["bits"]
    if type(bits) is not int or not 1 <= bits <= 64:
        raise ValueError("Expected ADC resolution from 1 to 64 bits")
    adc_err = (adc_hi-adc_lo)/(2**(bits+1)) + magnitude(adc["additional_error_mv"])*1e-3
    nominal = thermal(r, current, ambient, shunt)
    nominal["output_v"] = ref + gain*current*(nominal["r_mohm"]*1e-3 + pickup)
    corners = [thermal(r*(1+sign*tol), current, ambient, shunt) for sign in (-1, 1)]
    sense = endpoints([current*(x["r_mohm"]*1e-3 + pickup) for x in corners])
    outputs = [ref + dr + gain*(1+dg)*(v+dv) for v, dr, dg, dv in
               product(sense, (-ref_err, ref_err), (-gain_err, gain_err), (-offset, offset))]
    output = endpoints(outputs)
    drop = max(x["r_mohm"]*abs(current) for x in corners)
    loss = max(x["loss_mw"] for x in corners)
    temp = max(x["shunt_c"] for x in corners)
    margins = dict(common_v=margin([cm], amp["common_v"]),
                   differential_mv=margin([v*1000 for v in sense], amp["differential_mv"]),
                   amplifier_v=margin(output, amp["output_v"]),
                   adc_v=margin(output, adc["input_v"]),
                   loss_mw=magnitude(shunt["max_loss_mw"])-loss,
                   shunt_c=finite(shunt["max_temp_c"])-temp)
    if "max_drop_mv" in shunt:
        margins["drop_mv"] = magnitude(shunt["max_drop_mv"]) - drop
    linear = all(margins[k] >= 0 for k in ("common_v", "differential_mv", "amplifier_v", "adc_v"))
    errors = worst = None
    budget = magnitude(case["max_error_ma"])
    if linear:
        errors = [((v+e-ref)/(gain*r)-current)*1000 for v, e in zip(output, (-adc_err, adc_err))]
        worst = max(map(abs, errors))
        margins["error_ma"] = budget-worst
    return dict(current_a=current, nominal=nominal, pickup_uv=current*pickup*1e6,
                cm_bound_uv=cm_err*1e6, total_offset_bound_uv=offset*1e6,
                gain_bound_pct=gain_err*100, adc_bound_mv=adc_err*1000,
                sense_mv=[v*1000 for v in sense], required_output_v=output, linear=linear,
                error_ma=errors, worst_error_ma=worst, max_shunt_c=temp, max_loss_mw=loss, max_drop_mv=drop,
                margins=margins, failed=[key for key, value in margins.items() if value < 0])


def analyze(cfg):
    if not cfg["cases"] or not cfg["candidates"]:
        raise ValueError("Provide operating cases and candidates")
    candidates = {}
    for name, part in cfg["candidates"].items():
        shunt = {**cfg["shunt"], **part.get("shunt", {})}
        rows = {}
        for key, case in cfg["cases"].items():
            try:
                rows[key] = evaluate(case, part, shunt, cfg["amplifier"], cfg["adc"])
            except ThermalLimit as exc:
                rows[key] = dict(current_a=case["current_a"], linear=False, nominal=None, failed=["thermal"],
                                 error=str(exc), error_ma=None, worst_error_ma=None, max_shunt_c=None,
                                 max_drop_mv=None, max_loss_mw=None, margins={})
        thermal_ok = all(x["max_loss_mw"] is not None for x in rows.values())
        passed = all(not x["failed"] for x in rows.values())
        margin_ma = (min(x["margins"]["error_ma"] for x in rows.values())
                     if all(x["linear"] for x in rows.values()) else None)
        candidates[name] = dict(name=name, cases=rows, passed=passed, min_margin_ma=margin_ma,
                                peak_loss_mw=max(x["max_loss_mw"] for x in rows.values()) if thermal_ok else None)
    installed = candidates[cfg["installed"]]
    valid = [row for row in candidates.values() if row["passed"]]
    best = max(valid, key=lambda row: (row["min_margin_ma"], -row["peak_loss_mw"]), default=None)
    return dict(installed=installed, candidates=candidates, feasible=len(valid),
                recommended=best["name"] if best else None,
                sampled_status="within" if installed["passed"] else "over")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        data = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")))
        print(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError, AttributeError) as exc:
        p.error(str(exc))
    return int(data["sampled_status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
