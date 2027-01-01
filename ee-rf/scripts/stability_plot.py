"""Draw conservative cell classifications for two independent reflection bounds."""
import math


def envelope(samples, boundary, response, steps=100):
    edges = []
    for i in range(steps+1):
        source = i/steps
        limit, hz = math.inf, None
        for f,a,b,p in samples:
            mapped = response(b,a*source,p*source)
            edge = boundary(b,a,p,source,0,mapped)["critical_abs"]
            if edge is not None and edge < limit:
                limit, hz = edge, f
        edges.append(dict(source=source, load=limit if hz is not None else None, at_hz=hz))
    # Larger radii contain every termination admitted by smaller radii.
    # Green cells pass at the upper right, red cells fail at the lower left.
    intervals = []
    for left,right in zip(edges,edges[1:]):
        good = sum(right["load"] is None or k/steps < right["load"] for k in range(1,steps+1))
        bad = sum(left["load"] is not None and k/steps >= left["load"] for k in range(steps))
        if good+bad > steps:
            raise ValueError("Inconsistent reflection bounds")
        intervals.append(dict(within=good, outside=bad, unresolved=steps-good-bad))
    return dict(steps=steps,edges=edges,columns=intervals)


def svg(report):
    bounds = report["bounded"]
    grid = bounds["grid"]
    n = grid["steps"]
    navy,gray,blue,red = "#112f43","#445e70","#164caf","#a42b30"
    colors = dict(within="#a5e1ca",outside="#f39c93",unresolved="#fdd577")
    x0,y0,size = 104,672,540
    x = lambda r:x0+r*size
    y = lambda r:y0-r*size
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1060 780" width="1060" height="780" font-family="Arial,sans-serif">',
           '<title>RF reflection bounds at measured frequencies</title>',
           '<rect width="1060" height="780" fill="white"/>']

    def text(a,b,value,font=16,color=navy,weight=400,anchor="start"):
        out.append(f'<text x="{a:g}" y="{b:g}" fill="{color}" font-size="{font}" font-weight="{weight}" text-anchor="{anchor}">{value}</text>')

    text(48,48,"Source and load mismatch",30,weight=700)
    text(48,80,f'{report["samples"]} sampled frequencies    /    {report["z0_ohm"]:g} Ω reference    /    Independent phases',18,gray)
    text(x0,116,"Load reflection magnitude bound",16,weight=700)
    out.append('<g shape-rendering="crispEdges">')
    for i,col in enumerate(grid["columns"]):
        top = 1.
        for key in ("outside","unresolved","within"):
            cells = col[key]
            if cells:
                out.append(f'<rect class="{key}" x="{x(i/n):.3f}" y="{y(top):.3f}" width="{size/n:.3f}" height="{size*cells/n:.3f}" fill="{colors[key]}"/>')
                top -= cells/n
    out.append('</g>')
    for i in range(11):
        ratio = i/10
        out.append(f'<path d="M{x(ratio)} 132 V672 M104 {y(ratio)} H644" stroke="white" opacity=".78"/>')
        text(x(ratio),696,f"{ratio:.1f}",15,gray,anchor="middle")
        text(91,y(ratio)+5,f"{ratio:.1f}",15,gray,anchor="end")
    text(374,733,"Source reflection magnitude bound",17,weight=700,anchor="middle")
    sx,ly = bounds["source_max"],bounds["load_max"]
    out.append(f'<path d="M104 {y(ly):.3f} H{x(sx):.3f} V672" stroke="{blue}" fill="none" stroke-dasharray="5 5"/>')
    out.append(f'<circle cx="{x(sx):.3f}" cy="{y(ly):.3f}" r="7" fill="{blue}" stroke="white" stroke-width="2"/>')
    text(700,145,"Specified bounds",21,weight=700)
    text(700,178,f"Source {sx:.5g}   /   Load {ly:.5g}",18,blue,700)
    text(700,208,f'{bounds["violations"]} of {report["samples"]} points with a singular pair',16)
    text(700,237,f'Unconditional screen failures: {report["violations"]}',16,gray)
    text(700,298,"Joint return loss change",20,weight=700)
    edge = bounds["joint"]
    if edge["status"] == "strict":
        cx,cy = x(edge["source_abs"]),y(edge["load_abs"])
        out.append(f'<path d="M{cx:.3f} {cy-10:.3f} l10 10 -10 10 -10 -10 Z" stroke="{red}" stroke-width="3" fill="none"/>')
        text(700,338,f'{edge["margin_db"]:+.6g} dB',28,red,700)
        unit,scale = next((u,d) for u,d in (("GHz",1e9),("MHz",1e6),("kHz",1e3),("Hz",1))
                          if edge["at_hz"] >= d or d == 1)
        text(700,367,f'First singular pair at {edge["at_hz"]/scale:.7g} {unit}')
        text(700,395,f'Bounds {edge["source_abs"]:.5g} / {edge["load_abs"]:.5g}',16,gray)
    else:
        text(700,338,"No crossing up to passive caps",17,gray)
    text(700,459,f"{n} × {n} cells",20,weight=700)
    for i,(key,label) in enumerate([("within","Upper right passes"),("outside","Lower left fails"),("unresolved","Boundary cell: check separately")]):
        at = 495+i*36
        out.append(f'<rect x="700" y="{at-15}" width="22" height="17" fill="{colors[key]}"/>')
        text(734,at,label)
    text(700,627,"Blue dot = specified bounds",16,blue)
    if edge["status"] == "strict":
        text(700,655,"Red diamond = joint boundary",16,red)
    text(700,707,"Only recorded frequencies are tested.",15,gray)
    text(700,730,"No interpolation between samples.",15,gray)
    return "\n".join(out+["</svg>",""])
