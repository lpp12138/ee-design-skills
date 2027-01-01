# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Compute low-pass apparent TDR impedance in an explicit round-trip time gate."""
import argparse
import csv
import json
from pathlib import Path
import tempfile

import numpy as np
import skrf

from cascade import interpolated
from tdr_path import PathModel


def reflection(a):
    data = skrf.Network(str(a.file))
    if a.dc_range is not None:
        low, high = a.dc_range
        if not -1 <= low < high <= 1:
            raise ValueError("Expected -1 <= minimum DC gamma < maximum <= 1")
    if not 1 <= a.port <= data.nports:
        raise ValueError("Port index is one-based and must exist")
    k = a.port - 1
    f, s, z = data.f, data.s[:, k, k], data.z0[:, k]
    if len(f) < 3 or not all(np.isfinite(x).all() for x in (f, s, z)):
        raise ValueError("Expected at least three finite samples")
    if not np.all(z == z[0]) or z[0].imag or z[0].real <= 0:
        raise ValueError("Use constant, real positive reference impedance")
    df = (f[-1]-f[0])/(len(f)-1)
    if df <= 0 or not np.allclose(np.diff(f), df, atol=0, rtol=1e-8):
        raise ValueError("Expected a uniformly spaced sweep")
    z0 = float(z[0].real)
    net = skrf.Network(f=f, s=s, z0=z0, f_unit="hz")
    if f[0] == 0:
        if a.dc_gamma is not None or a.extrapolate or a.dc_range is not None:
            raise ValueError("Input already contains DC")
        if abs(s[0].imag) > 1e-10:
            raise ValueError("Expected a real reflection at DC")
        method = "file"
    elif np.isclose(f[0], df, rtol=1e-8, atol=0):
        if a.dc_range is not None:
            net = skrf.Network(f=np.r_[0, f], s=np.r_[(low+high)/2, s], z0=z0, f_unit="hz")
            method = "range_midpoint"
        elif a.extrapolate:
            net = net.extrapolate_to_dc(kind="linear")
            method = "skrf_linear"
        elif a.dc_gamma is not None and np.isfinite(a.dc_gamma):
            net = skrf.Network(f=np.r_[0, f], s=np.r_[a.dc_gamma, s], z0=z0, f_unit="hz")
            method = "specified"
        else:
            raise ValueError("Supply --dc-gamma, --dc-range or --extrapolate")
    else:
        raise ValueError("Low-pass TDR requires DC or a sweep beginning at one frequency step")
    return net, z0, df, method, f.tolist()


def excursions(x, y, z, target, tolerance, z0, vf):
    """Interpolate threshold times in reflection coefficient, flag clipped intervals."""
    result = []
    for direction, sign in (("high", 1), ("low", -1)):
        bound = target + sign*tolerance
        idx = np.flatnonzero(sign*(z-bound) > 0)
        if not len(idx):
            continue
        threshold = (bound-z0)/(bound+z0)

        def crossing(i, j):
            if j < 0 or j >= len(x):
                return float(x[i])
            return float(x[i] + (x[j]-x[i])*(threshold-y[i])/(y[j]-y[i]))

        for group in np.split(idx, np.flatnonzero(np.diff(idx) > 1)+1):
            i, j = group[0], group[-1]
            start, stop = crossing(i, i-1), crossing(j, j+1)
            result.append(dict(direction=direction, start_ns=start, stop_ns=stop,
                               start_clipped=bool(i == 0), stop_clipped=bool(j == len(x)-1),
                               start_mm=start*149.896229*vf if vf else None,
                               stop_mm=stop*149.896229*vf if vf else None,
                               samples=len(group)))
    return sorted(result, key=lambda r: r["start_ns"])


def dc_envelope(net, gate, midpoint, report, limits):
    """Intersect the allowable DC intervals for every time sample in rho space."""
    window = report["window"]
    endpoints = []
    for gamma in limits:
        trial = net.copy()
        trial.s[0, 0, 0] = gamma
        _, values = trial.step_response(window=None if window == "rect" else window, pad=0)
        endpoints.append(values[gate])
    left, right = endpoints
    if not np.all(np.abs(endpoints) < 1):
        raise ValueError("DC range produces apparent reflection outside (-1,1) in gate")
    if not np.allclose((left+right)/2, midpoint, atol=1e-12, rtol=1e-10):
        raise ValueError("DC sensitivity requires a linear step transform")
    z0 = report["z0_ohm"]
    z = z0*(1+np.array(endpoints))/(1-np.array(endpoints))
    lower, upper = z.min(axis=0), z.max(axis=0)
    target, tol = report["target_ohm"], report["tolerance_ohm"]
    worst = float(np.max(abs(z-target)))
    audit = dict(gamma=limits, minimum_ohm=float(lower.min()), maximum_ohm=float(upper.max()),
                 max_deviation_ohm=worst, midpoint_status=report["sampled_status"])
    report["dc_sensitivity"] = audit
    if tol is not None:
        # One shared DC value must satisfy ALL samples, including when each
        # endpoint fails on a different side of the tolerance band.
        low_z = max(0., target-tol)
        low = (low_z-z0)/(low_z+z0)
        high = (target+tol-z0)/(target+tol+z0)
        begin, end = 0., 1.
        for a, b in zip(left.tolist(), right.tolist()):
            if a == b:
                if not low <= a <= high:
                    begin, end = 1., 0.
                    break
                continue
            t1, t2 = (low-a)/(b-a), (high-a)/(b-a)
            begin, end = max(begin, min(t1, t2)), min(end, max(t1, t2))
        span = limits[1]-limits[0]
        feasible = None if begin > end else [limits[0]+t*span for t in (begin, end)]
        audit.update(passing_gamma=feasible, worst_margin_ohm=tol-worst)
        report["sampled_status"] = ("within" if worst <= tol else
                                    "over" if feasible is None else "unconfirmed")
    return lower, upper


def analyze(a):
    net, z0, df, method, frequencies = reflection(a)
    target = a.target_ohm if a.target_ohm is not None else z0
    if not np.isfinite([a.start_ns, a.stop_ns, target]).all() or target <= 0:
        raise ValueError("Expected a positive target and finite gate")
    if not 0 <= a.start_ns < a.stop_ns < 0.5e9/df:
        raise ValueError("Gate must be within the positive half of the transform period")
    if a.vf is not None and not 0 < a.vf <= 1:
        raise ValueError("Velocity factor must be in (0,1]")
    if a.tolerance_ohm is not None and not 0 <= a.tolerance_ohm < np.inf:
        raise ValueError("Expected finite nonnegative tolerance")
    path_model = None
    if a.path_csv or a.zero_error_ps is not None or a.reverse_path:
        path_model = PathModel(a.path_csv, a.vf, a.zero_error_ps or 0., a.reverse_path)
    marked = sorted(interpolated(a.file, frequencies))
    if marked:
        # Every transform sample depends on the complete spectrum.
        return dict(file=a.file.name, port=a.port, z0_ohm=z0, frequency_hz=frequencies,
                    interpolated_hz=marked, gate_ns=[a.start_ns, a.stop_ns], window=a.window,
                    dc_method=method, samples=0, minimum=None, maximum=None, worst=None,
                    max_deviation_ohm=None, margin_ohm=None, violations=None, excursions=None,
                    sampled_status="unconfirmed", incomplete=True, reason="interpolated_spectrum")
    t, rho = net.step_response(window=None if a.window == "rect" else a.window, pad=0)
    times = t * 1e9
    gate = (times >= a.start_ns) & (times <= a.stop_ns)
    x, y = times[gate], rho[gate]
    if len(x) < 2:
        raise ValueError("Need at least two samples in the selected gate")
    if not np.isfinite(y).all() or np.any(np.abs(y) >= 1):
        raise ValueError("Apparent reflection outside (-1,1). Check DC, ringing, or the chosen gate")
    z = z0*(1+y)/(1-y)
    dev = abs(z-target)
    worst = int(dev.argmax())
    distance = x * (149.896229 * a.vf) if a.vf is not None else None

    def point(i):
        return dict(ohm=float(z[i]), ns=float(x[i]), rho=float(y[i]),
                    mm=float(distance[i]) if distance is not None else None)

    report = dict(file=a.file.name, port=a.port, z0_ohm=z0, target_ohm=target,
                  frequency_hz=frequencies, interpolated_hz=[],
                  tolerance_ohm=a.tolerance_ohm, vf=a.vf, window=a.window,
                  dc_method=method, dc_gamma=float(net.s[0, 0, 0].real),
                  df_hz=float(df), max_hz=float(net.f[-1]), period_ns=float(1e9/df),
                  sample_interval_ns=float(x[1]-x[0]), samples=len(x),
                  gate_ns=[a.start_ns, a.stop_ns], first_ns=float(x[0]), last_ns=float(x[-1]),
                  minimum=point(z.argmin()), maximum=point(z.argmax()), worst=point(worst),
                  max_deviation_ohm=float(dev[worst]), sampled_status="unrated")
    if a.tolerance_ohm is not None:
        outside = dev > a.tolerance_ohm
        report["excursions"] = excursions(x, y, z, target, a.tolerance_ohm, z0, a.vf)
        report.update(margin_ohm=float(a.tolerance_ohm-dev[worst]),
                      violations=int(outside.sum()), sampled_status="over" if outside.any() else "within")
    if path_model:
        report["distance_model"] = dict(segments=path_model.segments, vf=a.vf,
                                        zero_error_ps=a.zero_error_ps or 0.)
        if a.reverse_path:
            report["distance_model"]["reverse_path"] = True
        for key in ("minimum", "maximum", "worst"):
            sample = report[key]
            sample["location"] = path_model.locate(sample["ns"])
            sample["mm"] = sample["location"]["mm"]
        for region in report.get("excursions", []):
            for edge in ("start", "stop"):
                location = path_model.locate(region[edge+"_ns"])
                if region[edge+"_clipped"]:
                    location["status"] = "gate_clipped"
                region[edge+"_location"] = location
                region[edge+"_mm"] = location["mm"]
    envelope = dc_envelope(net, gate, y, report, a.dc_range) if a.dc_range is not None else None
    for path, suffix in ((a.csv, ".csv"), (a.svg, ".svg")):
        if path and (path.suffix.lower() != suffix or path.resolve() in {src.resolve() for src in (a.file, a.path_csv) if src}):
            raise ValueError(f"Choose a separate {suffix} output")
    for path in (a.csv, a.svg):
        if not path:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            source = Path(tmp, "trace")
            if path == a.csv:
                with source.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    header = ["time_ns", "rho", "apparent_ohm", "distance_mm"]
                    columns = [x, y, z, distance if distance is not None else [""]*len(x)]
                    if path_model:
                        header.extend(["distance_min_mm", "distance_max_mm"])
                        if a.path_csv:
                            header.extend(["path_mm", "path_min_mm", "path_max_mm"])
                        columns[3:] = path_model.columns(x)
                    if envelope is not None:
                        header.extend(["dc_min_ohm", "dc_max_ohm"])
                        columns.extend(envelope)
                    writer.writerow(header)
                    writer.writerows(zip(*columns))
            else:
                from tdr_plot import svg
                source.write_text(svg(x, z, report, envelope), encoding="utf-8")
            source.replace(path)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--port", type=int, default=1)
    dc = p.add_mutually_exclusive_group()
    dc.add_argument("--dc-gamma", type=float, help="Real DC reflection if missing")
    dc.add_argument("--dc-range", type=float, nargs=2, metavar=("LOW", "HIGH"),
                    help="Bound a missing real DC reflection and evaluate the full interval")
    dc.add_argument("--extrapolate", action="store_true", help="Use scikit-rf extrapolation to DC")
    p.add_argument("--window", choices=("hamming", "hann", "rect"), default="hamming")
    p.add_argument("--start-ns", type=float, required=True)
    p.add_argument("--stop-ns", type=float, required=True)
    p.add_argument("--target-ohm", type=float, help="Defaults to port reference")
    p.add_argument("--tolerance-ohm", type=float, help="Allowed absolute deviation")
    mapping = p.add_mutually_exclusive_group()
    mapping.add_argument("--vf", type=float, help="Propagation velocity / c")
    mapping.add_argument("--path-csv", type=Path, help="Ordered segments with length and VF bounds")
    p.add_argument("--reverse-path", action="store_true",
                   help="Observe from the last segment while retaining coordinates from the CSV origin")
    p.add_argument("--zero-error-ps", type=float, help="Absolute round-trip time-zero error bound")
    p.add_argument("--csv", type=Path)
    p.add_argument("--svg", type=Path)
    args = p.parse_args()
    try:
        result = analyze(args)
        print(json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False))
        return {"unconfirmed": 3, "over": 1}.get(result["sampled_status"], 0)
    except (OSError, ValueError, TypeError, KeyError, IndexError, NotImplementedError, ArithmeticError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
