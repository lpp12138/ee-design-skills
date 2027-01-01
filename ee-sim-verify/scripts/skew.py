# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Separate amplitude and phase contributions to differential mode conversion."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import skrf


def db(x):
    return 20*math.log10(max(float(abs(x)), 1e-15))


def interval_skew(freq, pos, neg, bound, floor):
    # Use the relative complex phase, not a difference of independently wrapped delays.
    rows = []
    relative = pos*neg.conj()
    for i, gap in enumerate(np.diff(freq)):
        angle = float(np.angle(relative[i+1]*relative[i].conjugate()))
        reason = None
        if min(abs(pos[i]), abs(pos[i+1]), abs(neg[i]), abs(neg[i+1])) <= floor:
            reason = "weak_leg"
        elif gap*bound >= 5e11 or abs(angle) >= np.pi-1e-12:
            reason = "ambiguous_phase"
        skew = None if reason else -angle*1e12/(2*np.pi*gap)
        if skew is not None and abs(skew) > bound+1e-9:
            reason = "exceeds_assumption"
            skew = None
        rows.append(dict(start_hz=float(freq[i]), stop_hz=float(freq[i+1]),
                         skew_ps=None if skew is None else float(skew), reason=reason))
    return rows


def load(path, ports):
    n = skrf.Network(str(path))
    if n.nports != 4 or sorted(ports) != [1,2,3,4] or np.any(n.port_modes != "S"):
        raise ValueError("Supply four single-ended ports in near+, near-, far+, far- order")
    if not all(np.isfinite(x).all() for x in (n.f,n.s,n.z0)) or len(n.f) < 2:
        raise ValueError("Expected at least two finite samples")
    if n.f[0] < 0 or np.any(np.diff(n.f) <= 0):
        raise ValueError("Expected increasing nonnegative frequencies")
    z = n.z0[0,0]
    if z.imag or z.real <= 0 or np.any(n.z0 != z):
        raise ValueError("Expected equal fixed real positive port references")
    idx = np.array(ports)-1
    return n.f, n.s[:,idx][:,:,idx], float(z.real)


def responses(s):
    p, m = s[:,2,0]-s[:,2,1], s[:,3,1]-s[:,3,0]
    return {"SDD21": (p+m)/2, "SCD21": (p-m)/2,
            "SDD11": (s[:,0,0]-s[:,0,1]-s[:,1,0]+s[:,1,1])/2,
            "SDD22": (s[:,2,2]-s[:,2,3]-s[:,3,2]+s[:,3,3])/2}


def align(f, s, grid, gap):
    right = np.searchsorted(f, grid).clip(1, len(f)-1)
    left = right-1
    delta = f[right]-f[left]
    exact = (grid == f[left]) | (grid == f[right])
    within = (grid >= f[0]) & (grid <= f[-1])
    valid = within & (exact | (delta <= gap))
    # np.interp on complex values interpolates real and imaginary components.
    data = {key: np.interp(grid, f, values) for key, values in responses(s).items()}
    return data, valid, valid & ~exact


def compare(a, freq, matrix, z, lo, hi):
    other, network, reference = load(a.compare, a.compare_ports)
    if reference != z:
        raise ValueError("Reference impedance mismatch")
    grid = np.union1d(np.union1d(freq, other), [lo, hi])
    grid = grid[(grid >= lo) & (grid <= hi)]
    left, ok1, interp1 = align(freq, matrix, grid, a.interp_gap_hz)
    right, ok2, interp2 = align(other, network, grid, a.interp_gap_hz)
    valid = ok1 & ok2
    failed = np.zeros(len(grid), dtype=bool)
    summary = {}
    for key in left:
        error = abs(left[key]-right[key])
        failed |= valid & (error > a.max_vector_error)
        if not valid.any():
            summary[key] = None
            continue
        i = int(np.argmax(np.where(valid, error, -1)))
        summary[key] = dict(max_error=float(error[i]), worst_hz=float(grid[i]),
                            rms_error=float(np.sqrt(np.mean(error[valid]**2))),
                            primary_ri=[float(left[key][i].real), float(left[key][i].imag)],
                            external_ri=[float(right[key][i].real), float(right[key][i].imag)])
    comparison = dict(file=a.compare.name, ports=a.compare_ports, limit=a.max_vector_error,
                interp_gap_hz=a.interp_gap_hz, requested=len(grid), compared=int(valid.sum()),
                primary_missing_hz=grid[~ok1].tolist(), external_missing_hz=grid[~ok2].tolist(),
                primary_interpolated_hz=grid[valid & interp1].tolist(),
                external_interpolated_hz=grid[valid & interp2].tolist(),
                parameters=summary, failed_hz=grid[failed].tolist(), violations=int(failed.sum()),
                incomplete=not bool(valid.all()))
    if a.trace:
        comparison["trace"] = [dict(hz=float(grid[i]),
            errors={key: float(abs(left[key][i]-right[key][i])) for key in left})
            for i in np.flatnonzero(valid)]
    return comparison


def analyze(a):
    freq, matrix, z = load(a.file, a.ports)
    options = (a.compare, a.compare_ports, a.max_vector_error)
    if any(x is None for x in options) and any(x is not None for x in options):
        raise ValueError("Use --compare, --compare-ports and --max-vector-error together")
    if a.interp_gap_hz is None:
        a.interp_gap_hz = 0
    elif not a.compare or not math.isfinite(a.interp_gap_hz) or a.interp_gap_hz <= 0:
        raise ValueError("Positive --interp-gap-hz requires a comparison")
    if a.compare and (not math.isfinite(a.max_vector_error) or a.max_vector_error < 0):
        raise ValueError("Expected finite nonnegative complex error limit")
    if not all(math.isfinite(v) for v in (a.bound_ps,a.max_scd_db,a.floor_db,*a.trim_ps)):
        raise ValueError("Expected finite limits and delay candidates")
    if a.bound_ps <= 0 or not -300 <= a.floor_db <= 0 or a.max_scd_db < -300:
        raise ValueError("Check positive skew bound and amplitude thresholds (display floor -300 dB)")
    lo = freq[0] if a.lo is None else a.lo
    hi = freq[-1] if a.hi is None else a.hi
    mask = (freq >= lo) & (freq <= hi)
    if not freq[0] <= lo < hi <= freq[-1] or mask.sum() < 2:
        raise ValueError("Need two or more samples inside the requested sweep band")
    f, s = freq[mask], matrix[mask]
    p, m = s[:,2,0]-s[:,2,1], s[:,3,1]-s[:,3,0]
    signals = responses(s)
    dd, cd = signals["SDD21"], signals["SCD21"]
    reflection, output_reflection = signals["SDD11"], signals["SDD22"]
    floor = 10**(a.floor_db/20)
    intervals = interval_skew(f,p,m,a.bound_ps,floor)
    valid = [row["skew_ps"] for row in intervals if row["reason"] is None]
    worst = int(np.argmax(abs(cd)))
    amplitude = (abs(p)-abs(m))**2/4
    phase = abs(p)*abs(m)*np.sin(np.angle(p*m.conj())/2)**2
    failures = np.array([db(x)>a.max_scd_db+1e-12 for x in cd])
    candidates = []
    for delay in sorted({0.,*a.trim_ps}):
        # A negative candidate adds delay to the minus leg instead.
        plus = p*np.exp(-2j*np.pi*f*max(delay,0)*1e-12)
        minus = m*np.exp(-2j*np.pi*f*max(-delay,0)*1e-12)
        converted = (plus-minus)/2
        k = int(np.argmax(abs(converted)))
        candidates.append(dict(trim_ps=delay, max_scd_db=db(converted[k]), worst_hz=float(f[k]),
                               min_sdd_db=db(min(abs(plus+minus))/2)))
    best = min(candidates, key=lambda row: (row["max_scd_db"], abs(row["trim_ps"])))
    incomplete = len(valid) != len(intervals)
    result = dict(file=a.file.name, ports=a.ports, z0_ohm=float(z.real), samples=len(f),
                  frequency_hz=f.tolist(), first_hz=float(f[0]), last_hz=float(f[-1]), bound_ps=a.bound_ps, floor_db=a.floor_db,
                  max_scd_db=db(cd[worst]), limit_db=a.max_scd_db, worst_hz=float(f[worst]),
                  min_sdd21_db=db(min(abs(dd))), max_sdd11_db=db(max(abs(reflection))),
                  max_sdd22_db=db(max(abs(output_reflection))),
                  amplitude_power=float(amplitude[worst]), phase_power=float(phase[worst]),
                  amplitude_bound_db=db(math.sqrt(max(amplitude))),
                  min_skew_ps=min(valid,default=None), max_skew_ps=max(valid,default=None),
                  intervals=intervals, candidates=candidates, best=best,
                  failed_hz=f[failures].tolist(), violations=int(failures.sum()), incomplete=incomplete,
                  sampled_status="over" if failures.any() else "unconfirmed" if incomplete else "within")
    if a.compare:
        diff = compare(a, freq, matrix, z, lo, hi)
        result["comparison"] = diff
        result["incomplete"] |= diff["incomplete"]
        if diff["violations"]:
            result["sampled_status"] = "over"
        elif result["incomplete"] and result["sampled_status"] == "within":
            result["sampled_status"] = "unconfirmed"
    if a.trace:
        result["points"] = [dict(hz=float(freq), plus_db=db(x), minus_db=db(y),
                                relative_deg=float(np.angle(x*y.conjugate(),deg=True))
                                if min(abs(x),abs(y))>floor else None,
                                sdd21_db=db(d), scd21_db=db(c), sdd11_db=db(r), sdd22_db=db(out),
                                amplitude_power=float(u), phase_power=float(v))
                            for freq,x,y,d,c,r,out,u,v in zip(f,p,m,dd,cd,reflection,output_reflection,amplitude,phase)]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    parser.add_argument("--ports",nargs=4,type=int,required=True)
    parser.add_argument("--bound-ps",type=float,required=True,help="Prior upper bound on absolute relative delay")
    parser.add_argument("--max-scd-db",type=float,required=True)
    parser.add_argument("--floor-db",type=float,default=-80,help="Leg amplitude floor for phase estimates")
    parser.add_argument("--trim-ps",type=float,action="append",default=[],help="Add delay to plus leg, negative to minus")
    parser.add_argument("--lo",type=float)
    parser.add_argument("--hi",type=float)
    parser.add_argument("--trace",action="store_true")
    parser.add_argument("--compare", type=Path, help="External single-ended four-port Touchstone")
    parser.add_argument("--compare-ports", nargs=4, type=int, help="External near+, near-, far+, far-")
    parser.add_argument("--max-vector-error", type=float, help="Maximum absolute complex difference")
    parser.add_argument("--interp-gap-hz", type=float, help="Allow complex interpolation across gaps up to this width")
    args = parser.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (OSError,ValueError,IndexError,TypeError,ArithmeticError,KeyError) as exc:
        parser.error(str(exc))
    raise SystemExit({"over":1,"unconfirmed":3}.get(report["sampled_status"],0))
