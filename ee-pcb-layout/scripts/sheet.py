# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "scipy", "sexpdata", "shapely>=2"]
# ///
"""Screen DC voltage drop on one saved KiCad copper fill with a square finite-volume grid."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve
import sexpdata
import shapely as sh

from irdrop import positive, Incomplete
from kicad_routes import children
from return_path import isolated_zones, plane, parts


def contacts(cfg, shape):
    boxes = [cfg["source"]] + [load["box"] for load in cfg["loads"].values()]
    if len(boxes) < 2:
        raise ValueError("Specify at least one load")
    areas = []
    for box in boxes:
        x1, y1, x2, y2 = box
        if not (np.isfinite(box).all() and x1 < x2 and y1 < y2):
            raise ValueError("Expected [xmin,ymin,xmax,ymax] contact in mm")
        region = sh.box(*box)
        if not shape.covers(region):
            raise Incomplete(f"Contact {box} outside copper or across a void")
        if any(region.intersects(a) for a in areas):
            raise ValueError("Contacts must not overlap or touch")
        areas.append(region)
    for piece in parts(shape, "Polygon"):
        if all(piece.covers(a) for a in areas):
            return piece, boxes
    raise Incomplete("Contacts are on disconnected copper islands")


def discretize(shape, regions, step, sheet):
    # Anchor both grids to the KiCad origin. Approximate boundary cells by their centers.
    x0, y0, x1, y1 = shape.bounds
    x0, y0 = np.floor(np.array([x0, y0])/step)*step
    x = x0 + (np.arange(int(np.ceil((x1-x0)/step)))+.5)*step
    y = y0 + (np.arange(int(np.ceil((y1-y0)/step)))+.5)*step
    sh.prepare(shape)
    mask = sh.contains_xy(shape, x[None, :], y[:, None])
    ids = np.full(mask.shape, -1, dtype=int)
    sizes = []
    for i, region in enumerate(regions):
        if isinstance(region, sh.Geometry):
            inside = sh.contains_xy(region, x[None, :], y[:, None])
        else:
            xmin, ymin, xmax, ymax = region
            inside = ((x >= xmin) & (x < xmax))[None, :] & ((y >= ymin) & (y < ymax))[:, None]
        inside &= mask
        if not inside.any():
            raise Incomplete(f"Grid misses contact {i}. Reduce step_mm")
        sizes.append(float(inside.sum()*step**2))
        ids[inside] = i
    free = mask & (ids < 0)
    n = len(regions) + int(free.sum())
    ids[free] = np.arange(len(regions), n)
    # Collapse each ideal contact to a single node. No diagonal corner connections.
    pairs = []
    for dy, dx in ((0, 1), (1, 0)):
        a = ids[:len(y)-dy, :len(x)-dx]
        b = ids[dy:, dx:]
        j, i = np.nonzero((a >= 0) & (b >= 0) & (a != b))
        # Reject links bridging a slit even when narrower than one cell.
        lines = sh.linestrings(np.stack([np.column_stack([x[i], y[j]]),
                                         np.column_stack([x[i+dx], y[j+dy]])], axis=1))
        valid = sh.covers(shape, lines)
        pairs.append((a[j, i][valid], b[j, i][valid]))
    u, v = (np.concatenate(group) for group in zip(*pairs))
    halves = (u >= len(regions)).astype(int) + (v >= len(regions)).astype(int)
    if np.any(halves == 0):
        raise Incomplete("Grid cannot resolve the separation between contacts")
    g = 2/(sheet*halves)
    mat = coo_matrix((np.r_[g, g, -g, -g], (np.r_[u, v, u, v], np.r_[u, v, v, u])),
                     shape=(n, n)).tocsr()
    if connected_components(mat, directed=False, return_labels=False) != 1:
        raise Incomplete("Grid disconnected. Check slots and reduce step_mm")
    return mat, sizes, ids, x0, y0, u, v, g


def mesh(shape, boxes, cfg, step, sheet):
    mat, sizes, ids, x0, y0, u, v, g = discretize(shape, boxes, step, sheet)
    n = mat.shape[0]
    mask = ids >= 0
    rhs = np.zeros(n)
    for i, load in enumerate(cfg["loads"].values(), 1):
        rhs[i] = positive(load["current_a"])
    drop = np.r_[0., spsolve(mat[1:, 1:], rhs[1:])]
    if not np.isfinite(drop).all():
        raise Incomplete("No finite solution")
    loads = {}
    for i, (label, load) in enumerate(cfg["loads"].items(), 1):
        limit = positive(load["max_drop_mv"])
        loads[label] = dict(current_a=rhs[i], drop_mv=drop[i], margin_mv=limit-drop[i],
                            max_drop_mv=limit, contact_mm2=sizes[i])
    values = np.full(mask.shape, np.nan)
    values[mask] = drop[ids[mask]]
    info = dict(step_mm=step, cells=int(mask.sum()), copper_mm2=float(mask.sum()*step**2),
                source_mm2=sizes[0], loads=loads, loss_mw=float(g @ ((drop[u]-drop[v])**2)),
                source_a=float(-(mat @ drop)[0]))
    return info, (values, x0, y0, step)


def solve(board, cfg, isolated):
    if str(board[0]) != "kicad_pcb":
        raise ValueError("Expected kicad_pcb")
    names = {v[1]: v[2] for v in children(board, "net") if len(v) >= 3}
    copper, absent = plane(board, names, cfg["net"], cfg["layer"], isolated)
    if absent or copper.is_empty:
        raise Incomplete("Missing or isolated zone fill")
    shape, boxes = contacts(cfg, copper)
    step, tolerance = positive(cfg["step_mm"]), positive(cfg["tolerance_mv"])
    sheet = 17.241*positive(1+.0039*(cfg["copper_c"]-20))/positive(cfg["copper_um"])
    coarse, _ = mesh(shape, boxes, cfg, step, sheet)
    fine, grid = mesh(shape, boxes, cfg, step/2, sheet)
    for name, load in fine["loads"].items():
        prev = coarse["loads"][name]
        change = abs(load["drop_mv"]-prev["drop_mv"])
        over = load["margin_mv"] < 0
        stable = change <= tolerance and over == (prev["margin_mv"] < 0)
        load.update(change_mv=change, status=("over" if over else "within") if stable else "unconfirmed")
    statuses = {row["status"] for row in fine["loads"].values()}
    incomplete = "unconfirmed" in statuses
    report = dict(net=cfg["net"], layer=cfg["layer"], sheet_mohm=sheet,
                  domain_mm2=shape.area, ignored_mm2=copper.area-shape.area,
                  tolerance_mv=tolerance, coarse=coarse, **fine, incomplete=incomplete,
                  sampled_status="over" if "over" in statuses else "unconfirmed" if incomplete else "within")
    return report, grid


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("board", type=Path)
    p.add_argument("config", type=Path)
    p.add_argument("--drc", type=Path)
    p.add_argument("--svg", type=Path)
    a = p.parse_args()
    try:
        cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
        board = sexpdata.loads(a.board.read_text(encoding="utf-8-sig"))
        report, grid = solve(board, cfg, isolated_zones(a.drc, a.board.name))
        if a.svg:
            from sheet_plot import svg
            if a.svg.suffix.lower() != ".svg" or any(a.svg.resolve() == f.resolve()
                                                       for f in (a.board, a.config, a.drc) if f):
                raise ValueError("Choose a separate SVG output")
            content = svg(*grid, cfg["source"], {k: v["box"] for k, v in cfg["loads"].items()})
            a.svg.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=a.svg.parent) as folder:
                output = Path(folder, "map.svg")
                output.write_text(content, encoding="utf-8")
                output.replace(a.svg)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
        return {"over": 1, "unconfirmed": 3}.get(report["sampled_status"], 0)
    except Incomplete as exc:
        print(json.dumps(dict(sampled_status="unconfirmed", incomplete=True, reason=str(exc),
                              loads=None, loss_mw=None)))
        return 3
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, ArithmeticError,
            sh.errors.GEOSException, sexpdata.ExpectClosingBracket, sexpdata.ExpectNothing) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
