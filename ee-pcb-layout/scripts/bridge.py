# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "sexpdata", "shapely>=2"]
# ///
"""Couple KiCad copper sheets through plated via barrels and solve static load sharing."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import sexpdata
import shapely as sh
from scipy.sparse import block_diag, coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve

from irdrop import Incomplete, positive
from kicad_routes import children, field
from return_path import isolated_zones, net_name, plane
from sheet import discretize


def geometry(board, cfg, isolated):
    if str(board[0]) != "kicad_pcb":
        raise ValueError("Expected kicad_pcb")
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    layers = cfg["layers"]
    if len(layers) < 2 or not set(layers) <= set(stack):
        raise ValueError("Choose at least two existing copper layers")
    ordered = [name for name in stack if name in layers]
    depths = [layers[k]["z_mm"] for k in ordered]
    if not np.isfinite(depths).all() or any(a >= b for a, b in zip(depths, depths[1:])):
        raise ValueError("z_mm must increase in board stack order")
    scale = 17.241*positive(1+.0039*(cfg["copper_c"]-20))
    planes = {}
    for name in ordered:
        shape, absent = plane(board, names, cfg["net"], name, isolated)
        if absent or shape.is_empty:
            raise Incomplete(f"Missing or isolated fill on {name}")
        planes[name] = dict(shape=shape, sheet=scale/positive(layers[name]["copper_um"]), regions=[])
    if not cfg["loads"]:
        raise ValueError("Expected at least one load")

    def attach(name, region):
        layer = planes[name]
        if not layer["shape"].covers(region):
            raise Incomplete(f"Contact outside solid copper on {name}")
        if any(region.intersects(r) for r in layer["regions"]):
            raise Incomplete(f"Overlapping contacts on {name}")
        layer["regions"].append(region)
        return name, len(layer["regions"])-1

    def terminal(spec):
        x, y, x2, y2 = spec["box"]
        if not (x < x2 and y < y2):
            raise ValueError("Expected [xmin,ymin,xmax,ymax]")
        return attach(spec["layer"], sh.box(x, y, x2, y2))

    source = terminal(cfg["source"])
    loads = {name: terminal(v) for name, v in cfg["loads"].items()}
    barrels = []
    for via in children(board, "via"):
        if net_name(via, names) != cfg["net"]:
            continue
        if next(children(via, "padstack"), None) is not None:
            raise Incomplete("Custom via padstack")
        xy = field(via, "at")[:2]
        drill = positive(field(via, "drill")[0])
        size = positive(field(via, "size")[0])
        if size <= drill:
            raise ValueError("Expected a positive via annulus")
        start, end = sorted(stack.index(k) for k in field(via, "layers"))
        pad = sh.Point(xy).buffer(size/2, quad_segs=32)
        pins = []
        for layer in stack[start:end+1]:
            if layer not in planes:
                continue
            shape = planes[layer]["shape"]
            if shape.intersection(pad).area > 0:
                pins.append(attach(layer, pad))
        if len(pins) < 2:
            continue
        models = [row for row in cfg["holes"] if row["drill_mm"] == drill]
        if len(models) != 1:
            raise ValueError(f"Specify one finished hole model for drill {drill} mm")
        d = positive(models[0]["finished_mm"])
        p = positive(models[0]["plating_um"])/1000
        if d+2*p >= size:
            raise ValueError("Barrel exceeds via pad size")
        area = math.pi*p*(d+p)
        for a, b in zip(pins, pins[1:]):
            h = layers[b[0]]["z_mm"]-layers[a[0]]["z_mm"]
            barrels.append((a, b, dict(at_mm=xy, start=a[0], end=b[0],
                                       resistance_mohm=scale*.001*h/area)))
    if not barrels:
        raise Incomplete("No vias connecting selected planes")
    return planes, source, loads, barrels


def network(model, cfg, step):
    planes, source, loads, barrels = model
    matrices, offsets = {}, {}
    offset = 0
    for name, layer in planes.items():
        mat = discretize(layer["shape"], layer["regions"], step, layer["sheet"])[0]
        matrices[name] = mat
        offsets[name] = offset
        offset += mat.shape[0]

    def node(pin):
        return offsets[pin[0]] + pin[1]

    u = np.array([node(a) for a, b, row in barrels])
    v = np.array([node(b) for a, b, row in barrels])
    g = np.array([1/row["resistance_mohm"] for a, b, row in barrels])
    links = coo_matrix((np.r_[g, g, -g, -g], (np.r_[u, v, u, v], np.r_[u, v, v, u])),
                       shape=(offset, offset))
    matrix = block_diag(list(matrices.values()), format="csr") + links
    if connected_components(matrix, directed=False, return_labels=False) != 1:
        raise Incomplete("Selected planes are not all connected by the modeled vias")
    rhs = np.zeros(offset)
    for name, pin in loads.items():
        rhs[node(pin)] = positive(cfg["loads"][name]["current_a"])
    free = np.arange(offset) != node(source)
    drops = np.zeros(offset)
    drops[free] = spsolve(matrix[free][:, free], rhs[free])
    if not np.isfinite(drops).all():
        raise Incomplete("Nonfinite voltage solution")
    losses = {}
    for name, mat in matrices.items():
        d = drops[offsets[name]:offsets[name]+mat.shape[0]]
        losses[name] = float(d @ (mat @ d))
    vias = []
    for (_, _, row), delta, conductance in zip(barrels, drops[v]-drops[u], g):
        vias.append(dict(row, current_a=delta*conductance, drop_mv=delta, loss_mw=delta**2*conductance))
    via_loss = sum(via["loss_mw"] for via in vias)
    result = {}
    for name, pin in loads.items():
        d = drops[node(pin)]
        result[name] = dict(drop_mv=d, margin_mv=positive(cfg["loads"][name]["max_drop_mv"])-d,
                            current_a=rhs[node(pin)])
    return dict(step_mm=step, loads=result, vias=vias, source_a=float(-(matrix @ drops)[node(source)]),
                layer_loss_mw=losses, via_loss_mw=via_loss, loss_mw=sum(losses.values())+via_loss)


def analyze(board, cfg, isolated):
    model = geometry(board, cfg, isolated)
    step = positive(cfg["step_mm"])
    coarse, fine = [network(model, cfg, h) for h in (step, step/2)]
    for row, previous in zip(fine["vias"], coarse["vias"]):
        row["change_a"] = abs(row["current_a"]-previous["current_a"])
    delta = max(row["change_a"] for row in fine["vias"])
    stable = delta <= positive(cfg["tolerance_a"])
    for name, load in fine["loads"].items():
        prev = coarse["loads"][name]
        change = abs(load["drop_mv"]-prev["drop_mv"])
        over = load["margin_mv"] < 0
        ok = stable and change <= positive(cfg["tolerance_mv"]) and over == (prev["margin_mv"] < 0)
        load.update(change_mv=change, status=("over" if over else "within") if ok else "unconfirmed")
    statuses = {r["status"] for r in fine["loads"].values()}
    incomplete = "unconfirmed" in statuses
    return dict(net=cfg["net"], coarse=coarse, **fine, max_change_a=delta, incomplete=incomplete,
                sampled_status="over" if "over" in statuses else "unconfirmed" if incomplete else "within")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--drc", type=Path)
    a = p.parse_args()
    try:
        cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
        board = sexpdata.loads(a.board.read_text(encoding="utf-8-sig"))
        result = analyze(board, cfg, isolated_zones(a.drc, a.board.name))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        return {"over": 1, "unconfirmed": 3}.get(result["sampled_status"], 0)
    except Incomplete as exc:
        print(json.dumps(dict(sampled_status="unconfirmed", incomplete=True, reason=str(exc),
                              loads=None, vias=None, loss_mw=None, via_loss_mw=None)))
        return 3
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, ArithmeticError,
            sh.errors.GEOSException, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
