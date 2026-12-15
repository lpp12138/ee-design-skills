"""Screen out-of-channel CW pairs for in-band IM3 and compression headroom."""
import argparse
import csv
import json
import math
from pathlib import Path

from receiver import analyze as receiver_budget, number


def combine(levels, scale):
    # 10 for independent powers, 20 for coincident distortion amplitudes.
    top = max(levels)
    return top + scale*math.log10(math.fsum(10**((v-top)/scale) for v in levels))


def propagate(chain, cfg, powers, index):
    rows = []
    for stage in chain["stages"]:
        name, gain = stage["name"], stage["gain_db"]
        spec = cfg["stages"][name]
        reject = spec["rejection_db"]
        if not isinstance(reject, list) or len(reject) != 2:
            raise ValueError(f"{name}: give rejection at both tone offsets")
        total = combine(powers, 10)
        peak = combine(powers, 20)
        row = dict(name=name, tones_dbm=powers, total_input_dbm=total,
                   peak_envelope_dbm=peak, peak_headroom_db=None,
                   headroom_db=None, im3_referred_dbm=None)
        if spec.get("ideal_linear") is True:
            if "iip3_dbm" in spec or "input_p1db_dbm" in spec:
                raise ValueError(f"{name}: choose ideal or nonlinear stage")
        else:
            intercept = number(spec["iip3_dbm"], "iip3_dbm")
            row["headroom_db"] = number(spec["input_p1db_dbm"], "input_p1db_dbm")-total
            row["peak_headroom_db"] = spec["input_p1db_dbm"]-peak
            if index is not None:
                spur = 2*powers[index]+powers[1-index]-2*intercept
                # Propagate the spur at channel gain, then refer to receiver input.
                row["im3_referred_dbm"] = spur+gain-stage["cumulative_gain_db"]
        rows.append(row)
        powers = [power+gain-number(r, "rejection_db") for power, r in zip(powers, reject)]
    active = [r for r in rows if r["headroom_db"] is not None]
    if not active:
        raise ValueError("At least one stage needs IIP3 and input P1dB")
    limiting = min(active, key=lambda r: r["headroom_db"])
    headroom = limiting["headroom_db"]
    peak_margin = min(r["peak_headroom_db"] for r in active)
    im3 = None
    margin = None
    noise = chain["input_noise_dbm"]
    if index is not None:
        im3 = combine([r["im3_referred_dbm"] for r in active], 20)
        margin = noise-cfg["min_below_noise_db"]-im3
    reserve = headroom-cfg["min_headroom_db"]
    # Both tones shift by x dB. The IM3 estimate shifts by 3x dB.
    step = min(reserve, peak_margin)
    if margin is not None:
        step = min(step, margin/3)
    return dict(stages=rows, limiting_stage=limiting["name"], min_headroom_db=headroom,
                headroom_margin_db=reserve, input_noise_dbm=noise, im3_upper_dbm=im3,
                im3_margin_db=margin, common_tone_margin_db=step,
                min_peak_headroom_db=peak_margin, compression_risk=peak_margin <= 0,
                passed=step >= 0 and peak_margin > 0)


def analyze(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    rx = receiver_budget(path.parent/cfg["receiver"])
    return evaluate(cfg, rx)


def evaluate(cfg, rx):
    half = number(cfg["half_channel_hz"], "half_channel_hz")
    for key in ("min_headroom_db", "min_below_noise_db"):
        number(cfg[key], key, 0)
    offsets = [number(t["offset_hz"], "offset_hz") for t in cfg["tones"]]
    powers = [number(t["power_dbm"], "power_dbm") for t in cfg["tones"]]
    if (half <= 0 or len(offsets) != 2 or offsets[0] == offsets[1]
            or any(abs(f) <= half for f in offsets)):
        raise ValueError("Require positive channel half-width and two distinct out-of-channel tones")
    # Two distinct out-of-channel tones can produce at most one in-channel IM3.
    products = [2*offsets[i]-offsets[1-i] for i in range(2)]
    index = next((i for i, f in enumerate(products) if abs(f) <= half), None)
    chains = {name: propagate(chain, cfg, powers, index) for name, chain in rx["chains"].items()}
    failed = [name for name, row in chains.items() if not row["passed"]]
    return dict(tones=cfg["tones"], product_offsets_hz=products,
                in_channel_hz=products[index] if index is not None else None,
                half_channel_hz=half, min_headroom_db=cfg["min_headroom_db"],
                min_below_noise_db=cfg["min_below_noise_db"], chains=chains, failed=failed,
                incomplete=any(row["compression_risk"] for row in chains.values()),
                sampled_status="over" if failed else "within")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    try:
        result = analyze(parser.parse_args().config)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return int(bool(result["failed"]))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
