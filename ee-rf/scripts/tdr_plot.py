"""Render a gated TDR impedance profile without a plotting dependency."""
import math


def _ticks(lo, hi, count):
    """Choose evenly spaced, readable divisions inside a numeric interval."""
    raw = (hi - lo) / count
    scale = 10.0 ** math.floor(math.log10(raw))
    step = next(m * scale for m in (1, 2, 2.5, 5, 10) if m * scale >= raw)
    first, last = math.ceil(lo / step - 1e-10), math.floor(hi / step + 1e-10)
    return [i * step for i in range(first, last + 1)]


def svg(times_ns, impedance_ohm, report, envelope=None):
    """Return an SVG of the selected gate, preserving every input sample."""
    t, z = list(map(float, times_ns)), list(map(float, impedance_ohm))
    if not t or len(t) != len(z):
        raise ValueError("Expected matching nonempty time and impedance arrays")
    target = report["target_ohm"]
    tol, vf = report["tolerance_ohm"], report["vf"]
    low, high = min(z), max(z)
    lo, hi = min(low, target - (tol or 0)), max(high, target + (tol or 0))
    if envelope is not None:
        lo, hi = min(lo, min(envelope[0])), max(hi, max(envelope[1]))
    pad = (hi - lo) * 0.12 or max(1, abs(target) * 0.05)
    lo, hi = lo - pad, hi + pad
    start, stop = min(t), max(t)
    if start == stop:
        start, stop = start - 0.5, stop + 0.5

    left, right, top, bottom = 106, 980, 150 if vf else 116, 474
    width = right - left
    ink, muted, grid = "#142e43", "#465f73", "#dbe4eb"
    blue, red, teal = "#104d88", "#c64126", "#007564"

    def x(value):
        return left + width * ((value - start) / (stop - start))

    def y(value):
        return bottom - (bottom - top) * ((value - lo) / (hi - lo))

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="552" '
             'viewBox="0 0 1040 552" font-family="Arial, sans-serif" role="img">',
             '<title>TDR apparent impedance over round-trip time</title>',
             '<rect width="1040" height="552" fill="white"/>']

    def label(px, py, text, color=muted, size=15, anchor="middle", weight=400):
        parts.append(f'<text x="{px:.2f}" y="{py:.2f}" fill="{color}" font-size="{size}" '
                     f'text-anchor="{anchor}" font-weight="{weight}">{text}</text>')

    def line(x1, y1, x2, y2, color=grid, stroke=1, dash=""):
        pattern = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                     f'stroke="{color}" stroke-width="{stroke}"{pattern}/>')

    title = "TDR apparent impedance"
    if envelope is not None:
        title += " · DC midpoint and range"
    label(30, 38, title, ink, 25, "start", 700)
    label(1008, 36, f'Reference {report["z0_ohm"]:.6g} Ω', muted, 16, "end")
    legend = f"Target {target:.6g} Ω" if tol is None else f"Target {target:.6g} ± {tol:.5g} Ω"
    line(30, 72, 62, 72, teal, 2, "7 4")
    label(72, 77, legend, teal, 16, "start", 600)
    for px, name, value, color in [(428, "Min", low, blue), (738, "Max", high, red)]:
        at = t[z.index(value)]
        label(px, 77, f"{name} {value:.6g} Ω at {at:.6g} ns", color, 16, "start", 600)

    if tol is not None:
        band = y(target + tol)
        parts.append(f'<rect x="{left}" y="{band:.2f}" width="{width}" '
                     f'height="{y(target-tol)-band:.2f}" fill="#dcf5ed"/>')
    if vf:
        distance = 149.896229 * vf
        label((left + right) / 2, 107, f"Estimated distance (mm)  ·  VF {vf:.5g}", ink)
        for mm in _ticks(start * distance, stop * distance, 8):
            px = x(mm / distance)
            line(px, top - 6, px, top, muted)
            label(px, top - 12, f"{mm:.6g}")
        line(left, top, right, top, muted)

    for ns in _ticks(start, stop, 8):
        px = x(ns)
        line(px, top, px, bottom)
        label(px, bottom + 24, f"{ns:.6g}")
    for ohm in _ticks(lo, hi, 7):
        py = y(ohm)
        line(left, py, right, py)
        label(left - 12, py + 5, f"{ohm:.6g}", anchor="end")
    line(left, top, left, bottom, muted)
    line(left, bottom, right, bottom, muted)
    label((left + right) / 2, 532, "Round-trip time (ns)", ink, 17)
    parts.append(f'<g transform="translate(24 {(top+bottom)/2}) rotate(-90)">')
    label(0, 0, "Impedance (Ω)", ink, 17)
    parts.append("</g>")
    if envelope is not None:
        edges = list(zip(t, envelope[0])) + list(zip(t, envelope[1]))[::-1]
        outline = " ".join(f"{x(ns):.2f},{y(ohm):.2f}" for ns, ohm in edges)
        parts.append(f'<polygon points="{outline}" fill="{blue}" fill-opacity="0.19"/>')
    points = " ".join(f"{x(ns):.2f},{y(ohm):.2f}" for ns, ohm in zip(t, z))
    parts.append(f'<polyline points="{points}" stroke="{blue}" stroke-width="2.6" '
                 'stroke-linejoin="round" fill="none"/>')
    line(left, y(target), right, y(target), teal, 2, "7 4")
    for value, color, radius in [(low, blue, 6), (high, red, 3 if low == high else 6)]:
        parts.append(f'<circle cx="{x(t[z.index(value)]):.2f}" cy="{y(value):.2f}" '
                     f'r="{radius}" fill="{color}" stroke="white" stroke-width="1.5"/>')
    return "\n".join(parts + ["</svg>", ""])
