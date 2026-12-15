"""Budget coherent ADC input-referred supply spurs after real sampling."""
import argparse
import cmath
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path


def number(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("Expected finite amplitudes, phases and limits")
    return x


def group(hz, entries, edge):
    known = 0j
    unknown = []
    for entry in entries:
        amp = entry["input_uv_peak"]
        phase = entry["folded_deg"]
        if phase is None:
            unknown.append(amp)
        else:
            known += cmath.rect(amp,math.radians(phase))
    # DC and Nyquist sampled sinusoids have only a real projection.
    fixed = abs(known.real) if edge else abs(known)
    upper = fixed+math.fsum(unknown)
    lower = (max(0.,fixed-math.fsum(unknown)) if edge else
             max(0.,2*max([fixed,*unknown])-upper))
    rms_factor = 1 if edge else 1/math.sqrt(2)
    return dict(hz=float(hz),sources=[e["name"] for e in entries],edge=edge,
                lower_uv_peak=lower,upper_uv_peak=upper,
                lower_rms_uv=lower*rms_factor,upper_rms_uv=upper*rms_factor,
                real_uv=None if unknown else known.real,
                imag_uv=None if unknown else 0. if edge else known.imag)


def analyze(cfg, trace):
    rate = Fraction(cfg["sample_hz"])
    lo,hi = map(Fraction,cfg["band_hz"])
    bits = cfg["bits"]
    span = number(cfg["span_v"])
    peak_limit,rms_limit = (number(cfg[k]) for k in ("max_spur_uv_peak","max_rms_uv"))
    if not 0 <= lo <= hi <= rate/2 or rate<=0 or not cfg["tones"]:
        raise ValueError("Expected tones and a band within the real first Nyquist interval")
    if type(bits)!=int or not 1<=bits<=64 or min(span,peak_limit,rms_limit)<=0:
        raise ValueError("Check ADC resolution, voltage span and positive limits")
    lsb = span*1e6/2**bits
    points = {Fraction(str(r["hz"])):r["voltage_mv"] for r in trace["points"]} if trace else {}
    grouped = defaultdict(list)
    rows = []
    names = set()
    for tone in cfg["tones"]:
        name = tone["name"]
        f = Fraction(tone["hz"])
        if f<=0 or not name or name in names:
            raise ValueError("Each tone needs a unique name and positive analog frequency")
        names.add(name)
        if "port" in tone:
            if not trace or "rail_mv_peak" in tone or "rail_deg" in tone:
                raise ValueError("Port tones require --pdn and no explicit rail amplitude or phase")
            if f not in points:
                raise ValueError(f"No PDN sample at {float(f)} Hz")
            ref = points[f][tone["port"]]
            wave = complex(number(ref["real"]),number(ref["imag"]))
            rail_mv,angle = abs(wave),math.degrees(cmath.phase(wave))
        else:
            rail_mv,angle = number(tone["rail_mv_peak"]),tone.get("rail_deg")
        if rail_mv < 0:
            raise ValueError("Rail peak amplitude cannot be negative")
        amp = rail_mv*1000*10**(-number(tone["rejection_db"])/20)
        side = tone.get("sideband")
        if side is None:
            if "carrier_hz" in tone or "carrier_deg" in tone:
                raise ValueError("Specify lower or upper when supplying a carrier")
            physical = f
        else:
            carrier = Fraction(tone["carrier_hz"])
            if side not in ("lower","upper") or carrier <= 0:
                raise ValueError("Use lower or upper and a positive carrier frequency")
            sign = 1 if side=="upper" else -1
            physical = carrier+sign*f
            carrier_angle = tone.get("carrier_deg")
            angle = (number(carrier_angle)+sign*number(angle)
                     if angle is not None and carrier_angle is not None else None)
        signed = physical%rate
        if signed>rate/2:
            signed -= rate
        phase = None
        if angle is not None and tone.get("response_deg") is not None:
            phase = math.remainder(number(angle)+number(tone["response_deg"]),360)
            if signed<0:
                phase = -phase
        alias = abs(signed)
        row = dict(name=name,hz=float(f),signed_product_hz=float(physical),sideband=side,
                   rail_mv_peak=rail_mv,input_uv_peak=amp,
                   alias_hz=float(alias),conjugated=signed<0,folded_deg=phase,in_band=lo<=alias<=hi)
        if row["in_band"]:
            grouped[alias].append(row)
        rows.append(row)
    bins = [group(f,grouped[f],f==0 or 2*f==rate) for f in sorted(grouped)]
    lower = math.hypot(*(b["lower_rms_uv"] for b in bins))
    upper = math.hypot(*(b["upper_rms_uv"] for b in bins))
    worst = max(bins,key=lambda b:b["upper_uv_peak"],default=None)
    high = worst["upper_uv_peak"] if worst else 0.
    low = max((b["lower_uv_peak"] for b in bins),default=0.)
    over = low>peak_limit or lower>rms_limit
    uncertain = not over and (high>peak_limit or upper>rms_limit)
    return dict(sample_hz=float(rate),band_hz=[float(lo),float(hi)],lsb_uv=lsb,tones=rows,bins=bins,
                peak_limit_uv=peak_limit,rms_limit_uv=rms_limit,lower_rms_uv=lower,upper_rms_uv=upper,
                upper_rms_lsb=upper/lsb,lower_spur_uv=low,upper_spur_uv=high,
                worst_alias_hz=worst["hz"] if worst else None,incomplete=uncertain,
                sampled_status="over" if over else "unconfirmed" if uncertain else "within")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--pdn",type=Path,help="JSON from transfer.py --trace for port-referenced tones")
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text(encoding="utf-8-sig"),parse_float=str)
        trace = json.loads(args.pdn.read_text(encoding="utf-8-sig")) if args.pdn else None
        result = analyze(cfg,trace)
        print(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError,OSError) as exc:
        p.error(str(exc))
    raise SystemExit({"over":1,"unconfirmed":3}.get(result["sampled_status"],0))
