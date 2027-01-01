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


def candidates(spec, nm, plan):
    shared = ("barrel_outer_max_mm", "barrel_offset_mm", "copper_offset_mm", "clearance_mm")
    dimensions = {"tool_diameter_mm", "diameter_tolerance_mm"}
    catalog = "tools" in spec
    if set(spec) != set(shared) | ({"tools"} if catalog else dimensions):
        raise ValueError("Provide either one diameter and tolerance or a tools list with shared allowances")
    barrel, offset, registration, clearance = (nm(spec[k]) for k in shared)
    if min(offset, registration, clearance) < 0 or barrel <= 0:
        raise ValueError("Expected positive barrel diameter and nonnegative allowances")
    entries = spec["tools"] if catalog else [dict(id="single", **{k: spec[k] for k in dimensions})]
    if not isinstance(entries, list) or not entries:
        raise ValueError("Expected nonempty tools list")
    required = dimensions | {"id"}
    allowed = required | {"barrel_offset_mm", "copper_offset_mm", "drill_tolerance_mm", "step_mm"}
    tools = {}
    for entry in entries:
        if not isinstance(entry, dict) or not required <= set(entry) <= allowed:
            raise ValueError("Each tool requires id, tool_diameter_mm and diameter_tolerance_mm")
        key = entry["id"]
        if not isinstance(key, str) or not key.strip() or key != key.strip() or key in tools:
            raise ValueError("Expected unique nonempty tool IDs without outer whitespace")
        tool, tol = nm(entry["tool_diameter_mm"]), nm(entry["diameter_tolerance_mm"])
        if not 0 <= tol < tool:
            raise ValueError("Check diameter and diameter tolerance")
        offset = nm(entry.get("barrel_offset_mm", spec["barrel_offset_mm"]))
        registration = nm(entry.get("copper_offset_mm", spec["copper_offset_mm"]))
        drill = nm(entry.get("drill_tolerance_mm", plan["drill_tolerance_mm"]))
        step = nm(entry.get("step_mm", plan["step_mm"]))
        if min(offset, registration, drill) < 0 or step <= 0:
            raise ValueError(f"Invalid offsets, drill tolerance or depth step for {key}")
        tools[key] = dict(id=key, barrel_offset_mm=offset/1e6, copper_offset_mm=registration/1e6,
                          drill_tolerance_mm=drill/1e6, step_mm=step/1e6,
                          tool_diameter_mm=tool/1e6, diameter_tolerance_mm=tol/1e6,
                          removal_margin_mm=(tool-tol-barrel-2*offset)/2e6,
                          keepout_radius_mm=(tool+tol+2*(registration+clearance))/2e6)
    return barrel, list(tools.values())


def geometry(board, result, barrel, max_keepout, nm):
    """Measure once per site. Retain nearest copper and potential conflicts only."""
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    cache = {}
    sites = []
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
                    if not math.isfinite(distance):
                        raise ValueError("Invalid copper distance")
                    finding = dict(item, distance_mm=distance)
                    if nearest is None or distance < nearest["distance_mm"]:
                        nearest = finding
                    if distance < max_keepout:
                        hits.append(finding)
            sites.append((row, layers, unknown, nearest, hits))
    return sites


def margin(distance, radius):
    delta = distance - radius
    return 0. if abs(delta) < 1e-12 else delta


def screen(board, result, spec, nm, plan, depths, recorded_tool=None):
    barrel, tools = candidates(spec, nm, plan)

    def process(tool):
        return dict(plan, drill_tolerance_mm=tool["drill_tolerance_mm"], step_mm=tool["step_mm"])

    sites = geometry(board, result, barrel, max(t["keepout_radius_mm"] for t in tools), nm)
    incomplete = any(site[2] for site in sites)
    closest = min((s for s in sites if s[3]), key=lambda s: s[3]["distance_mm"], default=None)
    if closest:
        row, _, _, nearest, _ = closest
        result["limiting_copper"] = dict(target_net=row["net"], target_at_mm=row["at_mm"], **nearest)
    for tool in tools:
        gap = margin(closest[3]["distance_mm"], tool["keepout_radius_mm"]) if closest else None
        removal = tool["removal_margin_mm"]
        reasons = []
        if removal < 0:
            reasons.append("barrel")
        if gap is not None and gap < 0:
            reasons.append("copper")
        tool.update(copper_margin_mm=gap, worst_margin_mm=min(removal, gap) if gap is not None else removal,
                    failures=reasons, status="over" if reasons else "unconfirmed" if incomplete else "within")
        windows = depths(result, process(tool))
        feasible = all(w["status"] == "feasible" for w in windows)
        tool.update(depth_windows=windows, depth_feasible=feasible,
                    joint_status=tool["status"] if feasible else "over")
    # Prefer any process without known violations. Keep radial ranking for diagnostics.
    eligible = [tool for tool in tools if tool["joint_status"] != "over"]
    # Break numerical ties by smaller nominal diameter, then stable tool ID.
    best = min(eligible or tools, key=lambda t: (-round(t["worst_margin_mm"], 12), t["tool_diameter_mm"], t["id"]))
    if recorded_tool is not None:
        if "tools" not in spec:
            raise ValueError("Run records require an identified tool catalog")
        result["planned_tool"] = best["id"] if best["joint_status"] == "within" else None
        best = next((t for t in tools if t["id"] == recorded_tool), None)
        if best is None:
            raise ValueError(f"Unknown recorded tool {recorded_tool}")
    depths(result, process(best), write=True)
    if "tools" in spec:
        result.update(joint_options=sum(t["joint_status"] == "within" for t in tools),
                      tools=tools, evaluated_tool=best["id"],
                      radial_options=sum(t["status"] == "within" for t in tools),
                      worst_radial_margin_mm=best["worst_margin_mm"], recommended_tool=(
            best["id"] if best["status"] == "within" and not result["infeasible_groups"] else None))
    keepout, removal = best["keepout_radius_mm"], best["removal_margin_mm"]
    failures = 0
    for row, layers, unknown, nearest, hits in sites:
        def measure(item):
            return dict(item, margin_mm=margin(item["distance_mm"], keepout))

        conflicts = [hit for hit in map(measure, hits) if hit["margin_mm"] < 0]
        failed = removal < 0 or bool(conflicts)
        failures += int(failed)
        row["radial"] = dict(layers=layers, nearest=measure(nearest) if nearest else None,
                             conflicts=conflicts, unresolved=unknown,
                             status="over" if failed else "unconfirmed" if unknown else "within")
    result.update(scope="selected_depth_and_radial_screen", removal_margin_mm=removal,
                  keepout_radius_mm=keepout, radial_failures=failures, incomplete=incomplete)
    if failures:
        result["sampled_status"] = "over"
    elif incomplete and not result["infeasible_groups"]:
        result["sampled_status"] = "unconfirmed"
