# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Measure shunt-through PDN impedance and compare it with a complex RLC model."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import skrf

from pdn import complex_impedance, positive, read_cases


def bounds(s, radius, scale):
    # Exact image of a complex disk under Z = scale*s/(1-s), excluding its pole.
    if not radius and s != 1:
        value = abs(scale*s/(1-s))
        return value, value
    denominator = abs(1-s)**2-radius**2
    if denominator <= 0:
        return None, None
    center = scale*(s*(1-s.conjugate())+radius**2)/denominator
    spread = scale*radius/denominator
    return max(0.,abs(center)-spread), abs(center)+spread


def analyze(a):
    net = skrf.Network(str(a.file))
    if net.nports != 2 or np.any(net.port_modes != "S") or not len(net.f):
        raise ValueError("Use single-ended two-port shunt data")
    if not all(np.isfinite(x).all() for x in (net.f,net.z0,net.s)) or np.any(np.diff(net.f)<=0):
        raise ValueError("Expected finite data and increasing frequencies")
    z0 = net.z0[0,0]
    if z0.imag or z0.real <= 0 or np.any(net.z0 != z0):
        raise ValueError("Expected equal, constant, positive real reference impedances")
    if not all(0 <= x < math.inf for x in (a.s_error,a.max_residual)):
        raise ValueError("Expected nonnegative finite absolute S-parameter tolerances")
    lo = net.f[0] if a.lo is None else a.lo
    hi = net.f[-1] if a.hi is None else a.hi
    if not 0 <= net.f[0] <= lo <= hi <= net.f[-1]:
        raise ValueError("Band must lie inside the sweep")
    mask = (net.f>=lo)&(net.f<=hi)
    if not mask.any():
        raise ValueError("No in-band samples")
    if bool(a.model) != bool(a.case):
        raise ValueError("Specify both --model and --case")
    branches = read_cases(a.model)[a.case] if a.model else None
    if branches and net.f[mask][0] == 0:
        raise ValueError("RLC comparison requires a positive lower frequency")
    scale = float(z0.real)*500  # Z0 / 2, in milliohms
    rows = []
    for hz,matrix in zip(net.f[mask],net.s[mask]):
        s = complex(matrix[1,0])
        residual = float(max(abs(matrix[0,1]-s),abs(matrix[0,0]-(s-1)),abs(matrix[1,1]-(s-1))))
        low,high = bounds(s,a.s_error,scale)
        z = scale*s/(1-s) if s!=1 else None
        reason = None
        limit = a.target_mohm*(1+1e-13)
        if residual > a.max_residual:
            reason = "topology"
        elif low is None:
            reason = "pole"
        elif low <= limit < high:
            reason = "uncertainty"
        status = "unconfirmed" if reason else "over" if low>limit else "within"
        row = dict(hz=float(hz),mohm=abs(z) if z is not None else None,
                   real_mohm=z.real if z is not None else None,imag_mohm=z.imag if z is not None else None,
                   phase_deg=math.degrees(math.atan2(z.imag,z.real)) if z else None,
                   lower_mohm=low,upper_mohm=high,residual=residual,status=status,reason=reason)
        if branches:
            ref = 1000*complex_impedance(branches,float(hz))
            row.update(model_mohm=abs(ref),error_mohm=abs(z-ref) if z is not None else None,
                       delta_r_mohm=(z-ref).real if z is not None else None,
                       delta_l_ph=(z-ref).imag*1e9/(2*math.pi*float(hz)) if z is not None else None)
        rows.append(row)
    # Retain raw estimates in the trace, but exclude incompatible or singular data from extrema.
    valid = [r for r in rows if r["reason"] not in ("topology","pole")]
    peak = max(valid,key=lambda r:r["mohm"],default=None)
    failures = [r["hz"] for r in rows if r["status"]=="over"]
    unknown = [dict(hz=r["hz"],reason=r["reason"]) for r in rows if r["reason"]]
    result = dict(file=a.file.name,z0_ohm=float(z0.real),samples=len(rows),valid=len(valid),
                  first_hz=rows[0]["hz"],last_hz=rows[-1]["hz"],target_mohm=a.target_mohm,
                  s_error=a.s_error,residual_limit=a.max_residual,max_residual=max(r["residual"] for r in rows),
                  peak=peak,violations=len(failures),failed_hz=failures,unconfirmed=unknown,
                  unknown_samples=len(unknown),incomplete=bool(unknown),sampled_status="over" if failures else "unconfirmed" if unknown else "within")
    if branches:
        result.update(model=a.model.name,case=a.case,
                      worst_error=max(valid,key=lambda r:r["error_mohm"],default=None))
    if a.trace:
        result["points"] = rows
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file",type=Path)
    p.add_argument("--target-mohm",required=True,type=positive)
    p.add_argument("--s-error",required=True,type=float,help="Absolute complex S21 uncertainty radius")
    p.add_argument("--max-residual",required=True,type=float,help="Maximum absolute ideal-shunt S-matrix residual")
    p.add_argument("--lo",type=float)
    p.add_argument("--hi",type=float)
    p.add_argument("--model",type=Path,help="pdn.py branch CSV")
    p.add_argument("--case")
    p.add_argument("--trace",action="store_true")
    args = p.parse_args()
    try:
        report = analyze(args)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (ValueError,TypeError,KeyError,OSError,ArithmeticError,IndexError) as exc:
        p.error(str(exc))
    raise SystemExit({"over":1,"unconfirmed":3}.get(report["sampled_status"],0))
