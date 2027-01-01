"""Shunt capacitances and paired probe-loading reports for the coupled-line model."""
import csv
import math

PORTS = ("receiver", "victim_near", "victim_far")


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative load value")
    return float(value)


def loads(cfg, receiver, near, far):
    caps = cfg.get("input_pf", {})
    if not isinstance(caps, dict) or set(caps)-set(PORTS):
        raise ValueError("input_pf must map receiver, victim_near or victim_far to pF")
    probes = cfg.get("_bench_probes", {})
    if not isinstance(probes, dict) or set(probes)-set(PORTS):
        raise ValueError("Unknown probe point")
    parts, grounds = [], {}
    for port, node in zip(PORTS, (receiver, near, far)):
        cap = number(caps.get(port, 0))
        if cap:
            parts.append(f"Cin_{port} {node} 0 {cap*1e-12}")
        if port not in probes:
            continue
        spec = probes[port]
        if (not isinstance(spec, dict)
                or set(spec)-{"ground_nh", "ground_ohm", "scope"} != {"pf", "ohm"}):
            raise ValueError("Each probe requires pf and ohm")
        pf, ohm = number(spec["pf"]), number(spec["ohm"])
        if ohm <= 0:
            raise ValueError("Probe resistance must be positive")
        nh = number(spec.get("ground_nh", 0))
        resistance = number(spec.get("ground_ohm", 0))
        ground = "g_"+port if nh or resistance else "0"
        grounds[port] = ground
        parts.append(f"Rprobe_{port} {node} {ground} {ohm}")
        if pf:
            parts.append(f"Cprobe_{port} {node} {ground} {pf*1e-12}")
        if nh:
            mid = "m_"+port if resistance else "0"
            parts.append(f"Lreturn_{port} {ground} {mid} {nh*1e-9}")
            ground = mid
        if resistance:
            parts.append(f"Rreturn_{port} {ground} 0 {resistance}")
    return "\n".join(parts), grounds


def probe_columns(grounds, values, receiver, near, far):
    # Keep the terminal voltage separate from the board-referenced pad voltage.
    pads = dict(zip(PORTS, (receiver, near, far)))
    readings = []
    for port, node in grounds.items():
        g = values.pop(0) if node != "0" else 0.
        readings.extend((g*1000, (pads[port]-g)*1000))
    return readings


def probe_summary(rows, grounds, offset):
    results = {}
    for port in grounds:
        ground = max(rows, key=lambda r: abs(r[offset]))
        tip = max(rows, key=lambda r: abs(r[offset+1]))
        results[port] = dict(ground_peak_mv=ground[offset], ground_peak_ps=ground[0],
                             tip_peak_mv=tip[offset+1], tip_peak_ps=tip[0])
        offset += 2
    return results


def compare(bare, loaded, probes):
    def cases(report):
        if "cases" in report:
            return report["cases"]
        return [dict(id="step", probe_readings=report.get("probe_readings"), passed=report["sampled_status"] == "within",
                     **{port+"_"+field: report[port][field] for port in ("next", "fext")
                        for field in ("peak_mv", "margin_mv")})]

    rows = []
    for a, b in zip(cases(bare), cases(loaded), strict=True):
        if a["id"] != b["id"]:
            raise ValueError("Mismatched probe cases")
        item = dict(id=a["id"], bare_passed=a["passed"], probed_passed=b["passed"],
                    probe_readings=b["probe_readings"])
        checks = ["next", "fext"]
        if "signal_margin_mv" in a:
            checks.append("signal")
            item["receiver_delta_v"] = b["receiver_v"]-a["receiver_v"]
        for name in checks:
            k = name+"_margin_mv"
            item[name] = dict(bare_margin_mv=a[k], probed_margin_mv=b[k], delta_mv=b[k]-a[k],
                              changed=(a[k] < 0) != (b[k] < 0))
            if name != "signal":
                peak = name+"_peak_mv"
                item[name].update(bare_peak_mv=a[peak], probed_peak_mv=b[peak])
                port = "victim_near" if name == "next" else "victim_far"
                if port in item["probe_readings"]:
                    item[name].update(item["probe_readings"][port])
        rows.append(item)
    return dict(probes=probes, probed_status=loaded["sampled_status"],
                masked=[r["id"] for r in rows if not r["bare_passed"] and r["probed_passed"]],
                introduced=[r["id"] for r in rows if r["bare_passed"] and not r["probed_passed"]],
                cases=rows)

def write_comparison(path, comparison):
    if "capture_plan" in comparison:
        with path.with_name("capture-plan.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["port", "id", "count", "spacing_ps", "detected_ps",
                             "below_or_equal_ps", "no_sample_ps", "uncovered_ps",
                             "offset_error_ps", "unprotected_ps", "offset_step_ps", "offsets_ps", "recommended"])
            for port, plan in comparison["capture_plan"].items():
                selected = plan["recommended"]
                for case in comparison["cases"]:
                    scan = case["probe_readings"][port]["scope"]["repeat_scan"]
                    for trial in scan:
                        writer.writerow([port, case["id"], trial["count"], trial["spacing_ps"],
                                         trial["detected_ps"], trial["below_or_equal_ps"],
                                         trial["no_sample_ps"], trial["uncovered_ps"],
                                         trial["offset_error_ps"], trial["unprotected_ps"],
                                         trial.get("offset_step_ps"), " ".join(map(str, trial["offsets_ps"])),
                                         bool(selected and trial["offsets_ps"] == selected["offsets_ps"]
                                              and case["id"] in plan["evaluated_cases"]
                                              and case["id"] not in plan["no_protected_window"])])
    fields = ("period_ps", "detected_ps", "below_or_equal_ps", "no_sample_ps")
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "check", "bare_passed", "probed_passed", "bare_margin_mv",
                         "probed_margin_mv", "delta_mv", "bare_peak_mv", "probed_peak_mv", "changed",
                         "ground_peak_mv", "tip_peak_mv", "tip_margin_mv", "disagrees_with_pad",
                         "filtered_peak_mv", *fields])
        for case in comparison["cases"]:
            for check in ("next", "fext", "signal"):
                if check in case:
                    item = case[check]
                    scope = item.get("scope", {})
                    spans = scope.get("phase_coverage", {})
                    writer.writerow([case["id"], check, item["bare_margin_mv"] >= 0,
                                     item["probed_margin_mv"] >= 0, item["bare_margin_mv"],
                                     item["probed_margin_mv"], item["delta_mv"], item.get("bare_peak_mv"),
                                     item.get("probed_peak_mv"), item["changed"],
                                     item.get("ground_peak_mv"), item.get("tip_peak_mv"),
                                     item.get("tip_margin_mv"), item.get("disagrees_with_pad"),
                                     scope.get("filtered_peak_mv"), *(spans.get(k) for k in fields)])
