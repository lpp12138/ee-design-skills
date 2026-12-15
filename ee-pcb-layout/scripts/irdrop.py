# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata", "numpy", "scipy"]
# ///
"""Solve static IR drop on a routed KiCad net with constant-current loads."""
import argparse
import csv
import json
import math
from pathlib import Path
import tempfile

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
import sexpdata

from thermal_fit import calibrate
from kicad_routes import children, field, graph, point


class Incomplete(ValueError):
    """Board connectivity or copper cannot be represented by the trace graph."""


def positive(v):
    if type(v) not in (int, float) or not math.isfinite(v) or v <= 0:
        raise ValueError(f"Expected finite positive number, got {v}")
    return v


def endpoint(v):
    layer, x, y = v
    return (layer, *point([x, y]))


def coords(node):
    return [node[0], node[1]/1e6, node[2]/1e6]


def extract(board, config, factor):
    if str(board[0]) != "kicad_pcb":
        raise ValueError("Expected kicad_pcb")
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    stack = [v[1] for v in field(board, "layers") if str(v[1]).endswith(".Cu")]
    items = []
    for item in board:
        if not isinstance(item, list) or not item or str(item[0]) not in ("segment", "arc", "via", "zone"):
            continue
        raw = next(children(item, "net"), [None, None])[1]
        name = next(children(item, "net_name"), [None, names.get(raw, raw)])[1]
        if name != config["net"]:
            continue
        if str(item[0]) == "zone":
            raise Incomplete("Selected net has a copper zone. Use a plane-aware solver")
        items.append(item)
    try:
        adj = graph(items, stack)
    except ValueError as e:
        raise Incomplete(str(e)) from e
    source = endpoint(config["source"])
    if source not in adj:
        raise Incomplete("Supply point is not a routed endpoint")
    index = {source: 0}
    queue = [source]
    for u in queue:
        for v, _ in adj[u]:
            if v not in index:
                index[v] = len(index)
                queue.append(v)
    if len(index) != len(adj):
        raise Incomplete("Disconnected copper endpoints in selected net")
    edges = []
    seen = set()
    for u in queue:
        for v, geom in adj[u]:
            if index[u] >= index[v]:
                continue
            row = dict(start=coords(u), end=coords(v))
            if geom is None:
                span = "/".join(sorted((u[0], v[0]), key=stack.index))
                r20 = positive(config["via_mohm_20c"][span])
                row.update(kind="via", span=span)
                mid = None
            else:
                length, item = geom
                width = positive(field(item, "width")[0])
                thickness = positive(config["copper_um"][u[0]])
                # 1.7241e-8 ohm m at 20 C. Length and width are both mm.
                r20 = 17.241*length/(width*thickness)
                row.update(kind=str(item[0]), length_mm=length, width_mm=width, copper_um=thickness)
                mid = point(field(item, "mid")) if row["kind"] == "arc" else None
            key = (u, v, mid)
            if key in seen:
                raise Incomplete("Duplicate trace or via would double-count copper")
            seen.add(key)
            row.update(resistance_mohm=r20*factor)
            edges.append((index[u], index[v], row))
    return index, edges


def electrical(edges, currents):
    # Conductance in 1/milliohm and voltage drop in mV. Ground the source drop.
    rows, cols, values = [], [], []
    for i, j, row in edges:
        g = 1/row["resistance_mohm"]
        rows.extend([i, j, i, j])
        cols.extend([i, j, j, i])
        values.extend([g, g, -g, -g])
    matrix = coo_matrix((values, (rows, cols)), shape=(len(currents),)*2).tocsr()
    drops = np.r_[0., spsolve(matrix[1:, 1:], currents[1:])]
    if not np.isfinite(drops).all():
        raise Incomplete("Cannot solve the selected copper network")
    for i, j, row in edges:
        delta = float(drops[j]-drops[i])
        amps = delta/row["resistance_mohm"]
        row.update(current_a=amps, drop_mv=delta, loss_mw=amps*delta)
    return drops


def theta(value):
    return 0.0 if type(value) in (int, float) and value == 0 else positive(value)


def equilibrium(edges, currents, model, ambient, factor):
    board = theta(model["board_k_w"])
    local = [theta(model["local_k_w"][r["kind"]]) for _, _, r in edges]
    base = [r["resistance_mohm"]/factor for _, _, r in edges]
    temperatures = [ambient]*len(edges)
    for iteration in range(1, 81):
        drops = electrical(edges, currents)
        if iteration == 1:
            cold = drops
            for _, _, r in edges:
                r["cold_current_a"] = r["current_a"]
        board_c = ambient + board*sum(r["loss_mw"] for _, _, r in edges)/1000
        target = [board_c + t*r["loss_mw"]/1000 for t, (_, _, r) in zip(local, edges)]
        if not all(map(math.isfinite, target)):
            raise Incomplete("Nonfinite electrothermal estimate")
        residual = max(abs(t-u) for t, u in zip(target, temperatures))
        if residual <= 1e-6:
            for t, (_, _, r) in zip(temperatures, edges):
                r["copper_c"] = t
            return drops, cold, dict(ambient_c=ambient, board_c=board_c, peak_c=max(temperatures),
                                     iterations=iteration, residual_c=residual)
        for t, r20, (_, _, r) in zip(target, base, edges):
            r["resistance_mohm"] = r20*(1 + .0039*(t-20))
        temperatures = target
    raise Incomplete("Electrothermal iteration did not converge in 80 solves")


def solve(board, cfg, calibration=None):
    coupled = "thermal" in cfg
    if calibration and not coupled:
        raise ValueError("Calibration requires thermal.ambient_c")
    if coupled and "copper_c" in cfg:
        raise ValueError("Choose thermal or copper_c")
    temp = cfg["thermal"]["ambient_c"] if coupled else cfg["copper_c"]
    factor = positive(1 + .0039*(temp-20))
    supply = positive(cfg["source_v"])
    index, edges = extract(board, cfg, factor)
    loads = {}
    currents = np.zeros(len(index))
    for name, spec in cfg["loads"].items():
        pt = endpoint(spec["at"])
        if pt not in index:
            raise Incomplete(f"{name} is not a routed endpoint")
        i = index[pt]
        amps = positive(spec["current_a"])
        currents[i] += amps
        loads[name] = dict(at=coords(pt), current_a=amps, node=i, max_drop_mv=positive(spec["max_drop_mv"]))
    if not loads:
        raise ValueError("Specify at least one load")
    if coupled:
        model = cfg["thermal"]
        if calibration:
            fit = calibrate(calibration, sorted({r["kind"] for _, _, r in edges}))
            if fit["incomplete"]:
                raise Incomplete("; ".join(fit["issues"]))
            model = fit
        drops, cold, thermal = equilibrium(edges, currents, model, temp, factor)
        if calibration:
            thermal["calibration"] = fit
            for _, _, r in edges:
                lo, hi = fit["fits"][r["kind"]]["power_range_mw"]
                r["local_extrapolated"] = not lo <= r["loss_mw"] <= hi
            lo, hi = fit["fits"]["board"]["power_range_mw"]
            thermal["board_extrapolated"] = not lo <= sum(r["loss_mw"] for _, _, r in edges) <= hi
        for load in loads.values():
            load["cold_drop_mv"] = float(cold[load["node"]])
    else:
        drops = electrical(edges, currents)
    for load in loads.values():
        drop = float(drops[load["node"]])
        load.update(drop_mv=drop, voltage_v=supply-drop/1000, margin_mv=load["max_drop_mv"]-drop)
    worst = min(loads, key=lambda name: loads[name]["margin_mv"])
    ranked = sorted((row for i, j, row in edges), key=lambda r: -r["loss_mw"])
    result = dict(net=cfg["net"], source=cfg["source"], source_v=supply, copper_c=temp,
                  total_current_a=float(currents.sum()), total_loss_mw=sum(r["loss_mw"] for r in ranked),
                  worst_load=worst, margin_mv=loads[worst]["margin_mv"], loads=loads, edges=ranked,
                  sampled_status="over" if loads[worst]["margin_mv"] < 0 else "within", incomplete=False)
    if coupled:
        del result["copper_c"]
        result["thermal"] = thermal
    deck = ["KiCad routed copper DC model", f"Vsrc n0 0 {supply}"]
    for k, (i, j, row) in enumerate(edges):
        deck.append(f"R{k} n{i} n{j} {row['resistance_mohm']*1e-3}")
    for k, row in enumerate(loads.values()):
        deck.append(f"I{k} n{row['node']} 0 {row['current_a']}")
    deck += [".control", "set numdgt=14", "op"]
    deck.extend(f"print v(n{i})" for i in range(len(index)))
    deck += ["quit", ".endc", ".end"]
    return result, "\n".join(deck)+"\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--calibration", type=Path, help="Override thermal resistances with a steady-state CSV fit")
    p.add_argument("--spice", type=Path, help="Export a DC operating point netlist")
    a = p.parse_args()
    try:
        board = sexpdata.loads(a.board.read_text(encoding="utf-8-sig"))
        cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
        result, deck = solve(board, cfg, a.calibration)
        if a.spice:
            if a.spice.suffix.lower() != ".cir" or a.spice.resolve() in (a.board.resolve(), a.config.resolve()):
                raise ValueError("Choose a separate .cir output")
            a.spice.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=a.spice.parent) as tmp:
                path = Path(tmp, "netlist")
                path.write_text(deck)
                path.replace(a.spice)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return int(result["sampled_status"] == "over")
    except Incomplete as exc:
        print(json.dumps(dict(sampled_status="unconfirmed", incomplete=True, reason=str(exc),
                              thermal=None, loads=None, edges=None, margin_mv=None, total_loss_mw=None)))
        return 3
    except (csv.Error, ValueError, OSError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError,
            sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
