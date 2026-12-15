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


def analyze(a):
    n = skrf.Network(str(a.file))
    if n.nports != 4 or sorted(a.ports) != [1,2,3,4] or np.any(n.port_modes != "S"):
        raise ValueError("Supply four single-ended ports in near+, near-, far+, far- order")
    if not all(np.isfinite(x).all() for x in (n.f,n.s,n.z0)) or len(n.f) < 2:
        raise ValueError("Expected at least two finite samples")
    if n.f[0] < 0 or np.any(np.diff(n.f) <= 0):
        raise ValueError("Expected increasing nonnegative frequencies")
    z = n.z0[0,0]
    if z.imag or z.real <= 0 or np.any(n.z0 != z):
        raise ValueError("Expected equal fixed real positive port references")
    if not all(math.isfinite(v) for v in (a.bound_ps,a.max_scd_db,a.floor_db,*a.trim_ps)):
        raise ValueError("Expected finite limits and delay candidates")
    if a.bound_ps <= 0 or not -300 <= a.floor_db <= 0 or a.max_scd_db < -300:
        raise ValueError("Check positive skew bound and amplitude thresholds (display floor -300 dB)")
    lo = n.f[0] if a.lo is None else a.lo
    hi = n.f[-1] if a.hi is None else a.hi
    mask = (n.f >= lo) & (n.f <= hi)
    if not n.f[0] <= lo < hi <= n.f[-1] or mask.sum() < 2:
        raise ValueError("Need two or more samples inside the requested sweep band")
    idx = np.array(a.ports)-1
    f = n.f[mask]
    s = n.s[mask][:,idx][:,:,idx]
    p, m = s[:,2,0]-s[:,2,1], s[:,3,1]-s[:,3,0]
    dd, cd = (p+m)/2, (p-m)/2
    reflection = (s[:,0,0]-s[:,0,1]-s[:,1,0]+s[:,1,1])/2
    output_reflection = (s[:,2,2]-s[:,2,3]-s[:,3,2]+s[:,3,3])/2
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
    args = parser.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (OSError,ValueError,IndexError,TypeError,ArithmeticError,KeyError) as exc:
        parser.error(str(exc))
    raise SystemExit({"over":1,"unconfirmed":3}.get(report["sampled_status"],0))
