# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Project selected KiCad tracks onto saved copper zone fills on one reference layer."""
import argparse
from collections import defaultdict, deque
import heapq
import json
import math
from pathlib import Path

import sexpdata
import shapely as sh

from kicad_routes import children, field, footprint_text, pad_center


def attr(item, key, default=None):
    entry = next(children(item, key), None)
    return entry[1] if entry else default


def net_name(item, names):
    key = attr(item, "net")
    return attr(item, "net_name", names.get(key, key))


def parts(shape, kind):
    if shape.is_empty:
        return
    if shape.geom_type == kind:
        yield shape
    elif hasattr(shape, "geoms"):
        for sub in shape.geoms:
            yield from parts(sub, kind)


def isolated_zones(path, board_name):
    if path is None:
        return set()
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    if Path(report["source"]).name != board_name:
        raise ValueError("DRC source does not match board file name")
    return {item["uuid"] for finding in report["violations"]
            if finding["type"] == "isolated_copper" for item in finding["items"]}


def plane(board, names, net, layer, isolated=()):
    polygons = []
    incomplete = 0
    for zone in children(board, "zone"):
        if net_name(zone, names) != net:
            continue
        layers = next(children(zone, "layers"), [None, attr(zone, "layer")])[1:]
        if layer not in layers and "*.Cu" not in layers:
            continue
        if str(attr(zone, "uuid", attr(zone, "tstamp"))) in isolated:
            incomplete += 1
            continue
        present = False
        for fill in children(zone, "filled_polygon"):
            if attr(fill, "layer", attr(zone, "layer")) != layer:
                continue
            points = [tuple(xy[1:3]) for xy in children(field(fill, "pts"), "xy")]
            # KiCad can stitch a hole to its shell with a doubled bridge.
            # Keep only area after repair, never the bridge as a return path.
            areas = list(parts(sh.make_valid(sh.Polygon(points)), "Polygon"))
            polygons.extend(areas)
            present |= bool(areas)
        if not present:
            incomplete += 1
    return sh.union_all(polygons), incomplete


def centerline(item, tolerance):
    start, end = (tuple(field(item, k)[:2]) for k in ("start", "end"))
    if str(item[0]) == "segment":
        return sh.LineString([start, end])
    mx, my = field(item, "mid")[:2]
    ax, ay = start[0]-mx, start[1]-my
    bx, by = end[0]-mx, end[1]-my
    cross = ax*by-ay*bx
    if cross == 0:
        raise ValueError(f"Degenerate arc near {mx}, {my}")
    a2, b2 = ax*ax+ay*ay, bx*bx+by*by
    cx = mx + (a2*by-b2*ay)/(2*cross)
    cy = my + (ax*b2-bx*a2)/(2*cross)
    radius = math.hypot(start[0]-cx, start[1]-cy)
    begin = math.atan2(start[1]-cy, start[0]-cx)
    sweep = math.copysign(2*math.atan2(abs(cross), -(ax*bx+ay*by)), -cross)
    step = 4*math.asin(math.sqrt(min(1, tolerance/(2*radius))))
    count = max(4, math.ceil(abs(sweep)/step))
    angles = [begin+sweep*i/count for i in range(1, count)]
    return sh.LineString([start, *((cx+radius*math.cos(t), cy+radius*math.sin(t))
                                  for t in angles), end])


def pad_outline(pad):
    width,height = field(pad,"size")[:2]
    shape = str(pad[3])
    angle = field(pad,"at")[2:3]
    envelope = math.hypot(width,height)/2
    result = dict(shape=shape, size_mm=[width,height], angle_deg=angle[0] if angle else 0,
                  radius_mm=envelope, model="envelope")
    if (any(next(children(pad,key),None) is not None for key in ("padstack","chamfer","offset"))
            or any(next(children(drill,"offset"),None) for drill in children(pad,"drill"))):
        return result
    if shape == "rect":
        corner = 0.
    elif shape == "oval" or (shape == "circle" and width == height):
        corner = min(width,height)/2
    elif shape == "roundrect":
        ratio = attr(pad,"roundrect_rratio")
        if ratio is None or not 0 <= ratio <= .5:
            return result
        corner = min(width,height)*ratio
    else:
        return result
    return dict(result, model="outline", corner_mm=corner)


def site_distance(site, xy):
    x,y = site["center_mm"]
    if site.get("model") != "outline":
        return math.dist(xy,(x,y)) - site["radius_mm"]
    # KiCad stores pad orientation in board coordinates. Undo it once.
    theta = math.radians(site["angle_deg"])
    c,s = math.cos(theta),math.sin(theta)
    dx,dy = xy[0]-x,xy[1]-y
    width,height = site["size_mm"]
    r = site["corner_mm"]
    u = max(0.,abs(c*dx-s*dy)-width/2+r)
    v = max(0.,abs(s*dx+c*dy)-height/2+r)
    return math.hypot(u,v) - r


def touches(site, xy):
    return site_distance(site, xy) <= 1e-9


def junction_sites(board, names, layer, selected):
    """Conservative same-net contact envelopes on the selected signal layer."""
    stack = [row[1] for row in field(board,"layers") if str(row[1]).endswith(".Cu")]
    sites = defaultdict(list)
    for via in children(board,"via"):
        net = net_name(via,names)
        if net not in selected:
            continue
        span = field(via,"layers")
        lo,hi = sorted(stack.index(k) for k in span)
        if layer in stack[lo:hi+1]:
            sites[net].append(dict(kind="via", center_mm=field(via,"at")[:2],
                                   radius_mm=field(via,"size")[0]/2, layers=span,
                                   id=attr(via,"uuid",attr(via,"tstamp"))))
    for fp in children(board,"footprint"):
        for pad in children(fp,"pad"):
            net = net_name(pad,names)
            if net not in selected:
                continue
            layers = field(pad,"layers")
            if not (layer in layers or "*.Cu" in layers or
                    ("F&B.Cu" in layers and layer in ("F.Cu","B.Cu"))):
                continue
            sites[net].append(dict(kind="pad", center_mm=[v/1e6 for v in pad_center(fp,pad)],
                                   **pad_outline(pad), reference=footprint_text(fp,"reference"),
                                   number=str(pad[1]), id=attr(pad,"uuid",attr(pad,"tstamp"))))
    return sites


def join_gaps(gaps, lines, copper, sites, blocked):
    """Follow only exact two-way endpoint joins outside the reference fill."""
    if len(gaps) < 2:
        return gaps
    ends = defaultdict(list)
    for index, gap in enumerate(gaps):
        for key in ("start_mm","end_mm"):
            ends[gap[key]].append(index)
    tree = sh.STRtree(lines)
    envelopes = []
    for site in sites:
        x,y = site["center_mm"]
        r = site["radius_mm"] + 1e-9
        envelopes.append(sh.box(x-r,y-r,x+r,y+r))
    contacts = sh.STRtree(envelopes)
    joins = {}
    for xy, incident in ends.items():
        if len(incident) != 2 or incident[0] == incident[1]:
            continue
        point = sh.Point(xy)
        if copper.covers(point):
            continue
        # A track through the junction may not have an endpoint there.
        touching = tree.query(point,predicate="intersects")
        if len(touching) == 2 and all(xy in (lines[i].coords[0],lines[i].coords[-1])
                                     for i in touching):
            hits = [sites[i] for i in sorted(contacts.query(point))
                    if touches(sites[i],xy)]
            if hits:
                blocked.append(dict(at_mm=xy,contacts=hits))
            else:
                joins[xy] = incident

    used, groups = set(), []
    for seed, gap in enumerate(gaps):
        if seed in used:
            continue
        used.add(seed)
        chain = deque([gap])
        for side in ("end_mm","start_mm"):
            while True:
                xy = (chain[-1] if side == "end_mm" else chain[0])[side]
                index = next((i for i in joins.get(xy,()) if i not in used),None)
                if index is None:
                    break
                used.add(index)
                part = gaps[index]
                if part[side] == xy:
                    part = dict(part,start_mm=part["end_mm"],end_mm=part["start_mm"])
                if side == "end_mm":
                    chain.append(part)
                else:
                    chain.appendleft(part)
        if len(chain) == 1:
            groups.append(gap)
        else:
            groups.append(dict(start_mm=chain[0]["start_mm"],end_mm=chain[-1]["end_mm"],
                               length_mm=math.fsum(p["length_mm"] for p in chain),
                               track=None, fragments=list(chain)))
    return groups


def detour(copper, gap):
    """Shortest zero-width path on one closed polygon between the two gap edges."""
    start, end = gap["start_mm"], gap["end_mm"]
    a, b = sh.Point(start), sh.Point(end)
    if not copper.covers(a) or not copper.covers(b):
        return dict(status="unanchored")
    poly = next((p for p in parts(copper, "Polygon") if p.covers(a) and p.covers(b)), None)
    if poly is None:
        return dict(status="separate_fills")
    # Every route bending at v has length >= |start-v| + |v-end|.
    # Keep the nearest vertices in this ordering, but always test visibility
    # against the original fill. The first omitted bound certifies optimality.
    count = int(sh.get_num_coordinates(poly)-1-len(poly.interiors))
    vertices = (xy for ring in [poly.exterior, *poly.interiors]
                for i,xy in enumerate(ring.coords) if i)
    info = {}
    if count > 256:
        ranked = heapq.nsmallest(257, ((math.dist(start,xy)+math.dist(xy,end),xy)
                                      for xy in vertices))
        nodes = {xy for _,xy in ranked[:256]}
        info = dict(vertices=count, searched_vertices=len(nodes),
                    omitted_lower_mm=ranked[256][0])
    else:
        nodes = set(vertices)
    nodes.update([start,end])
    sh.prepare(poly)
    queue = [(math.dist(start,end),0.,start)]
    distance, previous = {start:0.}, {}
    while queue:
        estimate, length, point = heapq.heappop(queue)
        if point not in nodes:
            continue
        if info and estimate >= info["omitted_lower_mm"]:
            break
        nodes.remove(point)
        if point == end:
            path = [end]
            while path[-1] != start:
                path.append(previous[path[-1]])
            return dict(status="routed", path_mm=path[::-1], length_mm=length,
                        chord_mm=math.dist(start,end), extra_mm=max(0.,length-math.dist(start,end)),
                        **info)
        for target in nodes:
            candidate = length+math.dist(point,target)
            estimate = candidate+math.dist(target,end)
            if estimate >= distance.get(end,math.inf):
                continue
            if info and estimate >= info["omitted_lower_mm"]:
                continue
            if (candidate < distance.get(target,math.inf)
                    and poly.covers(sh.LineString([point,target]))):
                distance[target] = candidate
                previous[target] = point
                heapq.heappush(queue,(estimate,candidate,target))
    return dict(status="vertex_limit" if info else "unresolved", **info)


def overlay(destination, copper, traces, report):
    from xml.etree.ElementTree import Element, SubElement, ElementTree
    root = Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 960 680")
    SubElement(root, "rect", width="960", height="680", fill="#ffffff")

    def text(x, y, label, size=16, color="#20354a"):
        SubElement(root, "text", x=str(x), y=str(y), fill=color,
                   style=f"font:{size}px sans-serif").text = label

    text(30, 39, f"{report['file']}   /   {report['layer']}  →  {report['reference_layer']}", 23)
    for x, label, color in [(30, report["reference_net"]+" fill", "#92cbbd"),
                             (300, "Track projection", "#164c75"), (580, "Uncovered", "#dc3d28")]:
        SubElement(root, "rect", x=str(x), y="63", width="25", height="12", fill=color)
        text(x+35, 75, label)
    text(30, 660, f"Extra margin: {report['extra_mm']:g} mm     |     Status: {report['sampled_status']}"
         + ("     |     Incomplete coverage" if report["incomplete"] else ""))
    if not traces:
        text(30, 150, "No rated tracks. Check selected nets and saved zone fills.")
    else:
        x0, y0, x1, y1 = sh.union_all([copper, *traces.values()]).bounds
        scale = min(890/(x1-x0), 500/(y1-y0))
        dx, dy = 480-scale*(x0+x1)/2, 355-scale*(y0+y1)/2

        def draw(shape, color, label):
            for poly in parts(shape, "Polygon"):
                rings = [poly.exterior, *poly.interiors]
                d = " ".join("M"+" ".join(f"{x*scale+dx:.4f},{y*scale+dy:.4f}"
                             for x, y in ring.coords)+"Z" for ring in rings)
                node = SubElement(root, "path", d=d, fill=color, **{"fill-rule": "evenodd"})
                SubElement(node, "title").text = label

        draw(copper, "#92cbbd", report["reference_net"])
        for name, projection in traces.items():
            draw(projection, "#164c75", name)
        for name, projection in traces.items():
            draw(projection.difference(copper), "#dc3d28", name+" outside fill")
            x, y, _, _ = projection.bounds
            text(x*scale+dx, y*scale+dy-7, name)
            for gap in report["nets"][name]["gaps"]:
                route = gap.get("detour", {})
                if route.get("status") == "routed":
                    points = " ".join(f"{u*scale+dx:.4f},{v*scale+dy:.4f}" for u,v in route["path_mm"])
                    node = SubElement(root, "polyline", points=points, stroke="#7533a0", fill="none",
                                      **{"stroke-width":"3","stroke-dasharray":"7 4"})
                    SubElement(node,"title").text = f'{name} geometric detour {route["length_mm"]:.4g} mm'
        if report.get("detour_requested"):
            text(755, 75, "Dashed: fill path")
    ElementTree(root).write(destination, encoding="utf-8", xml_declaration=True)


def check(board, a):
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    isolated = isolated_zones(a.drc, a.board.name)
    copper, absent = plane(board, names, a.reference_net, a.reference_layer, isolated)
    results, traces = {}, {}
    sites = junction_sites(board,names,a.layer,set(a.net)) if a.detour else {}
    for name in a.net:
        tracks = [item for kind in ("segment", "arc") for item in children(board, kind)
                  if net_name(item, names) == name and attr(item, "layer") == a.layer]
        if not tracks or copper.is_empty or absent:
            results[name] = dict(status="unconfirmed", tracks=len(tracks),
                                 reason="missing tracks" if not tracks else "missing reference fills")
            continue
        gaps, projections, lines = [], [], []
        total = 0
        for item in tracks:
            line = centerline(item, a.arc_error_mm)
            lines.append(line)
            total += line.length
            radius = field(item, "width")[0]/2 + a.extra_mm
            projections.append(line.buffer(radius, quad_segs=32))
            for gap in parts(line.difference(copper), "LineString"):
                gaps.append(dict(start_mm=gap.coords[0], end_mm=gap.coords[-1],
                                 length_mm=gap.length, track=attr(item, "uuid", attr(item, "tstamp"))))
        if a.detour:
            blocked = []
            gaps = join_gaps(gaps, lines, copper, sites[name], blocked)
            for gap in gaps:
                gap["detour"] = detour(copper, gap)
        traces[name] = sh.union_all(projections)
        missing = traces[name].difference(copper)
        results[name] = dict(status="over" if gaps or missing.area > 0 else "within",
                            tracks=len(tracks), length_mm=total,
                            uncovered_mm=sum(g["length_mm"] for g in gaps), gaps=gaps,
                            uncovered_area_mm2=missing.area,
                            uncovered_bounds_mm=[poly.bounds for poly in parts(missing, "Polygon")])
        if a.detour:
            results[name]["blocked_joins"] = blocked
    statuses = {row["status"] for row in results.values()}
    incomplete = "unconfirmed" in statuses
    status = "over" if "over" in statuses else "unconfirmed" if incomplete else "within"
    report = dict(file=a.board.name, layer=a.layer, reference_layer=a.reference_layer,
                reference_net=a.reference_net, extra_mm=a.extra_mm, arc_error_mm=a.arc_error_mm,
                drc_isolated_uuids=sorted(isolated), missing_zone_fills=absent, nets=results, incomplete=incomplete, sampled_status=status)
    if a.detour:
        report["detour_requested"] = True
        for row in results.values():
            if "gaps" in row:
                routes = [gap["detour"] for gap in row["gaps"]]
                row["unrouted_gaps"] = sum(route["status"] != "routed" for route in routes)
                row["max_extra_mm"] = max((route["extra_mm"] for route in routes
                                           if route["status"] == "routed"),default=None)
    if a.svg:
        if a.svg.suffix.lower() != ".svg":
            raise ValueError("Choose an .svg output")
        overlay(a.svg, copper, traces, report)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("--drc", type=Path, help="KiCad DRC JSON from the same board revision")
    p.add_argument("--net", action="append", required=True)
    p.add_argument("--layer", required=True)
    p.add_argument("--reference-layer", required=True)
    p.add_argument("--reference-net", required=True)
    p.add_argument("--extra-mm", type=float, default=0)
    p.add_argument("--arc-error-mm", type=float, default=.001)
    p.add_argument("--detour", action="store_true", help="Trace shortest geometric paths around centerline gaps")
    p.add_argument("--svg", type=Path, help="Draw the reference fill, projections and gaps")
    args = p.parse_args()
    if args.layer == args.reference_layer or not 0 <= args.extra_mm < math.inf or not 0 < args.arc_error_mm < math.inf:
        p.error("Choose distinct layers, nonnegative clearance and positive arc tolerance")
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        report = check(board, args)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AssertionError, sh.errors.GEOSException,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Malformed board")
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0))
