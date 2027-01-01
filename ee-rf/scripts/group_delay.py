# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Estimate transmission group delay over native S2P intervals and bound ripple."""
import argparse
import json
import math

import numpy as np

from cascade import load, interpolated


def samples(net, a):
    s = net.s[:, 1, 0] if a.trace == "S21" else net.s[:, 0, 1]
    weak = [not abs(x) or 20 * math.log10(abs(x)) < a.floor_db for x in s.tolist()]
    phase = np.angle(s, deg=True).tolist()
    return phase, weak


def reject(step, delta, weak, a):
    budget = step * 3.6e-7 * a.bound_ns + 2 * a.phase_error_deg
    if weak:
        return "low_magnitude"
    if budget >= 180 - 1e-10:
        return "ambiguous_step"
    if abs(delta) > budget + 1e-10:
        return "inconsistent_bound"
    return None


def compare(net, f, phase, weak, a, synthetic):
    if a.phase_error_deg >= 45:
        raise ValueError("Rescan requires four endpoint errors to total less than 180 degrees")
    dense = net.f.tolist()
    indices = {freq: i for i, freq in enumerate(dense)}
    if any(x not in indices for x in f):
        raise ValueError("Rescan must contain every original frequency in Hz")
    fine, dropout = samples(net, a)
    rows = []
    for i in range(1, len(f)):
        lo, hi = indices[f[i-1]], indices[f[i]]
        if hi - lo < 2:
            raise ValueError("Rescan needs interior samples in every original interval")
        sparse = math.remainder(phase[i] - phase[i-1], 360)
        row = dict(lo_hz=f[i-1], hi_hz=f[i], substeps=hi-lo,
                   original_issue=reject(f[i]-f[i-1], sparse, weak[i-1] or weak[i], a),
                   rescan_delta_deg=None, extra_phase_turns=None, reason=None)
        rows.append(row)
        if any(dense[j] in synthetic for j in range(lo, hi+1)):
            row["reason"] = "interpolated"
            continue
        if weak[i-1] or weak[i] or dropout[lo] or dropout[hi]:
            row["reason"] = "low_magnitude"
            continue
        if row["original_issue"] == "inconsistent_bound":
            row["reason"] = "inconsistent_bound"
            continue
        drift = max(abs(math.remainder(fine[lo] - phase[i-1], 360)),
                    abs(math.remainder(fine[hi] - phase[i], 360)))
        row["max_endpoint_drift_deg"] = drift
        if drift > 2 * a.phase_error_deg + 1e-10:
            row["reason"] = "phase_drift"
            continue
        increments = []
        for j in range(lo+1, hi+1):
            delta = math.remainder(fine[j] - fine[j-1], 360)
            reason = reject(dense[j]-dense[j-1], delta, dropout[j-1] or dropout[j], a)
            if reason:
                row.update(reason=reason, failed_lo_hz=dense[j-1], failed_hi_hz=dense[j])
                break
            increments.append(delta)
        else:
            total = math.fsum(increments)
            if abs(total) > (f[i]-f[i-1]) * 3.6e-7 * a.bound_ns + 2*a.phase_error_deg + 1e-10:
                row["reason"] = "inconsistent_bound"
                continue
            row.update(rescan_delta_deg=total, extra_phase_turns=round((total-sparse)/360))
    return rows


def band_indices(freq, band):
    if band is None:
        return 0, len(freq)-1
    if not all(map(math.isfinite, band)) or not 0 <= band[0] < band[1]:
        raise ValueError("Expected finite 0 <= low < high in Hz")
    edges = []
    for x in band:
        matches = [i for i, y in enumerate(freq) if abs(x-y) <= 4*math.ulp(x)]
        if len(matches) != 1:
            raise ValueError(f"Band edge {x} Hz must match one native frequency")
        edges.append(matches[0])
    if edges[0] >= edges[1]:
        raise ValueError("Band needs two distinct frequency samples")
    return edges


def classify(lower, upper, spec_min, spec_max):
    if lower > spec_max or upper < spec_min:
        return "over"
    if lower >= spec_min and upper <= spec_max:
        return "within"
    return "uncertain"


def combined(statuses):
    return next(s for s in ("over", "uncertain", "within", "measured") if s in statuses)


def analyze(a):
    if not all(math.isfinite(x) for x in (a.bound_ns, a.floor_db, a.phase_error_deg)):
        raise ValueError("Expected finite limits")
    if a.bound_ns <= 0 or a.phase_error_deg < 0 or a.intervals < 1:
        raise ValueError("Need positive delay bound and aperture, nonnegative phase error")
    if a.max_ripple_ns is not None and not (0 <= a.max_ripple_ns < math.inf):
        raise ValueError("Expected finite nonnegative ripple limit")
    if a.delay_range_ns is not None:
        lo, hi = a.delay_range_ns
        if not (math.isfinite(lo) and math.isfinite(hi) and lo <= hi):
            raise ValueError("Expected finite minimum <= maximum delay in ns")
    nets, z0 = load([a.file, a.rescan] if a.rescan else [a.file], [])
    net = nets[0]
    error = 2 * a.phase_error_deg
    f = net.f.tolist()
    first, last = band_indices(f, a.band_hz)
    f = f[first:last+1]
    n = a.intervals
    if len(f) <= n:
        raise ValueError("Aperture needs more frequency samples")
    phase, weak = samples(net, a)
    phase, weak = phase[first:last+1], weak[first:last+1]
    synthetic = interpolated(a.file, net.f)
    diagnostics = None
    if a.rescan:
        synthetic.update(interpolated(a.rescan, nets[1].f))
        diagnostics = compare(nets[1], f, phase, weak, a, synthetic)
    rejected = []
    windows = []
    # Accumulate phase only within contiguous runs of usable adjacent steps.
    cumulative = [0.]
    start = 0
    for i in range(1, len(f)):
        delta = math.remainder(phase[i] - phase[i-1], 360)
        if diagnostics is None:
            reason = ("interpolated" if f[i-1] in synthetic or f[i] in synthetic else
                      reject(f[i] - f[i-1], delta, weak[i-1] or weak[i], a))
        else:
            row = diagnostics[i-1]
            reason = row["reason"]
            delta = row["rescan_delta_deg"]
        if reason:
            rejected.append(dict(lo_hz=f[i-1], hi_hz=f[i], reason=reason))
            start = i
            cumulative.append(0.)
            continue
        cumulative.append(cumulative[-1] + delta)
        if i - start < n:
            continue
        width = f[i] - f[i-n]
        scale = 1e9 / 360 / width
        delay = (cumulative[i-n] - cumulative[i]) * scale
        windows.append(dict(lo_hz=f[i-n], hi_hz=f[i], center_hz=f[i-n] + width/2,
                            aperture_hz=width, delay_ns=delay, error_ns=error * scale))
    result = dict(trace=a.trace, z0_ohm=z0, intervals=n, bound_ns=a.bound_ns,
                  floor_db=a.floor_db, phase_error_deg=a.phase_error_deg,
                  max_ripple_ns=a.max_ripple_ns, rejected_steps=rejected,
                  windows=windows, ripple_ns=None, status="incomplete")
    result["band"] = dict(lo_hz=f[0], hi_hz=f[-1], points=len(f),
                          excluded_below=first, excluded_above=len(net.f)-last-1)
    result["frequency_hz"] = f
    result["delay_range_ns"] = a.delay_range_ns
    result["worst_delay_window"] = None
    result["ripple_range_ns"] = None
    result["min_delay"] = result["max_delay"] = None
    if a.delay_range_ns is not None:
        for w in windows:
            delay, err = w["delay_ns"], w["error_ns"]
            w["delay_status"] = classify(delay-err, delay+err, *a.delay_range_ns)
            w["margin_ns"] = min(delay-lo, hi-delay) - err
        if windows:
            result["worst_delay_window"] = min(windows, key=lambda w: w["margin_ns"])
    if diagnostics is not None:
        result["original_hz"] = f
        result["frequency_hz"] = [x for x in nets[1].f.tolist() if f[0] <= x <= f[-1]]
        result["rescan_steps"] = diagnostics
        result["delay_source"] = "rescan_at_original_aperture"
    result["interpolated_hz"] = sorted(synthetic.intersection(result["frequency_hz"]))
    if rejected or len(windows) < 2:
        return result
    # Different apertures smooth different features. Do not compare them.
    if any(not math.isclose(w["aperture_hz"], windows[0]["aperture_hz"], rel_tol=1e-9)
           for w in windows):
        result["status"] = "mixed_aperture"
        return result
    low = min(windows, key=lambda w: w["delay_ns"])
    high = max(windows, key=lambda w: w["delay_ns"])
    ripple = high["delay_ns"] - low["delay_ns"]
    margin = 2 * max(w["error_ns"] for w in windows)
    bounds = [max(0., ripple-margin), ripple+margin]
    ripple_status = ("measured" if a.max_ripple_ns is None else
                     classify(*bounds, 0, a.max_ripple_ns))
    delay_status = combined({w.get("delay_status", "measured") for w in windows})
    result.update(status=combined([delay_status, ripple_status]), ripple_ns=ripple,
                  min_delay=low, max_delay=high, ripple_range_ns=bounds,
                  delay_status=delay_status, ripple_status=ripple_status)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file")
    p.add_argument("--rescan", help="Denser S2P covering each original step at unchanged aperture")
    p.add_argument("--trace", choices=["S21", "S12"], default="S21")
    p.add_argument("--intervals", type=int, default=1, help="Adjacent steps per aperture")
    p.add_argument("--bound-ns", type=float, required=True, help="Independent absolute delay bound")
    p.add_argument("--phase-error-deg", type=float, required=True, help="Per-point phase error bound")
    p.add_argument("--floor-db", type=float, required=True, help="Minimum usable transmission")
    p.add_argument("--band-hz", type=float, nargs=2, metavar=("LOW", "HIGH"),
                   help="Restrict aperture endpoints to this sampled frequency band")
    p.add_argument("--delay-range-ns", type=float, nargs=2, metavar=("MIN", "MAX"),
                   help="Allowed signed group delay range at each window")
    p.add_argument("--max-ripple-ns", type=float)
    try:
        result = analyze(p.parse_args())
        print(json.dumps(result, allow_nan=False, indent=2))
        return int(result["status"] not in ("within", "measured"))
    except (OSError, ValueError, TypeError, IndexError, KeyError, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
