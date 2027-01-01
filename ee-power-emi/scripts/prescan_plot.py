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
    repeat = report.get("attenuation")
    budget = report.get("uncertainty")
    height = (980 if repeat else 640) + (330 if budget else 0)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="{height}" viewBox="0 0 1120 {height}" '
           'font-family="Arial, sans-serif" role="img">',
           '<title>EMI pre-scan at recorded frequencies</title>',
           f'<rect width="1120" height="{height}" fill="white"/>']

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
    if (budget and budget["pending"]) or report["unrated"] or issues or (repeat and repeat["issues"]):
        state = "Incomplete"
    if budget and budget["over"] and state == "Incomplete":
        state = "Over + incomplete"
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
    if budget and not ambient:
        groups.extend([("Interval over", [r["hz"] for r in budget["rows"] if r["status"] == "over"]),
                       ("Uncertain", budget["uncertain_hz"]),
                       ("Missing budget", [r["hz"] for r in budget["missing"]])])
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
    if not ambient and not budget:
        label(340, 584, "No background acquisition supplied", muted, 16)
    if repeat:
        cfg = report["profile"]["attenuation_check"]
        tolerance = float(cfg["max_delta_db"])
        pairs = repeat["pairs"]
        failures = {p["hz"]:p["reason"] for p in repeat["issues"]}
        base, high = float(cfg["base_db"]), float(cfg["repeat_db"])
        label(42, 658, "Internal attenuation check", navy, 22, weight=700)
        label(right, 658, f"{base:g} to {high:g} dB   /   allowed change ±{tolerance:g} dB", navy, 17, "end")
        label(left, 690, "Repeat minus powered reading (dB)", weight=700)
        label(right, 690, f"{len(pairs)} paired   /   {len(on)} evaluated   /   frequency ({unit})", anchor="end")
        extent = max([1., tolerance, *(abs(p["delta_db"]) for p in pairs)])
        zero = 793
        def dy(value):
            return zero-81*value/extent
        out.append(f'<rect x="{left}" y="{dy(tolerance):.2f}" width="{right-left}" '
                   f'height="{162*tolerance/extent:.2f}" fill="#dcf3ea"/>')
        for tick in (-extent,0,extent):
            line(left,dy(tick),right,dy(tick), muted if not tick else "#d8e3ed")
            label(left-12,round(dy(tick)+5),f"{tick:.4g}",anchor="end")
        last = -1000
        for f in hz:
            a = x(f)
            if a-last >= 112 and (f == hz[-1] or right-a >= 112):
                line(a,710,a,878,"#e2eaf0")
                label(a,905,f"{f/divisor:.8g}",anchor="middle")
                last = a
        for pair in pairs:
            f, delta = pair["hz"], pair["delta_db"]
            a,b = x(f),dy(delta)
            ink = red if pair["margin_db"] < 0 else green
            line(a,zero,a,b,ink,2)
            out.append(f'<circle class="attenuation" cx="{a:.2f}" cy="{b:.2f}" r="5" fill="{ink}">'
                       f'<title>{f:.12g} Hz · {delta:+.4g} dB · margin {pair["margin_db"]:+.4g} dB</title></circle>')
        for f, reason in failures.items():
            if reason == "attenuation_shift":
                continue
            a = x(f)
            marker = {"attenuation_missing":"M","attenuation_settings":"S","attenuation_floor":"F"}[reason]
            out.append(f'<g class="{reason}"><title>{f:.12g} Hz · {reason}</title>')
            label(a,736,marker,orange,17,"middle",700)
            out.append("</g>")
        reasons = list(failures.values())
        if "min_clearance_db" in cfg:
            label(42,972,f'F   Floor missing or insufficient clearance · {reasons.count("attenuation_floor")}'
                  f'   /   required {float(cfg["min_clearance_db"]):g} dB',orange,14)
        label(42,952,f'Outside band · {reasons.count("attenuation_shift")}',red,16,weight=700)
        label(371,952,f'M   Missing repeat · {reasons.count("attenuation_missing")}',orange,16,weight=700)
        label(728,952,f'S   Settings mismatch · {reasons.count("attenuation_settings")}',orange,16,weight=700)
    if budget:
        origin = height-330
        rows = {r["hz"]: r for r in budget["rows"]}
        label(42, origin+22, "Margin after reserve", navy, 22, weight=700)
        label(right, origin+22, f'Expanded uncertainty   /   k = {budget["k"]:g}', navy, 17, "end")
        label(left, origin+53, "Remaining margin (dB)", weight=700)
        label(right, origin+53, f"Frequency ({unit})", anchor="end")
        margins = [v for row in rows.values() for v in row["remaining_range_db"]]
        lower, upper = min(margins+[-1]), max(margins+[1])
        pitch = 10**math.floor(math.log10((upper-lower)/5))
        pitch *= next(m for m in (1, 2, 2.5, 5, 10) if 5*m*pitch >= upper-lower)
        first, last_tick = math.floor(lower/pitch), math.ceil(upper/pitch)

        def margin_y(v):
            return origin+244-172*(v/pitch-first)/(last_tick-first)

        for i in range(first, last_tick+1):
            b = margin_y(i*pitch)
            line(left,b,right,b,navy if not i else "#d8e3ed",2 if not i else 1)
            label(left-12, round(b+5), f"{i*pitch:g}", anchor="end")
        last = -1000
        for f in hz:
            a = x(f)
            if a-last >= 112 and (f == hz[-1] or right-a >= 112):
                label(a, origin+270, f"{f/divisor:.8g}", anchor="middle")
                last = a
            if f not in rows:
                kind = "unrated" if f not in on else "missing_budget"
                out.append(f'<g class="{kind}"><title>{f:.12g} Hz · {kind}</title>')
                label(a, origin+95, "×" if f not in on else "?", muted, 20, "middle", 700)
                out.append("</g>")
                continue
            row = rows[f]
            low, high = row["remaining_range_db"]
            ink = {"within": green, "over": red, "uncertain": orange}[row["status"]]
            out.append(f'<g class="budget-{row["status"]}"><title>{f:.12g} Hz · {row["status"]} · '
                       f'{low:+.4g} to {high:+.4g} dB</title>')
            line(a,margin_y(low),a,margin_y(high),ink,2)
            for v in (low,high):
                line(a-5,margin_y(v),a+5,margin_y(v),ink,2)
            out.append(f'<circle cx="{a:.2f}" cy="{margin_y(on[f]["remaining_db"]):.2f}" '
                       f'r="4" fill="{ink}"/></g>')
        keys = [("Within", budget["within"], green), ("Over", budget["over"], red),
                ("Uncertain", len(budget["uncertain_hz"]), orange),
                ("?  Missing budget", len(budget["missing"]), muted),
                ("×  Unrated", len(report["unrated"]), muted)]
        for i, (title, count, ink) in enumerate(keys):
            label(54+211*i, origin+309, f"{title} · {count}", ink, 15, weight=700)
    return "\n".join(out + ["</svg>", ""])
