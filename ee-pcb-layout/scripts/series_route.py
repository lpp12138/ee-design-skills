# /// script
# requires-python = ">=3.10"
# dependencies = ["sexpdata"]
# ///
"""Read two point-to-point KiCad nets around a series resistor and simulate the routed delays."""
import argparse
import csv
import json
import math
from pathlib import Path

import sexpdata

from kicad_routes import children, field, graph, point, route
from termination import analyze as sweep, positive


class Incomplete(ValueError):
    pass


def footprint_text(fp, label):
    for key in ("property","fp_text"):
        for item in children(fp,key):
            if str(item[1]).lower()==label:
                return str(item[2])
    return None


def center(fp,pad):
    pos = field(fp,"at")
    angle = math.radians(float(pos[2]) if len(pos)>2 else 0)
    x,y = map(float,field(pad,"at")[:2])
    c,s = math.cos(angle),math.sin(angle)
    return point((float(pos[0])+c*x+s*y, float(pos[1])-s*x+c*y))


def paths(board, cfg):
    if str(board[0])!="kicad_pcb":
        raise ValueError("Expected a KiCad board")
    pins = [tuple(cfg[k]) for k in ("driver","entry","exit","receiver")]
    if (any(len(p)!=2 or not all(isinstance(v,str) and v for v in p) for p in pins)
            or len(set(pins))!=4 or pins[1][0]!=pins[2][0]):
        raise ValueError("Provide four distinct [reference, pad] pairs around one resistor")
    names = {n[1]:n[2] for n in children(board,"net") if len(n)>=3}
    stack = [l[1] for l in field(board,"layers") if str(l[1]).endswith(".Cu")]

    def net(item):
        tag = next(children(item,"net"),None)
        return names.get(tag[1],tag[1]) if tag else None

    pads = {}
    for fp in children(board,"footprint"):
        ref = footprint_text(fp,"reference")
        for pad in children(fp,"pad"):
            pads.setdefault((ref,str(pad[1])),[]).append((fp,pad))
    result = {}
    for name,ends in (("lead",pins[:2]),("post",pins[2:])):
        if any(len(pads.get(p,[]))!=1 for p in ends):
            raise Incomplete(f"{name}: missing or duplicate pad {ends}")
        network = net(pads[ends[0]][0][1])
        if not network or net(pads[ends[1]][0][1])!=network:
            raise Incomplete(f"{name}: endpoints do not share a named net")
        if sum(net(pad)==network for entries in pads.values() for _,pad in entries)!=2:
            raise Incomplete(f"{network}: additional load or test pad")
        if any(net(z)==network for z in children(board,"zone")):
            raise Incomplete(f"{network}: copper zone outside centerline model")
        tracks = [item for kind in ("segment","arc","via") for item in children(board,kind)
                  if net(item)==network]
        try:
            adj = graph(tracks,stack)
        except ValueError as exc:
            raise Incomplete(f"{network}: {exc}") from exc
        if not adj or any(len(v)>2 for v in adj.values()):
            raise Incomplete(f"{network}: missing or branched route")
        spec = {}
        for key,pin in zip(("from","to"),ends):
            fp,pad = pads[pin][0]
            layers = [l for l in field(pad,"layers") if l in stack]
            if str(pad[2])!="smd" or len(layers)!=1:
                raise Incomplete(f"{pin}: expected a single-layer SMD pad")
            xy = center(fp,pad)
            hits = [node for node,edges in adj.items() if len(edges)==1 and node[0]==layers[0]
                    and math.dist(node[1:],xy)<=2]
            if len(hits)!=1:
                raise Incomplete(f"{pin}: route must end at the pad center")
            layer,x,y = hits[0]
            spec[key] = [layer,x/1e6,y/1e6]
        lengths, vias = {}, {}
        try:
            for layer,other,segment in route(adj,spec):
                if segment is None:
                    span = "/".join(sorted((layer,other),key=stack.index))
                    vias[span] = vias.get(span,0)+1
                else:
                    lengths[layer] = lengths.get(layer,0)+segment[0]
        except ValueError as exc:
            raise Incomplete(f"{network}: {exc}") from exc
        result[name] = dict(net=network,ends=ends,layer_mm=lengths,via_count=vias,
                            length_mm=sum(lengths.values()),**spec)
    if pads[pins[1]][0][0] is not pads[pins[2]][0][0]:
        raise Incomplete("Resistor pads belong to different footprints")
    return result, footprint_text(pads[pins[1]][0][0],"value")


def flight(path, model):
    copper = sum(mm*positive(model["ps_per_mm"][layer]) for layer,mm in path["layer_mm"].items())
    via = sum(count*positive(model["via_ps"][span],True) for span,count in path["via_count"].items())
    return dict(copper_ps=copper,via_ps=via,total_ps=copper+via)


def analyze(board, path, export):
    cfg = json.loads(path.read_text())
    try:
        traces, value = paths(board,cfg)
    except Incomplete as exc:
        return dict(sampled_status="unconfirmed",incomplete=True,reason=str(exc),
                    paths=None,delays=None,installed=None,recommended=None)
    source = path.parent/cfg["termination"]
    base = json.loads(source.read_text())
    delays = {}
    for name,corner in base["corners"].items():
        d = {k:flight(trace,cfg["corners"][name]) for k,trace in traces.items()}
        lead = d["lead"]["total_ps"]
        corner.update(lead_ps=lead,flight_ps=lead+d["post"]["total_ps"])
        delays[name] = dict(**d,flight_ps=corner["flight_ps"],round_trip_edges=2*lead/positive(corner["edge_ps"]))
    if export:
        if (export/"routed.json").resolve() in (path.resolve(),source.resolve()):
            raise ValueError("Choose a separate export directory")
        export.mkdir(parents=True,exist_ok=True)
        (export/"routed.json").write_text(json.dumps(base,indent=2)+"\n")
    return dict(footprint_value=value,paths=traces,delays=delays,incomplete=False,**sweep(base,export))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board",type=Path)
    parser.add_argument("config",type=Path)
    parser.add_argument("--export",type=Path)
    args = parser.parse_args()
    try:
        board = sexpdata.loads(args.board.read_text(encoding="utf-8-sig"))
        report = analyze(board,args.config,args.export)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (ValueError,KeyError,TypeError,AssertionError,IndexError,AttributeError,OSError,ArithmeticError,
            csv.Error,sexpdata.ExpectClosingBracket,sexpdata.ExpectNothing) as exc:
        parser.error(str(exc))
    raise SystemExit({"within":0,"over":1,"unconfirmed":3}[report["sampled_status"]])
