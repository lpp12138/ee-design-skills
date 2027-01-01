"""Review paired pre-scans without interpolating between acquisitions."""
import csv
import json
import math
from pathlib import Path
import tempfile


def table(path, report):
    check = report["after_reserve_check"]
    absolute = {p["hz"]: p for p in check["rows"]}
    background = report.get("background")
    contrast = {}
    if background:
        for name, stage in background["stages"].items():
            for point in stage["rows"]:
                contrast.setdefault(point["hz"], {}).update(
                    {name+"_delta_db": point["on_minus_off_db"], name+"_level": point["off_level"],
                     name+"_low_db": point.get("lower_db"), name+"_high_db": point.get("upper_db"),
                     name+"_expanded_db": point.get("budget", {}).get("expanded_db")})
            for issue in stage["issues"]:
                contrast.setdefault(issue["hz"], {}).update(
                    {name+"_issue": issue["reason"], "background_review": True})
        for hz in background["affected_hz"]:
            contrast.setdefault(hz, {})["background_review"] = True
        if background["drift"]:
            for point in background["drift"]["rows"]:
                reason = {"within": "", "over": "ambient_drift"}.get(point["status"], point["status"])
                contrast[point["hz"]].update(off_drift_db=point["delta_db"], off_drift_issue=reason,
                    off_drift_expanded_db=point.get("budget", {}).get("expanded_db"),
                    off_drift_abs_low_db=point.get("absolute_lower_db"),
                    off_drift_abs_high_db=point.get("absolute_upper_db"))
            for issue in background["drift"]["unavailable"]:
                contrast.setdefault(issue["hz"], {}).update(off_drift_issue=issue["reason"], background_review=True)
    columns = ["hz", "unit", "min_reduction_db", "reserve_db", "before_raw", "after_raw",
               "before_correction_db", "after_correction_db", "before_level", "after_level",
               "limit", "before_margin_db", "after_margin_db", "reduction_db", "expanded_db", "lower_db", "upper_db", "status",
               "min_on_off_db", "background_review", "before_off_delta_db", "after_off_delta_db",
               "before_off_expanded_db", "before_off_low_db", "before_off_high_db",
               "after_off_expanded_db", "after_off_low_db", "after_off_high_db",
               "before_off_issue", "after_off_issue", "before_off_level", "after_off_level",
               "off_drift_expanded_db", "off_drift_abs_low_db", "off_drift_abs_high_db",
               "max_off_drift_db", "off_drift_db", "off_drift_issue",
               "require_after_reserve", "after_remaining_lower_db", "after_remaining_upper_db",
               "before_reserve", "after_reserve", "dwell_ms", "shared", "cross_correlations", "cross_bounds_hz", "cross_weight", "issue"]
    meta = {key: report[key] for key in ("unit", "min_reduction_db", "reserve_db")}
    if background:
        meta["min_on_off_db"] = background["min_on_off_db"]
        if background["drift"]:
            meta["max_off_drift_db"] = background["drift"]["max_db"]
    meta["require_after_reserve"] = check["required"]
    meta["shared"] = json.dumps(report["shared"], ensure_ascii=False)
    if isinstance(report["cross_correlations"], list):
        meta["cross_correlations"] = json.dumps(report["cross_correlations"], ensure_ascii=False)
    entries = report["rows"] + [dict(hz=i["hz"], status="unpaired",
                                     issue=json.dumps(i, ensure_ascii=False)) for i in report["issues"]]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in sorted(entries, key=lambda r: r["hz"]):
            record = {**meta, **absolute.get(row["hz"], {}), **contrast.get(row["hz"], {}), **row}
            evidence = record.pop("cross_table", None)
            if evidence:
                record.update(cross_correlations=json.dumps(evidence["pairs"], ensure_ascii=False),
                              cross_bounds_hz=json.dumps(evidence["bounds_hz"]), cross_weight=evidence["weight"])
            writer.writerow(record)


def plot(path, report):
    rows = sorted(report["rows"], key=lambda r: r["lower_db"])[:25]
    target = report["min_reduction_db"]
    low = min([target, 0] + [r["lower_db"] for r in rows])
    high = max([target, 0] + [r["upper_db"] for r in rows])
    step = 10**math.floor(math.log10(max(high-low, 1)/6))
    step *= next(m for m in (1, 2, 2.5, 5, 10) if 6*m*step >= high-low)
    lo, hi = math.floor(low/step-.1), math.ceil(high/step+.1)
    bottom = 154+44*len(rows)
    bands = report.get("peak_bands", []) + report.get("margin_bands", [])
    check = report["after_reserve_check"]
    background = report.get("background")
    drift = (background or {}).get("drift")
    height = bottom+104+34*(len(bands)+int(check["required"])+bool(background)+bool(drift))
    ink, muted, blue = "#17324a", "#49657b", "#2557ba"
    states = {"within": ("#007861", "Met"), "over": ("#b42342", "Miss"),
              "uncertain": ("#985305", "Review")}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" '
           f'viewBox="0 0 1120 {height}" font-family="Arial, sans-serif" role="img">',
           '<title>EMI reduction by lower bound, worst first</title>',
           '<rect width="100%" height="100%" fill="white"/>']

    def label(x, y, value, color=ink, size=15, anchor="start", weight=400):
        out.append(f'<text x="{x:.2f}" y="{y}" text-anchor="{anchor}" fill="{color}" '
                   f'font-size="{size}" font-weight="{weight}">{value}</text>')

    def x(v):
        return 190 + 460*(v/step-lo)/(hi-lo)

    label(30, 42, "EMI reduction   /   Before − after", size=26, weight=700)
    label(1090, 41, f"Target ≥ {target:g} dB", blue, 19, "end", 700)
    label(30, 77, f'{len(rows)} of {report["compared"]} paired points by lowest lower bound'
          f'     •     {len(report["issues"])} unpaired     •     {len(report["failed_hz"])} missed'
          f'     •     {len(report["uncertain_hz"])} need review', muted)
    for a, title in [(30, "Frequency (Hz)"), (190, "Reduction interval (dB)"),
                     (680, "Change ± U (dB)"), (865, "Target"), (967, "After reserve")]:
        label(a, 128, title, muted, 14, weight=700)
    if not rows:
        label(30, 171, "No comparable readings. See CSV for acquisition and budget issues.")
    else:
        for i in range(lo, hi+1):
            a = x(i*step)
            out.append(f'<path d="M{a:.2f} 148 V{bottom}" stroke="#dae3ee"/>')
            label(a, bottom+22, f"{i*step:g}", muted, 13, "middle")
        out.append(f'<path d="M{x(target):.2f} 148 V{bottom}" stroke="{blue}" '
                   'stroke-width="2" stroke-dasharray="5 4"/>')
    for index, row in enumerate(rows):
        y = 176+44*index
        color, status = states[row["status"]]
        left, right = x(row["lower_db"]), x(row["upper_db"])
        label(30, y+5, f'{row["hz"]:.12g}')
        out.append(f'<path d="M{left:.2f} {y} H{right:.2f} M{left:.2f} {y-6} v12 '
                   f'M{right:.2f} {y-6} v12" stroke="{color}" stroke-width="2.5"/>')
        out.append(f'<circle cx="{x(row["reduction_db"]):.2f}" cy="{y}" r="5" fill="{color}"/>')
        label(680, y+5, f'{row["reduction_db"]:+.4g} ± {row["expanded_db"]:.4g}')
        label(865, y+5, status, color, weight=700)
        color, status = states[row["after_reserve"]]
        label(967, y+5, status, color, weight=700)
    label(30, bottom+68, f'Positive means lower emissions. Dashed line = reduction target.'
          f'     After reserve = separate {report["reserve_db"]:g} dB requirement.', muted, 14)
    for i, band in enumerate(bands):
        y = bottom+103+i*34
        margin = "min_gain_db" in band
        title = "margin gain" if margin else "peak"
        label(30, y, f'{band["lo_hz"]:g}–{band["hi_hz"]:g} Hz {title}', weight=700)
        if band["status"] == "incomplete":
            label(380, y, "Incomplete coverage", muted)
            continue
        color, status = states[band["status"]]
        value = band["gain_db"] if margin else band["reduction_db"]
        goal = band["min_gain_db"] if margin else band["min_reduction_db"]
        label(380, y, f'{value:+.4g} dB   [{band["lower_db"]:.4g}, {band["upper_db"]:.4g}]')
        label(740, y, f'Target ≥ {goal:g} dB')
        label(967, y, status, color, weight=700)
    if check["required"]:
        y = bottom+103+len(bands)*34
        color, status = states[check["status"]]
        label(30, y, "Required after reserve", weight=700)
        label(380, y, f'{len(check["failed_hz"])} missed   •   {len(check["uncertain_hz"])} uncertain'
              f'   •   {len(check["unavailable_hz"])} unavailable')
        label(740, y, f'Margin ≥ {report["reserve_db"]:g} dB')
        label(967, y, status, color, weight=700)
    if background:
        y = bottom+103+34*(len(bands)+int(check["required"]))
        n = len(background["contrast_hz"])
        color, status = states["uncertain" if n else "within"]
        has_budget = background["stages"]["before_off"]["budget"] is not None
        label(30, y, "On/off contrast interval" if has_budget else "On/off contrast", weight=700)
        label(380, y, f"{n} frequencies need background review")
        label(740, y, f'On − off ≥ {background["min_on_off_db"]:g} dB')
        label(967, y, status, color, weight=700)
    if drift:
        y += 34
        changed, missing = len(drift["changed_hz"]), len(drift["unavailable"])
        missing += len(drift["missing_budget"])
        uncertain = len(drift["uncertain_hz"])
        color, status = states["uncertain" if changed or missing or uncertain else "within"]
        label(30, y, "Background drift", weight=700)
        label(380, y, f"{changed} over   •   {uncertain} uncertain   •   {missing} unavailable")
        label(740, y, f'|Δ off| ≤ {drift["max_db"]:g} dB')
        label(967, y, status, color, weight=700)
    path.write_text("\n".join(out+["</svg>", ""]), encoding="utf-8")


def export(args, report):
    outputs = [(p, ext, fn) for p, ext, fn in ((args.svg, ".svg", plot), (args.csv, ".csv", table)) if p]
    inputs = [args.before, args.after, args.profile]
    inputs.extend(args.ambient_pair or [])
    inputs.extend(args.contrast_budgets or [])
    if args.off_budget:
        inputs.append(args.off_budget)
    if args.after_profile:
        inputs.append(args.after_profile)
    if args.cross_correlations:
        inputs.append(args.cross_correlations)
    for path, ext, _ in outputs:
        if path.suffix.lower() != ext or path.is_dir() or not path.parent.is_dir():
            raise ValueError(f"Expected {ext} path in an existing directory")
        if any(path.resolve() == p.resolve() or (path.exists() and path.samefile(p)) for p in inputs):
            raise ValueError("Choose distinct input and output files")
    for path, _, fn in outputs:
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            staged = Path(tmp)/path.name
            fn(staged, report)
            staged.replace(path)
