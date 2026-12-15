"""Integrate clock SSB phase noise and budget independent ADC timing errors."""
import argparse
import csv
import json
import math
from pathlib import Path

from noise import checked


def finite(x):
    x = float(x)
    if not math.isfinite(x):
        raise ValueError("Expected a finite dB level")
    return x


def integrate(path, lo, hi):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        points = [(checked(float(r["offset_hz"]),True),finite(r["ssb_dbc_hz"]))
                  for r in csv.DictReader(stream)]
    if len(points)<2 or not points[0][0]<=lo<hi<=points[-1][0]:
        raise ValueError("Provide a phase noise trace covering the integration band")
    parts = []
    for (a,x),(b,y) in zip(points,points[1:]):
        if b<=a:
            raise ValueError("Offsets must increase strictly")
        left,right = max(lo,a),min(hi,b)
        if left>=right:
            continue
        # dBc/Hz linear on log-frequency implies a power law in linear units.
        slope = math.log(10)*(y-x)/(10*math.log(b/a))
        start = math.exp(math.log(10)*x/10+slope*math.log(left/a))
        width = math.log(right/left)
        power = start*left*(width if slope==-1 else math.expm1((slope+1)*width)/(slope+1))
        parts.append(dict(lo_hz=left,hi_hz=right,ssb_power=power))
    total = math.fsum(row["ssb_power"] for row in parts)
    if not total>0:
        raise ValueError("Expected nonzero integrated phase noise")
    for row in parts:
        row["variance_fraction"] = row["ssb_power"]/total
    return total,parts


def fold(f,rate):
    return min(f%rate,(-f)%rate)


def analyze(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    clock = checked(cfg["clock_hz"],True)
    lo,hi = [checked(x,True) for x in cfg["band_hz"]]
    power,parts = integrate(path.parent/cfg["spectrum"],lo,hi)
    phase = math.sqrt(2*power)
    clock_fs = phase*1e15/(math.tau*clock)
    fixed_fs = math.hypot(checked(cfg["aperture_fs"]),checked(cfg["buffer_fs"]))
    total_fs = math.hypot(clock_fs,fixed_fs)
    spurs = []
    seen = set()
    for row in cfg.get("spurs",[]):
        offset = checked(row["offset_hz"],True)
        level = finite(row["ssb_dbc"])
        if offset in seen or level>=0:
            raise ValueError("Supply one negative dBc level per distinct PM spur offset")
        seen.add(offset)
        spurs.append((offset,level))
    cases = {}
    for name,row in cfg["cases"].items():
        f = checked(row["input_hz"],True)
        alias = fold(f,clock)
        if alias in (0,clock/2):
            raise ValueError("Avoid a sampled carrier exactly at DC or Nyquist")
        target = finite(row["min_snr_db"])
        other = 10**(-finite(row["other_snr_db"])/10)
        gain = math.tau*f*1e-15
        ratio = gain*total_fs
        snr = -10*math.log10(other+ratio**2)
        # Solve for the clock contribution alone after all other independent noise.
        room = 10**(-target/10)-other-(gain*fixed_fs)**2
        allowance = math.sqrt(room)/gain if room>=0 else None
        lines = []
        for offset,level in spurs:
            lines.append(dict(offset_hz=offset,clock_ssb_dbc=level,
                              adc_ssb_dbc=level+20*math.log10(f/clock),
                              lower_hz=fold(f-offset,clock),upper_hz=fold(f+offset,clock)))
        locations = [x[k] for x in lines for k in ("lower_hz","upper_hz")]
        ambiguous = len(locations)!=len(set(locations)) or bool(set(locations)&{0,clock/2,alias})
        cases[name] = dict(input_hz=f,alias_hz=alias,jitter_snr_db=-20*math.log10(ratio),
                           combined_snr_db=snr,min_snr_db=target,margin_db=snr-target,
                           clock_allowance_fs=allowance,sidebands=lines,sideband_collision=ambiguous)
    if not cases:
        raise ValueError("Specify at least one analog input")
    worst = min(cases,key=lambda key:cases[key]["margin_db"])
    return dict(clock_hz=clock,band_hz=[lo,hi],integrated_ssb_dbc=10*math.log10(power),
                phase_rms_rad=phase,clock_fs=clock_fs,fixed_fs=fixed_fs,total_fs=total_fs,
                segments=parts,cases=cases,worst_case=worst,margin_db=cases[worst]["margin_db"],
                sampled_status="over" if cases[worst]["margin_db"]<0 else "within")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.config)
        print(json.dumps(report,indent=2,allow_nan=False,ensure_ascii=False))
    except (ValueError,TypeError,KeyError,IndexError,OSError,ArithmeticError,AttributeError,csv.Error) as exc:
        parser.error(str(exc))
    raise SystemExit(int(report["sampled_status"]=="over"))
