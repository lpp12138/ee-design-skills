"""Check a two-pole voltage follower with a capacitive load and series isolation."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile

from noise import checked


def loop(cfg, iso, pf):
    gain, ft, f2, ro, rl = (checked(cfg[k], True) for k in
        ("dc_gain", "gbw_hz", "second_pole_hz", "output_ohm", "load_ohm"))
    if cfg["feedback"] not in ("pin", "load"):
        raise ValueError("Select pin or load feedback")
    pin = cfg["feedback"] == "pin"
    c = pf*1e-12
    t1, t2 = gain/(math.tau*ft), 1/(math.tau*f2)
    tp = c*rl*(ro+iso)/(rl+ro+iso)
    tz = c*rl*iso/(rl+iso) if pin else 0.
    dc = gain*(rl+(iso if pin else 0))/(rl+ro+iso)
    if dc <= 1:
        raise ValueError("No unity crossover with this DC loop gain")
    # Each pole attenuates monotonically, and tp > tz. GBW bounds the crossing.
    low, high = 0., math.tau*ft
    for _ in range(75):
        w = (low+high)/2
        mag = dc*math.hypot(1,w*tz)/math.prod(math.hypot(1,w*t) for t in (t1,t2,tp))
        if mag > 1:
            low = w
        else:
            high = w
    phase = math.atan(w*tz)-sum(math.atan(w*t) for t in (t1,t2,tp))
    # Cubic characteristic polynomial has positive coefficients.
    stable = (t1*t2+t1*tp+t2*tp)*(t1+t2+tp+dc*tz) > t1*t2*tp*(1+dc)
    final = gain*rl/(rl+ro+iso)/(1+dc)
    return dict(load_pf=pf, crossover_hz=w/math.tau, phase_deg=180+math.degrees(phase),
                stable=stable, final_gain=final, dc_error_pct=100*(1-final))


def deck(cfg, iso, pf):
    pin = "out" if iso else "load"
    sense = pin if cfg["feedback"]=="pin" else "load"
    series = f"Riso out load {iso}" if iso else ""
    if cfg["feedback"] == "dual":
        sense = "sense"
        series += f"\nRf load sense {cfg['rf_ohm']}\nCf {pin} sense {cfg['cf_pf']*1e-12}"
    stop = cfg["max_settle_ns"]+cfg["hold_ns"]
    step = cfg["step_ns"]*1e-9
    return f"""Small signal follower, 10 mV ramp
Vin in 0 PWL(0 0 {cfg['rise_ns']*1e-9} 10m)
Eamp a 0 in {sense} {cfg['dc_gain']}
R1 a b 1k
C1 b 0 {cfg['dc_gain']/(math.tau*cfg['gbw_hz']*1000)}
Ebuf c 0 b 0 1
R2 c d 1k
C2 d 0 {1/(math.tau*cfg['second_pole_hz']*1000)}
Eout src 0 d 0 1
Ro src {pin} {cfg['output_ohm']}
{series}
Rl load 0 {cfg['load_ohm']}
Cl load 0 {pf*1e-12}
.options reltol=1e-6 vntol=1e-10
.control
set wr_singlescale
set numdgt=14
tran {step} {stop*1e-9} 0 {step}
wrdata step.dat v(load) v({pin})
quit
.endc
.end
"""


def transient(cfg, netlist, final, iso):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root/"step.cir").write_text(netlist)
        proc = subprocess.run(["ngspice","-n","-b","step.cir"], cwd=root,
                              capture_output=True, text=True)
        if proc.returncode or not (root/"step.dat").exists():
            raise ValueError(proc.stderr or proc.stdout)
        rows = [tuple(map(float,line.split())) for line in (root/"step.dat").read_text().splitlines()]
    if not rows or rows[-1][0]*1e9 < (cfg["max_settle_ns"]+cfg["hold_ns"])*.999999:
        raise ValueError("Incomplete ngspice transient")
    ratio = [v/(.01*final) for _,v,_ in rows]
    pin_final = .01*final*(1+iso/cfg['load_ohm'])
    pin = [v/pin_final for _,_,v in rows]
    if not all(map(math.isfinite,ratio+pin)):
        raise ValueError("Nonfinite step response")
    last = max((i for i,x in enumerate(ratio) if abs(x-1)*100>cfg["settle_band_pct"]), default=-1)
    settled = rows[last+1][0]*1e9 if last+1<len(rows) else None
    return max(0.,100*(max(ratio)-1)), max(0.,100*(max(pin)-1)), settled


def analyze(cfg, loop_model=loop):
    for key in ("min_phase_deg","settle_band_pct","max_settle_ns","hold_ns","rise_ns","step_ns"):
        checked(cfg[key],True)
    for key in ("max_overshoot_pct","max_dc_error_pct"):
        checked(cfg[key])
    if cfg["settle_band_pct"]>=100 or cfg["rise_ns"]>cfg["max_settle_ns"]:
        raise ValueError("Use a band below 100 percent and a rise within the settling deadline")
    installed = checked(cfg["installed_ohm"])
    loads = sorted({checked(x,True) for x in cfg["loads_pf"]})
    if not loads:
        raise ValueError("Provide load capacitances")
    options = sorted({installed, *map(checked,cfg["candidates_ohm"])})
    results = []
    for iso in options:
        cases = []
        for pf in loads:
            row = loop_model(cfg,iso,pf)
            over = pin_over = settled = None
            if row["stable"]:
                over,pin_over,settled = transient(cfg,deck(cfg,iso,pf),row["final_gain"],iso)
            failed = [name for name, bad in (
                ("unstable",not row["stable"]), ("phase",row["phase_deg"]<cfg["min_phase_deg"]),
                ("dc",row["dc_error_pct"]>cfg["max_dc_error_pct"]),
                ("overshoot",over is not None and over>cfg["max_overshoot_pct"]),
                ("settling",row["stable"] and (settled is None or settled>cfg["max_settle_ns"]))) if bad]
            row.update(overshoot_pct=over,pin_overshoot_pct=pin_over,settle_ns=settled,failed=failed)
            cases.append(row)
        results.append(dict(iso_ohm=iso,cases=cases,meets=all(not x["failed"] for x in cases),
                            worst_phase=min(cases,key=lambda r:r["phase_deg"]),
                            dc_error_pct=cases[0]["dc_error_pct"]))
    current = next(x for x in results if x["iso_ohm"]==installed)
    return dict(feedback=cfg["feedback"],installed=current,candidates=results,
                recommended=next((x for x in results if x["meets"]),None),
                sampled_status="within" if current["meets"] else "over")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    args = p.parse_args()
    try:
        data = analyze(json.loads(args.config.read_text()))
        print(json.dumps(data,indent=2,allow_nan=False))
    except (ValueError, TypeError, KeyError, ArithmeticError, OSError) as exc:
        p.error(str(exc))
    raise SystemExit(int(data["sampled_status"]=="over"))
