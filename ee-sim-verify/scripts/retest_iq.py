"""Create traceable I/Q retest requests from saved sweep results."""
import csv

from sweep import hz_decimal, missing_targets


def requests(row, fill_gap, unresolved):
    data, spec = row["data"], row["spec"]
    key = spec["id"]
    cfg = data["criteria"]["verification"]
    center, rate = cfg["center_hz"], cfg["sample_rate_hz"]
    rule = spec.get("sweep", {})
    def valid(hz):
        offset = hz_decimal(hz)-hz_decimal(center)
        return 0 < abs(offset) < min(hz_decimal(rate)/2,hz_decimal(center))

    points = {p["hz"]:p for p in data["points"]}
    anchors = set(points).union(data["missing_hz"])
    reasons = {hz:"missing_capture" for hz in data["missing_hz"]}
    for hz in missing_targets(sorted(anchors), rule.get("required_hz", []),rule.get("tolerance_hz",0)):
        if not valid(hz):
            unresolved[key] = "invalid_tone_frequency"
            continue
        reasons[hz] = "required"
        anchors.add(hz)
    if "max_gap_hz" in rule:
        ordered = sorted(anchors)
        if len(ordered) < 2:
            unresolved[key] = "need_band_edges"
        for a,b in zip(ordered,ordered[1:]):
            for f,reason in fill_gap(a,b,rule["max_gap_hz"]):
                if f is None:
                    unresolved[key] = reason
                elif f == center:
                    # DC is not a separable tone. Split this step on both sides.
                    radius = min(hz_decimal(center)-hz_decimal(a), hz_decimal(b)-hz_decimal(center),
                                 hz_decimal(rule["max_gap_hz"]))/4
                    for value in (hz_decimal(center)-radius, hz_decimal(center)+radius):
                        tone = float(value)
                        if not a < tone < b or tone == center:
                            unresolved[key] = "frequency_resolution"
                        else:
                            reasons[tone] = "gap"
                else:
                    reasons[f] = reason

    bad = {"missing_quadrature","ill_conditioned_or_reversed"}
    calibration = data["calibration"]
    issues = set(r for r in calibration["reasons"] if r != "uncertainty")
    for hz,p in points.items():
        if p["sampled_status"] == "over":
            reasons[hz] = "outside_limit"
        elif p["incomplete"]:
            local = []
            for reason in p["reasons"]:
                if reason.startswith("calibration_") or reason in bad:
                    issues.add(reason.removeprefix("calibration_"))
                else:
                    local.append(reason.removeprefix("verification_"))
            if local:
                reasons[hz] = "+".join(local)
    if issues:
        unresolved[key] = "invalid_iq_calibration"
        yield "calibration", calibration["desired_hz"], "+".join(sorted(issues)), calibration
    for hz,reason in sorted(reasons.items()):
        if not valid(hz):
            unresolved.setdefault(key,"invalid_tone_frequency")
            continue
        yield "verification", hz, reason, points.get(hz,{})


def write_iq(rows, stream, fill_gap):
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["check_id","stage","reason","hz","offset_hz","center_hz","sample_rate_hz",
                     "min_irr_db","ratio_error_pct","plan","source_path","dataset","channel",
                     "capture","first_index","samples","calibration_path","calibration_sha256"])
    counts, unresolved = {}, {}
    for key,row in rows.items():
        spec = row["spec"]
        if spec["tool"] != "iq_sweep":
            continue
        counts[key] = 0
        if row["status"] == "error" or "data" not in row:
            unresolved[key] = "invalid_iq_sweep"
            continue
        data = row["data"]
        criteria = data["criteria"]
        for stage,hz,reason,point in requests(row,fill_gap,unresolved):
            cfg = criteria[stage]
            meta = point.get("sigmf",{})
            offset = point.get("offset_hz",hz_decimal(hz)-hz_decimal(cfg["center_hz"]))
            writer.writerow([key,stage,reason,hz,offset,cfg["center_hz"],cfg["sample_rate_hz"],
                             cfg["min_irr_db"],cfg["ratio_error_pct"],spec["args"][0],
                             point.get("source_path",""),meta.get("dataset",""),meta.get("channel",""),
                             meta.get("capture",""),point.get("first_index",""),point.get("samples",""),
                             data["calibration"]["source_path"],criteria["calibration_sha256"]])
            counts[key] += 1
        if not counts[key] and row["status"] != "within":
            unresolved.setdefault(key,"check_project_criteria")
    if not counts:
        raise ValueError("No I/Q sweep checks in this report")
    return dict(requests=sum(counts.values()),by_check=counts,unresolved=unresolved)
