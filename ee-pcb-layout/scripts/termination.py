"""Sweep point-to-point source termination using ngspice and a fixed receiver clock."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import tempfile

from eye import analyze as eye_metrics, finite, plot, traces


def positive(value, zero=False):
    x = finite(value)
    if x<0 or (not zero and x==0):
        raise ValueError("Check line, driver and timing parameters")
    return x


def simulate(cfg, corner, resistor, folder):
    ui = 1e12/positive(cfg["rate_bps"])
    bits = cfg["bits"]
    if not isinstance(bits,str) or set(bits)!={"0","1"}:
        raise ValueError("Specify both levels in the binary pattern")
    warm = cfg["warmup_patterns"]
    if type(warm) is not int or warm<0:
        raise ValueError("Use a nonnegative integer warmup count")
    driver,z0,flight,edge = (positive(corner[k]) for k in
        ("driver_ohm","z0_ohm","flight_ps","edge_ps"))
    load = positive(corner["load_pf"],True)
    swing = positive(cfg["swing_v"])
    delay = positive(cfg["reference_delay_ps"],True)
    if edge>=ui:
        raise ValueError("Edge must finish in one UI")
    step = min(positive(cfg["step_ps"]),edge/8,flight/8,ui/40)
    lead = positive(corner.get("lead_ps",0),True)
    if lead > flight:
        raise ValueError("Lead delay exceeds total flight time")
    lead_z = positive(corner.get("lead_z0_ohm",z0))
    # A zero-ohm link on a uniform trace has no physical discontinuity.
    # A redundant transmission-line junction can create interpolation spikes.
    split = bool(lead and (resistor or lead_z != z0))
    if split:
        step = min(step, lead/4)
        if flight > lead:
            step = min(step,(flight-lead)/4)
        far = "tx" if lead < flight else "rx"
        near = "before" if resistor else far
        network = [f"Rsource src pin {driver}",
                   f"Tlead pin 0 {near} 0 Z0={lead_z} TD={lead*1e-12}"]
        if resistor:
            network.append(f"Rseries before {far} {resistor}")
        if lead < flight:
            network.append(f"Tline tx 0 rx 0 Z0={z0} TD={(flight-lead)*1e-12}")
        probes = f"v(rx) v({far}) v(pin) v({near})"
        columns = ["time_s","voltage_v","tx_v","pin_v","before_v"]
    else:
        network = [f"Rsource src tx {driver+resistor}",
                   f"Tline tx 0 rx 0 Z0={z0} TD={flight*1e-12}"]
        probes = "v(rx) v(tx)"
        columns = ["time_s","voltage_v","tx_v"]
    circuit = "\n".join(network)
    start = (warm*len(bits)*ui+delay)*1e-12
    stop = start+(len(bits)+1)*ui*1e-12
    pattern = bits*(warm+2+int(delay/(ui*len(bits))))
    lines = [f"Vtx src 0 PWL(0 {int(bits[0])*swing}"]
    for i in range(1,len(pattern)):
        if i*ui>stop*1e12:
            break
        if pattern[i]!=pattern[i-1]:
            lines.append(f"+ {i*ui*1e-12} {int(pattern[i-1])*swing} {(i*ui+edge)*1e-12} {int(pattern[i])*swing}")
    lines[-1] += ")"
    source = "\n".join(lines)
    cap = f"Crx rx 0 {load*1e-12}" if load else ""
    deck = f"""NRZ point-to-point source termination
{source}
{circuit}
{cap}
Rleak rx 0 1e12
.control
set numdgt=16
set wr_singlescale
tran {step*1e-12} {stop} 0 {step*1e-12}
wrdata response.dat {probes}
quit
.endc
.end
"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/"line.cir").write_text(deck)
        proc = subprocess.run(["ngspice","-n","-b","line.cir"],cwd=tmp,text=True,capture_output=True)
        out = root/"response.dat"
        if proc.returncode or not out.exists():
            raise ValueError(proc.stderr or proc.stdout)
        response = [tuple(map(finite,line.split())) for line in out.read_text().splitlines()]
        if not response or response[-1][0]<stop*(1-1e-9):
            raise ValueError("Incomplete transient: "+proc.stderr)
    params = {k:cfg[k] for k in ("bits","rate_bps","sample_ui","setup_ps","hold_ps","vil_v","vih_v")}
    params.update(start_s=start,waveform="wave.csv",max_gap_ui=1.1*step/ui)
    with (folder/"wave.csv").open("w",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(response)
    rows,skipped = traces(params,folder)
    if skipped:
        raise ValueError(f"Incomplete simulated UI coverage: {skipped}")
    result = eye_metrics(params,rows,skipped)
    peaks = [(v,i,t) for i,_,points in rows for t,v in points]
    low,high = min(peaks),max(peaks)
    limits = dict(aperture=result["aperture_margin_v"],undershoot=low[0]-finite(cfg["min_rx_v"]),
                  overshoot=finite(cfg["max_rx_v"])-high[0])
    result.update(min_rx_v=low[0],max_rx_v=high[0],min_bit=low[1],max_bit=high[1],
                  reflection=((driver-lead_z)/(driver+lead_z) if lead else
                              (driver+resistor-z0)/(driver+resistor+z0)),step_ps=step,
                  lead_ps=lead, post_ps=flight-lead, split_line=split,
                  margin_v=min(limits.values()),failed=[k for k,v in limits.items() if v<0])
    result["sampled_status"] = "over" if result["failed"] else "within"
    return result,params,rows,deck


def analyze(cfg, export=None):
    installed = positive(cfg["installed_ohm"],True)
    values = sorted({installed,*(positive(x,True) for x in cfg["candidates_ohm"])})
    if not isinstance(cfg["corners"],dict) or not cfg["corners"]:
        raise ValueError("Specify at least one line corner")
    tolerance = positive(cfg.get("tolerance_pct",0),True)/100
    if tolerance>=1 or finite(cfg["min_rx_v"])>=finite(cfg["max_rx_v"]):
        raise ValueError("Check resistor tolerance and receiver voltage limits")
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for i,resistor in enumerate(values):
            cases = {}
            for j,(name,corner) in enumerate(cfg["corners"].items()):
                actuals = sorted({resistor*(1-tolerance),resistor*(1+tolerance)})
                for k,actual in enumerate(actuals):
                    suffix = "" if len(actuals)==1 else ("_lo" if k==0 else "_hi")
                    folder = Path(tmp) if export is None else export/f"r{i}_c{j}{suffix}"
                    folder.mkdir(parents=True,exist_ok=True)
                    case,params,rows,deck = simulate(cfg,corner,actual,folder)
                    case.update(line_corner=name,actual_ohm=actual)
                    if export is not None:
                        (folder/"line.cir").write_text(deck)
                        (folder/"eye.json").write_text(json.dumps(params,indent=2)+"\n")
                        plot(folder/"eye.svg",params,rows,case)
                        case["directory"] = folder.name
                    cases[name+suffix] = case
            worst = min(cases,key=lambda key:cases[key]["margin_v"])
            results.append(dict(series_ohm=resistor,cases=cases,worst_corner=worst,
                                margin_v=cases[worst]["margin_v"],
                                aperture_margin_v=min(c["aperture_margin_v"] for c in cases.values()),
                                min_rx_v=min(c["min_rx_v"] for c in cases.values()),
                                max_rx_v=max(c["max_rx_v"] for c in cases.values())))
    current = next(r for r in results if r["series_ohm"]==installed)
    best = max((r for r in results if r["margin_v"]>=0),key=lambda r:r["margin_v"],default=None)
    return dict(installed=current,recommended=best,candidates=results,
                sampled_status="over" if current["margin_v"]<0 else "within")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--export",type=Path,help="Keep ngspice decks, two-node CSV and receiver eye files")
    args = p.parse_args()
    try:
        report = analyze(json.loads(args.config.read_text()),args.export)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,ArithmeticError,csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit(int(report["sampled_status"]=="over"))
