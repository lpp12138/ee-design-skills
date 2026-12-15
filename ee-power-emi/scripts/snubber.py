"""Fit a switch-node resonance from added capacitors and screen series RC shunts in ngspice."""
import argparse
import itertools
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

from damping import value


def fit(plan):
    points = [(value(p["added_pf"], True), value(p["ring_mhz"])) for p in plan["measurements"]]
    if len(points) < 2 or min(x for x, _ in points) != 0 or max(x for x, _ in points) == 0:
        raise ValueError("Measure a baseline and at least one positive added capacitance")
    # Linear least squares on period squared (ns^2) versus added capacitance (pF).
    pairs = [(x, (1000/f)**2) for x, f in points]
    cx, cy = [sum(v)/len(v) for v in zip(*pairs)]
    slope = sum((x-cx)*(y-cy) for x, y in pairs)/sum((x-cx)**2 for x, y in pairs)
    if slope <= 0:
        raise ValueError("No positive inductance from the measured frequency shift")
    loaded = cy/slope-cx
    cp = loaded-value(plan.get("probe_pf", 0), True)
    if cp <= 0:
        raise ValueError("Fitted capacitance cannot account for probe loading")
    inductance = slope*1000/(2*math.pi)**2
    errors = [100*(1000/math.sqrt(slope*(loaded+x))/f-1) for x, f in points]
    return dict(loop_nh=inductance, loaded_pf=loaded, node_pf=cp,
                characteristic_ohm=math.sqrt(1000*inductance/cp),
                unprobed_mhz=1000/math.sqrt(slope*cp),
                frequency_errors_percent=errors, max_error_percent=max(map(abs, errors)))


def deck(plan, model, candidates, step_ns):
    period = 1e6/plan["switch_khz"]
    edge = plan["edge_ns"]
    lines = ["Switch node, unprobed, symmetric 50 percent trapezoid",
             ".options reltol=1e-6 abstol=1e-12 vntol=1e-9",
             f"Vdrive src 0 pulse(0 {plan['swing_v']} 0 {edge}n {edge}n {period/2-edge}n {period}n)"]
    measures = []
    for i, (r, c) in enumerate(candidates):
        lines += [f"Rloop{i} src n{i} {plan['loop_ohm']}",
                  f"Lloop{i} n{i} sw{i} {model['loop_nh']}n",
                  f"Cnode{i} sw{i} 0 {model['node_pf']}p"]
        if c:
            lines += [f"Rsn{i} sw{i} rc{i} {r}", f"Csn{i} rc{i} 0 {c}p"]
            measures.append(f"let heat{i} = (v(sw{i})-v(rc{i}))^2/{r}")
        for j in (1, 2):
            window = f"from={j*period}n to={(j+1)*period}n"
            measures += [f"meas tran hi{i}_{j} max v(sw{i}) {window}",
                         f"meas tran lo{i}_{j} min v(sw{i}) {window}"]
            if c:
                measures.append(f"meas tran pw{i}_{j} avg heat{i} {window}")
        if c:
            for label, start, stop in (("rise", 2, 2.5), ("fall", 2.5, 3)):
                window = f"from={start*period}n to={stop*period}n"
                measures += [f"meas tran {label}p{i} max heat{i} {window}",
                             f"meas tran {label}e{i} integ heat{i} {window}"]
    lines += [".control", "set numdgt=14", f"tran {step_ns}n {3*period}n 0 {step_ns}n",
              *measures, "quit", ".endc", ".end"]
    return "\n".join(lines)+"\n"


def simulate(text, candidates):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"snubber.cir"
        path.write_text(text)
        proc = subprocess.run(["ngspice", "-n", "-b", path.name], cwd=tmp, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode or "aborted" in proc.stdout.lower():
        raise ValueError(proc.stdout[-800:])
    data = {k: float(v) for k, v in re.findall(r"^((?:hi|lo|pw)\d+_[12])\s*=\s*(\S+)", proc.stdout, re.M)}
    if len(data) != 6*len(candidates)-2 or not all(map(math.isfinite, data.values())):
        raise ValueError("Incomplete ngspice measurements: "+proc.stdout[-500:])
    pulses = {k: float(v) for k, v in re.findall(r"^((?:rise|fall)[pe]\d+)\s*=\s*(\S+)", proc.stdout, re.M)}
    if len(pulses) != 4*(len(candidates)-1) or not all(map(math.isfinite, pulses.values())):
        raise ValueError("Incomplete edge measurements: "+proc.stdout[-500:])
    return [[(data[f"hi{i}_{j}"], data[f"lo{i}_{j}"], 1000*data.get(f"pw{i}_{j}", 0))
             for j in (1, 2)] for i in range(len(candidates))], pulses


def sweep(plan, model, candidates, export):
    for key in ("swing_v", "switch_khz", "edge_ns", "loop_ohm", "max_excursion_v",
                "max_resistor_mw", "max_fit_percent"):
        value(plan[key])
    if plan["edge_ns"] >= 5e5/plan["switch_khz"]:
        raise ValueError("Each transition must fit in half a switching period")
    step = min(plan["edge_ns"]/10, 1000/model["unprobed_mhz"]/50)
    coarse, _ = simulate(deck(plan, model, candidates, step), candidates)
    fine_deck = deck(plan, model, candidates, step/2)
    fine, pulses = simulate(fine_deck, candidates)
    if export:
        export.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=export.parent) as tmp:
            path = Path(tmp)/"snubber.cir"
            path.write_text(fine_deck)
            path.replace(export)
    rows = []
    fit_ok = model["max_error_percent"] <= plan["max_fit_percent"]
    for (r, c), (_, rough), (prior, final) in zip(candidates, coarse, fine):
        hi, lo, mw = final
        dv, dl, dp = [max(abs(x-y), abs(x-z)) for x, y, z in zip(final, rough, prior)]
        excursion = max(0, hi-plan["swing_v"], -lo)
        vm = plan["max_excursion_v"]-excursion
        pm = plan["max_resistor_mw"]-mw
        uncertain = (not fit_ok or max(dv, dl) > .02 or dp > .2
                     or abs(vm) < max(dv, dl) or abs(pm) < dp)
        status = "unconfirmed" if uncertain else "within" if min(vm, pm) >= 0 else "over"
        rows.append(dict(r_ohm=r, c_pf=c, peak_v=hi, minimum_v=lo, excursion_v=excursion,
                         resistor_mw=mw, cv2f_mw=c*plan["swing_v"]**2*plan["switch_khz"]*1e-6,
                         voltage_margin_v=vm, power_margin_mw=pm, voltage_change_v=max(dv, dl),
                         power_change_mw=dp, status=status))
        if c:
            i = len(rows)-1
            for edge in ("rise", "fall"):
                rows[-1][edge] = dict(peak_w=pulses[f"{edge}p{i}"], energy_nj=pulses[f"{edge}e{i}"]*1e9)
    return dict(step_ns=step/2, baseline=rows[0], candidates=rows[1:])


def scales(plan, key):
    tolerance = value(plan.get(key, 0), True)/100
    if tolerance >= 1:
        raise ValueError(f"{key} must be less than 100 percent")
    return [1, 1-tolerance, 1+tolerance] if tolerance else [1]


def analyze(plan, export=None):
    model = fit(plan)
    choices = [list(dict.fromkeys(map(value, plan[key]))) for key in ("resistors_ohm", "capacitors_pf")]
    if not all(choices):
        raise ValueError("Supply at least one R and C")
    nominal = list(itertools.product(*choices))
    points = plan.get("operating_points", {})
    if not isinstance(points, dict) or "nominal" in points:
        raise ValueError("Use named operating points other than nominal")
    axes = list(itertools.product(scales(plan, "r_tolerance_percent"),
                                  scales(plan, "c_tolerance_percent")))
    settings = ("swing_v", "switch_khz", "edge_ns", "loop_ohm", "max_excursion_v", "max_resistor_mw")
    runs = {}
    settings += ("r_factor", "c_factor")
    for index, (name, changes) in enumerate({"nominal": {}, **points}.items()):
        if not name or not isinstance(changes, dict) or set(changes)-set(settings):
            raise ValueError(f"Unsupported operating point: {name}")
        case = {**plan, "r_factor": 1, "c_factor": 1, **changes}
        rf, cf = value(case["r_factor"]), value(case["c_factor"])
        effective = [(r*kr*rf, c*kc*cf) for r, c in nominal for kr, kc in axes]
        dest = export
        if index and export:
            dest = export.with_name(f"{export.stem}-{index}.cir")
        run = sweep(case, model, [(0, 0), *effective], dest)
        run.update(settings={k: case[k] for k in settings}, export=dest.name if dest else None)
        runs[name] = run

    options = []
    width = len(axes)
    for i, (r, c) in enumerate(nominal):
        samples = []
        for name, run in runs.items():
            for j, (kr, kc) in enumerate(axes):
                pos = i*width+j
                samples.append(dict(point=name, deck_index=pos+1, r_scale=kr, c_scale=kc,
                                    **run["candidates"][pos]))
        statuses = {row["status"] for row in samples}
        status = "over" if "over" in statuses else "unconfirmed" if "unconfirmed" in statuses else "within"
        voltage = min(samples, key=lambda x: x["voltage_margin_v"])
        power = min(samples, key=lambda x: x["power_margin_mw"])
        summary = dict(r_ohm=r, c_pf=c, status=status, nominal=samples[0],
                       voltage_margin_v=voltage["voltage_margin_v"], power_margin_mw=power["power_margin_mw"],
                       excursion_v=max(x["excursion_v"] for x in samples),
                       resistor_mw=max(x["resistor_mw"] for x in samples),
                       voltage_corner=voltage, power_corner=power, samples=samples)
        if len(samples) == 1:
            summary.update(samples[0])
        options.append(summary)
    baseline = runs["nominal"]["baseline"]
    for run in runs.values():
        del run["candidates"]
    good = [row for row in options if row["status"] == "within"]
    best = min(good, key=lambda x: (x["resistor_mw"], x["excursion_v"]), default=None)
    unresolved = sum(row["status"] == "unconfirmed" for row in options)
    return dict(model=model, step_ns=runs["nominal"]["step_ns"], baseline=baseline, candidates=options,
                operating_points=runs, samples_per_candidate=len(runs)*width,
                nominal_feasible=sum(x["nominal"]["status"] == "within" for x in options),
                evaluated=len(options), feasible=len(good), unresolved=unresolved, selected=best,
                sampled_status="within" if good else "unconfirmed" if unresolved else "over")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("--export", type=Path, help="Write the refined transient .cir deck")
    args = p.parse_args()
    try:
        if args.export and args.export.suffix.lower() != ".cir":
            raise ValueError("Use a .cir export file")
        report = analyze(json.loads(args.config.read_text(encoding="utf-8-sig")), args.export)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError) as exc:
        p.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[report["sampled_status"]])
