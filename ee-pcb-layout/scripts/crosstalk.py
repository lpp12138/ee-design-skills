# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen continuous same-layer parallel runs on selected KiCad signal nets."""
import argparse
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path

import sexpdata

from kicad_routes import children, field, point, pad_center, footprint_text
from return_path import attr, net_name, pad_outline


def project(track):
    # Integer nanometres and a primitive direction keep shared endpoints exact.
    a, b = sorted(point(field(track, key)) for key in ("start", "end"))
    dx, dy = b[0]-a[0], b[1]-a[1]
    scale = math.gcd(dx, dy)
    width = float(attr(track, "width"))
    if not scale or not 0 < width < math.inf:
        raise ValueError("Expected nonzero track length and positive width")
    u, v = dx//scale, dy//scale
    offset = u*a[1]-v*a[0]
    return (u, v), (offset, u*a[0]+v*a[1], u*b[0]+v*b[1], width)


def merge(intervals):
    current = None
    for start, stop, gap in sorted(intervals):
        if current and start <= current[1]:
            current = current[0], max(current[1], stop), min(current[2], gap)
        else:
            if current:
                yield current
            current = start, stop, gap
    if current:
        yield current


def locate(u, v, offset, pos):
    divisor = (u*u+v*v)*1e6
    return [(u*pos-v*offset)/divisor, (v*pos+u*offset)/divisor]


def pairs(victims, sources):
    # Sweep the longitudinal axis. End events precede starts at a shared coordinate.
    events = []
    for side, group in enumerate((victims, sources)):
        for index, span in enumerate(group):
            events.append((span[1], 1, side, index, span))
            events.append((span[2], 0, side, index, span))
    active = [{}, {}]
    for _, entering, side, index, span in sorted(events):
        if not entering:
            del active[side][index]
            continue
        for other in active[1-side].values():
            yield (other, span) if side else (span, other)
        active[side][index] = span


def exposure(layer, u, v, overlaps, multi_lines):
    """Partition each victim centerline by the set of adjacent net names."""
    events = defaultdict(lambda: defaultdict(list))
    for (net, left, _), intervals in overlaps.items():
        for start, stop, _ in merge(intervals):
            events[left][start].append((net, 1))
            events[left][stop].append((net, -1))
    unit = math.hypot(u, v)*1e6
    for offset, changes in events.items():
        active = defaultdict(int)
        start = None
        names = ()
        for pos in sorted(changes):
            for net, delta in changes[pos]:
                active[net] += delta
                if not active[net]:
                    del active[net]
            updated = tuple(sorted(active))
            if names == updated:
                continue
            if len(names) >= 2:
                multi_lines[layer, (u, v), offset].append((start, pos, 0))
            if names:
                yield dict(layer=layer, aggressors=list(names), length_mm=(pos-start)/unit,
                           victim_mm=[locate(u, v, offset, t) for t in (start, pos)])
            names, start = updated, pos


def angled_intervals(groups, layer, victim, direction, clearance, angle, overlaps):
    """Clip victim points to the source strip with perpendicular feet on the source segment."""
    u, v = direction
    n = u*u+v*v
    for (other_layer, (s, t)), sources in groups.items():
        if layer != other_layer or (s, t) == direction:
            continue
        dot, cross = u*s+v*t, u*t-v*s
        if not dot or math.degrees(math.atan2(abs(cross), abs(dot))) > angle:
            continue
        normal = n*math.hypot(s, t)*1e6
        for net, spans in sources.items():
            if net == victim:
                continue
            for left, a, b, width in groups[layer, direction][victim]:
                for right, c, d, other in spans:
                    # The foot coordinate is (dot*pos + cross*left)/n.
                    lo, hi = sorted((Fraction(n*q-cross*left, dot) for q in (c, d)))
                    lo, hi = max(a, lo), min(b, hi)
                    if lo >= hi:
                        continue
                    center = Fraction(dot*left-n*right, cross)
                    radius = (width+other)/2
                    extent = Fraction((clearance+radius)*normal)/abs(cross)
                    lo, hi = max(lo, center-extent), min(hi, center+extent)
                    if lo >= hi:
                        continue
                    distance = max(lo-center, center-hi, 0)*abs(cross)/normal
                    gap = distance-radius
                    if gap < clearance-1e-9:
                        overlaps[net, left, (s, t, right)].append((lo, hi, gap))


def site_hits(layer, u, v, by_site, sites):
    """Measure the length lost if one land alone vanished, retaining every other source."""
    lines = defaultdict(lambda: defaultdict(list))
    unit = math.hypot(u, v)*1e6
    for (offset, key), pieces in by_site.items():
        for a, b, _ in merge(pieces):
            hit = None
            if key:
                hit = dict(layer=layer, length_mm=(b-a)/unit, exclusive_mm=0.,
                           victim_mm=[locate(u, v, offset, t) for t in (a, b)])
                sites[key]["hits"].append(hit)
            lines[offset][a].append((key, True, hit))
            lines[offset][b].append((key, False, hit))
    for events in lines.values():
        active = {}
        previous = None
        for pos in sorted(events):
            if len(active) == 1 and None not in active:
                hit = next(iter(active.values()))
                hit["exclusive_mm"] += (pos-previous)/unit
            for key, entering, hit in events[pos]:
                if entering:
                    active[key] = hit
                else:
                    del active[key]
            previous = pos


def source_vias(board, names, aggressors):
    stack = [entry[1] for entry in field(board, "layers") if str(entry[1]).endswith(".Cu")]
    for item in children(board, "via"):
        net = net_name(item, names)
        if net not in aggressors:
            continue
        if next(children(item, "padstack"), None):
            raise ValueError(f"Unsupported per-layer via padstack on {net}")
        lo, hi = sorted(stack.index(layer) for layer in field(item, "layers"))
        diameter = float(attr(item, "size"))
        if lo == hi or not 0 < diameter < math.inf:
            raise ValueError(f"Invalid via span or diameter on {net}")
        x, y = point(field(item, "at"))
        yield dict(net=net, center_mm=[x/1e6, y/1e6], diameter_mm=diameter, layers=stack[lo:hi+1])


def source_pads(board, names, aggressors):
    stack = [row[1] for row in field(board, "layers") if str(row[1]).endswith(".Cu")]
    for fp in children(board, "footprint"):
        ref = footprint_text(fp, "reference") or "?"
        for pad in children(fp, "pad"):
            net = net_name(pad, names)
            if net not in aggressors:
                continue
            mask = field(pad, "layers")
            layers = [l for l in stack if l in mask or "*.Cu" in mask or
                      ("F&B.Cu" in mask and l in ("F.Cu", "B.Cu"))]
            outline = pad_outline(pad)
            if (not layers or outline["model"] != "outline" or str(pad[2]) == "np_thru_hole"
                    or not all(0 < x < math.inf for x in outline["size_mm"])
                    or not math.isfinite(outline["angle_deg"])):
                raise ValueError(f"Unsupported pad geometry or layers on {ref}.{pad[1]} ({net})")
            yield dict(net=net, reference=ref, number=str(pad[1]), layers=layers,
                       center_mm=[x/1e6 for x in pad_center(fp, pad)], **outline)


def analyze(board, victim, aggressors, clearance, budget, max_exposed=None, max_multi=None, angle=0, max_near=None,
            include_vias=False, include_pads=False):
    if include_pads and max_near is None:
        raise ValueError("--include-pads requires --max-near-mm")
    if include_vias and max_near is None:
        raise ValueError("--include-vias requires --max-near-mm")
    if not 0 <= angle < 90:
        raise ValueError("Expected 0 <= max angle < 90 degrees")
    selected = {victim, *aggressors}
    if victim in aggressors or not all(selected):
        raise ValueError("Specify distinct victim and aggressor net names")
    if not (0 < clearance < math.inf and 0 <= budget < math.inf):
        raise ValueError("Expected a positive gap and a nonnegative length limit")
    if any(x is not None and not 0 <= x < math.inf for x in (max_exposed, max_multi, max_near)):
        raise ValueError("Expected nonnegative finite exposure limits")
    names = {n[1]: n[2] for n in children(board, "net") if len(n) >= 3}
    groups = defaultdict(lambda: defaultdict(list))
    seen = set()
    arcs = []
    for kind in ("segment", "arc"):
        for item in children(board, kind):
            net = net_name(item, names)
            if net not in selected:
                continue
            layer = attr(item, "layer")
            if kind == "arc":
                arcs.append(dict(net=net, layer=layer, start_mm=field(item, "start")))
                continue
            direction, span = project(item)
            groups[layer, direction][net].append(span)
            seen.add(net)

    runs, sections, multi = [], [], []
    multi_lines = defaultdict(list)
    for (layer, (u, v)), tracks in groups.items():
        if victim not in tracks:
            continue
        unit = math.hypot(u, v)*1e6
        overlaps = defaultdict(list)
        for net, spans in tracks.items():
            if net == victim:
                continue
            for (left, a, b, width), (right, c, d, other) in pairs(tracks.get(victim, []), spans):
                gap = abs(right-left)/unit-(width+other)/2
                if gap < clearance-1e-9:
                    overlaps[net, left, (u, v, right)].append((max(a, c), min(b, d), gap))
        if angle:
            angled_intervals(groups, layer, victim, (u, v), clearance, angle, overlaps)
        sections.extend(exposure(layer, u, v, overlaps, multi_lines))
        for (net, left, (s, t, right)), intervals in overlaps.items():
            dot, cross = u*s+v*t, u*t-v*s
            degrees = math.degrees(math.atan2(abs(cross), abs(dot)))
            for a, b, gap in merge(intervals):
                length = (b-a)/unit
                runs.append(dict(layer=layer, aggressor=net, length_mm=length, min_gap_mm=gap,
                                 victim_mm=[locate(u, v, left, t) for t in (a, b)],
                                 angle_deg=degrees,
                                 aggressor_mm=[locate(s, t, right, Fraction(dot*q+cross*left, u*u+v*v))
                                               for q in (a, b)],
                                 over=length > budget+1e-9))
    runs.sort(key=lambda x: (-x["length_mm"], x["min_gap_mm"], x["aggressor"], x["layer"], x["victim_mm"]))
    sections.sort(key=lambda s: (s["layer"], s["victim_mm"]))
    # Keep exact line identity while joining adjacent multi-net sections.
    for (layer, (u, v), offset), parts in multi_lines.items():
        unit = math.hypot(u, v)*1e6
        for a, b, _ in merge(parts):
            length = (b-a)/unit
            multi.append(dict(layer=layer, length_mm=length,
                              victim_mm=[locate(u, v, offset, t) for t in (a, b)],
                              over=max_multi is not None and length > max_multi+1e-9))
    multi.sort(key=lambda s: (-s["length_mm"], s["layer"], s["victim_mm"]))
    total = math.fsum(s["length_mm"] for s in sections)
    total_over = max_exposed is not None and total > max_exposed+1e-9
    missing = sorted(selected-seen)
    vias = list(source_vias(board, names, aggressors)) if include_vias else []
    pads = list(source_pads(board, names, aggressors)) if include_pads else []
    incomplete = bool(set(missing)-{item["net"] for item in vias+pads} or arcs)
    violations = sum(r["over"] for r in runs) + sum(r["over"] for r in multi) + int(total_over)
    proximity = None
    if max_near is not None:
        from trace_proximity import proximity as intervals
        near = []
        sites = {}
        for prefix, items in (("V", vias), ("D", pads)):
            for index, item in enumerate(items, 1):
                item.update(id=f"{prefix}{index}", hits=[])
                sites[item["id"]] = item
        for layer, (u, v), spans, by_site in intervals(groups, victim, clearance, vias, pads):
            site_hits(layer, u, v, by_site, sites)
            near.extend(exposure(layer, u, v, spans, defaultdict(list)))
        for item in sites.values():
            item["hits"].sort(key=lambda h: (h["layer"], h["victim_mm"]))
            for index, hit in enumerate(item["hits"], 1):
                hit["id"] = f'{item["id"]}.{index}'
            for metric in ("length_mm", "exclusive_mm"):
                item[metric] = math.fsum(h[metric] for h in item["hits"])
        near.sort(key=lambda s: (s["layer"], s["victim_mm"]))
        length = math.fsum(s["length_mm"] for s in near)
        proximity = dict(sections=near, length_mm=length, limit_mm=max_near, over=length > max_near+1e-9)
        if include_pads:
            proximity["pads"] = pads
        if include_vias:
            proximity["vias"] = vias
        violations += int(proximity["over"])
    return dict(proximity=proximity, victim=victim, aggressors=sorted(set(aggressors)), gap_below_mm=clearance,
                max_parallel_mm=budget, max_angle_deg=angle, missing_straight_nets=missing, skipped_arcs=arcs,
                longest_mm=runs[0]["length_mm"] if runs else 0,
                min_gap_mm=min((r["min_gap_mm"] for r in runs), default=None),
                exposed_mm=total, max_exposed_mm=max_exposed, exposure_over=total_over, sections=sections,
                max_neighbors=max((len(s["aggressors"]) for s in sections), default=0),
                multi_runs=multi, max_multi_mm=max_multi, longest_multi_mm=multi[0]["length_mm"] if multi else 0,
                runs=runs, violations=violations, incomplete=incomplete,
                sampled_status="over" if violations else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("--victim", required=True)
    p.add_argument("--aggressor", action="append", required=True)
    p.add_argument("--gap-below-mm", type=float, required=True)
    p.add_argument("--max-parallel-mm", type=float, required=True)
    p.add_argument("--max-angle-deg", type=float, default=0, help="Maximum acute angle between centerlines")
    p.add_argument("--max-exposed-mm", type=float, help="Total victim length next to any selected net")
    p.add_argument("--max-multi-mm", type=float, help="Longest continuous run next to at least two distinct nets")
    p.add_argument("--max-near-mm", type=float, help="Total victim length near round-ended traces at any angle")
    p.add_argument("--include-vias", action="store_true", help="Include aggressor via lands in --max-near-mm")
    p.add_argument("--include-pads", action="store_true", help="Include aggressor footprint pads in --max-near-mm")
    p.add_argument("--svg", type=Path, help="Layer maps with selected victim sections")
    p.add_argument("--csv", type=Path, help="Coordinates of sections, pairs and multi-net runs")
    args = p.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        result = analyze(board, args.victim, args.aggressor, args.gap_below_mm, args.max_parallel_mm,
                         args.max_exposed_mm, args.max_multi_mm, args.max_angle_deg, args.max_near_mm, args.include_vias,
                         args.include_pads)
        if args.svg or args.csv:
            from crosstalk_export import export
            export(args, board, result)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AssertionError, ArithmeticError,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Malformed board")
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0))
