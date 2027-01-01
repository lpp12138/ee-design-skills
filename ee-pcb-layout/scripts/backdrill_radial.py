"""Conservative radial screen of the entire stub span, excluding the target via itself."""
import math

import shapely as sh

from kicad_routes import children, field, point
from return_path import attr, centerline, junction_sites, net_name, plane, site_distance

ARC_ERROR = .001


def copper(board, names, layer):
    obstacles, unknown = [], []

    def add(kind, net, identity, shape, radius=0):
        if not math.isfinite(radius) or radius < 0 or shape.is_empty or not shape.is_valid:
            raise ValueError(f"Invalid {kind} geometry on {layer}")
        obstacles.append((dict(kind=kind, net=net, id=str(identity), layer=layer), shape, radius))

    for kind in ("segment", "arc"):
        for item in children(board, kind):
            if attr(item, "layer") == layer:
                add(kind, net_name(item, names), attr(item, "uuid", attr(item, "tstamp")),
                    centerline(item, ARC_ERROR), field(item, "width")[0]/2 + (ARC_ERROR if kind == "arc" else 0))

    selected = set(names.values()) | {None}
    for fp in children(board, "footprint"):
        selected.update(net_name(pad, names) for pad in children(fp, "pad"))
        if any(children(fp, "zone")):
            unknown.append("footprint_zone")
    selected.update(net_name(v, names) for v in children(board, "via"))
    for net, sites in junction_sites(board, names, layer, selected).items():
        for site in sites:
            if site["kind"] == "pad" and site["model"] != "outline":
                unknown.append(f"unsupported_pad:{site['reference']}.{site['number']}")
                continue
            obstacles.append((dict(kind=site["kind"], net=net, id=str(site["id"]), layer=layer), site, None))

    for via in children(board, "via"):
        if any(children(via, "padstack")):
            unknown.append("via_padstack")
    zones = [z for z in children(board, "zone") if not any(children(z, "keepout"))]
    for net in sorted({net_name(z, names) for z in zones}, key=str):
        fill, missing = plane(["zones", *zones], names, net, layer)
        if missing:
            unknown.append(f"missing_fill:{net}")
        if not fill.is_empty:
            add("zone", net, "merged_fill", fill)
    for parent in [board, *children(board, "footprint")]:
        for item in parent:
            if (isinstance(item, list) and item and str(item[0]).startswith(("gr_", "fp_", "image"))
                    and attr(item, "layer") in (layer, "*.Cu")):
                unknown.append(f"unsupported_graphic:{item[0]}")
    return obstacles, sorted(set(unknown))


def screen(board, result, spec, nm):
    fields = ("barrel_outer_max_mm", "tool_diameter_mm", "diameter_tolerance_mm",
              "barrel_offset_mm", "copper_offset_mm", "clearance_mm")
    if set(spec) != set(fields):
        raise ValueError(f"Expected radial fields {fields}")
    barrel, tool, tol, offset, registration, clearance = (nm(spec[k]) for k in fields)
    if min(tol, offset, registration, clearance) < 0 or tool <= tol or barrel <= 0:
        raise ValueError("Check positive diameters and nonnegative radial allowances")
    removal = (tool-tol-barrel-2*offset)/2e6
    keepout = (tool+tol+2*(registration+clearance))/2e6
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    cache = {}
    failures, incomplete = 0, False
    for group in result["groups"]:
        order = stack if group["side"] == "top" else stack[::-1]
        for row in group["targets"]:
            xy = row["at_mm"]
            vias = [v for v in children(board, "via") if point(field(v, "at")) == point(xy)]
            if len(vias) != 1 or not 0 < nm(field(vias[0], "drill")[0]) <= barrel:
                raise ValueError(f"Check coincident vias and maximum barrel diameter at {xy}")
            layers = order[:order.index(row["must_not_cut"])]
            origin = sh.Point(xy)
            hits, unknown, nearest = [], {}, None
            for layer in layers:
                if layer not in cache:
                    cache[layer] = copper(board, names, layer)
                obstacles, issues = cache[layer]
                if issues:
                    unknown[layer] = issues
                for item, shape, radius in obstacles:
                    if item["kind"] == "via" and point(shape["center_mm"]) == point(xy):
                        continue
                    distance = site_distance(shape, xy) if radius is None else origin.distance(shape) - radius
                    margin = distance - keepout
                    if not math.isfinite(margin):
                        raise ValueError("Invalid copper distance")
                    if abs(margin) < 1e-12:
                        margin = 0.
                    finding = dict(item, margin_mm=margin)
                    if nearest is None or margin < nearest["margin_mm"]:
                        nearest = finding
                    if margin < 0:
                        hits.append(finding)
            failed = removal < 0 or bool(hits)
            failures += int(failed)
            incomplete |= bool(unknown)
            row["radial"] = dict(layers=layers, nearest=nearest, conflicts=hits, unresolved=unknown,
                                 status="over" if failed else "unconfirmed" if unknown else "within")
    result.update(scope="selected_depth_and_radial_screen", removal_margin_mm=removal,
                  keepout_radius_mm=keepout, radial_failures=failures, incomplete=incomplete)
    if failures:
        result["sampled_status"] = "over"
    elif incomplete and not result["infeasible_groups"]:
        result["sampled_status"] = "unconfirmed"
