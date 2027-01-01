"""Check passive I2C pull-ups at design corners and optionally measure scope edges."""
import argparse
import json
import math
from pathlib import Path

from i2c_setup import Setup
from i2c_hold import Hold
from i2c_decode import Decoder
from i2c_expect import compare, load_plan
from i2c_edges import Clock, Coverage, analyze

# UM10204 Table 11: rise max, fall max, rise min (ns), capacitance (pF)
MODES = {"standard": (1000, 300, 0, 400), "fast": (300, 300, 20, 400),
         "fast-plus": (120, 120, 0, 550)}
K = math.log(7 / 3) * 1e-3  # ohm pF to ns, 30% to 70%


def number(x):
    if type(x) not in (int, float) or not math.isfinite(x) or x <= 0:
        raise ValueError(f"Expected a finite positive number, got {x!r}")
    return x


def interval(values):
    a, b = map(number, values)
    if a > b:
        raise ValueError("Expected [minimum, maximum]")
    return a, b


def leakage(config, vmax, vmin, limits, cmin, cmax, lo, hi, vol, iol, tol):
    # Independent aggregate current magnitudes. At either extreme the relative
    # shift of the asymptote is largest at the lowest supply.
    vmin = number(vmin)
    if not vol < vmin <= vmax:
        raise ValueError("Require VOL < vdd_min_v <= vdd_max_v")
    if not isinstance(config, dict) or set(config) != {"into_bus_ua", "out_of_bus_ua"}:
        raise ValueError("leakage requires into_bus_ua and out_of_bus_ua")
    for x in config.values():
        if type(x) not in (int, float) or not math.isfinite(x) or x < 0:
            raise ValueError("Expected finite nonnegative leakage magnitudes")
    source = config["into_bus_ua"] * 1e-6
    drain = config["out_of_bus_ua"] * 1e-6
    rise, _, minimum, cap = limits

    def edge(r, c, current):
        headroom = 0.3 * vmin - current * r
        if headroom <= 0:
            return math.inf
        return r * c * 1e-3 * math.log1p(0.4 * vmin / headroom)

    # Rise time increases with R. With current injection it approaches a
    # finite constant-current charging time, so a lower bound may not exist.
    def bound(target, c, current, lower):
        if not target:
            return 0.0
        if current < 0 and 0.4 * vmin * c * 1e-3 <= -current * target:
            return None
        a, b = 0.0, target / (K * c)
        while edge(b, c, current) < target:
            b *= 2
            if not math.isfinite(b):
                raise ValueError("Cannot bracket a finite resistance")
        for _ in range(80):
            mid = (a + b) / 2
            if edge(mid, c, current) < target:
                a = mid
            else:
                b = mid
        return b if lower else a

    budget = iol * 1e-3 - source
    floor = bound(minimum, cmin, -source, True)
    lower = None if budget <= 0 or floor is None else max((vmax-vol)/budget, floor)/(1-tol)
    upper = bound(rise, cmax, drain, False)/(1+tol)
    fastest, slowest = edge(lo, cmin, -source), edge(hi, cmax, drain)
    sink = (vmax-vol)/lo + source
    margin = 0.3*vmin - drain*hi
    checks = dict(sink=sink <= iol*1e-3, rise_min=fastest >= minimum,
                  high=margin > 0, rise_max=slowest <= rise, capacitance=cmax <= cap)
    return dict(nominal_min_ohm=lower, nominal_max_ohm=upper,
                feasible=lower is not None and lower <= upper and cmax <= cap,
                rise_min_ns=fastest, rise_max_ns=slowest if margin > 0 else None,
                sink_at_vol_ma=sink*1e3, high_min_v=vmin-drain*hi,
                high_margin_v=margin, leakage=config, vdd_min_v=vmin,
                violations=[name for name, ok in checks.items() if not ok],
                status="within" if all(checks.values()) else "over")


def line(config, limits, vmax, vmin=None):
    rise, _, minimum, cap = limits
    cmin, cmax = interval(config["cb_pf"])
    vol = number(config["vol_max_v"])
    iol = number(config["iol_ma"])
    if vol >= vmax:
        raise ValueError("VOL must be below the pull-up supply")
    tol = config["tolerance_pct"]
    if type(tol) not in (int, float) or not 0 <= tol < 100:
        raise ValueError("Require 0 <= tolerance_pct < 100")
    tol /= 100
    if not isinstance(config["pullups_ohm"], list) or not config["pullups_ohm"]:
        raise ValueError("List at least one pull-up in ohms")
    nominal = 1 / sum(1 / number(r) for r in config["pullups_ohm"])
    lo, hi = nominal * (1 - tol), nominal * (1 + tol)
    if {"into_bus_ua", "out_of_bus_ua"} & config.keys():
        raise ValueError("Place current bounds inside the line leakage object")
    if "leakage" in config:
        return dict(equivalent_ohm=nominal, **leakage(config["leakage"], vmax, vmin,
                    limits, cmin, cmax, lo, hi, vol, iol, tol))
    sink_floor = 1e3 * (vmax - vol) / iol
    lower = max(sink_floor, minimum / (K * cmin)) / (1 - tol)
    upper = rise / (K * cmax) / (1 + tol)
    tr_min, tr_max = lo * K * cmin, hi * K * cmax
    checks = {"sink": lo >= sink_floor, "rise_min": tr_min >= minimum,
              "rise_max": tr_max <= rise, "capacitance": cmax <= cap}
    return dict(equivalent_ohm=nominal, nominal_min_ohm=lower, nominal_max_ohm=upper,
                feasible=lower <= upper and cmax <= cap, rise_min_ns=tr_min,
                rise_max_ns=tr_max, sink_at_vol_ma=(vmax - vol) * 1e3 / lo,
                violations=[name for name, ok in checks.items() if not ok],
                status="within" if all(checks.values()) else "over")


def check(config, scope, vdd, measure_clock=False, max_gap_ns=None, data_setup=False, data_hold_ns=None, decode=False, expect=None):
    mode = config["mode"]
    limits = MODES[mode]
    vmax = number(config["vdd_max_v"])
    if {"leakage", "into_bus_ua", "out_of_bus_ua"} & config.keys():
        raise ValueError("Specify leakage separately under scl and sda")
    if "vdd_min_v" in config and number(config["vdd_min_v"]) > vmax:
        raise ValueError("vdd_min_v must not exceed vdd_max_v")
    design = {name: line(config[name], limits, vmax, config.get("vdd_min_v")) for name in ("scl", "sda")}
    over = any(row["violations"] for row in design.values())
    incomplete = False
    report = dict(mode=mode, design=design)
    coverage = Coverage(max_gap_ns) if max_gap_ns is not None else None
    hold = Hold(data_hold_ns) if data_hold_ns is not None else None
    plan = load_plan(expect) if expect is not None else None
    decoder = Decoder() if decode or plan else None
    if decoder and not coverage:
        raise ValueError("--decode requires --max-gap-ns")
    if hold and not coverage:
        raise ValueError("--data-hold-ns requires --max-gap-ns")
    if data_setup and not coverage:
        raise ValueError("--data-setup requires --max-gap-ns")
    if coverage and scope is None:
        raise ValueError("--max-gap-ns requires --scope and --vdd")
    if scope is not None:
        clock = Clock(mode) if measure_clock else None
        setup = Setup(mode) if data_setup else None
        traces = analyze(scope, number(vdd), *limits[:2], clock=clock, coverage=coverage, setup=setup, hold=hold, decoder=decoder)
        if coverage:
            report["sampling"] = coverage.report
            incomplete = bool(coverage.report["gaps"])
        if decoder:
            report["decode"] = decoder.finish()
            incomplete |= report["decode"]["status"] == "unconfirmed"
            if plan:
                audit = report["expectation"] = compare(plan, report["decode"])
                incomplete |= audit["incomplete"]
                over |= audit["status"] == "over"
        for name, monitor in (("data_setup", setup), ("data_hold", hold)):
            if monitor is None:
                continue
            row = report[name] = monitor.finish()
            over |= row["status"] == "over"
            incomplete |= bool(row["interruptions"] or not row["count"])
        if clock:
            report["clock"] = clock.finish()
            for row in clock.rows.values():
                over |= row["status"] == "over"
                incomplete |= row["status"] == "unconfirmed"
        compat = config.get("fm_compatible", False)
        if type(compat) is not bool:
            raise ValueError("fm_compatible must be boolean")
        fall_min = 20 * vdd / 5.5 if mode == "fast" or (mode == "fast-plus" and compat) else 0
        for channel in traces.values():
            for key, edge in channel.items():
                minimum = limits[2] if key == "rise" else fall_min
                edge["minimum_ns"] = minimum
                if edge["count"] and edge["fastest_ns"] < minimum * (1 - 1e-12):
                    edge["status"] = "over"
                if coverage and coverage.report["gaps"] and edge["status"] == "within":
                    edge["status"] = "unconfirmed"
                over |= edge["status"] == "over"
                incomplete |= bool(not edge["count"] or edge["coarse_count"] or edge["incomplete_count"])
        report.update(scope=traces, scope_vdd_v=vdd)
    report.update(incomplete=incomplete,
                  sampled_status="over" if over else "unconfirmed" if incomplete else "within")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--vdd", type=float, help="Measured pull-up rail in volts")
    parser.add_argument("--max-gap-ns", type=float,
                        help="Break both traces at sampling intervals exceeding this many ns")
    parser.add_argument("--expect", type=Path,
                        help="Compare decoded transactions against an ordered JSON plan (implies --decode)")
    parser.add_argument("--decode", action="store_true",
                        help="Decode complete 7-bit transactions with --max-gap-ns")
    parser.add_argument("--data-hold-ns", type=float,
                        help="Minimum external SDA hold after SCL falling 30%% (0 for I2C)")
    parser.add_argument("--data-setup", action="store_true",
                        help="Check SDA setup to SCL rising 30%% with --max-gap-ns")
    parser.add_argument("--clock", action="store_true",
                        help="Measure SCL high, low and falling-to-falling period from --scope")
    args = parser.parse_args()
    if args.clock and args.scope is None:
        parser.error("--clock requires --scope and --vdd")
    if (args.scope is None) != (args.vdd is None):
        parser.error("Supply --scope and --vdd together")
    try:
        result = check(json.loads(args.config.read_text(encoding="utf-8-sig")), args.scope, args.vdd, args.clock, args.max_gap_ns, args.data_setup, args.data_hold_ns, args.decode, args.expect)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
