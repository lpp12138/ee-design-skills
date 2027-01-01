"""Dependency-free SVG review of evaluated EMI samples and paired background."""
import math


def svg(report, points, background):
    on = {p["hz"]: p for p in points}
    off = {p["hz"]: p for p in background}
    ambient = report.get("ambient")
    issues = {p["hz"]: p["reason"] for p in (ambient or {}).get("issues", [])}
    hz = sorted([*on, *(p["hz"] for p in report["unrated"])])
    reserve = report["reserve_db"]
    extra = ambient["headroom_db"] if ambient else 0
    values = [p["level"] for p in background]
    for p in points:
        values.extend([p["level"], p["limit"], p["limit"]-reserve-extra])
    low, high = (min(values), max(values)) if values else (0, 1)
    step = 10**math.floor(math.log10(max(high-low, 1)/6))
    step *= next(m for m in (1, 2, 2.5, 5, 10) if 6*m*step >= high-low)
    lo, hi = math.floor(low/step-.3), math.ceil(high/step+.3)
    left, right, top, bottom = 90, 1060, 160, 462
    log = hz[-1]/hz[0] >= 10
    scale = math.log10 if log else float
    start, stop = scale(hz[0]), scale(hz[-1])
    unit, divisor = next((u, d) for u, d in (("GHz", 1e9), ("MHz", 1e6), ("kHz", 1e3), ("Hz", 1))
                         if hz[0] >= d or d == 1)

    def x(f):
        return (left+right)/2 if start == stop else left+(right-left)*(scale(f)-start)/(stop-start)

    def y(v):
        return bottom-(bottom-top)*(v/step-lo)/(hi-lo)

    navy, blue, green, orange, red, muted = "#16324a", "#185ac6", "#007861", "#b45a06", "#bb283f", "#49657b"
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="640" viewBox="0 0 1120 640" '
           'font-family="Arial, sans-serif" role="img">',
           '<title>EMI pre-scan at recorded frequencies</title>',
           '<rect width="1120" height="640" fill="white"/>']

    def label(a, b, text, color=muted, size=15, anchor="start", weight=400):
        out.append(f'<text x="{a:.2f}" y="{b}" font-size="{size}" text-anchor="{anchor}" '
                   f'font-weight="{weight}" fill="{color}">{text}</text>')

    def line(a, b, c, d, color, width=1, dash="none"):
        out.append(f'<path d="M{a:.2f} {b:.2f} L{c:.2f} {d:.2f}" stroke="{color}" '
                   f'stroke-width="{width}" stroke-dasharray="{dash}"/>')

    label(42, 45, "EMI pre-scan", navy, 29, weight=700)
    label(42, 75, f'{len(points)} of {len(hz)} powered samples evaluated   /   '
          f'{report["above_limit"]} above limit   /   {report["below_reserve"]} below reserve', size=17)
    state = "Below reserve" if report["below_reserve"] else "Within reserve"
    if report["unrated"] or issues:
        state = "Incomplete"
    color = red if report["below_reserve"] else orange if state == "Incomplete" else green
    worst = report["worst"]
    margin = f'{worst["remaining_db"]:+.2f} dB' if worst else "Unavailable"
    label(1070, 42, f"{state}   /   {margin}", color, 23, "end", 700)
    label(1070, 73, "Worst powered margin after reserve", anchor="end")
    series = [("Powered", blue, "none"), ("Limit", navy, "none")]
    if reserve:
        series.append((f"Reserve ({reserve:g} dB)", red, "6 4"))
    if ambient:
        series.append(("Ambient", green, "none"))
        if extra:
            series.append((f"Background cap (−{extra:g} dB)", orange, "3 4"))
    for i, (name, ink, dash) in enumerate(series):
        a = 44+201*i
        line(a, 111, a+28, 111, ink, 3, dash)
        label(a+36, 116, name, navy)
    label(left, 145, report["unit"].replace("uV", "µV"), size=14, weight=700)
    if not points:
        label((left+right)/2, 310, "No powered samples could be evaluated", orange, 21, "middle", 700)
    for i in range(lo, hi+1) if points else ():
        b = y(i*step)
        line(left, b, right, b, "#d8e3ed")
        label(left-12, round(b+5), f"{i*step:g}", anchor="end")
    last = -1000
    for f in hz:
        a = x(f)
        if a-last >= 112 and (f == hz[-1] or right-a >= 112):
            line(a, top, a, bottom, "#e2eaf0")
            label(a, 490, f"{f/divisor:.8g}", anchor="middle")
            last = a
    label(right, 145, f'Frequency ({unit})  /  {"log" if log else "linear"}', anchor="end")

    # Join only equal thresholds. A jump between samples is not a sloping limit.
    thresholds = [(0, navy, "none")]
    if reserve:
        thresholds.append((reserve, red, "6 4"))
    if extra:
        thresholds.append((reserve+extra, orange, "3 4"))
    for delta, ink, dash in thresholds:
        prev = None
        for f in hz:
            if f not in on:
                prev = None
                continue
            b = y(on[f]["limit"]-delta)
            a = x(f)
            if prev and prev[1] == b:
                line(prev[0], b, a, b, ink, 2, dash)
            out.append(f'<rect x="{a-3:.2f}" y="{b-2:.2f}" width="6" height="4" fill="{ink}"/>')
            prev = (a, b)

    for name, trace, ink, key in (("powered", on, blue, "remaining_db"), ("ambient", off, green, "margin_db")):
        prev = None
        markers = []
        for f in hz:
            if f not in trace:
                prev = None
                continue
            row = trace[f]
            a, b = x(f), y(row["level"])
            if prev:
                line(*prev, a, b, ink, 2)
            prev = (a, b)
            border = (red if name == "powered" else orange) if row[key] < 0 else ink
            markers.append(f'<circle class="{name}" cx="{a:.2f}" cy="{b:.2f}" r="4" fill="white" '
                       f'stroke="{border}" stroke-width="3"><title>{f:.12g} Hz · {row["level"]:.4f} '
                       f'· margin {row[key]:+.3f} dB</title></circle>')

        out.extend(markers)
    out.append('<rect x="32" y="513" width="1056" height="104" rx="10" fill="#f0f5fa"/>')
    label(54, 542, "Review at recorded frequencies", navy, 17, weight=700)
    groups = [("Powered unrated", [f for f in hz if f not in on])]
    if ambient:
        for title, reason in (("Background high", "ambient_high"), ("Background missing", "ambient_missing"),
                              ("Settings mismatch", "ambient_settings")):
            groups.append((title, [f for f in hz if issues.get(f) == reason]))
    for i, (title, frequencies) in enumerate(groups):
        a = 54 + 258*i
        label(a, 570, f"{title} · {len(frequencies)}", muted)
        text = ", ".join(f"{f/divisor:.7g}" for f in frequencies[:2])
        if len(frequencies) > 2:
            text += ", …"
        label(a, 596, f"{text} {unit}" if text else "—", orange if text else muted, 16, weight=700)
    if not ambient:
        label(340, 584, "No background acquisition supplied", muted, 16)
    return "\n".join(out + ["</svg>", ""])
