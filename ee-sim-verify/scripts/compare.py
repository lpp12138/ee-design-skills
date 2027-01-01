"""Compare two project.py JSON reports by stable check ID and metric path."""
import argparse
from collections import Counter
import csv
import io
import json
import math
from pathlib import Path

from project import LABELS, cell, index, measurement, save


CHANGES = {
    "regressed": "新增超限", "resolved": "超限消除", "persistent": "持续超限",
    "stable": "持续满足", "changed": "判据或配置变化", "added": "新增检查",
    "removed": "缺少检查", "unknown": "无法判定变化", "not_run": "本次未对比",
}


def definition(row):
    spec = row["spec"]
    args = list(spec.get("args", []))
    for i in spec.get("input_indices", []):
        if type(i) is not int or not 0 <= i < len(args) or args[i].startswith("--"):
            raise ValueError(f'{spec["id"]}: invalid input index {i}')
        try:
            float(args[i])
        except ValueError:
            args[i] = None
        else:
            raise ValueError(f'{spec["id"]}: input index {i} refers to a numeric argument')
    data = row.get("data", {}) if spec.get("tool") == "osl" else {}
    criteria = {}
    if spec.get("tool") == "coupon":
        fields = ("layer", "gate_ns", "max_step_ns", "rule", "target_ohm", "tolerance_ohm")
        for key, item in row.get("data", {}).get("coupons", {}).items():
            criteria[key] = {field: item[field] for field in fields}
            criteria[key]["uncertainty_ohm"] = item.get("uncertainty_ohm", 0)
    profile = row.get("data", {}).get("profile") if spec.get("tool") in ("prescan", "emi_change") else None
    spectrum = row.get("data", {}) if spec.get("tool") == "spectrum" else {}
    iq = row.get("data", {}) if spec.get("tool") in ("iq", "iq_balance", "iq_sweep") else {}
    fmt = iq.get("sigmf", {})
    staircase = row.get("data", {}) if spec.get("tool") == "staircase" else {}
    plan = row.get("data", {}) if spec.get("tool") == "staircase_plan" else {}
    audit = staircase.get("plan_audit") or {}
    timing = audit.get("timing") or {}
    bus = row.get("data", {}) if spec.get("tool") == "i2c" else {}
    hotplug = row.get("data", {}) if spec.get("tool") == "hotplug" else {}
    tia = row.get("data", {}) if spec.get("tool") == "tia" else {}
    dwell = row.get("data",{}).get("receiver_dwell_ms") if profile is not None else None
    spi = row.get("data",{}) if spec.get("tool") == "spi" else {}
    cross = row.get("data", {}).get("cross_correlations") if spec.get("tool") == "emi_change" else None
    after_profile = row.get("data", {}).get("after_profile") if spec.get("tool") == "emi_change" else None
    background = (row.get("data", {}).get("background") or {}) if spec.get("tool") == "emi_change" else {}
    off_budget = (background.get("drift") or {}).get("budget")
    contrast_budgets = {k: v["budget"] for k, v in background.get("stages", {}).items() if v.get("budget")}
    sequence = row.get("data", {}).get("criteria") if spec.get("tool") == "sequence" else None
    return dict(sequence_criteria=sequence, distance_model=row.get("data", {}).get("distance_model"),
                contrast_budgets=contrast_budgets, off_budget=off_budget, after_profile=after_profile, cross_correlations=cross, spi_criteria=spi.get("criteria"), receiver_dwell_ms=dwell, tia_criteria=tia.get("criteria"), hotplug=hotplug.get("criteria"), i2c_expectation=bus.get("expectation", {}).get("criteria"), i2c_mode=bus.get("mode"),
                period_tolerance_s=timing.get("period_tolerance_s"),
                acquisition_plan=audit.get("criteria"), setpoint_tolerance_v=audit.get("setpoint_tolerance_v"),
                staircase_plan=plan.get("criteria"), staircase_statistics=staircase.get("statistics"),
                iq_criteria=iq.get("criteria"), iq_samples=iq.get("samples"),
                iq_format=[fmt.get(k) for k in ("datatype", "channels", "capture", "channel", "segment_start")],
                spectrum_criteria=spectrum.get("criteria"), spectrum_mode=spectrum.get("input_mode"),
                spectrum_bins=spectrum.get("bins_hz"), prescan_profile=profile, coupon_criteria=criteria, standard_models=data.get("models", {}), calibration_criteria=data.get("criteria"),
                calibration_references=data.get("references"), reference_ohm=row.get("data",{}).get("z0_ohm"),
                tool=spec.get("tool"), source=spec.get("source"), args=args,
                routes=spec.get("routes"), sweep=spec.get("sweep"), input_from=spec.get("input_from"))


def observations(row):
    if row["status"] == "error":
        return {}
    specs = row["spec"].get("metrics", [])
    if len(specs) != len(row["metrics"]):
        raise ValueError(f'{row["spec"]["id"]}: metric count mismatch')
    values = {}
    for spec, metric in zip(specs, row["metrics"]):
        path = spec["path"]
        key = tuple(path.split(".") if isinstance(path, str) else map(str, path))
        if key in values:
            raise ValueError(f'{row["spec"]["id"]}: ambiguous metric path {key}')
        values[key] = metric
    return values


def difference(before, after):
    if all(type(x) in (float, int) and math.isfinite(x) for x in (before, after)):
        return after - before
    return None


def upstream(row, rows):
    chain = []
    seen = set()
    while "input_from" in row["spec"]:
        ref = row["spec"]["input_from"]
        if ref in seen:
            return None
        seen.add(ref)
        row = rows.get(ref)
        if not row or row["status"] == "error" or row["incomplete"]:
            return None
        stage = upstream_stage(row)
        if stage is None:
            return None
        chain.append(stage)
    return chain


def upstream_stage(parent):
    limits = {path: (m["unit"], m["lower"], m["upper"])
              for path, m in observations(parent).items()}
    grid = None
    if parent["spec"]["tool"] == "pwm_table":
        data = parent["data"]
        if data["validated_table"] is None:
            return None
        grid = [(row["start"], row["stop"], tick)
                for row, tick in zip(data["rows"], data["validated_table"])]
    elif parent["spec"]["tool"] == "iq":
        grid = [(float(r["lo_hz"]), float(r["hi_hz"]))
                for r in csv.DictReader(io.StringIO(parent["export_csv"]))]
    elif "export_csv" in parent:
        samples = csv.DictReader(io.StringIO(parent["export_csv"]))
        grid = [(float(r["hz"]), r.get("status", "ok")) for r in samples]
    return dict(definition=definition(parent), limits=limits, grid=grid,
                coverage=parent.get("coverage"))


def stability_diff(old, new, changed):
    """Keep grid omissions separate from changes at comparable frequencies."""
    def points(row):
        rows = row.get("data",{}).get("points",[])
        result = {}
        for p in rows:
            hz = p["hz"]
            if type(hz) not in (int,float) or not math.isfinite(hz) or hz<0 or hz in result:
                raise ValueError("Invalid or duplicate stability frequency")
            result[hz] = p
        return result

    a,b = points(old),points(new)
    if a.keys()!=b.keys() and "frequency_grid" not in changed:
        changed.append("frequency_grid")
    if not a or not b:
        if "stability_points" not in changed:
            changed.append("stability_points")
        return None
    comparable = not changed and not (old["incomplete"] or new["incomplete"])
    audit = dict(removed_hz=sorted(a.keys()-b.keys()), added_hz=sorted(b.keys()-a.keys()),
                 comparable=comparable,criteria={})
    predicates = {"overall":lambda p:not p["passed"],
                  "unconditional":lambda p:not p["unconditional"],
                  "mu_floor":lambda p:p["unconditional"] and not p["passed"]}
    modes = {"bounded" in p for rows in (a,b) for p in rows.values()}
    if len(modes)>1:
        audit["comparable"] = False
        changed.append("bounded_points")
    if all("bounded" in p for p in a.values()):
        predicates["bounded"] = lambda p:not p["bounded"]["passed"]
    for key,failed in predicates.items():
        first = {hz for hz,p in a.items() if failed(p)}
        detail = dict(unmeasured_hz=sorted(first-b.keys()))
        if audit["comparable"]:
            last = {hz for hz,p in b.items() if failed(p)}
            detail.update(regressed_hz=sorted(last-first),resolved_hz=sorted(first-last),
                          persistent_hz=sorted(first&last))
        audit["criteria"][key] = detail
    return audit


def compare_one(key, old, new, before, after, *, not_run=False):
    def summary(row):
        if row is None:
            return None
        return dict(status=row["status"], incomplete=row["incomplete"], spec=row["spec"],
                    evidence=row["spec"].get("evidence"), error=row.get("error"))

    entry = dict(id=key, before=summary(old), after=summary(new), metrics=[], changes=[])
    if not_run:
        entry["change"] = "not_run"
        return entry
    if old is None or new is None:
        entry["change"] = "added" if new else "removed"
        entry["observations"] = (new or old)["metrics"]
        return entry
    a, b = old["status"], new["status"]
    left, right = definition(old), definition(new)
    changed = entry["changes"]
    changed.extend(name for name in left if left[name] != right[name])
    if old.get("coverage") != new.get("coverage"):
        changed.append("frequency_grid")
    source_a, source_b = upstream(old, before), upstream(new, after)
    if source_a != source_b:
        changed.append("upstream")
    if "error" in (a, b) or source_a is None or source_b is None:
        entry["change"] = "unknown"
        return entry
    m1, m2 = observations(old), observations(new)
    if m1.keys() != m2.keys():
        changed.append("paths")
    for path in m1:
        if path not in m2:
            continue
        first, last = m1[path], m2[path]
        for field in ("unit", "lower", "upper"):
            if first[field] != last[field]:
                changed.append(f"{list(path)} {field}")
        item = dict(path=path, label=last["label"], before=first, after=last)
        entry["metrics"].append(item)
    if left["tool"] == right["tool"] == "stability":
        entry["stability"] = stability_diff(old,new,changed)
    if changed:
        entry["change"] = "changed"
        return entry
    if old["incomplete"] or new["incomplete"]:
        entry["change"] = "unknown"
        return entry
    for item in entry["metrics"]:
        first, last = item["before"], item["after"]
        if first["margin"] is not None and last["margin"] is not None:
            if first["margin"] >= 0 > last["margin"]:
                item["crossing"] = "regressed"
            elif first["margin"] < 0 <= last["margin"]:
                item["crossing"] = "resolved"
        for field in ("value", "margin"):
            item[field + "_delta"] = difference(first[field], last[field])
    entry["change"] = {
        ("within", "outside"): "regressed", ("outside", "within"): "resolved",
        ("outside", "outside"): "persistent", ("within", "within"): "stable",
    }.get((a, b), "unknown")
    return entry


def omissions(report, rows):
    omitted = report.get("scope", {}).get("omitted", [])
    if not isinstance(omitted, list) or any(
            not isinstance(key, str) or not key.strip() or key in rows for key in omitted):
        raise ValueError("Expected omitted check IDs distinct from executed checks")
    return omitted


def compare(before, after):
    left, right = index(before), index(after)
    skipped = dict.fromkeys([*omissions(before, left), *omissions(after, right)])
    rows = [compare_one(key, left.get(key), right.get(key), left, right, not_run=key in skipped)
            for key in dict.fromkeys([*left, *right, *skipped])]
    counts = Counter(row["change"] for row in rows)
    statuses = {row["status"] for row in right.values()}
    review = any(row["change"] in ("removed", "changed", "unknown", "not_run") for row in rows)
    review |= any(row["incomplete"] for row in right.values())
    code = (2 if "error" in statuses else 1 if "outside" in statuses
            else 3 if review or statuses != {"within"} else 0)
    return dict(before=before["title"], after=after["title"], counts=counts,
                exit_code=code, results=rows)


def markdown(report):
    def state(side):
        if not side:
            return "—"
        return LABELS[side["status"]] + ("，覆盖不全" if side["incomplete"] else "")

    lines = [f'# {cell(report["before"])} → {cell(report["after"])}', "",
             " · ".join(f"{CHANGES[k]} {v}" for k, v in report["counts"].items()), "",
             "| 编号 | 原结果 | 新结果 | 变化 | 观测值与裕量变化（新版减旧版） | 证据 |",
             "| --- | --- | --- | --- | --- |"]
    for row in report["results"]:
        details = ["频点或插值范围变化" if v == "frequency_grid" else v for v in row["changes"]]
        details.extend(measurement(m) for m in row.get("observations", []))
        audit = row.get("stability")
        if audit:
            for criterion,group in audit["criteria"].items():
                label = {"overall":"主判据","unconditional":"无条件判据","mu_floor":"额外 μ 裕量","bounded":"受限端接"}[criterion]
                for key,desc in (("unmeasured_hz","旧失败点未复测"),("regressed_hz","新增未通过"),
                                 ("resolved_hz","不再属于此类"),("persistent_hz","持续未通过")):
                    hz = group.get(key,[])
                    if hz:
                        preview = "、".join(str(f) for f in hz[:5])
                        details.append(f'{label} {desc} {len(hz)} 点（{preview}{"…" if len(hz)>5 else ""} Hz）')
        for m in row["metrics"]:
            if "value_delta" not in m:
                continue
            a, b = m["before"], m["after"]
            text = f'{cell(b["label"])} {cell(a["value"])} → {cell(b["value"])} {cell(b["unit"])}'
            text += f'，差值 {cell(m["value_delta"])}'
            if m["margin_delta"] is not None:
                text += f'，裕量变化 {cell(m["margin_delta"])}'
            if "crossing" in m:
                text += "（" + CHANGES[m["crossing"]] + "）"
            details.append(text)
        for side in ("before", "after"):
            if row[side] and row[side]["error"]:
                details.append(row[side]["error"].splitlines()[-1])
        evidence = "<br>".join(prefix + cell(row[k]["evidence"])
                               for k, prefix in (("before", "原版 "), ("after", "新版 ")) if row[k])
        fields = [row["id"], state(row["before"]), state(row["after"]),
                  CHANGES[row["change"]], "<br>".join(details), evidence]
        lines.append("| " + " | ".join(map(cell, fields)) + " |")
    lines += ["", "请核对两版证据的工况和测量面。变化仅描述所列检查，缺项不计为修复。", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="Output prefix for .md and .json")
    args = parser.parse_args()
    try:
        sources = (args.before, args.after)
        raw, md = (Path(str(args.out) + ext) for ext in (".json", ".md"))
        if any(p.resolve() in (raw.resolve(), md.resolve()) for p in sources):
            parser.error("Choose an output prefix distinct from both reports")
        report = compare(*(json.loads(p.read_text(encoding="utf-8-sig")) for p in sources))
        text = markdown(report)
        save(raw, json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        save(md, text)
        print(json.dumps(report["counts"]))
        return report["exit_code"]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
