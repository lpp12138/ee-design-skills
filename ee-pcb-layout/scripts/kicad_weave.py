# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata"]
# ///
"""Read two KiCad paths and bound weave skew across modeled layers and vias."""
import argparse
import json
import math
from pathlib import Path

import sexpdata

from weave_panel import panel
from weave_plot import export_svg
from kicad_routes import field, graph, point, route_edges, routed_nets
from weave import analyze, angle_options, bound, curvature, number, pair, rank_angles, read_config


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
    # KiCad may reorder track objects on save. Auto-directed paths should stay stable.
    if "from" not in spec and "to" not in spec:
        adj = dict(sorted(adj.items(), key=lambda item: (stack.index(item[0][0]), *item[0][1:])))
    rows, arcs, endpoints, vias = {}, {}, [], []
    multi = "width_mm_by_layer" in cfg
    for start, end, edge in route_edges(adj, spec):
        if not endpoints:
            endpoints.append(start)
        endpoints.append(end)
        layer = start[0]
        if not multi and (edge is None or layer != cfg["layer"]):
            raise ValueError(f"{name}: select a single layer excluding vias, or set width_mm_by_layer")
        if edge is None:
            span = "/".join(sorted([layer, end[0]], key=stack.index))
            vias.append(dict(span=span, x_mm=start[1]/1e6, y_mm=start[2]/1e6))
            continue
        length, item = edge
        width = number(cfg["width_mm_by_layer"][layer] if multi else cfg["width_mm"])
        if width <= 0 or not math.isclose(float(field(item, "width")[0]), width, abs_tol=5e-7):
            raise ValueError(f"{name}: {layer} track width differs from calibrated width_mm")
        a, b = xy(start), xy(end)
        if str(item[0]) == "arc":
            mid = xy(point(field(item, "mid")))
            pieces = arc_pieces(a, mid, b, length, tolerance)
            arcs[layer] = arcs.get(layer, 0.) + length
        else:
            pieces = [(a, b, length)]
        rows.setdefault(layer, []).extend(((z.real, z.imag), (w.real, w.imag), size)
                                           for z, w, size in pieces)
    route = dict(net=name, vertices_mm=[[p[1]/1e6, p[2]/1e6] for p in endpoints],
                 arc_mm=sum(arcs.values()), integration_segments=sum(map(len, rows.values())),
                 omitted_edges=sum(map(len, adj.values()))//2 - len(endpoints)+1)
    if multi:
        route.update(vias=vias, vertex_layers=[p[0] for p in endpoints], arc_mm_by_layer=arcs,
                     length_mm_by_layer={k: math.fsum(r[2] for r in v) for k, v in rows.items()})
        return rows, route
    return rows[cfg["layer"]], route


def via_delay(case, trace, leg):
    total = 0.
    for via in trace["vias"]:
        value = case["via_ps"][via["span"]]
        delay = number(value[leg] if isinstance(value, dict) else value)
        if delay < 0:
            raise ValueError("via_ps must be nonnegative")
        total += delay
    return total


def arc_bound(case, arc_mm, tolerance):
    if not arc_mm:
        return 0.
    gradient = math.tau*math.hypot(*(a/p for a, p in zip(
        pair(case["amplitude_ps_mm"]), pair(case["pitch_mm"]))))
    return gradient*tolerance*arc_mm


def multilayer(cfg, paths, traces, tolerance):
    legs = ("positive", "negative")
    lengths = [traces[leg]["length_mm_by_layer"] for leg in legs]
    layers = list(dict.fromkeys([*paths[0], *paths[1]]))
    if not layers or not cfg["cases"]:
        raise ValueError("Expected modeled tracks and at least one case")
    arcs = {k: sum(t["arc_mm_by_layer"].get(k, 0.) for t in traces.values()) for k in layers}
    reserve = number(cfg.get("reserve_ps", 0))
    if reserve < 0:
        raise ValueError("Use nonnegative reserve_ps")
    errors = [sum(arc_bound(case["layers"][k], arcs[k], tolerance) for k in layers)
              for case in cfg["cases"].values()]

    def evaluate_case(angle, case, fixed):
        vias = {leg: via_delay(case, traces[leg], leg) for leg in legs}
        results = {}
        for k in layers:
            delta = lengths[1].get(k, 0.) - lengths[0].get(k, 0.)
            # All same-layer sections see one registration, even across a layer excursion.
            results[k] = bound(paths[0].get(k, []), paths[1].get(k, []), delta, 0.,
                               angle, case["layers"][k])
        center = fixed + vias["negative"] - vias["positive"] + math.fsum(
            r["center_ps"] for r in results.values())
        radius = math.fsum(r["radius_ps"] for r in results.values())
        return dict(layers=results, via_ps=vias, center_ps=center, radius_ps=radius,
                    min_ps=center-radius, max_ps=center+radius, worst_abs_ps=abs(center)+radius)

    def curvature_case(case):
        return math.fsum(curvature(paths[0].get(k, []), paths[1].get(k, []), case["layers"][k])
                         for k in layers)

    report = rank_angles(dict(cfg, reserve_ps=reserve+max(errors)),
                         [math.fsum(v.values()) for v in lengths], evaluate_case, curvature_case)
    report.update(traces=traces, width_mm_by_layer=cfg["width_mm_by_layer"],
                  arc_reserve_ps=max(errors), design_reserve_ps=reserve)
    return report


def evaluate(board, cfg):
    nets, stack = routed_nets(board)
    if "pairs" in cfg:
        return panel(cfg, lambda spec: evaluate_pair(nets, stack, spec))
    return evaluate_pair(nets, stack, cfg)


def evaluate_pair(nets, stack, cfg):
    tolerance = number(cfg.get("arc_error_um", .1)) * 1e-3
    if tolerance <= 0:
        raise ValueError("Use positive arc_error_um")
    if "width_mm_by_layer" in cfg and ("width_mm" in cfg or "layer" in cfg):
        raise ValueError("Choose width_mm_by_layer or single-layer settings")
    if cfg["positive"]["net"] == cfg["negative"]["net"]:
        raise ValueError("Specify two different nets")
    paths, traces = [], {}
    for leg in ("positive", "negative"):
        rows, traces[leg] = extract(nets, stack, cfg, leg, tolerance)
        paths.append(rows)
    if "width_mm_by_layer" in cfg:
        return multilayer(cfg, paths, traces, tolerance)
    arc_mm = sum(t["arc_mm"] for t in traces.values())
    error = max((arc_bound(c, arc_mm, tolerance) for c in cfg["cases"].values()), default=0.)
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
    angle_options(p)
    p.add_argument("--svg", type=Path, help="Export an angle and skew margin chart")
    args = p.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        report = evaluate(board, read_config(args))
        export_svg(args.svg, report, args.config, args.board)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, ArithmeticError, AttributeError,
            IndexError, AssertionError, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Expected a single KiCad board")
    return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
