"""Screen fixed receiver designs jointly against noise and two-tone budgets."""
import argparse
import csv
import itertools
import json
from pathlib import Path

import blockers
import receiver


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def trial(rx, bb, band, order, case, conditions, parts):
    # Each operating point starts from the same source model, never the previous corner.
    front = dict(rx, chains={"dut": order}, source_k=conditions["source_k"],
                 stages={k: v.copy() for k, v in rx["stages"].items()})
    pair = dict(bb, stages={k: v.copy() for k, v in bb["stages"].items()})
    if set(conditions) != {"source_k", "tone_delta_db"}:
        raise ValueError(f"{case}: specify source_k and tone_delta_db")
    shifts = conditions["tone_delta_db"]
    if not isinstance(shifts, list) or len(shifts) != 2:
        raise ValueError("Expected two tone_delta_db values")
    pair["tones"] = [dict(t, power_dbm=receiver.number(t["power_dbm"], "power_dbm") + receiver.number(d, "tone_delta_db"))
                     for t, d in zip(bb["tones"], shifts)]
    for stage, cases in parts.items():
        for key, value in cases[case].items():
            for model in (front, pair):
                spec = model["stages"][stage]
                if key in spec:
                    spec[key] = value
                    break
            else:
                raise ValueError(f"{stage}: unknown stage parameter {key}")
    budget = receiver.evaluate(front, band)
    signals = blockers.evaluate(pair, budget)
    noise, stress = budget["chains"]["dut"], signals["chains"]["dut"]
    return dict(sensitivity_dbm=noise["sensitivity_dbm"], sensitivity_margin_db=noise["margin_db"],
                noise_figure_db=noise["noise_figure_db"], tone_margin_db=stress["common_tone_margin_db"],
                im3_margin_db=stress["im3_margin_db"], headroom_margin_db=stress["headroom_margin_db"],
                peak_headroom_db=stress["min_peak_headroom_db"], compression_risk=stress["compression_risk"],
                limiting_stage=stress["limiting_stage"], passed=noise["margin_db"] >= 0 and stress["passed"])


def frontier(rows):
    # Maximize both worst-case margins. Preserve tied designs.
    eligible = [r for r in rows if r["passed"]]
    ranked = sorted(eligible, key=lambda r: -r["sensitivity_margin_db"])
    best = -float("inf")
    for _, group in itertools.groupby(ranked, key=lambda r: r["sensitivity_margin_db"]):
        group = list(group)
        top = max(r["tone_margin_db"] for r in group)
        if top > best:
            for row in group:
                row["pareto"] = row["tone_margin_db"] == top
            best = top


def analyze(path):
    plan = read(path)
    bb_path = path.parent/plan["blockers"]
    bb = read(bb_path)
    rx_path = bb_path.parent/bb["receiver"]
    rx = read(rx_path)
    band = receiver.bandwidth(rx, rx_path.parent)
    cases, options = plan["cases"], plan["options"]
    if not cases or not rx["chains"] or len(bb["tones"]) != 2 or "max_sensitivity_dbm" not in rx:
        raise ValueError("Need cases, chains, two tones and max_sensitivity_dbm")
    if not isinstance(options, dict) or not isinstance(cases, dict):
        raise ValueError("Expected named cases and options")
    used = {name for chain in rx["chains"].values() for name in chain}
    for stage, choices in options.items():
        if not choices or stage not in used:
            raise ValueError(f"Unknown stage or empty choices: {stage}")
        for name, data in choices.items():
            if set(data) != set(cases):
                raise ValueError(f"{stage}/{name}: supply exactly one entry per case")
    rows = []
    for topology, order in rx["chains"].items():
        stages = [s for s in options if s in order]
        for names in itertools.product(*(options[s] for s in stages)):
            selection = dict(zip(stages, names))
            parts = {s: options[s][v] for s, v in selection.items()}
            results = {case: trial(rx, bb, band, order, case, values, parts)
                       for case, values in cases.items()}
            row = dict(topology=topology, selection=selection, cases=results, pareto=False,
                       passed=all(r["passed"] for r in results.values()))
            for key in ("sensitivity", "tone"):
                field = key+"_margin_db"
                worst = min(results, key=lambda c: results[c][field])
                row[key+"_case"] = worst
                row[field] = results[worst][field]
            rows.append(row)
    frontier(rows)
    count = sum(r["passed"] for r in rows)
    individual = {case: sum(row["cases"][case]["passed"] for row in rows) for case in cases}
    return dict(evaluated=len(rows), case_count=len(cases), feasible=count, feasible_by_case=individual,
                pareto_count=sum(r["pareto"] for r in rows), designs=rows,
                sampled_status="within" if count else "under")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    try:
        result = analyze(p.parse_args().config)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return int(not result["feasible"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ArithmeticError, csv.Error) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
