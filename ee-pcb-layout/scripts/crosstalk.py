# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "shapely>=2"]
# ///
"""Screen continuous same-layer parallel runs on selected KiCad signal nets."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

import sexpdata

from kicad_routes import children, field, point
from return_path import attr, net_name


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


def analyze(board, victim, aggressors, clearance, budget):
    selected = {victim, *aggressors}
    if victim in aggressors or not all(selected):
        raise ValueError("Specify distinct victim and aggressor net names")
    if not (0 < clearance < math.inf and 0 <= budget < math.inf):
        raise ValueError("Expected a positive gap and a nonnegative length limit")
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

    runs = []
    for (layer, (u, v)), tracks in groups.items():
        unit = math.hypot(u, v)*1e6
        overlaps = defaultdict(list)
        for net, spans in tracks.items():
            if net == victim:
                continue
            for (left, a, b, width), (right, c, d, other) in pairs(tracks.get(victim, []), spans):
                gap = abs(right-left)/unit-(width+other)/2
                if gap < clearance-1e-9:
                    overlaps[net, left, right].append((max(a, c), min(b, d), gap))
        for (net, left, right), intervals in overlaps.items():
            for a, b, gap in merge(intervals):
                length = (b-a)/unit
                runs.append(dict(layer=layer, aggressor=net, length_mm=length, min_gap_mm=gap,
                                 victim_mm=[locate(u, v, left, t) for t in (a, b)],
                                 aggressor_mm=[locate(u, v, right, t) for t in (a, b)],
                                 over=length > budget+1e-9))
    runs.sort(key=lambda x: (-x["length_mm"], x["min_gap_mm"], x["aggressor"], x["layer"], x["victim_mm"]))
    missing = sorted(selected-seen)
    incomplete = bool(missing or arcs)
    violations = sum(r["over"] for r in runs)
    return dict(victim=victim, aggressors=sorted(set(aggressors)), gap_below_mm=clearance,
                max_parallel_mm=budget, missing_straight_nets=missing, skipped_arcs=arcs,
                longest_mm=runs[0]["length_mm"] if runs else 0,
                min_gap_mm=min((r["min_gap_mm"] for r in runs), default=None),
                runs=runs, violations=violations, incomplete=incomplete,
                sampled_status="over" if violations else "unconfirmed" if incomplete else "within")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("--victim", required=True)
    p.add_argument("--aggressor", action="append", required=True)
    p.add_argument("--gap-below-mm", type=float, required=True)
    p.add_argument("--max-parallel-mm", type=float, required=True)
    args = p.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        if str(board[0]) != "kicad_pcb":
            raise ValueError("Expected kicad_pcb")
        result = analyze(board, args.victim, args.aggressor, args.gap_below_mm, args.max_parallel_mm)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AssertionError, ArithmeticError,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc) or "Malformed board")
    raise SystemExit({"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0))
