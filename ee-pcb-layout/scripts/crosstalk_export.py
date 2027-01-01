"""Layer maps and coordinate tables for the same-layer parallel screening report."""
from collections import defaultdict
from contextlib import ExitStack
import csv
import json
from pathlib import Path
import tempfile
from xml.sax.saxutils import escape

from kicad_routes import children, field, point
from return_path import attr, net_name


def numbered(report):
    for i, section in enumerate(report["sections"], 1):
        yield f"S{i}", section


def site_name(site):
    return f'{site["reference"]}.{site["number"]}' if "reference" in site else "Via"


def table(path, report):
    def safe(value):
        return "'"+value if value.lstrip().startswith(("=", "+", "-", "@")) else value

    with path.open("w", newline="", encoding="utf-8") as stream:
        write = csv.writer(stream).writerow
        near = report["proximity"] or {}
        extra = (["site_id", "site_name", "center_x_mm", "center_y_mm", "exclusive_mm"]
                 if "pads" in near or "vias" in near else [])
        write(["id", "kind", "layer", "victim", "neighbors_json", "length_mm", "limit_mm", "over",
               "x1_mm", "y1_mm", "x2_mm", "y2_mm", "min_gap_mm", "neighbor_x1_mm", "neighbor_y1_mm",
               "neighbor_x2_mm", "neighbor_y2_mm", "angle_deg", "incomplete"] + extra)
        def emit(key, kind, item, limit, names, site=None):
            details = ([site["id"], safe(site_name(site)), *site["center_mm"], item["exclusive_mm"]]
                       if site else [""]*len(extra))
            a, b = item["victim_mm"]
            c, d = item.get("aggressor_mm", [(None, None)]*2)
            write([key, kind, safe(item["layer"]), safe(report["victim"]),
                   json.dumps(names, ensure_ascii=False) if names else "", item["length_mm"], limit,
                   item["over"] if limit is not None else "", *a, *b, item.get("min_gap_mm"), *c, *d,
                   item.get("angle_deg"), report["incomplete"]] + details)
        for key, section in numbered(report):
            emit(key, "section", section, None, section["aggressors"])
        for i, run in enumerate(report["runs"], 1):
            emit(f"P{i}", "pair", run, report["max_parallel_mm"], [run["aggressor"]])
        for i, run in enumerate(report["multi_runs"], 1):
            emit(f"M{i}", "multi", run, report["max_multi_mm"], None)
        if report["proximity"]:
            near = report["proximity"]
            for i, row in enumerate(near["sections"], 1):
                emit(f"N{i}", "near", row, None, row["aggressors"])
            for kind in ("pad", "via"):
                for site in near.get(kind+"s", []):
                    for hit in site["hits"]:
                        emit(hit["id"], kind+"_hit", hit, None, [site["net"]], site)
            emit("NEAR", "near_union", dict(layer="", victim_mm=[(None, None)]*2,
                 length_mm=near["length_mm"], over=near["over"]), near["limit_mm"], None)
        emit("ALL", "union", dict(layer="", victim_mm=[(None, None)]*2, length_mm=report["exposed_mm"],
                                  over=report["exposure_over"]), report["max_exposed_mm"], None)


def short(value, n):
    value = " ".join(value.split())
    return value if len(value) <= n else value[:n-1]+"…"


def plot(path, board, report):
    victim = report["victim"]
    nets = {victim, *report["aggressors"]}
    names = {n[1]: n[2] for n in children(board, "net") if len(n) >= 3}
    layers, sections = defaultdict(list), defaultdict(list)
    for track in children(board, "segment"):
        name = net_name(track, names)
        if name in nets:
            a, b = [tuple(v/1e6 for v in point(field(track, k))) for k in ("start", "end")]
            layers[attr(track, "layer")].append((name, a, b, float(attr(track, "width"))))
    for key, row in numbered(report):
        sections[row["layer"]].append((key, row))
    ink, muted, blue, orange, red = "#152f43", "#486276", "#1366a5", "#bc6105", "#b92a47"
    out = []

    def label(x, y, text, size=15, color=ink, bold=False, anchor="start"):
        out.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{anchor}" '
                   f'font-weight="{700 if bold else 400}">{escape(str(text))}</text>')

    def box(x, y, w, h, color):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{color}"/>')

    label(32, 42, "Parallel exposure   /   "+short(victim, 32), 24, bold=True)
    violations = report["violations"]
    status = ("No violations found" if not violations else
              "1 violation" if violations == 1 else f"{violations} violations")
    if report["incomplete"]:
        status += "   •   INCOMPLETE"
    label(1086, 41, status, 16, red if report["violations"] or report["incomplete"] else muted, True, "end")
    for i, (title, value, limit) in enumerate([
            ("Longest pair", "longest_mm", "max_parallel_mm"),
            ("Total exposed", "exposed_mm", "max_exposed_mm"),
            ("Longest multi-net", "longest_multi_mm", "max_multi_mm")]):
        x = 32+i*356
        v, cap = report[value], report[limit]
        over = cap is not None and v > cap+1e-9
        box(x, 66, 342, 76, "#fcecef" if over else "#eef4f8")
        label(x+16, 92, title, 14, muted)
        detail = f"{v:.6g} mm" + (f"   /   {cap:.6g} mm limit" if cap is not None else "")
        label(x+16, 124, detail, 18, red if over else ink, True)
    angle = report["max_angle_deg"]
    condition = f'Edge gap < {report["gap_below_mm"]:g} mm'
    if angle:
        condition += f"   /   ≤ {angle:g}°"
    label(32, 177, condition, 15, muted)
    for x, color, title in [(302, blue, "Victim"), (492, "#7894a7", "Neighbor"),
                            (682, orange, "One net"), (884, red, "Multiple nets")]:
        box(x, 165, 22, 10, color)
        label(x+32, 177, title)
    top = 203
    if report["proximity"]:
        near = report["proximity"]
        color = red if near["over"] else muted
        label(32, top+7, f'All angles incl. round ends   /   {near["length_mm"]:.6g} mm'
              f'   /   {near["limit_mm"]:g} mm limit     •     Purple underlay, CSV rows N', 16, color, True)
        top += 40
    via_layers = defaultdict(list)
    for via in (report["proximity"] or {}).get("vias", []):
        for layer in via["layers"]:
            via_layers[layer].append(via)
    pad_layers = defaultdict(list)
    for pad in (report["proximity"] or {}).get("pads", []):
        for layer in pad["layers"]:
            pad_layers[layer].append(pad)
    by_layer = defaultdict(list)
    for key in ("pads", "vias"):
        for site in (report["proximity"] or {}).get(key, []):
            for hit in site["hits"]:
                by_layer[hit["layer"]].append((site, hit))
    for layer, tracks in sorted(layers.items()):
        active_ids = {site["id"] for site, _ in by_layer[layer]}
        def fill(site):
            return "#7642b8" if site["id"] in active_ids else "#527787"
        label(32, top+22, short(layer, 28), 18, bold=True)
        label(1086, top+22, "Board coordinates in mm   /   +Y down", 14, muted, anchor="end")
        box(32, top+36, 1054, 252, "#f2f6f9")
        centers = [via["center_mm"] for via in via_layers[layer]]
        centers.extend(p["center_mm"] for p in pad_layers[layer])
        xs, ys = zip(*([p for _, a, b, _ in tracks for p in (a, b)] + centers))
        trace_width = max(t[3] for t in tracks)
        width = max([trace_width] + [v["diameter_mm"] for v in via_layers[layer]]
                    + [2*p["radius_mm"] for p in pad_layers[layer]])
        scale = min(970/(max(xs)-min(xs)+width), 204/(max(ys)-min(ys)+width))
        def xy(p):
            return 559+(p[0]-(minx+maxx)/2)*scale, top+162+(p[1]-(miny+maxy)/2)*scale
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        def line(a, b, stroke, color, text):
            x, y = xy(a)
            u, v = xy(b)
            out.append(f'<path d="M{x:.3f} {y:.3f} L{u:.3f} {v:.3f}" stroke="{color}" '
                       f'stroke-width="{stroke:.3f}"><title>{escape(text)}</title></path>')
        for i, row in enumerate((report["proximity"] or {}).get("sections", []), 1):
            if row["layer"] == layer:
                line(*row["victim_mm"], max(18, trace_width*scale+8) if centers else 18, "#c2a4f5", f"N{i} / "+", ".join(row["aggressors"]))
        for net, a, b, w in tracks:
            line(a, b, max(2, w*scale), blue if net == victim else "#7894a7", net)
        for pad in pad_layers[layer]:
            x, y = xy(pad["center_mm"])
            w, h = (size*scale for size in pad["size_mm"])
            angle, r = -pad["angle_deg"], pad["corner_mm"]*scale
            title = f'Pad / {pad["reference"]}.{pad["number"]} / {pad["net"]}'
            out.append(f'<rect x="{x-w/2:.4f}" y="{y-h/2:.4f}" width="{w:.4f}" height="{h:.4f}" '
                       f'rx="{r:.4f}" fill="{fill(pad)}" transform="rotate({angle:g} {x:.4f} {y:.4f})">'
                       f'<title>{escape(title)} / {pad["id"]}</title></rect>')
        for via in via_layers[layer]:
            x, y = xy(via["center_mm"])
            radius = max(2, via["diameter_mm"]*scale/2)
            out.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}" fill="{fill(via)}">'
                       f'<title>Via / {escape(via["net"])} / {via["id"]}</title></circle>')
        for key, row in sections[layer]:
            a, b = row["victim_mm"]
            line(a, b, 6, red if len(row["aggressors"]) > 1 else orange,
                 key+" / "+", ".join(row["aggressors"]))
        # Keep labels in the panel and omit colliding tags, retaining every ID in the table.
        tags = []
        for key, row in sections[layer]:
            a, b = map(xy, row["victim_mm"])
            x, y = (a[0]+b[0])/2, (a[1]+b[1])/2
            dy = -68 if y >= top+124 else 68
            if any(abs(px-x) < 60 and abs(py-y-dy) < 32 for px, py in tags):
                continue
            tags.append((x, y+dy))
            color = red if len(row["aggressors"]) > 1 else orange
            out.append(f'<path d="M{x:.2f} {y:.2f} v{dy}" stroke="{color}" stroke-dasharray="4 3"/>')
            box(round(x-26, 2), round(y+dy-13, 2), 52, 26, color)
            label(round(x, 2), round(y+dy+5, 2), key, 14, "white", True, "middle")
        top += 322
        for x, title in [(40, "ID"), (123, "Neighbors"), (480, "Victim start → end (mm)"), (948, "Length")]:
            label(x, top, title, 14, muted, True)
        top += 30
        if not sections[layer]:
            label(40, top, "No selected parallel sections on this layer.", 14, muted)
            top += 32
        for key, row in sections[layer]:
            color = red if len(row["aggressors"]) > 1 else orange
            label(40, top, key, 15, color, True)
            label(123, top, short(", ".join(row["aggressors"]), 32))
            coords = " → ".join(f"({x:.7g}, {y:.7g})" for x, y in row["victim_mm"])
            label(480, top, coords, 14)
            label(948, top, f'{row["length_mm"]:.6g} mm', 15, color, True)
            top += 32
        if by_layer[layer]:
            top += 8
            for x, title in [(40, "ID"), (123, "Land / net"), (410, "Land center (mm)"),
                             (700, "Covered"), (875, "Exclusive")]:
                label(x, top, title, 14, muted, True)
            top += 28
            for site, hit in by_layer[layer]:
                label(40, top, hit["id"], 14, fill(site), True)
                label(123, top, short(site_name(site)+" / "+site["net"], 26))
                x, y = site["center_mm"]
                label(410, top, f"({x:.7g}, {y:.7g})", 14)
                label(700, top, f'{hit["length_mm"]:.6g} mm')
                label(875, top, f'{hit["exclusive_mm"]:.6g} mm', 15, fill(site), True)
                top += 28
        top += 12
    geometry = "Straight segments + neighbor via disks" if any(via_layers.values()) else "Straight segments only"
    if any(pad_layers.values()):
        geometry = "Straight segments + pads" + (" + via disks" if any(via_layers.values()) else "")
    label(32, top+10, f'{geometry}   •   {len(report["skipped_arcs"])} skipped arcs'
          f'   •   {len(report["missing_straight_nets"])} missing straight nets   •   Highlight widths are schematic.', 14, muted)
    height = top+38
    header = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" viewBox="0 0 1120 {height}" '
              'font-family="Arial, sans-serif" role="img">', '<title>KiCad parallel exposure by layer</title>',
              '<rect width="100%" height="100%" fill="white"/>']
    path.write_text("\n".join(header+out+["</svg>", ""]), encoding="utf-8")


def export(args, board, report):
    tasks = []
    with ExitStack() as stack:
        for path, suffix in ((args.csv, ".csv"), (args.svg, ".svg")):
            if not path:
                continue
            if path.suffix.lower() != suffix or path.is_dir():
                raise ValueError(f"Expected {suffix} output file")
            if path.exists() and any(path.samefile(p) for p in [args.board]+[d for _, d in tasks if d.exists()]):
                raise ValueError("Use distinct input and output files")
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=path.parent)))/path.name
            if suffix == ".csv":
                table(tmp, report)
            else:
                plot(tmp, board, report)
            tasks.append((tmp, path))
        for tmp, path in tasks:
            tmp.replace(path)
