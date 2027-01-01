"""Match a declared set of section measurements to selected KiCad via ends."""
import csv
from decimal import Decimal

FIELDS = "sample net x_mm y_mm side must_not_cut residual_mm uncertainty_mm".split()


def classify(low, high, minimum, maximum):
    if minimum > maximum:
        return "empty_window"
    if high < minimum:
        return "short"
    if low > maximum:
        return "long"
    if low < minimum or high > maximum:
        return "uncertain"
    return "within"


def pairs(groups, samples, records, nm, location):
    checks = []
    for group in groups:
        if "max_pair_delta_mm" not in group:
            continue
        sites = [(location(t), group["side"]) for t in group["targets"]]
        limit = nm(group["max_pair_delta_mm"])
        for sample in samples:
            a, b = (records.get((sample, site)) for site in sites)
            pair = dict(sample=sample, side=group["side"], max_pair_delta_mm=limit/1e6,
                        targets=[dict(net=t["net"], at_mm=t["at_mm"]) for t in group["targets"]])
            if a is None or b is None:
                pair.update(status="missing")
            else:
                delta = abs(nm(a["residual_mm"]) - nm(b["residual_mm"]))
                error = nm(a["uncertainty_mm"]) + nm(b["uncertainty_mm"])
                low, high = max(0, delta-error), delta+error
                pair.update(lines=[a["line"], b["line"]], delta_mm=delta/1e6,
                            delta_interval_mm=[low/1e6, high/1e6], margin_mm=(limit-high)/1e6,
                            status="over" if low > limit else "uncertain" if high > limit else "within")
            checks.append(pair)
    return checks


def review(result, plan, path, samples, nm, location):
    if not samples or len(set(samples)) != len(samples) or any(not s or s != s.strip() for s in samples):
        raise ValueError("Declare unique sample IDs with --sample for each expected board")
    targets = {(location(row), group["side"]): row
               for group in result["groups"] for row in group["targets"]}
    minimum = nm(plan["min_residual_mm"])
    maximum = nm(result["notch"]["residual_limit_mm"] if "notch" in result else plan["max_residual_mm"])
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if sorted(reader.fieldnames or []) != sorted(FIELDS):
            raise ValueError(f"Expected section columns {FIELDS}")
        for line in reader:
            if None in line or any(not cell for cell in line.values()):
                raise ValueError(f"Missing or extra section data near line {reader.line_num}")
            sample = line["sample"]
            position = dict(net=line["net"], at_mm=[Decimal(line[k]) for k in ("x_mm", "y_mm")])
            site = location(position), line["side"]
            if (sample not in samples or site not in targets or
                    targets[site]["must_not_cut"] != line["must_not_cut"]):
                raise ValueError(f"Unexpected sample or via end near line {reader.line_num}")
            if (sample, site) in records:
                raise ValueError(f"Duplicate section near line {reader.line_num}")
            measured, uncertainty = (nm(Decimal(line[k])) for k in ("residual_mm", "uncertainty_mm"))
            if min(measured, uncertainty) < 0:
                raise ValueError("Residual length and uncertainty must be nonnegative")
            low, high = measured-uncertainty, measured+uncertainty
            predicted = targets[site].get("residual_range_mm")
            model = classify(low, high, *map(nm, predicted)) if predicted else None
            records[sample, site] = dict(line=reader.line_num, residual_mm=measured/1e6,
                                         uncertainty_mm=uncertainty/1e6, interval_mm=[low/1e6, high/1e6],
                                         status=classify(low, high, minimum, maximum),
                                         predicted_range_mm=predicted, model_comparison=model)
    rows = []
    for sample in samples:
        for site, target in targets.items():
            record = records.get((sample, site), dict(status="missing"))
            rows.append(dict(sample=sample, net=target["net"], at_mm=target["at_mm"],
                             must_not_cut=target["must_not_cut"], side=site[1], **record))
    failures = sum(r["status"] in ("short", "long", "empty_window") for r in rows)
    pending = sum(r["status"] in ("uncertain", "missing") for r in rows)
    deviations = sum(r.get("model_comparison") in ("short", "long") for r in rows)
    review_needed = sum(r["status"] == "within" and r.get("model_comparison") in ("short", "long")
                        for r in rows)
    checks = pairs(result["groups"], samples, records, nm, location)
    pair_failures = sum(c["status"] == "over" for c in checks)
    pair_pending = sum(c["status"] in ("missing", "uncertain") for c in checks)
    outside = failures or pair_failures
    unresolved = pending or pair_pending
    result["design_status"] = result["sampled_status"]
    result["sections"] = dict(rows=rows, limits_mm=[minimum/1e6, maximum/1e6],
                              expected=len(rows), measured=len(records), missing=len(rows)-len(records),
                              violations=failures, pending=pending, model_deviations=deviations, model_review=review_needed,
                              status="over" if outside else "unconfirmed" if unresolved else "within")
    if checks:
        result["sections"].update(pairs=checks, pair_violations=pair_failures, pair_pending=pair_pending)
    result["scope"] += "_with_sections"
    result["incomplete"] = result.get("incomplete", False) or bool(unresolved or review_needed)
    if outside:
        result["sampled_status"] = "over"
    elif result["incomplete"] and result["sampled_status"] == "within":
        result["sampled_status"] = "unconfirmed"
    if result["sampled_status"] != "within" and "recommended_tool" in result:
        result["recommended_tool"] = None
