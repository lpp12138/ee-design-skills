"""Measure threshold excursions on piecewise-linear samples and plot both quiet ports."""
import math
from xml.sax.saxutils import escape


def excursions(rows, column, limit):
    events = []
    for sign in (1, -1):
        t, v = rows[0][0], sign*rows[0][column]
        start = t if v > limit else None
        clipped = start is not None
        peak = (v, t)
        for row in rows[1:]:
            time, value = row[0], sign*row[column]
            if (v > limit) != (value > limit):
                cross = t+(time-t)*(limit-v)/(value-v)
                if value > limit:
                    start, peak = cross, (value, time)
                else:
                    events.append((start, cross, sign*peak[0], peak[1], clipped, False))
                    start, clipped = None, False
            if value > peak[0]:
                peak = (value, time)
            t, v = time, value
        if start is not None:
            events.append((start, t, sign*peak[0], peak[1], clipped, True))
    pulses = [dict(start_ps=a, end_ps=b, duration_ps=b-a, peak_mv=v, peak_ps=t,
                   clipped_start=left, clipped_end=right) for a, b, v, t, left, right in sorted(events)]
    return dict(excursions=pulses, total_over_ps=math.fsum(p["duration_ps"] for p in pulses),
                longest_over_ps=max((p["duration_ps"] for p in pulses), default=0),
                over_at_end=abs(rows[-1][column]) > limit)


def envelope(rows, column, x):
    """Preserve both extrema and their time order in each display pixel."""
    bucket = []
    pixel = None
    for row in rows:
        pos = int(x(row[0]))
        if pixel != pos and bucket:
            yield from sorted({bucket[0], bucket[-1], min(bucket), max(bucket)}, key=lambda p: p[1])
            bucket = []
        pixel = pos
        bucket.append((row[column], row[0]))
    yield from sorted({bucket[0], bucket[-1], min(bucket), max(bucket)}, key=lambda p: p[1])


def plot(path, report, rows):
    ink, mute, red = "#142e42", "#466074", "#b32740"
    window = report.get("signal_window")
    edge = report["edge"]
    height = 1077 if window else 780
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" viewBox="0 0 1120 {height}" '
           'font-family="Arial, sans-serif" role="img"><title>Quiet line noise and threshold crossings</title>',
           '<rect width="1120" height="780" fill="white"/>']

    def label(x, y, text, size=15, color=ink, anchor="start", bold=False):
        weight = 700 if bold else 400
        text = "".join(ch if ch.isprintable() else " " for ch in text)
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                   f'font-weight="{weight}">{escape(text)}</text>')

    def line(a, b, c, d, color, dash="none"):
        out.append(f'<path d="M{a} {b} L{c} {d}" stroke="{color}" stroke-dasharray="{dash}"/>')

    run = report["run"]
    title = "Coupled line step response"
    if "probes" in report["model"]:
        title += "  /  probe attached"
    elif "input_pf" in report["model"]:
        title += "  /  no probe"
    label(36, 42, title, 23 if "/" in title else 25, bold=True)
    names = " → ".join(str(run[k])[:28] for k in ("aggressor", "victim"))
    label(1084, 41, names, 16, mute, "end")
    label(36, 74, f'{run["layer"][:20]}    /    {run["length_mm"]:.5g} mm parallel    /    '
          f'{run["gap_mm"]:.5g} mm gap    /    {report["model"][edge+"_ps"]:g} ps {edge}    /    '
          f'{report["even_ps"]:.5g} ps even    /    {report["odd_ps"]:.5g} ps odd', 16, mute)
    model = report["model"]
    if "position_mm" in model:
        label(1084, 74, f'{model["actual_series_ohm"]:.5g} Ω at {model["position_mm"]:.5g}'
              f' / {model["feed_mm"]:.5g} mm', 15, ink, "end", True)
    left, right = rows[0][0], rows[-1][0]

    def x(t):
        return 92+972*(t-left)/(right-left)

    for key, column, top, color in (("next", 3, 108, "#086895"), ("fext", 4, 405, "#6442a7")):
        data = report[key]
        limit = data["limit_mv"]
        peak = data["peak_mv"]
        boundary = report.get("boundary", {}).get(key)
        probes = report.get("probe_readings", {})
        port = "victim_near" if key == "next" else "victim_far"
        reading = probes.get(port)
        span = max(limit, abs(peak), abs(boundary["peak_mv"]) if boundary else 0)
        if reading:
            span = max(span, abs(reading["ground_peak_mv"]), abs(reading["tip_peak_mv"]))
        scale = 80/span
        mid = top+145
        label(36, top+16, key.upper()+(" pad" if boundary else "")+"  /  mV", 18, color, bold=True)
        if boundary:
            label(36, top+36, f'Gray dashed = boundary {boundary["peak_mv"]:+.5g} mV', 13, mute)
        label(207, top+16, f'{peak:+.5g} mV at {data["peak_ps"]:.5g} ps', 16, bold=True)
        label(552, top+16, f'Limit ±{limit:g} mV', 16, mute)
        status = "Within limit"
        if data["excursions"]:
            status = f'{data["total_over_ps"]:.5g} ps over limit'
            if data["over_at_end"]:
                status += " (open)"
        label(1084, top+16, status, 16, red if data["excursions"] else "#12735a", "end", True)
        out.append(f'<rect x="92" y="{mid-100}" width="972" height="200" fill="#f1f5f8"/>')
        for pulse in data["excursions"]:
            a, b = x(pulse["start_ps"]), x(pulse["end_ps"])
            out.append(f'<rect x="{a:.3f}" y="{mid-100}" width="{max(.5,b-a):.3f}" height="200" '
                       f'fill="#f9ced6"><title>{pulse["duration_ps"]:.6g} ps over limit</title></rect>')
        for i in range(9):
            t = report["observe_ps"]*i/8
            line(x(t), mid-100, x(t), mid+100, "#d1dfe9")
            label(x(t), mid+121, f"{t:.5g}", 13, mute, "middle")
        for sign in (1, 0, -1):
            y = mid-sign*80
            label(80, y+5, f"{sign*80/scale:.4g}", 13, mute, "end")
            if sign:
                y = mid-sign*limit*scale
                line(92, y, 1064, y, red, "6 5")
            else:
                line(92, y, 1064, y, "#9bb1c3")
        if boundary:
            index = column+2+int("pin_min_v" in report)
            points = " ".join(f"{x(t):.2f},{mid-v*scale:.2f}" for v, t in envelope(rows, index, x))
            out.append(f'<polyline points="{points}" fill="none" stroke="#647789" stroke-width="2" stroke-dasharray="6 4"/>')
        if reading:
            start = 5+int("pin_min_v" in report)+2*int(bool(boundary))+2*list(probes).index(port)
            for offset, stroke, name, pos in ((0, "#a34900", "Ground", 475), (1, "#006e59", "Tip − ground", 754)):
                voltage = reading["ground_peak_mv" if not offset else "tip_peak_mv"]
                label(pos, top+36, f"{name} {voltage:+.5g} mV", 13, stroke, bold=True)
                points = " ".join(f"{x(t):.2f},{mid-v*scale:.2f}" for v, t in envelope(rows, start+offset, x))
                out.append(f'<polyline points="{points}" fill="none" stroke="{stroke}" stroke-width="1.8"/>')
        points = " ".join(f"{x(t):.2f},{mid-v*scale:.2f}" for v, t in envelope(rows, column, x))
        out.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.4"/>')
        out.append(f'<circle cx="{x(data["peak_ps"]):.2f}" cy="{mid-peak*scale:.2f}" r="4" fill="{color}"/>')
    if window:
        falling = edge == "fall"
        metric, title, op = ("maximum", "Max", "≤") if falling else ("minimum", "Min", "≥")
        extreme, limit = window[metric+"_v"], window["required_v"]
        at = window[metric+"_ps"]
        color = red if (extreme > limit if falling else extreme < limit) else "#12735a"
        tail = report["sample_node"] == "rx"
        label(36, 718, "Receiver  /  V" if tail else "Drive far end  /  V", 18, ink, bold=True)
        label(240, 718, f'{title} {extreme:.5g} V at {at:.5g} ps', 16, color, bold=True)
        label(590, 718, f'Required {op} {limit:g} V', 16, mute)
        label(1084, 718, f'Window {window["start_ps"]:.5g} – {window["end_ps"]:.5g} ps', 16, mute, "end")
        columns = (2, -1) if tail else (2,)
        vmin = min(0, min(r[k] for r in rows for k in columns))
        vmax = max(limit, max(r[k] for r in rows for k in columns))
        def y_signal(value):
            return 932-170*(value-vmin)/(vmax-vmin)
        out.append('<rect x="92" y="747" width="972" height="200" fill="#f1f5f8"/>')
        a, b = x(window["start_ps"]), x(window["end_ps"])
        out.append(f'<rect x="{a:.3f}" y="747" width="{max(.5,b-a):.3f}" height="200" fill="#fce5ae"/>')
        for i in range(9):
            t = report["observe_ps"]*i/8
            line(x(t), 747, x(t), 947, "#d1dfe9")
            label(x(t), 968, f"{t:.5g}", 13, mute, "middle")
        for value in (vmin, vmax):
            label(80, y_signal(value)+5, f"{value:.4g}", 13, mute, "end")
        line(92, y_signal(limit), 1064, y_signal(limit), red, "6 5")
        line(x(window["sample_ps"]), 747, x(window["sample_ps"]), 947, ink, "3 3")
        if tail:
            points = " ".join(f"{x(t):.2f},{y_signal(v):.2f}" for v, t in envelope(rows, 2, x))
            out.append(f'<polyline points="{points}" fill="none" stroke="#647789" stroke-width="2" stroke-dasharray="6 4"/>')
            label(92, 990, f'Gray dashed = coupled exit     •     Teal = receiver after {model["tail_mm"]:.5g} mm ({model["tail_ps"]:.5g} ps)', 14, mute)
        points = " ".join(f"{x(t):.2f},{y_signal(v):.2f}" for v, t in envelope(rows, columns[-1], x))
        out.append(f'<polyline points="{points}" fill="none" stroke="#057c75" stroke-width="2.4"/>')
        out.append(f'<circle cx="{x(at):.2f}" cy="{y_signal(extreme):.2f}" r="5" fill="{color}"/>')
        label(36, 1011, "Time from drive edge (ps)     •     Pink = over noise limit     •     Gold = sampling window     •     Dotted line = sample", 15, mute)
    else:
        label(36, 714, "Time from start of drive edge (ps)     •     Dashed limits     •     Shaded intervals exceed limit", 15, mute)
    label(36, height-30, "Lossless modal model    /    "+report["model_source"][:78], 14, mute)
    path.write_text("\n".join(out+["</svg>", ""]), encoding="utf-8")
