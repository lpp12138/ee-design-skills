# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Step response of a selected uniform KiCad parallel run using two lossless ngspice modes."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import tempfile

import sexpdata
from coupled_load import compare, loads, probe_columns, probe_summary, write_comparison
from coupled_scope import capture, capture_plan, write_samples
from coupled_wave import excursions, plot
from crosstalk import analyze
from kicad_routes import children, field
from return_path import attr, net_name


def positive(x):
    if type(x) not in (int, float) or not 0 < x < math.inf:
        raise ValueError("Expected positive finite numeric parameters")
    return float(x)


def select(board, cfg):
    victim, aggressor = cfg["victim"], cfg["aggressor"]
    gap, width = positive(cfg["gap_mm"]), positive(cfg["width_mm"])
    data = analyze(board, victim, [aggressor], gap+1e-6, 0)
    if data["incomplete"]:
        raise ValueError("Missing straight traces or selected nets contain unsupported arcs")
    matches = []
    for run in data["runs"]:
        if run["layer"] != cfg["layer"] or abs(run["min_gap_mm"]-gap) > 1e-9:
            continue
        for i in (0, 1):
            if all(math.dist(run[k+"_mm"][i], cfg[k+"_near_mm"]) < 1e-7 for k in ("victim", "aggressor")):
                matches.append((run, i))
    if len(matches) != 1:
        raise ValueError("Expected one parallel run matching layer, gap and both near endpoints")
    run, i = matches[0]
    result = dict(layer=run["layer"], length_mm=run["length_mm"], gap_mm=gap, width_mm=width,
                  victim=victim, aggressor=aggressor)
    names = {n[1]: n[2] for n in children(board, "net") if len(n) >= 3}
    for name in ("victim", "aggressor"):
        ends = run[name+"_mm"]
        result[name+"_near_mm"], result[name+"_far_mm"] = ends[i], ends[1-i]
        # Check every constituent segment, including width changes inside a merged run.
        # Projected ends can be fractional nanometres on diagonal runs.
        a, b = ends
        length = run["length_mm"]
        u, v = [(y-x)/length for x, y in zip(a, b)]
        found = False
        for track in children(board, "segment"):
            if net_name(track, names) != cfg[name] or attr(track, "layer") != cfg["layer"]:
                continue
            offsets = [(x-a[0], y-a[1]) for x, y in (field(track, k) for k in ("start", "end"))]
            if any(abs(u*y-v*x) > 1e-9 for x, y in offsets):
                continue
            start, end = sorted(u*x+v*y for x, y in offsets)
            if max(0, start) < min(length, end)-1e-9:
                found = True
                if abs(float(attr(track, "width"))-width) > 1e-9:
                    raise ValueError("Model requires equal uniform widths")
        if not found:
            raise ValueError("Cannot verify trace widths")
    return result


def convert(side):
    # Ve=(Va+Vb)/2, Vo=(Va-Vb)/2. Ia=Ie+Io, Ib=Ie-Io.
    # SPICE senses current into the voltage source, opposite to current into the line.
    return f"""Eadd{side} h{side} 0 b{side} 0 0.5
Eeven{side} e{side} h{side} a{side} 0 0.5
Eodd{side} o{side} 0 a{side} b{side} 0.5
Fae{side} a{side} 0 Eeven{side} -1
Fao{side} a{side} 0 Eodd{side} -1
Fbe{side} b{side} 0 Eeven{side} -1
Fbo{side} b{side} 0 Eodd{side} 1"""


def drive_network(cfg, driver):
    if driver is None:
        return f'Rdrive drive an {positive(cfg["source_ohm"])}'
    high, low = driver["driver_high_ohm"], driver["driver_low_ohm"]
    series = driver["actual_series_ohm"]
    before, after = feed_delays(driver)
    pin = "pin" if series or before or after else "an"
    # Interpolate the driver resistance with the commanded source voltage.
    # This preserves the loaded high state before a falling edge.
    if high == low:
        source = f"Rdrive drive {pin} {high}"
    else:
        slope = (high-low)/positive(cfg["drive_v"])
        source = f"Bdrive drive {pin} I=V(drive,{pin})/({low}+({slope})*V(drive))"
    network = [source]
    if before:
        network.append(f'Tlead pin 0 pre 0 Z0={driver["feed_z0_ohm"]} TD={before*1e-12}')
        pin = "pre"
    if series:
        load = "post" if after else "an"
        network.append(f"Rseries {pin} {load} {series}")
        pin = load
    if after:
        network.append(f'Tpost {pin} 0 an 0 Z0={driver["feed_z0_ohm"]} TD={after*1e-12}')
    return "\n".join(network)


def feed_delays(driver):
    if not driver or "position_mm" not in driver:
        return 0, 0
    before, after = driver["lead_ps"], driver["post_ps"]
    # Avoid an artificial junction on an uninterrupted zero-ohm link.
    return (before, after) if driver["actual_series_ohm"] else (0, before+after)


def simulate(cfg, run, edge="rise", driver=None):
    length = run["length_mm"]
    even, odd = [positive(cfg[m+"_ps_per_mm"])*length for m in ("even", "odd")]
    duration, stop = positive(cfg[edge+"_ps"]), positive(cfg["observe_ps"])
    drive = positive(cfg["drive_v"])
    initial, final = (drive, 0) if edge == "fall" else (0, drive)
    step = min(positive(cfg["step_ps"]), duration/32, even/32, odd/32)
    before, after = feed_delays(driver)
    tail = (driver or {}).get("tail_ps", 0)
    quiet = run.get("victim_route", {})
    near, far = quiet.get("near_ps", 0), quiet.get("far_ps", 0)
    for delay in (before, after, tail, near, far):
        if delay:
            step = min(step, delay/16)
    if stop < duration+2*(max(even, odd)+before+after+tail+near+far) or (duration+stop)/step > 500000:
        raise ValueError("Observe at least an edge plus a round trip and at most 500000 steps")
    pin_probe = " v(pin)" if driver and "position_mm" in driver else ""
    receiver = "rx" if tail else "af"
    tail_line = f'Ttail af 0 rx 0 Z0={driver["feed_z0_ohm"]} TD={tail*1e-12}' if tail else ""
    tail_probe = " v(rx)" if tail else ""
    bn, bf = ("vn" if near else "bn"), ("vf" if far else "bf")
    near_line = f'Tnear bn 0 vn 0 Z0={quiet["z0_ohm"]} TD={near*1e-12}' if near else ""
    far_line = f'Tfar bf 0 vf 0 Z0={quiet["z0_ohm"]} TD={far*1e-12}' if far else ""
    boundaries = (" v(bn)" if near else "")+(" v(bf)" if far else "")
    components, grounds = loads(cfg, receiver, bn, bf)
    returns = [node for node in grounds.values() if node != "0"]
    ground_probes = "".join(f" v({node})" for node in returns)
    lead = duration
    deck = f"""Symmetric lossless even and odd mode lines
Vstep drive 0 PWL(0 {initial} {lead*1e-12} {initial} {(lead+duration)*1e-12} {final})
{drive_network(cfg, driver)}
{tail_line}
Rload {receiver} 0 {positive(cfg["aggressor_far_ohm"])}
{near_line}
{far_line}
Rnear {bn} 0 {positive(cfg["victim_near_ohm"])}
Rfar {bf} 0 {positive(cfg["victim_far_ohm"])}
{components}
{convert("n")}
{convert("f")}
Teven en 0 ef 0 Z0={positive(cfg["even_ohm"])} TD={even*1e-12}
Todd on 0 of 0 Z0={positive(cfg["odd_ohm"])} TD={odd*1e-12}
.control
set numdgt=16
set wr_singlescale
tran {step*1e-12} {(lead+stop)*1e-12} 0 {step*1e-12}
wrdata wave.dat v(an) v(af) v({bn}) v({bf}){pin_probe}{boundaries}{tail_probe}{ground_probes}
quit
.endc
.end
"""
    if boundaries:
        # Multiple ideal lines can recursively schedule reflection breakpoints.
        # Bound the integration step explicitly and test convergence by halving it.
        deck = "\n".join(line+" REL=3" if line.startswith("T") else line for line in deck.split("\n"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path/"pair.cir").write_text(deck)
        proc = subprocess.run(["ngspice", "-n", "-b", "pair.cir"], cwd=tmp, text=True,
                              capture_output=True, timeout=60)
        if proc.returncode or not (path/"wave.dat").exists():
            raise ValueError("ngspice failed: "+proc.stderr[-500:])
        rows = []
        for line in (path/"wave.dat").read_text().splitlines():
            t, an, af, bn, bf, *extra = map(float, line.split())
            if len(extra) != len(returns)+sum(map(bool, (pin_probe, near, far, tail_probe))):
                raise ValueError("Unexpected transient columns")
            ground_values = extra[-len(returns):] if returns else []
            if returns:
                del extra[-len(returns):]
            if quiet:
                offset = int(bool(pin_probe))
                inlet = extra.pop(offset) if near else bn
                outlet = extra.pop(offset) if far else bf
                extra[offset:offset] = [inlet*1000, outlet*1000]
            if grounds:
                tip = extra.pop() if tail else af
                extra.extend(probe_columns(grounds, ground_values, tip, bn, bf))
                if tail:
                    extra.append(tip)
            row = (t*1e12-lead, an, af, bn*1000, bf*1000, *extra)
            if not all(map(math.isfinite, row)) or (rows and not 0 < row[0]-rows[-1][0] <= step*1.01):
                raise ValueError("Invalid transient data")
            rows.append(row)
        if not rows or rows[-1][0] < stop*(1-1e-8):
            raise ValueError("Incomplete transient: "+proc.stderr[-500:])
    model = {k: cfg[k] for k in ("even_ohm", "odd_ohm", "even_ps_per_mm", "odd_ps_per_mm",
                                  "drive_v", edge+"_ps", "source_ohm", "aggressor_far_ohm",
                                  "victim_near_ohm", "victim_far_ohm")}
    if "input_pf" in cfg:
        model["input_pf"] = cfg["input_pf"]
    if "_bench_probes" in cfg:
        model["probes"] = cfg["_bench_probes"]
    if driver is not None:
        del model["source_ohm"]
        model.update(driver)
    report = dict(run=run, edge=edge, model_source=cfg["model_source"], model=model, even_ps=even, odd_ps=odd,
                  step_ps=step, observe_ps=stop, sample_node=receiver)
    if grounds:
        offset = 5+int(bool(pin_probe))+2*int(bool(quiet))
        report["probe_readings"] = probe_summary(rows, grounds, offset)
        limits = {"victim_near": cfg["next_limit_mv"], "victim_far": cfg["fext_limit_mv"]}
        for i, port in enumerate(grounds):
            probe = model["probes"][port]
            if "scope" in probe:
                scope = capture(rows, offset+1+2*i, probe["scope"], limits.get(port))
                report["probe_readings"][port]["scope"] = scope
    if pin_probe:
        report["pin_min_v"] = min(row[5] for row in rows)
        report["pin_max_v"] = max(row[5] for row in rows)
    if quiet:
        report["boundary"] = {}
        for key, column in (("next", 5), ("fext", 6)):
            column += int(bool(pin_probe))
            peak = max(rows, key=lambda r: abs(r[column]))
            report["boundary"][key] = dict(peak_mv=peak[column], peak_ps=peak[0])
    for key, column in (("next", 3), ("fext", 4)):
        limit = positive(cfg[key+"_limit_mv"])
        peak = max(rows, key=lambda r: abs(r[column]))
        values = [r[column] for r in rows]
        report[key] = dict(min_mv=min(values), max_mv=max(values), peak_mv=peak[column],
                           peak_ps=peak[0], limit_mv=limit, margin_mv=limit-abs(peak[column]),
                           **excursions(rows, column, limit))
    for port, key in (("victim_near", "next"), ("victim_far", "fext")):
        if port in grounds:
            reading = report["probe_readings"][port]
            reading["tip_margin_mv"] = report[key]["limit_mv"]-abs(reading["tip_peak_mv"])
            reading["disagrees_with_pad"] = (reading["tip_margin_mv"] < 0) != (report[key]["margin_mv"] < 0)
    report["sampled_status"] = "over" if any(report[k]["margin_mv"] < 0 for k in ("next","fext")) else "within"
    return report, deck, rows


def encode(result):
    return json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)


def save(folder, result, circuit, wave):
    output = encode(result)
    folder.mkdir(exist_ok=True)
    if any("scope" in p for p in result.get("probe_readings", {}).values()):
        write_samples(folder/"scope.csv", result, wave)
    plot(folder/"wave.svg", result, wave)
    (folder/"pair.cir").write_text(circuit)
    (folder/"report.json").write_text(output+"\n")
    with (folder/"excursions.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["port", "start_ps", "end_ps", "duration_ps",
                                              "peak_mv", "peak_ps", "clipped_start", "clipped_end"])
        writer.writeheader()
        for port in ("next", "fext"):
            for event in result[port]["excursions"]:
                writer.writerow(dict(port=port, **event))
    with (folder/"wave.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        columns = ["time_ps","aggressor_near_v","aggressor_far_v","next_mv","fext_mv"]
        if "pin_min_v" in result:
            columns.append("driver_pin_v")
        if "boundary" in result:
            columns.extend(["boundary_next_mv", "boundary_fext_mv"])
        for port in result.get("probe_readings", {}):
            columns.extend([port+"_ground_mv", port+"_tip_mv"])
        if result["sample_node"] == "rx":
            columns.append("receiver_v")
        writer.writerow(columns)
        writer.writerows(wave)


def analyze_case(cfg, run, spec, evidence, folder):
    if folder:
        folder.mkdir(exist_ok=True)
    if spec is not None:
        from coupled_sweep import sweep
        result = sweep(cfg, run, spec, folder, simulate, save)
        if evidence:
            result["routed_feed"] = evidence
        if "input_pf" in cfg:
            result["input_pf"] = cfg["input_pf"]
        if "_bench_probes" in cfg:
            result["probes"] = cfg["_bench_probes"]
        if folder:
            (folder/"report.json").write_text(encode(result)+"\n")
    else:
        result, circuit, wave = simulate(cfg, run)
        if folder:
            save(folder, result, circuit, wave)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--probe", type=Path, help="Compare shunt probes against the unprobed design")
    p.add_argument("--sweep", type=Path, help="Source resistance and rise-time grid with signal constraint")
    p.add_argument("--out", type=Path, help="New directory for the netlist, report and waveform")
    args = p.parse_args()
    try:
        cfg = json.loads(args.config.read_text())
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb" or not isinstance(cfg["model_source"], str) or not cfg["model_source"].strip():
            raise ValueError("Expected a KiCad board and documented model source")
        run = select(board, cfg)
        if "victim_route" in cfg:
            from coupled_route import victim_route
            run["victim_route"] = victim_route(board, run, cfg["victim_route"])
        if "_bench_probes" in cfg:
            raise ValueError("Specify probe data using --probe")
        spec = json.loads(args.sweep.read_text()) if args.sweep else None
        evidence = None
        if args.sweep and not isinstance(spec, dict):
            raise ValueError("Expected a sweep object")
        if spec and isinstance(spec.get("feed"), dict) and "route" in spec["feed"]:
            from coupled_route import resolve
            spec, evidence = resolve(board, run, spec, cfg)
        if args.out and args.out.exists():
            raise ValueError("Use a new output directory")
        with tempfile.TemporaryDirectory(dir=args.out.parent if args.out else None) as tmp:
            folder = Path(tmp) if args.out else None
            result = analyze_case(cfg, run, spec, evidence, folder)
            if args.probe:
                probes = json.loads(args.probe.read_text())
                if not isinstance(probes, dict) or not probes:
                    raise ValueError("Expected at least one probe")
                paired = analyze_case(dict(cfg, _bench_probes=probes), run, spec, evidence,
                                      folder/"probed" if folder else None)
                result["probe_comparison"] = compare(result, paired, probes)
                comparison = result["probe_comparison"]
                plans = capture_plan(comparison["cases"])
                if plans:
                    comparison["capture_plan"] = plans
                if folder:
                    write_comparison(folder/"probe-comparison.csv", result["probe_comparison"])
            output = encode(result)
            if folder:
                (folder/"report.json").write_text(output+"\n")
                if args.out.exists():
                    raise ValueError("Use a new output directory")
                folder.rename(args.out)
        print(output)
    except (ValueError, OSError, KeyError, IndexError, ArithmeticError, TypeError, subprocess.TimeoutExpired,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc))
    raise SystemExit(int(result["sampled_status"] == "over"))
