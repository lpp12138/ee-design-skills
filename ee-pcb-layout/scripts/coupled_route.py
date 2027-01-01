"""Recover the resistor position and stop the feed at the first coupled point."""
import math
import re

from shapely.geometry import LineString, Point

from kicad_routes import field, graph, route_edges, routed_nets
from series_route import paths, point_paths


def resistor_ohm(value):
    text = (value or "").strip()
    if re.fullmatch(r"[0-9]+[Rr][0-9]+", text):
        return float(text.upper().replace("R", "."))
    match = re.fullmatch(r"([0-9]+(?:[.][0-9]+)?)\s*([kK]?)(?:[RrΩ]|[Oo]hm)?", text)
    if not match:
        raise ValueError("Expected resistor value in ohms, e.g. 33, 33R, 4R7 or 1.2k")
    return float(match[1])*(1000 if match[2] else 1)


def resolve(board, run, spec, cfg):
    feed = spec["feed"]
    if set(feed) != {"route", "z0_ohm", "ps_per_mm", "positions_mm"}:
        raise ValueError("Routed feed requires route, z0_ohm, ps_per_mm and positions_mm")
    pins = feed["route"]
    if not isinstance(pins, dict) or set(pins) != {"driver", "entry", "exit", "receiver"}:
        raise ValueError("Identify the driver, both resistor pins and the receiver")
    routes, value = paths(board, pins)
    resistance = resistor_ohm(value)
    if not math.isclose(resistance+spec["driver_high_ohm"], cfg["source_ohm"], abs_tol=1e-9):
        raise ValueError("Board resistor plus driver_high_ohm must match the base source_ohm")
    if routes["post"]["net"] != run["aggressor"] or routes["lead"]["net"] == run["victim"]:
        raise ValueError("Expected a series resistor driving the selected aggressor")
    lines = centerlines(board, run, routes)
    if lines["lead"].intersects(lines["post"]):
        raise ValueError("Resistor nets intersect on the signal layer")
    lead, post = lines["lead"], lines["post"]
    near, far = (Point(run["aggressor_"+side+"_mm"]) for side in ("near", "far"))
    if max(post.distance(near), post.distance(far)) > 1e-7:
        raise ValueError("Coupled endpoints are outside the post-resistor route")
    start, stop = post.project(near), post.project(far)
    if abs(stop-start-run["length_mm"]) > 1e-7:
        raise ValueError("Near and far must follow the route from the resistor toward the receiver")
    # Only the approach to the coupled region belongs to the extra transmission line.
    tail = post.length-stop
    geometry = dict(installed_mm=lead.length, length_mm=lead.length+start,
                    tail_mm=tail if tail > 1e-7 else 0.)
    evidence = dict(**geometry, post_to_near_mm=start, coupled_mm=stop-start,
                    receiver_mm=routes["post"]["to"][1:], layer=run["layer"], pins=pins,
                    lead_net=routes["lead"]["net"], post_net=routes["post"]["net"],
                    footprint_value=value, installed_series_ohm=resistance, resistor_entry_mm=routes["lead"]["to"][1:],
                    resistor_exit_mm=routes["post"]["from"][1:])
    return dict(spec, feed={**{k: v for k, v in feed.items() if k != "route"}, **geometry}), evidence


def centerlines(board, run, routes):
    nets, stack = routed_nets(board)
    lines = {}
    for name, route in routes.items():
        items = nets[route["net"]]
        for item in items:
            if (str(item[0]) != "segment" or field(item, "layer")[0] != run["layer"]
                    or not math.isclose(float(field(item, "width")[0]), run["width_mm"], abs_tol=1e-9)):
                raise ValueError("Routed feed requires uniform straight segments on the selected layer")
        edges = list(route_edges(graph(items, stack), route))
        nodes = [edges[0][0]]+[end for _, end, _ in edges]
        line = LineString([(x/1e6, y/1e6) for _, x, y in nodes])
        if not line.is_simple or line.length <= 0:
            raise ValueError("Ambiguous routed centerline")
        lines[name] = line
    return lines


def victim_route(board, run, spec):
    if not isinstance(spec, dict) or set(spec) != {"near", "far", "ps_per_mm", "z0_ohm"}:
        raise ValueError("Specify near and far victim pads, ps_per_mm and z0_ohm")
    for field_name in ("ps_per_mm", "z0_ohm"):
        value = spec[field_name]
        if type(value) not in (int, float) or not 0 < value < math.inf:
            raise ValueError("Expected finite positive victim line parameters")
    ends = [spec[k] for k in ("near", "far")]
    if any(not isinstance(p, list) or len(p) != 2 or not all(isinstance(v, str) and v for v in p) for p in ends):
        raise ValueError("Use [reference, pad] for each victim pad")
    routes, _ = point_paths(board, [("victim", [tuple(p) for p in ends])])
    if routes["victim"]["net"] != run["victim"]:
        raise ValueError("Victim pads must belong to the selected victim net")
    line = centerlines(board, run, routes)["victim"]
    near, far = (Point(run["victim_"+side+"_mm"]) for side in ("near", "far"))
    start, stop = line.project(near), line.project(far)
    if (max(line.distance(near), line.distance(far)) > 1e-7
            or abs(stop-start-run["length_mm"]) > 1e-7):
        raise ValueError("Victim pads must follow the aggressor near-to-far orientation")
    result = dict(spec)
    for side, distance in (("near", start), ("far", line.length-stop)):
        result[side+"_mm"] = distance if distance > 1e-7 else 0.
        result[side+"_ps"] = result[side+"_mm"]*spec["ps_per_mm"]
    return result
