# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Compare simultaneous load phasors and independent phase bounds on a multiport PDN."""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from pdn import positive


def pins(item):
    pair = item["pins"]
    if (not isinstance(pair,list) or len(pair)!=2 or pair[0]==pair[1]
            or not all(isinstance(x,str) and x for x in pair)):
        raise ValueError("Expected two distinct node names per pin pair")
    return pair


def circuit(config, ports, lo, hi):
    count = config["samples"]
    if type(count) is not int or count < 2:
        raise ValueError("Expected two or more linear samples")
    f = np.linspace(lo,hi,count)
    edges = config["branches"]
    nodes = {n for edge in edges for n in pins(edge)}
    if "0" not in nodes:
        raise ValueError("Use node 0 for the AC reference")
    reach = {"0"}
    for _ in nodes:
        for edge in edges:
            pair = pins(edge)
            if reach.intersection(pair):
                reach.update(pair)
    if nodes != reach:
        raise ValueError("Floating subnetwork without a path to node 0")
    indices = {name:i for i,name in enumerate(sorted(nodes-{"0"}))}

    def column(item):
        vector = np.zeros(len(indices))
        for name,sign in zip(pins(item),(1,-1)):
            if name != "0":
                vector[indices[name]] = sign
        return vector

    incidence = np.stack([column(edge) for edge in edges],axis=1)
    port_matrix = np.stack([column(port) for port in ports.values()],axis=1)
    admittances = []
    s = 2j*np.pi*f
    for edge in edges:
        r = positive(edge["r_mohm"])*1e-3
        l = float(edge.get("l_nh",0))*1e-9
        if not 0 <= l < math.inf:
            raise ValueError("Inductance must be finite and nonnegative")
        xc = 1/(s*positive(edge["c_uf"])*1e-6) if "c_uf" in edge else 0
        admittances.append(1/(r+s*l+xc))
    # Each RHS injects one amp at the positive pin and removes it at the local return.
    y = (incidence*np.stack(admittances,axis=1)[:,None,:]) @ incidence.T
    solution = np.linalg.solve(y,np.broadcast_to(port_matrix, (count,*port_matrix.shape)))
    return f,port_matrix.T @ solution


def measured(path, order, names, lo, hi):
    import skrf
    net = skrf.Network(str(path))
    if not order or sorted(order)!=sorted(names) or net.nports!=len(names):
        raise ValueError("List each logical port once in physical Touchstone order")
    if np.any(net.port_modes!="S") or np.any(net.z0.imag!=0) or np.any(net.z0.real<=0):
        raise ValueError("Use single-ended port pairs with positive real reference impedances")
    if not all(np.isfinite(x).all() for x in (net.s,net.f,net.z0)) or np.any(np.diff(net.f)<=0):
        raise ValueError("Expected increasing finite network data")
    mask = (net.f>=lo)&(net.f<=hi)
    if mask.sum()<2 or net.f[0]>lo or net.f[-1]<hi:
        raise ValueError("Sweep must cover the band and include at least two points")
    s = net.s[mask]
    identity = np.eye(len(names))
    root = np.sqrt(net.z0[mask].real)
    z = root[:,:,None]*np.linalg.solve(identity-s,identity+s)*root[:,None,:]
    idx = [order.index(n) for n in names]
    return net.f[mask],z[:,idx][:,:,idx]


def wave(x):
    return dict(real=float(x.real),imag=float(x.imag),magnitude=float(abs(x)))


def analyze(config, args):
    ports = config["ports"]
    if not ports or not all(ports):
        raise ValueError("Provide named load ports")
    names = list(ports)
    lo,hi = positive(config["lo_hz"]),positive(config["hi_hz"])
    if hi <= lo:
        raise ValueError("Upper frequency must exceed lower frequency")
    if args.network:
        f,z = measured(args.network,args.order,names,lo,hi)
    else:
        if args.order:
            raise ValueError("Use --order with --network")
        f,z = circuit(config,ports,lo,hi)
    if not np.isfinite(z).all():
        raise ValueError("Nonfinite impedance matrix")
    z = 1000*z
    amplitudes = np.array([float(p["peak_a"]) for p in ports.values()])
    phases = np.array([float(p["phase_deg"]) for p in ports.values()])
    if not np.isfinite([amplitudes,phases]).all() or np.any(amplitudes<0):
        raise ValueError("Expected finite phase and nonnegative peak amplitude")
    terms = -z*(amplitudes*np.exp(1j*np.deg2rad(phases)))
    volts = terms.sum(axis=2)
    envelope = np.sum(abs(terms),axis=2)
    results = {}
    for i,name in enumerate(names):
        limit = positive(ports[name]["limit_mv"])
        k = int(np.argmax(abs(volts[:,i])))
        j = int(np.argmax(envelope[:,i]))
        actual = float(abs(volts[k,i]))
        bound = float(envelope[j,i])
        paths = {}
        for h,source in enumerate(names):
            t = int(np.argmax(abs(z[:,i,h])))
            paths[source] = dict(peak_mohm=float(abs(z[t,i,h])),peak_hz=float(f[t]),
                                 at_peak_mv=wave(terms[k,i,h]),
                                 aligning_phase_deg=float(-np.angle(z[j,i,h],deg=True)))
        results[name] = dict(limit_mv=limit,peak_mv=actual,peak_hz=float(f[k]),margin_mv=limit-actual,
                             bound_mv=bound,bound_hz=float(f[j]),bound_margin_mv=limit-bound,paths=paths)
    key = "bound_margin_mv" if args.independent else "margin_mv"
    worst = min(results,key=lambda name:results[name][key])
    margin = results[worst][key]
    data = dict(source=args.network.name if args.network else "rlc",order=args.order or names,
                samples=len(f),first_hz=float(f[0]),last_hz=float(f[-1]),max_gap_hz=float(max(np.diff(f))),
                criterion="independent" if args.independent else "specified",ports=results,
                worst_port=worst,margin_mv=margin,sampled_status="over" if margin<0 else "within")
    if args.trace:
        data["points"] = [dict(hz=float(hz),
            voltage_mv={n:wave(volts[t,i]) for i,n in enumerate(names)},
            z_mohm={n:{m:wave(z[t,i,h]) for h,m in enumerate(names)} for i,n in enumerate(names)})
            for t,hz in enumerate(f)]
    return data


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--network",type=Path,help="Read an SnP in place of the RLC circuit")
    p.add_argument("--order",nargs="+",help="Logical names in physical Touchstone order")
    p.add_argument("--independent",action="store_true",help="Rate worst-case phase alignment")
    p.add_argument("--trace",action="store_true")
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")),args)
        print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,ArithmeticError,IndexError,AttributeError,np.linalg.LinAlgError) as exc:
        p.error(str(exc))
    raise SystemExit(int(report["sampled_status"]=="over"))
