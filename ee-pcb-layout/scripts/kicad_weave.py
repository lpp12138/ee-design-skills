# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata"]
# ///
"""Read two KiCad paths and bound weave skew on a common copper layer."""
import argparse
import json
import math
from pathlib import Path

import sexpdata

from kicad_routes import field, graph, point, route_edges, routed_nets
from weave import analyze, number, pair


def xy(node):
    # KiCad board coordinates have positive y down, weave angles use positive y up.
    return complex(node[-2], -node[-1])/1e6


def arc_pieces(a, mid, b, length, tolerance):
    u, v = mid-a, b-a
    cross = (u.conjugate()*v).imag
    if cross == 0:
        raise ValueError("Degenerate arc")
    center = a + 1j*(u*abs(v)**2 - v*abs(u)**2)/(2*cross)
    radius = abs(a-center)
    angle = math.copysign(length/radius, cross)
    # Linear interpolation error for a circular arc <= R * step_angle^2 / 8.
    n = max(1, math.ceil(abs(angle)*math.sqrt(radius/(8*tolerance))))
    step = angle/n
    start = a
    for i in range(1, n+1):
        end = b if i == n else center+(a-center)*complex(math.cos(i*step), math.sin(i*step))
        yield start, end, length/n
        start = end


def extract(nets, stack, cfg, leg, tolerance):
    spec = cfg[leg]
    name = spec["net"]
    adj = graph(nets[name], stack)
    rows, arcs, endpoints = [], 0., []
    for start, end, edge in route_edges(adj, spec):
        if edge is None or start[0] != cfg["layer"] or end[0] != cfg["layer"]:
            raise ValueError(f"{name}: select endpoints on a single modeled layer, excluding vias")
        length, item = edge
        if not math.isclose(float(field(item, "width")[0]), number(cfg["width_mm"]), abs_tol=5e-7):
            raise ValueError(f"{name}: track width differs from calibrated width_mm")
        if not endpoints:
            endpoints.append(start)
        endpoints.append(end)
        a, b = xy(start), xy(end)
        if str(item[0]) == "arc":
            mid = xy(point(field(item, "mid")))
            pieces = arc_pieces(a, mid, b, length, tolerance)
            arcs += length
        else:
            pieces = [(a, b, length)]
        rows.extend(((z.real, z.imag), (w.real, w.imag), size) for z, w, size in pieces)
    route = dict(net=name, vertices_mm=[[p[1]/1e6, p[2]/1e6] for p in endpoints],
                 arc_mm=arcs, integration_segments=len(rows),
                 omitted_edges=sum(map(len, adj.values()))//2 - len(endpoints)+1)
    return rows, route


def evaluate(board, cfg):
    nets, stack = routed_nets(board)
    tolerance = number(cfg.get("arc_error_um", .1)) * 1e-3
    if tolerance <= 0 or number(cfg["width_mm"]) <= 0:
        raise ValueError("Use positive arc_error_um and width_mm")
    if cfg["positive"]["net"] == cfg["negative"]["net"]:
        raise ValueError("Specify two different nets")
    paths, traces = [], {}
    for leg in ("positive", "negative"):
        rows, traces[leg] = extract(nets, stack, cfg, leg, tolerance)
        paths.append(rows)
    arc_mm = sum(t["arc_mm"] for t in traces.values())
    error = 0.
    if arc_mm:
        for case in cfg["cases"].values():
            gradient = math.tau*math.hypot(*(a/p for a, p in zip(
                pair(case["amplitude_ps_mm"]), pair(case["pitch_mm"]))))
            error = max(error, gradient*tolerance*arc_mm)
    reserve = number(cfg.get("reserve_ps", 0))
    if reserve < 0:
        raise ValueError("Use nonnegative reserve_ps")
    result = analyze(dict(cfg, reserve_ps=reserve+error), paths)
    result.update(traces=traces, layer=cfg["layer"], width_mm=cfg["width_mm"],
                  arc_reserve_ps=error, design_reserve_ps=reserve)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    args = p.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        report = evaluate(board, json.loads(args.config.read_text(encoding="utf-8-sig")))
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, ArithmeticError, AttributeError,
            IndexError, AssertionError, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Expected a single KiCad board")
    return int(report["sampled_status"] == "over")


if __name__ == "__main__":
    raise SystemExit(main())
