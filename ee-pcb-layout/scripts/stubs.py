# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen unused KiCad via barrel ends as ideal open transmission lines."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path

import sexpdata

from kicad_routes import children, field, point
from return_path import net_name
from stitch import route_endpoints

C = 299.792458  # mm/ns


def number(x, lower=0):
    if type(x) not in (int, float) or not math.isfinite(x) or x < lower:
        raise ValueError(f"Expected finite number >= {lower}, got {x}")
    return x


def analyze(board, cfg):
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    z = cfg["depth_mm"]
    if set(z) != set(stack) or any(number(z[a]) >= number(z[b]) for a, b in zip(stack, stack[1:])):
        raise ValueError("Supply increasing copper depths for all board layers")
    er = number(cfg["effective_er"], 1)
    high = number(cfg.get("max_effective_er", er), er)
    extra = number(cfg.get("extra_length_mm", 0))
    limit = number(cfg["min_notch_ghz"])
    nets = cfg["nets"]
    if not limit or not isinstance(nets, list) or not nets or not all(isinstance(n, str) and n for n in nets):
        raise ValueError("Expected positive min_notch_ghz and nonempty signal net names")
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    endpoints = route_endpoints(board, names, nets)
    vias = [(net_name(v, names), v, field(v, "at")[:2]) for v in children(board, "via")
            if net_name(v, names) in nets]
    counts = Counter((name, point(at)) for name, _, at in vias)
    missing = sorted(set(nets)-{name for name, _, _ in vias})
    rows, ends = [], []
    for name, via, at in vias:
        key = name, point(at)
        top, bottom = sorted(field(via, "layers"), key=stack.index)
        used = sorted(endpoints[key], key=stack.index)
        row = dict(net=name, at_mm=at, span=[top, bottom], routed_layers=used, stubs=[])
        rows.append(row)
        if counts[key] > 1 or len(used) != 2 or not z[top] <= z[used[0]] < z[used[1]] <= z[bottom]:
            row["status"] = "unconfirmed"
            row["reason"] = "stacked_vias" if counts[key] > 1 else "need_two_routed_layers_inside_span"
            continue
        for side, end, tap in (("top", top, used[0]), ("bottom", bottom, used[1])):
            if end == tap:
                continue
            length = abs(z[end]-z[tap])
            nominal = C/(4*length*math.sqrt(er))
            low = C/(4*(length+extra)*math.sqrt(high))
            stub = dict(side=side, from_layer=tap, to_layer=end, length_mm=length,
                        nominal_ghz=nominal, lower_ghz=low, margin_ghz=low-limit)
            row["stubs"].append(stub)
            ends.append(stub)
        row["status"] = "over" if any(s["margin_ghz"] < 0 for s in row["stubs"]) else "within"
    incomplete = bool(missing or any(v["status"] == "unconfirmed" for v in rows))
    failures = sum(v["status"] == "over" for v in rows)
    return dict(vias=rows, missing_vias=missing, incomplete=incomplete, violations=failures,
                min_notch_ghz=limit, max_corner_length_mm=C/(4*limit*math.sqrt(high)),
                longest_stub_mm=max((s["length_mm"] for s in ends), default=None),
                lowest_corner_ghz=min((s["lower_ghz"] for s in ends), default=None),
                sampled_status="over" if failures else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        result = analyze(board, json.loads(args.config.read_text(encoding="utf-8-sig")))
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, IndexError, ArithmeticError, AssertionError,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        parser.error(str(exc))
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0))
