"""Shunt capacitances and paired probe-loading reports for the coupled-line model."""
import csv
import math

PORTS = ("receiver", "victim_near", "victim_far")


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative capacitance or resistance")
    return float(value)


def loads(cfg, receiver, near, far):
    caps = cfg.get("input_pf", {})
    if not isinstance(caps, dict) or set(caps)-set(PORTS):
        raise ValueError("input_pf must map receiver, victim_near or victim_far to pF")
    probes = cfg.get("_bench_probes", {})
    if not isinstance(probes, dict) or set(probes)-set(PORTS):
        raise ValueError("Unknown probe point")
    parts = []
    for port, node in zip(PORTS, (receiver, near, far)):
        cap = number(caps.get(port, 0))
        if cap:
            parts.append(f"Cin_{port} {node} 0 {cap*1e-12}")
        if port not in probes:
            continue
        spec = probes[port]
        if not isinstance(spec, dict) or set(spec) != {"pf", "ohm"}:
            raise ValueError("Each probe requires pf and ohm")
        pf, ohm = number(spec["pf"]), number(spec["ohm"])
        if ohm <= 0:
            raise ValueError("Probe resistance must be positive")
        parts.append(f"Rprobe_{port} {node} 0 {ohm}")
        if pf:
            parts.append(f"Cprobe_{port} {node} 0 {pf*1e-12}")
    return "\n".join(parts)


def compare(bare, loaded, probes):
    def cases(report):
        if "cases" in report:
            return report["cases"]
        return [dict(id="step", passed=report["sampled_status"] == "within",
                     **{port+"_"+field: report[port][field] for port in ("next", "fext")
                        for field in ("peak_mv", "margin_mv")})]

    rows = []
    for a, b in zip(cases(bare), cases(loaded), strict=True):
        if a["id"] != b["id"]:
            raise ValueError("Mismatched probe cases")
        item = dict(id=a["id"], bare_passed=a["passed"], probed_passed=b["passed"])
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
        rows.append(item)
    return dict(probes=probes, probed_status=loaded["sampled_status"],
                masked=[r["id"] for r in rows if not r["bare_passed"] and r["probed_passed"]],
                introduced=[r["id"] for r in rows if r["bare_passed"] and not r["probed_passed"]],
                cases=rows)

def write_comparison(path, comparison):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "check", "bare_passed", "probed_passed", "bare_margin_mv",
                         "probed_margin_mv", "delta_mv", "bare_peak_mv", "probed_peak_mv", "changed"])
        for case in comparison["cases"]:
            for check in ("next", "fext", "signal"):
                if check in case:
                    item = case[check]
                    writer.writerow([case["id"], check, item["bare_margin_mv"] >= 0,
                                     item["probed_margin_mv"] >= 0, item["bare_margin_mv"],
                                     item["probed_margin_mv"], item["delta_mv"], item.get("bare_peak_mv"),
                                     item.get("probed_peak_mv"), item["changed"]])
