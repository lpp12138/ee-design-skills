"""Select series RC shunts for measured or simulated converter impedance interfaces."""
import argparse
import csv
import itertools
import json
import math
from pathlib import Path

import interaction


def value(x, zero=False):
    if type(x) not in (float, int) or not math.isfinite(x) or x < 0 or (not zero and not x):
        raise ValueError(f"Expected a finite {'nonnegative' if zero else 'positive'} value: {x}")
    return x


def prepare(plan, directory):
    cache, cases = {}, {}
    for name, spec in plan["cases"].items():
        path = (directory/spec["file"]).resolve()
        if path not in cache:
            cache[path] = interaction.load(path)
        trace = cache[path][spec["source"]]
        tones = {}
        missing = []
        for tone in spec["injection"]:
            hz, amps = value(tone["hz"]), value(tone["rms_a"], True)
            matches = [f for f, *_ in trace if math.isclose(hz, f, rel_tol=1e-9)]
            if not matches:
                missing.append(hz)
            elif len(matches) != 1 or matches[0] in tones:
                raise ValueError(f"Ambiguous or repeated ripple frequency: {hz} Hz")
            else:
                tones[matches[0]] = amps
        if not spec["injection"]:
            raise ValueError("Supply RMS ripple tones for each case")
        cases[name] = (spec, trace, tones, missing)
    if not cases:
        raise ValueError("Supply at least one operating case")
    return cases


def trial(plan, r, c, spec, trace, tones, missing):
    resistance = r*value(spec["r_scale"])
    capacitance = c*value(spec["c_scale"])*1e-6
    esr = value(spec["esr_mohm"], True)*1e-3
    esl = value(spec["esl_nh"], True)*1e-9
    damped, currents = [], []
    for f, zs, zin, ratio in trace:
        w = 2*math.pi*f
        branch = complex(resistance+esr, w*esl-1/(w*capacitance))
        if not zs+branch:
            raise ValueError(f"Singular source and damping branch at {f} Hz")
        z = zs*branch/(zs+branch)
        damped.append((f, z, zin, z/zin))
        if f in tones:
            # Current division between the original source, converter and RC branch.
            denominator = branch*(1+ratio)+zs
            amps = tones[f]*abs(zs/denominator) if denominator else None
            currents.append(dict(hz=f, branch_rms_a=amps))
    result = interaction.screen(damped, plan["min_separation_db"], plan["min_distance"])
    errors = ["impedance"] if result["violations"] else []
    complete = not missing and all(t["branch_rms_a"] is not None for t in currents)
    rms = power = cap_loss = None
    if complete:
        rms = math.sqrt(math.fsum(t["branch_rms_a"]**2 for t in currents))
        power = 1000*rms**2*resistance
        cap_loss = 1000*rms**2*esr
        if rms > plan["max_capacitor_rms_a"]:
            errors.append("capacitor_rms")
        if power > plan["max_resistor_mw"]:
            errors.append("resistor_power")
    incomplete = result["incomplete"] or not complete
    return dict(effective_r_ohm=resistance, effective_c_uf=capacitance*1e6,
                impedance=result, ripple=currents, missing_hz=missing,
                capacitor_rms_a=rms, resistor_mw=power, esr_mw=cap_loss,
                failed=errors, incomplete=incomplete)


def summarize(candidate):
    cases = candidate["cases"]
    summary = dict(r_ohm=candidate["r_ohm"], c_uf=candidate["c_uf"])
    for metric, extract, worst in (
        ("resistor_mw", lambda v: v["resistor_mw"], max),
        ("capacitor_rms_a", lambda v: v["capacitor_rms_a"], max),
        ("distance", lambda v: v["impedance"]["closest"]["distance"], min),
        ("ratio", lambda v: v["impedance"]["max_ratio"]["ratio_abs"], max),
    ):
        case = worst(cases, key=lambda name: extract(cases[name]))
        summary[metric] = extract(cases[case])
        summary[metric+"_case"] = case
    summary["separation_db"] = cases[summary["ratio_case"]]["impedance"]["max_ratio"]["separation_db"]
    return summary


def analyze(path):
    plan = json.loads(path.read_text(encoding="utf-8-sig"))
    for key in ("min_separation_db", "min_distance", "max_capacitor_rms_a", "max_resistor_mw"):
        value(plan[key], key == "min_separation_db")
    cases = prepare(plan, path.parent)
    rows = []
    resistors = sorted(set(map(value, plan["resistors_ohm"])))
    capacitors = sorted(set(map(value, plan["capacitors_uf"])))
    for c, r in itertools.product(capacitors, resistors):
        results = {name: trial(plan, r, c, *data) for name, data in cases.items()}
        failed = [name for name, row in results.items() if row["failed"]]
        pending = [name for name, row in results.items() if row["incomplete"]]
        status = "over" if failed else "unconfirmed" if pending else "within"
        rows.append(dict(r_ohm=r, c_uf=c, cases=results, failed=failed, pending=pending,
                         sampled_status=status))
    if not rows:
        raise ValueError("Specify resistors and capacitors")
    feasible = [r for r in rows if r["sampled_status"] == "within"]
    unresolved = sum(r["sampled_status"] == "unconfirmed" for r in rows)
    status = "within" if feasible else "unconfirmed" if unresolved else "over"
    return dict(evaluated=len(rows), feasible=len(feasible), unresolved=unresolved,
                qualified=[summarize(r) for r in feasible],
                sampled_status=status, incomplete=status == "unconfirmed", candidates=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    try:
        result = analyze(p.parse_args().config)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return {"unconfirmed": 3, "over": 1}.get(result["sampled_status"], 0)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
