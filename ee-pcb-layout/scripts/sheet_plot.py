"""Vector heatmap of a rectangular grid of copper sheet voltage drops."""
import math
from xml.sax.saxutils import escape

import numpy as np


_PALETTE = ("#173b77", "#17659d", "#15908e", "#73b979", "#d8d865", "#ffb24b", "#da5431")


def _ticks(origin, span, count):
    size = span / count
    scale = 10 ** math.floor(math.log10(size))
    step = next(m * scale for m in (1, 2, 2.5, 5, 10) if m * scale >= size)
    start = math.ceil(origin / step - 1e-9)
    stop = math.floor((origin + span) / step + 1e-9)
    return [k * step for k in range(start, stop + 1)] or [origin]


def _paths(values, valid, low, high):
    # Quantize only the display. Merge horizontal runs of like colour.
    stops = np.array([list(bytes.fromhex(hex_code[1:])) for hex_code in _PALETTE])
    bins = 256
    rgb = np.column_stack([np.interp(np.linspace(0, 1, bins), np.linspace(0, 1, len(c)), c)
                           for c in stops.T]).round().astype(np.uint8)
    paths = [[] for _ in range(bins)]
    for row, (line, mask) in enumerate(zip(values, valid)):
        codes = np.full(len(line), -1, dtype=int)
        if high > low:
            codes[mask] = np.rint((line[mask] - low) / (high - low) * (bins - 1))
        else:
            codes[mask] = 0
        bounds = np.r_[0, np.flatnonzero(np.diff(codes)) + 1, len(line)]
        for a, b in zip(bounds, bounds[1:]):
            if codes[a] >= 0:
                paths[codes[a]].append(f"M{a} {row}h{b-a}v1H{a}Z")
    for color, path in zip(rgb, paths):
        if path:
            yield f'<path fill="#{color.tobytes().hex()}" d="{"".join(path)}"/>'


def svg(values_mv, x0, y0, step_mm, source, loads):
    """Render a KiCad-oriented heatmap with absolute coordinates in millimeters."""
    values = np.asarray(values_mv, dtype=float)
    valid = np.isfinite(values)
    if values.ndim != 2 or not valid.any() or not step_mm > 0:
        raise ValueError("Expected a 2D sheet with finite cells and positive pitch")
    ny, nx = values.shape
    low, high = min(0., values[valid].min()), max(0., values[valid].max())
    pitch = min(670 / nx, 540 / ny)
    width, height = nx * pitch, ny * pitch
    left, top = 100 + (670-width)/2, 119
    right, bottom = left+width, top+height
    canvas = math.ceil(max(bottom+84, 310+len(loads)*46))
    ink, muted, rule = "#112f46", "#456074", "#c9d6e0"
    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="{canvas}" '
             f'viewBox="0 0 1060 {canvas}" font-family="Arial, sans-serif">',
             '<title>DC voltage drop across a copper sheet</title>',
             '<rect width="100%" height="100%" fill="white"/>',
             '<defs><linearGradient id="drop">']
    for i, color in enumerate(_PALETTE):
        lines.append(f'<stop offset="{i/(len(_PALETTE)-1):.5f}" stop-color="{color}"/>')
    lines.append('</linearGradient></defs>')

    def label(x, y, text, size=15, align="start", color=ink, weight=400):
        lines.append(f'<text x="{x:g}" y="{y:g}" text-anchor="{align}" font-size="{size}" '
                     f'fill="{color}" font-weight="{weight}">{escape(str(text))}</text>')

    label(34, 43, "Copper plane  /  DC voltage drop", 26, weight=700)
    label(1026, 42, f"{nx} × {ny} cells    ·    {step_mm:g} mm pitch", 16, "end", muted)
    lines.append(f'<path d="M34 65H1026" stroke="{rule}"/>')
    label(left, top-19, "Y (mm) ↓", color=muted)
    lines.append(f'<rect x="{left}" y="{top}" width="{width}" height="{height}" fill="#eef3f6"/>')
    lines.append(f'<g transform="translate({left} {top}) scale({pitch})" shape-rendering="crispEdges">')
    lines.extend(_paths(values, valid, low, high))
    lines.append('</g>')
    for t in _ticks(x0, nx*step_mm, max(1, int(width/82))):
        x = left + (t-x0)*pitch/step_mm
        lines.append(f'<path d="M{x} {bottom}v6" stroke="{muted}"/>')
        label(x, bottom+25, f"{t:.7g}", align="middle", color=muted)
    for t in _ticks(y0, ny*step_mm, max(1, int(height/48))):
        y = top + (t-y0)*pitch/step_mm
        lines.append(f'<path d="M{left} {y}h-6" stroke="{muted}"/>')
        label(left-12, y+5, f"{t:.7g}", align="end", color=muted)
    label((left+right)/2, bottom+58, "X (mm) →", align="middle", color=muted)

    label(810, 100, "Drop (mV)", 17, weight=700)
    fill = "url(#drop)" if high > low else _PALETTE[0]
    lines.append(f'<rect x="810" y="119" width="216" height="16" fill="{fill}"/>')
    label(810, 157, f"{low:.5g}")
    label(1026, 157, f"{high:.5g}", align="end")
    lines.append('<rect x="810" y="176" width="17" height="14" fill="#eef3f6"/>')
    label(836, 188, "Outside solved region", 14, color=muted)
    label(810, 225, "Contacts", 17, weight=700)

    def badge(x, y, code):
        lines.append(f'<circle cx="{x}" cy="{y}" r="12" fill="{ink}" stroke="white" stroke-width="2"/>')
        label(x, y+4, code, 12, "middle", "white", 700)

    for i, (name, box) in enumerate([("Source", source), *loads.items()]):
        x1, y1, x2, y2 = box
        x, y = left+(x1-x0)*pitch/step_mm, top+(y1-y0)*pitch/step_mm
        w, h = (x2-x1)*pitch/step_mm, (y2-y1)*pitch/step_mm
        for color, sw in (("white", 4), (ink, 1.6)):
            lines.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" '
                         f'stroke="{color}" stroke-width="{sw}"/>')
        code = str(i) if i else "S"
        badge(x+w/2, y+h/2, code)
        badge(822, 254+46*i, code)
        label(844, 259+46*i, name if len(name) <= 20 else name[:19]+"…")
    lines.append('</svg>')
    return "\n".join(lines)+"\n"
