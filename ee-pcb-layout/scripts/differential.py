"""Terminate all single-ended ports of a differential channel in physical units."""
import numpy as np

from eye import finite


def receiver(cfg, s, z, freq, source, swing):
    ports = cfg["ports"]
    if sorted(ports)!=[1,2,3,4] or any(type(p) is not int for p in ports):
        raise ValueError("Map TX+, TX-, RX+, RX- to four distinct one-based port indices")
    order = np.array(ports)-1
    s = s[:,order][:,:,order]
    root = np.sqrt(z[order])
    rp,rn = map(finite,cfg["source_ohm"])
    cp,cn = map(finite,cfg["load_pf"])
    bridge = finite(cfg["bridge_ohm"])
    if min(rp,rn,bridge)<=0 or min(cp,cn)<0:
        raise ValueError("Expected positive resistances and nonnegative input capacitances")
    vcm = finite(cfg["common_v"])
    skew = finite(cfg["negative_skew_ps"])*1e-12
    plus = source.copy()
    plus[0] -= swing/2
    minus = -plus*np.exp(-2j*np.pi*freq*skew)
    plus[0] += vcm
    minus[0] += vcm
    # Norton equivalent currents and external shunt admittance. A resistor
    # across the pair contributes off-diagonal entries, even for uncoupled traces.
    current = np.zeros((len(freq),4,1),complex)
    current[:,0,0],current[:,1,0] = plus/rp,minus/rn
    y = np.zeros_like(s)
    y[:,0,0],y[:,1,1] = 1/rp,1/rn
    y[:,2,2] = 1/bridge+2j*np.pi*freq*cp*1e-12
    y[:,3,3] = 1/bridge+2j*np.pi*freq*cn*1e-12
    y[:,2,3] = y[:,3,2] = -1/bridge
    # V = sqrt(Z0)(I+S)a, network current = invsqrt(Z0)(I-S)a.
    identity = np.eye(4)
    matrix = identity-s+(root[:,None]*y*root)@(identity+s)
    try:
        incident = np.linalg.solve(matrix,root[:,None]*current)
    except np.linalg.LinAlgError as exc:
        raise ValueError("Singular terminated four-port") from exc
    voltages = root*((identity+s)@incident)[:,:,0]
    return voltages[:,2],voltages[:,3]


def common_metrics(cfg, common, samples_per_ui):
    lo,hi = finite(cfg["min_common_v"]),finite(cfg["max_common_v"])
    if lo>=hi:
        raise ValueError("Minimum common-mode voltage must be below maximum")
    margin = np.minimum(common-lo,hi-common)
    index = int(np.argmin(margin))
    return dict(min_v=float(min(common)),max_v=float(max(common)),margin_v=float(margin[index]),
                worst_ui=index/samples_per_ui,peak_to_peak_v=float(np.ptp(common)))

def pin_metrics(cfg, plus, minus):
    pins = {"plus":plus,"minus":minus}
    report = {name:dict(min_v=float(min(v)),max_v=float(max(v))) for name,v in pins.items()}
    report["margin_v"] = None
    if "pin_range_v" in cfg:
        lo,hi = map(finite,cfg["pin_range_v"])
        if lo>=hi:
            raise ValueError("Check pin voltage bounds")
        report["margin_v"] = min(min(float(min(v))-lo,hi-float(max(v))) for v in pins.values())
    return report
