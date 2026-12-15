# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen same-net return vias near KiCad signal transitions using saved zone fills."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import sexpdata
import shapely as sh

from kicad_routes import children, field, point
from return_path import attr, isolated_zones, net_name, plane


def spans(via, layers, stack):
    lo, hi = sorted(stack.index(k) for k in field(via, "layers"))
    return all(lo <= stack.index(k) <= hi for k in layers)


def overlap(via, copper):
    # Circular pad stack only. Check annular copper, excluding the drill.
    center = sh.Point(field(via, "at")[:2])
    outside = float(field(via, "size")[0])/2
    hole = float(field(via, "drill")[0])/2
    if not 0 < hole < outside:
        raise ValueError("Invalid via diameter or drill")
    ring = center.buffer(outside, quad_segs=64).difference(center.buffer(hole, quad_segs=64))
    return ring.intersection(copper).area


def route_endpoints(board, names, nets):
    endpoints = defaultdict(set)
    for kind in ("segment", "arc"):
        for item in children(board, kind):
            name = net_name(item, names)
            if name in nets:
                for key in ("start", "end"):
                    endpoints[name, point(field(item, key))].add(attr(item, "layer"))
    return endpoints


def analyze(board, args):
    stack = [row[1] for row in field(board, "layers") if str(row[1]).endswith(".Cu")]
    first, ref1, last, ref2 = args.transition
    if len(set(args.transition)) != 4 or not set(args.transition).issubset(stack):
        raise ValueError("Specify four distinct copper layers present in the board stack")
    if args.reference_net in args.net:
        raise ValueError("Select signal nets distinct from the common reference net")
    names = {row[1]: row[2] for row in children(board, "net") if len(row) >= 3}
    endpoints = route_endpoints(board, names, args.net)
    isolated = isolated_zones(args.drc, args.board.name)
    fills = {layer: plane(board, names, args.reference_net, layer, isolated) for layer in (ref1, ref2)}
    missing = [k for k, (copper, absent) in fills.items() if copper.is_empty or absent]
    signals = defaultdict(list)
    returns = []
    for via in children(board, "via"):
        name = net_name(via, names)
        xy = field(via, "at")[:2]
        if name in args.net:
            if spans(via, (first, last), stack) and {first, last} <= endpoints[name, point(xy)]:
                signals[name].append(xy)
        elif name == args.reference_net:
            returns.append((via, xy))

    checks = []
    skipped = [net for net in dict.fromkeys(args.net) if not signals[net]]
    for net, coords in signals.items():
        for xy in coords:
            nearby = []
            unknown = False
            for via, at in returns:
                distance = math.dist(xy, at)
                if distance > args.max_mm + 1e-9:
                    continue
                hit = dict(at_mm=at, distance_mm=distance, span=field(via, "layers"))
                if not spans(via, (ref1, ref2), stack):
                    hit["result"] = "wrong_span"
                elif missing or next(children(via, "padstack"), None) is not None:
                    hit["result"] = "missing_fill" if missing else "custom_padstack"
                    unknown = True
                else:
                    areas = {k: overlap(via, copper) for k, (copper, _) in fills.items()}
                    hit["overlap_mm2"] = areas
                    hit["result"] = "both_planes" if min(areas.values()) > 0 else "no_overlap"
                nearby.append(hit)
            nearby.sort(key=lambda row: row["distance_mm"])
            good = [r for r in nearby if r["result"] == "both_planes"]
            status = "within" if good else "unconfirmed" if unknown or missing else "over"
            nearest = min((math.dist(xy, at) for _, at in returns), default=None)
            checks.append(dict(net=net, at_mm=xy, status=status, nearest_same_net_mm=nearest,
                               best_qualified_mm=good[0]["distance_mm"] if good else None,
                               candidates=nearby))
    incomplete = bool(skipped or missing or any(row["status"] == "unconfirmed" for row in checks))
    failures = sum(row["status"] == "over" for row in checks)
    return dict(file=args.board.name, transition=args.transition, reference_net=args.reference_net,
                max_mm=args.max_mm, drc_isolated_uuids=sorted(isolated), missing_fills=missing, no_matching_transition=skipped,
                transitions=checks, violations=failures, incomplete=incomplete,
                sampled_status="over" if failures else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("--drc", type=Path, help="KiCad DRC JSON from the same board revision")
    p.add_argument("--net", action="append", required=True)
    p.add_argument("--transition", nargs=4, required=True, metavar=("SIGNAL1", "REF1", "SIGNAL2", "REF2"))
    p.add_argument("--reference-net", required=True)
    p.add_argument("--max-mm", type=float, required=True)
    a = p.parse_args()
    if not 0 < a.max_mm < math.inf:
        p.error("Expected a positive finite center distance")
    try:
        board = sexpdata.loads(a.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        result = analyze(board, a)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AssertionError, sh.errors.GEOSException,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Malformed board")
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0))
