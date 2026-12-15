"""Check passive I2C pull-ups at design corners and optionally measure scope edges."""
import argparse
import json
import math
from pathlib import Path

from i2c_edges import Clock, analyze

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


def line(config, limits, vmax):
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


def check(config, scope, vdd, measure_clock=False):
    mode = config["mode"]
    limits = MODES[mode]
    vmax = number(config["vdd_max_v"])
    design = {name: line(config[name], limits, vmax) for name in ("scl", "sda")}
    over = any(row["violations"] for row in design.values())
    incomplete = False
    report = dict(mode=mode, design=design)
    if scope is not None:
        clock = Clock(mode) if measure_clock else None
        traces = analyze(scope, number(vdd), *limits[:2], clock=clock)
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
    parser.add_argument("--clock", action="store_true",
                        help="Measure SCL high, low and falling-to-falling period from --scope")
    args = parser.parse_args()
    if args.clock and args.scope is None:
        parser.error("--clock requires --scope and --vdd")
    if (args.scope is None) != (args.vdd is None):
        parser.error("Supply --scope and --vdd together")
    try:
        result = check(json.loads(args.config.read_text(encoding="utf-8-sig")), args.scope, args.vdd, args.clock)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError) as exc:
        parser.error(str(exc))
    raise SystemExit({"within": 0, "over": 1, "unconfirmed": 3}[result["sampled_status"]])
