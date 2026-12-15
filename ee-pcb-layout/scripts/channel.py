# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scikit-rf"]
# ///
"""Reconstruct the periodic receiver eye from a terminated S2P or differential S4P."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np
import skrf

from differential import receiver, common_metrics, pin_metrics
from eye import analyze as eye_metrics, finite, fold, plot


def network(cfg, folder, freq, load=skrf.Network):
    net = load(str(folder/cfg["network"]))
    f,s,z = net.f,net.s,net.z0
    ports = 4 if "differential" in cfg else 2
    if net.nports!=ports or len(f)<2 or np.any(net.port_modes!="S"):
        raise ValueError(f"Expected a sweep with {ports} single-ended ports")
    if not all(np.isfinite(x).all() for x in (f,s,z)) or f[0]<0 or np.any(np.diff(f)<=0):
        raise ValueError("Supply finite, increasing, nonnegative frequency data")
    if np.any(z!=z[0]) or np.any(z.imag!=0) or np.any(z.real<=0):
        raise ValueError("Provide constant positive real port references")
    if f[0]>0:
        dc = np.asarray(cfg.get("dc_s"),dtype=float)
        if dc.shape!=(ports,ports) or not np.isfinite(dc).all():
            raise ValueError(f"Supply the real {ports} x {ports} dc_s matrix for a sweep missing DC")
        f,s = np.r_[0,f],np.concatenate((dc[None],s))
    elif "dc_s" in cfg or np.max(abs(s[0].imag))>1e-10:
        raise ValueError("Use one real DC point")
    if freq[-1]>f[-1]:
        raise ValueError("Harmonic exceeds sweep")
    values = np.empty((len(freq),ports,ports),complex)
    for i,j in np.ndindex(ports,ports):
        values[:,i,j] = np.interp(freq,f,s[:,i,j])
    return values,z[0].real,int(np.count_nonzero(~np.isin(freq,f))),float(np.max(np.diff(f)))


def transfer(s,z,freq,rs,rl,cl):
    # Incident source wave from the open-circuit Thevenin voltage.
    zs,zl = z
    gs = (rs-zs)/(rs+zs)
    yl = 1/rl+2j*np.pi*freq*cl
    gl = (1-zl*yl)/(1+zl*yl)
    denominator = (1-gs*s[:,0,0])*(1-gl*s[:,1,1])-gs*gl*s[:,1,0]*s[:,0,1]
    if np.any(abs(denominator)<1e-14):
        raise ValueError("Singular terminated network")
    return math.sqrt(zs*zl)/(rs+zs)*(1+gl)*s[:,1,0]/denominator


def analyze(cfg,folder,export=None, *, load=skrf.Network):
    bits = cfg["bits"]
    if not isinstance(bits,str) or set(bits)!={"0","1"}:
        raise ValueError("Use a periodic binary pattern containing both levels")
    rate,edge,swing,delay,stop = (finite(cfg[k]) for k in
        ("rate_bps","edge_ps","swing_v","reference_delay_ps","stop_hz"))
    if min(rate,edge,swing)<=0 or edge*rate>=1e12:
        raise ValueError("Check bit rate, swing and edge duration")
    pair = "differential" in cfg
    if not pair:
        rs,rl,cl = (finite(cfg[k]) for k in ("source_ohm","load_ohm","load_pf"))
        if min(rs,rl)<=0 or cl<0:
            raise ValueError("Check source and load")
    per = cfg["samples_per_ui"]
    if type(per) is not int or per<4:
        raise ValueError("Use at least four samples per UI")
    n = len(bits)*per
    fundamental = rate/len(bits)
    count = math.floor(stop/fundamental)
    if count<len(bits)/2 or 2*count>=n:
        raise ValueError("Cover the bit-rate Nyquist frequency and sample above twice the last harmonic")
    k = np.arange(count+1)
    freq = k*fundamental
    s,z,interpolated,spacing = network(cfg,folder,freq,load)
    # Bit impulses convolved with a unit-width rectangle and a causal ramp kernel.
    levels = np.array(list(bits),dtype=float)
    source = np.fft.fft(levels)[k%len(bits)]*swing/len(bits)
    x,y = k/len(bits),freq*edge*1e-12
    source *= np.sinc(x)*np.sinc(y)*np.exp(-1j*np.pi*(x+y))
    align = np.exp(2j*np.pi*freq*delay*1e-12)
    if pair:
        plus,minus = receiver(cfg["differential"],s,z,freq,source,swing)
        spectrum = (plus-minus)*align
        cm_spec = (plus+minus)*align/2
        common = np.fft.irfft(cm_spec,n=n)*n
        if not np.isfinite(common).all():
            raise ValueError("Nonfinite common-mode response")
    else:
        gain = transfer(s,z,freq,rs,rl,cl*1e-12)
        spectrum = source*gain*align
    wave = np.fft.irfft(spectrum,n=n)*n
    reduced = np.fft.irfft(spectrum[:int(.8*count)+1],n=n)*n
    if not np.isfinite(wave).all():
        raise ValueError("Nonfinite channel response")
    times = [i/per for i in range(n+1)]
    volts = [*wave.tolist(),float(wave[0])]
    rows,skipped = fold(bits,times,volts,1.01/per)
    result = eye_metrics(cfg,rows,skipped)
    result.update(fundamental_hz=fundamental,last_hz=float(freq[-1]),harmonics=count,
                  interpolated=interpolated,max_spacing_hz=spacing,
                  dc_source="specified" if "dc_s" in cfg else "file",
                  reduced_band_delta_mv=1000*float(max(abs(wave-reduced))),
                  min_rx_v=min(volts),max_rx_v=max(volts))
    if pair:
        result["differential_status"] = result["sampled_status"]
        result["common"] = common_metrics(cfg["differential"],common,per)
        cm_reduced = np.fft.irfft(cm_spec[:int(.8*count)+1],n=n)*n
        result["common"]["reduced_band_delta_mv"] = 1000*float(max(abs(common-cm_reduced)))
        result["pins"] = pin_metrics(cfg["differential"],common+wave/2,common-wave/2)
        if result["common"]["margin_v"]<0 or (result["pins"]["margin_v"] or 0)<0:
            result["sampled_status"] = "over"
    else:
        result["dc_gain"] = float(gain[0].real)
    if export is not None:
        export.mkdir(parents=True,exist_ok=True)
        params = {k:cfg[k] for k in ("bits","rate_bps","sample_ui","setup_ps","hold_ps","vil_v","vih_v")}
        params.update(start_s=0,waveform="wave.csv",max_gap_ui=1.01/per)
        with (export/"wave.csv").open("w",newline="") as stream:
            writer = csv.writer(stream)
            if pair:
                writer.writerow(["time_s","voltage_v","plus_v","minus_v","common_v"])
                for t,v,c in zip(times,volts,[*common.tolist(),float(common[0])]):
                    writer.writerow([t/rate,v,c+v/2,c-v/2,c])
            else:
                writer.writerow(["time_s","voltage_v"])
                writer.writerows((t/rate,v) for t,v in zip(times,volts))
        (export/"eye.json").write_text(json.dumps(params,indent=2)+"\n")
        plot(export/"eye.svg",params,rows,result)
    return result


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--export",type=Path)
    args = p.parse_args()
    try:
        result = analyze(json.loads(args.config.read_text()),args.config.parent,args.export)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,IndexError,OSError,ArithmeticError,csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit(int(result["sampled_status"]=="over"))
