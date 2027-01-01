# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata"]
# ///
"""Convert KiCad track centerlines into delay.py rows, without editing the board."""
import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import sexpdata


def children(obj, key):
    return (v for v in obj if isinstance(v, list) and v and str(v[0]) == key)


def field(obj, key):
    item = next(children(obj, key), None)
    if not item or len(item) < 2:
        raise ValueError(f"Missing {key} in {obj[0]}")
    return item[1:]


def point(coords):
    return tuple(round(float(x)*1_000_000) for x in coords[:2])


def footprint_text(fp, label):
    for key in ("property","fp_text"):
        for item in children(fp,key):
            if str(item[1]).lower()==label:
                return str(item[2])
    return None


def pad_center(fp,pad):
    pos = field(fp,"at")
    angle = math.radians(float(pos[2]) if len(pos)>2 else 0)
    x,y = map(float,field(pad,"at")[:2])
    c,s = math.cos(angle),math.sin(angle)
    return point((float(pos[0])+c*x+s*y, float(pos[1])-s*x+c*y))


def length_mm(item, a, b):
    if a == b:
        raise ValueError("Coincident track endpoints")
    chord = math.dist(a, b)
    if str(item[0]) == "segment":
        return chord / 1e6
    mid = point(field(item, "mid"))
    u, v = [(p[0]-mid[0], p[1]-mid[1]) for p in (a, b)]
    cross = abs(u[0]*v[1] - u[1]*v[0])
    if not cross:
        raise ValueError("Degenerate arc")
    dot = u[0]*v[0] + u[1]*v[1]
    # Half of the swept angle is supplementary to the inscribed angle at mid.
    half = math.atan2(cross, -dot)
    return chord * half / math.sin(half) / 1e6


def graph(items, stack):
    adj = defaultdict(list)
    vias = []
    layers_at = defaultdict(set)

    def edge(a, b, length):
        adj[a].append((b, length))
        adj[b].append((a, length))

    for item in items:
        if str(item[0]) == "via":
            vias.append(item)
            continue
        layer = field(item, "layer")[0]
        a, b = (point(field(item, name)) for name in ("start", "end"))
        layers_at[a].add(layer)
        layers_at[b].add(layer)
        edge((layer, *a), (layer, *b), (length_mm(item, a, b), item))
    for via in vias:
        xy = point(field(via, "at"))
        lo, hi = sorted(stack.index(v) for v in field(via, "layers"))
        used = sorted(layers_at[xy].intersection(stack[lo:hi+1]), key=stack.index)
        if len(used) != 2:
            raise ValueError(f"Via at {xy} nm touches {len(used)} routed layers, expected two")
        edge((used[0], *xy), (used[1], *xy), None)
    return adj


def route_edges(adj, spec):
    if not adj:
        raise ValueError("No routed tracks")
    ends = [k for k, v in adj.items() if len(v) == 1]
    if "from" in spec and "to" in spec:
        a, b = (spec[k] for k in ("from", "to"))
        start, end = (a[0], *point(a[1:])), (b[0], *point(b[1:]))
    elif "from" in spec or "to" in spec or len(ends) != 2:
        raise ValueError("Specify from and to for a branched tree, or inspect gaps and loops")
    else:
        start, end = ends
    if start not in adj or end not in adj or start == end:
        raise ValueError("Select two different existing track endpoints")
    parent = {start: None}
    queue = [start]
    for node in queue:
        for other, length in adj[node]:
            if other not in parent:
                parent[other] = (node, length)
                queue.append(other)
    if len(parent) != len(adj):
        raise ValueError("Disconnected track endpoints")
    if sum(map(len, adj.values())) != 2*(len(adj)-1):
        raise ValueError("Closed or duplicate tracks have ambiguous delay")
    path = []
    while end != start:
        previous, length = parent[end]
        path.append((previous, end, length))
        end = previous
    return reversed(path)


def route(adj, spec):
    return ((a[0], b[0], edge) for a, b, edge in route_edges(adj, spec))


def delay(value, positive=False):
    x = float(value)
    if not math.isfinite(x) or x < 0 or (positive and not x):
        raise ValueError(f"Invalid delay {value}")
    return x


def routed_nets(board):
    if str(board[0]) != "kicad_pcb":
        raise ValueError("Expected kicad_pcb")
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    nets = defaultdict(list)
    for item in board:
        if isinstance(item, list) and item and str(item[0]) in ("segment", "arc", "via"):
            key = field(item, "net")[0]
            nets[names.get(key, key)].append(item)
    return nets, stack


def extract(board, config, model=None):
    nets, stack = routed_nets(board)
    rows = []
    if not config["paths"]:
        raise ValueError("No selected paths")
    for label, spec in config["paths"].items():
        try:
            net = spec.get("net", label)
            adj = graph(nets[net], stack)
            package = delay(spec["package_ps"])
            for layer, other, segment in route(adj, spec):
                via = 0
                length = 0
                if segment is None:
                    span = sorted([layer, other], key=stack.index)
                    via = delay(config["via_ps"]["/".join(span)])
                else:
                    length, item = segment
                if model is not None:
                    nominal = model["layers"][layer]["current"]["nominal"]
                    if segment is not None:
                        width = float(field(item, "width")[0])*1000
                        expected = nominal["geometry"]["width_um"]
                        if not math.isclose(width, expected, abs_tol=0.0005):
                            raise ValueError(f"{layer} at {field(item, 'start')}: "
                                             f"{width} um track differs from {expected} um model")
                    rate = delay(nominal["group_ps_per_mm"], positive=True)
                else:
                    rate = delay(config["ps_per_mm"][layer], positive=True)
                rows.append([label, layer, length or 0, rate, via, package])
        except (KeyError, ValueError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--stack-report", type=Path, help="Use nominal group delay from impedance.py JSON")
    args = p.parse_args()
    try:
        try:
            board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        except AssertionError as exc:
            raise ValueError("Expected exactly one board expression") from exc
        model = None
        if args.stack_report:
            model = json.loads(args.stack_report.read_text(encoding="utf-8-sig"))
            print(f"Using nominal group delays at {model['frequency_hz']} Hz, "
                  f"cross-section status: {model['status']}", file=sys.stderr)
        rows = extract(board, json.loads(args.config.read_text(encoding="utf-8-sig")), model)
    except (ValueError, OSError, TypeError, IndexError, AttributeError,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("net layer length_mm ps_per_mm via_ps package_ps".split())
    writer.writerows(rows)


if __name__ == "__main__":
    main()
