"""Sweep a photodiode TIA feedback capacitor and integrate one-sided white noise."""
import argparse
import itertools
import json
import math
from pathlib import Path

from noise import KB, checked
from tia_pulse import pulse_result

Q = 1.602176634e-19


def root(a, b, c):
    """Positive root of a*x*x + b*x - c = 0 for positive a and c."""
    disc = math.hypot(b, 2*math.sqrt(a*c))
    return 2*c/(disc+b) if b >= 0 else (disc-b)/(2*a)


def moments(lo, hi, scale, damping):
    # x = 2*pi*f*scale. Integrate 1 and x^2 over (1-x^2)^2 + d^2*x^2.
    # atan((x-1/x)/d) resolves narrow peaks even with no feedback capacitor.
    d = damping
    a,b = lo*math.tau*scale,hi*math.tau*scale
    total = math.atan2(d*(b-a)*(1+1/(a*b)),d*d+(a-1/a)*(b-1/b))/d
    # Substitute y=x/(1+x^2) for the difference of the two moments.
    u,v = a/(1+a*a),b/(1+b*b)
    k = d*d-4
    delta = (b-a)*(1-a*b)/((1+a*a)*(1+b*b))
    if k < -3.99:
        # Near x=1, evaluate 1+x^2-sqrt(4-d^2)*x without cancellation.
        factor = math.sqrt(-k)
        def primitive(x):
            return math.log1p(2*factor*x/((x-1)**2+x*d*d/(2+factor)))/(2*factor)
        diff = primitive(b)-primitive(a)
    elif k < 0:
        diff = math.atanh(math.sqrt(-k)*delta/(1+k*u*v))/math.sqrt(-k)
    elif k > 0:
        diff = math.atan(math.sqrt(k)*delta/(1+k*u*v))/math.sqrt(k)
    else:
        diff = delta
    i0,i2 = (total+diff)/2,(total-diff)/2
    # Far from the peak subtracting nearly equal moments loses precision.
    if min(i0,i2) < total*1e-5:
        n = max(16, math.ceil(32*math.log(b/a)))
        h = math.log(b/a)/n
        i0 = i2 = 0.
        for j in range(n):
            for offset in (-.5/math.sqrt(3),.5/math.sqrt(3)):
                x = a*math.exp((j+.5+offset)*h)
                term = .5*h*x/((1-x*x)**2+(d*x)**2)
                i0 += term
                i2 += term*x*x
    return i0/(math.tau*scale), i2/(math.tau*scale)


def evaluate(cfg, diode, cf, sensor=None):
    rf,g,ft,temp = (checked(cfg[k],True) for k in ("rf_ohm","dc_gain","gbw_hz","temperature_k"))
    if g <= 1:
        raise ValueError("DC gain must exceed unity")
    lo,hi = cfg["band_hz"]
    if checked(lo,True) >= checked(hi,True):
        raise ValueError("Expected 0 < lower < upper noise frequency")
    tau = g/(math.tau*ft)
    tf = rf*cf*1e-12
    tn = tf+rf*(diode+checked(cfg["input_pf"]))*1e-12
    # L = g(1+s*tf)/[(1+s*tau)(b+s*tn)], b is the DC noise gain.
    conductance = 1/sensor["shunt_ohm"] if sensor else 0.
    b = 1 + rf*conductance
    if g <= b:
        raise ValueError("DC loop gain must exceed unity for crossover screening")
    w = math.sqrt(root((tau*tn)**2, (b*tau)**2+tn*tn-(g*tf)**2, g*g-b*b))
    phase = math.atan(w*tf)-math.atan(w*tau)-math.atan(w*tn/b)
    scale = math.sqrt(tau*tn/(b+g))
    d = (b*tau+tn+g*tf)/((b+g)*scale)
    f0 = 1/(math.tau*scale)
    bw = f0*math.sqrt(root(1,d*d-2,1))
    peak = math.sqrt(max(0,1-d*d/2))
    peak_db = -10*math.log10((1-peak*peak)**2+(d*peak)**2) if peak else 0.
    i0,i2 = moments(lo,hi,scale,d)
    dc = g/(b+g)
    dark = sensor["dark_na"] if sensor else checked(cfg["dark_na"])
    z2 = (rf*dc)**2*i0
    power = dict(feedback=4*KB*temp/rf*z2,
                 current=(checked(cfg["in_pa_sqrt_hz"])*1e-12)**2*z2,
                 shot=2*Q*(dark*1e-9+checked(cfg["photo_ua"])*1e-6)*z2,
                 voltage=(checked(cfg["en_nv_sqrt_hz"])*1e-9*dc)**2*(b*b*i0+(tn/scale)**2*i2))
    if sensor:
        power["shunt"] = 4*KB*temp*conductance*z2
    rms = math.sqrt(math.fsum(power.values()))*1e6
    result = dict(sensor=sensor, dc_noise_gain=b, dc_transimpedance_ohm=rf*dc,
                diode_pf=diode,total_cf_pf=cf,crossover_hz=w/math.tau,
                phase_deg=180+math.degrees(phase),bandwidth_hz=bw,peak_hz=f0*peak,
                peak_db=peak_db,noise_uv=rms,dominant=max(power,key=power.get),
                contributions_uv={k:math.sqrt(v)*1e6 for k,v in power.items()})


    if "pulse" in cfg:
        result.update(pulse_result(cfg["pulse"], scale, d, rf*dc))
    return result


def analyze(cfg):
    tol = checked(cfg["tolerance_pct"])/100
    low,high = cfg["feedback_stray_pf"]
    if tol>=1 or checked(low)>checked(high):
        raise ValueError("Check capacitor tolerance and stray bounds")
    if "shunt_ohm" in cfg:
        raise ValueError("Place shunt_ohm inside a named diode_cases entry")
    if "diode_cases" in cfg:
        sensors = cfg["diode_cases"]
        if not isinstance(sensors, dict) or "diode_pf" in cfg or "dark_na" in cfg:
            raise ValueError("Use named diode_cases instead of diode_pf and dark_na")
        loads = []
        for name, sensor in sensors.items():
            if (not name.strip() or not isinstance(sensor, dict)
                    or set(sensor) != {"diode_pf", "dark_na", "shunt_ohm"}):
                raise ValueError("Each named sensor needs diode_pf, dark_na and shunt_ohm")
            checked(sensor["shunt_ohm"], True)
            checked(sensor["dark_na"])
            loads.append((checked(sensor["diode_pf"], True),dict(sensor, name=name)))
    else:
        loads = [(c,None) for c in sorted({checked(c,True) for c in cfg["diode_pf"]})]
    if not loads:
        raise ValueError("Specify diode capacitance samples")
    installed = checked(cfg["installed_pf"])
    candidates = sorted({installed,*map(checked,cfg["candidates_pf"])})
    results = []
    for cap in candidates:
        corners = sorted({cap*(1-tol)+low,cap*(1+tol)+high})
        cases = [evaluate(cfg,c,cf,sensor) for (c,sensor),cf in itertools.product(loads,corners)]
        failed = []
        worst = {}
        limits = [("phase_deg","min_phase_deg",1),("peak_db","max_peak_db",-1),
                                  ("bandwidth_hz","min_bandwidth_hz",1),("noise_uv","max_noise_uv",-1)]
        if "pulse" in cfg:
            limits.extend([("capture_pct","max_capture_pct",-1),("recovery_pct","max_recovery_pct",-1)])
        for metric,limit,sign in limits:
            index = min(range(len(cases)),key=lambda i:sign*cases[i][metric])
            value = cases[index][metric]
            margin = sign*(value-checked(cfg["pulse"][limit] if metric.endswith("_pct") else cfg[limit]))
            worst[metric] = dict(value=value,case_index=index,margin=margin)
            if cases[index]["sensor"]:
                worst[metric]["sensor"] = cases[index]["sensor"]["name"]
            if margin<0:
                failed.append(metric)
        result = dict(cap_pf=cap,cases=cases,worst=worst,failed=failed)
        if "tail_upper_pct" in cases[0]:
            bounds = {key:max(c["tail_upper_pct"][key] for c in cases)
                      for key in ("capture","recovery")}
            result["tail_upper_pct"] = bounds
            result["tail_unconfirmed"] = [key for key,value in bounds.items()
                                          if value > cfg["pulse"]["max_"+key+"_pct"]]
            result["tail_confirmed"] = not result["tail_unconfirmed"]
        result["status"] = ("over" if failed else
                            "unconfirmed" if result.get("tail_unconfirmed") else "within")
        results.append(result)
    current = next(r for r in results if r["cap_pf"]==installed)
    best = max((r for r in results if r["status"] == "within"),
               key=lambda r:r["worst"]["bandwidth_hz"]["value"],default=None)
    return dict(criteria=cfg,installed=current,recommended=best,candidates=results,
                sampled_status=current["status"], incomplete=bool(current.get("tail_unconfirmed")))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    args = p.parse_args()
    try:
        result = analyze(json.loads(args.config.read_text()))
        print(json.dumps(result,indent=2,allow_nan=False))
    except (OSError,TypeError,ValueError,ArithmeticError,IndexError,KeyError) as exc:
        p.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[result["sampled_status"]])
