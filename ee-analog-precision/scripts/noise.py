"""Integrate uncorrelated one-sided noise spectra of a non-inverting ADC driver."""
import argparse
import json
import math
from pathlib import Path

KB = 1.380649e-23


def checked(x, positive=False):
    if type(x) not in (int, float) or not math.isfinite(x) or x < 0 or (positive and not x):
        raise ValueError(f"Expected a finite {'positive' if positive else 'nonnegative'} number: {x}")
    return x


def integrate(cfg, source, density, min_steps=2):
    lo, hi = cfg["band_hz"]
    if checked(lo, True) >= checked(hi, True):
        raise ValueError("Expected 0 < low < high in Hz")
    rf, rg, ft, temp = [checked(cfg[k], True) for k in ("rf_ohm", "rg_ohm", "gbw_hz", "temperature_k")]
    cf = checked(cfg["cf_pf"])*1e-12
    ro = checked(cfg["output_r_ohm"])
    co = checked(cfg["output_c_nf"])*1e-9
    rs, cs = checked(source["rs_ohm"]), checked(source["cs_pf"])*1e-12
    en = checked(cfg["voltage_nv_sqrt_hz"])*1e-9
    ip, im = [checked(cfg[k])*1e-12 for k in ("plus_pa_sqrt_hz", "minus_pa_sqrt_hz")]
    fv, fi = checked(cfg["voltage_corner_hz"]), checked(cfg["current_corner_hz"])
    dc = 1+rf/rg
    thermal = 4*KB*temp
    span = math.log(hi/lo)
    steps = max(min_steps, math.ceil(density*span/math.log(10)))
    # Midpoint integration in log(f), df = f dlog(f).
    step = span/steps
    totals = dict.fromkeys(("voltage", "plus_current", "minus_current", "source_r",
                            "feedback_r", "ground_r", "output_r", "signal_bw"), 0.)
    for n in range(steps):
        f = lo*math.exp((n+.5)*step)
        s = 2j*math.pi*f
        zf = rf/(1+s*rf*cf)
        noise_gain = 1+zf/rg
        post = 1/abs(1+s*ro*co)**2
        closed = post/abs(1+noise_gain*1j*f/ft)**2
        v_path = abs(noise_gain)**2*closed
        i_path = abs(zf)**2*closed
        signal = v_path/abs(1+s*rs*cs)**2
        df = f*step
        totals["voltage"] += df*en**2*(1+fv/f)*v_path
        totals["plus_current"] += df*ip**2*(1+fi/f)*signal*rs**2
        totals["minus_current"] += df*im**2*(1+fi/f)*i_path
        totals["source_r"] += df*thermal*rs*signal
        totals["feedback_r"] += df*thermal/rf*i_path
        totals["ground_r"] += df*thermal/rg*i_path
        totals["output_r"] += df*thermal*ro*post
        totals["signal_bw"] += df*signal/dc**2
    return totals


def analyze(cfg, density):
    bits = cfg["adc_bits"]
    if type(bits) is not int or bits <= 0:
        raise ValueError("Expected a positive integer ADC resolution")
    lsb = math.ldexp(checked(cfg["adc_span_v"], True)*1e6, -bits)
    limit = checked(cfg["max_rms_lsb"]) if "max_rms_lsb" in cfg else None
    cases = {}
    for name, source in cfg["sources"].items():
        coarse = integrate(cfg, source, density)
        values = integrate(cfg, source, 2*density)
        bw = values.pop("signal_bw")
        coarse.pop("signal_bw")
        total = math.fsum(values.values())
        rms = math.sqrt(total)*1e6
        original = math.sqrt(math.fsum(coarse.values()))*1e6
        change = abs(rms-original)
        crossed = limit is not None and ((original/lsb > limit) != (rms/lsb > limit))
        dc = 1+cfg["rf_ohm"]/cfg["rg_ohm"]
        contributions = {k: dict(rms_uv=math.sqrt(v)*1e6, variance_fraction=v/total)
                         for k, v in values.items()}
        cases[name] = dict(output_rms_uv=rms, output_rms_lsb=rms/lsb,
                           dc_referred_rms_uv=rms/dc, signal_enbw_hz=bw,
                           dominant=max(values, key=values.get), contributions=contributions,
                           refinement_change_uv=change, rating_changed=crossed,
                           margin_lsb=limit-rms/lsb if limit is not None else None)
    if not cases:
        raise ValueError("Specify at least one source")
    worst = max(cases, key=lambda k: cases[k]["output_rms_uv"])
    pending = [k for k, v in cases.items() if v["rating_changed"]]
    failed = [k for k, v in cases.items() if limit is not None and v["margin_lsb"] < 0 and not v["rating_changed"]]
    status = "unrated" if limit is None else "within"
    return dict(band_hz=cfg["band_hz"], points_per_decade=2*density, lsb_uv=lsb,
                max_rms_lsb=limit, cases=cases, worst=worst, failed=failed,
                pending=pending, incomplete=bool(pending),
                sampled_status="over" if failed else "unconfirmed" if pending else status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--points-per-decade", type=int, default=100, help="Initial log grid before doubling")
    args = parser.parse_args()
    try:
        result = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")),
                         checked(args.points_per_decade, True))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return {"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0)
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
