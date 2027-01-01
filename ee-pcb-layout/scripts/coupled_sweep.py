"""Compare source resistances across all required step rise times."""
from bisect import bisect_left
import csv
import math


def sample(rows, time):
    i = bisect_left(rows, time, key=lambda row: row[0])
    if i == len(rows):
        if math.isclose(time, rows[-1][0], rel_tol=1e-10):
            return rows[-1][2]
        raise ValueError("Sample outside transient")
    if rows[i][0] == time:
        return rows[i][2]
    if not i:
        raise ValueError("Sample outside transient")
    a, b = rows[i-1], rows[i]
    return a[2]+(b[2]-a[2])*(time-a[0])/(b[0]-a[0])


def sweep(cfg, run, spec, folder, simulate, save):
    def numeric(x):
        if type(x) not in (float, int) or not math.isfinite(x) or x <= 0:
            raise ValueError("Expected positive finite sweep settings")
        return float(x)

    def axis(name):
        values = spec[name]
        if not isinstance(values, list) or not values:
            raise ValueError(f"Expected nonempty array for {name}")
        numbers = list(map(numeric, values))
        if len(set(numbers)) != len(values):
            raise ValueError(f"Repeated value in {name}")
        # A proposed grid must never erase the original operating point.
        return sorted(set(numbers) | {numeric(cfg[name])})

    if not isinstance(spec, dict) or set(spec) != {"rise_ps", "source_ohm", "aggressor_sample_ps", "aggressor_min_v"}:
        raise ValueError("Specify rise_ps, source_ohm, aggressor_sample_ps and aggressor_min_v")
    resistors, edges = axis("source_ohm"), axis("rise_ps")
    time, minimum = numeric(spec["aggressor_sample_ps"]), numeric(spec["aggressor_min_v"])
    if time > numeric(cfg["observe_ps"]):
        raise ValueError("Sample outside observation window")
    cases, candidates = [], []
    baseline = None
    for resistance in resistors:
        group = []
        for rise in edges:
            case = dict(cfg, rise_ps=rise, source_ohm=resistance)
            report, deck, wave = simulate(case, run)
            level = sample(wave, time)
            key = f"case-{len(cases)+1:03d}"
            item = dict(id=key, source_ohm=resistance, rise_ps=rise, aggressor_far_v=level,
                        signal_margin_mv=(level-minimum)*1000)
            for port in ("next", "fext"):
                for metric in ("peak_mv", "margin_mv", "total_over_ps", "over_at_end"):
                    item[port+"_"+metric] = report[port][metric]
            margins = {k: item[k+"_margin_mv"] for k in ("next", "fext", "signal")}
            item["limiting_check"] = min(margins, key=margins.get)
            item["worst_margin_mv"] = min(margins.values())
            item["passed"] = item["worst_margin_mv"] >= 0
            if resistance == cfg["source_ohm"] and rise == cfg["rise_ps"]:
                baseline = item
            cases.append(item)
            group.append(item)
            if folder:
                save(folder/key, report, deck, wave)
        worst = min(group, key=lambda row: row["worst_margin_mv"])
        candidates.append(dict(source_ohm=resistance, worst_case=worst["id"],
                               worst_margin_mv=worst["worst_margin_mv"], limiting_check=worst["limiting_check"],
                               passed=all(row["passed"] for row in group)))
    candidates.sort(key=lambda row: (-row["worst_margin_mv"], row["source_ohm"]))
    if folder:
        with (folder/"cases.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(cases[0]))
            writer.writeheader()
            writer.writerows(cases)
    passed = candidates[0]["passed"]
    return dict(run=run, model_source=cfg["model_source"], baseline_case=baseline["id"],
                sweep=dict(spec, source_ohm=resistors, rise_ps=edges), cases=cases, candidates=candidates,
                next_limit_mv=cfg["next_limit_mv"], fext_limit_mv=cfg["fext_limit_mv"],
                selected_ohm=candidates[0]["source_ohm"] if passed else None,
                sampled_status="within" if passed else "over")
