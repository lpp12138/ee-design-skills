"""Standalone SVG table of per-pair margins at every panel rotation."""
from pathlib import Path
import tempfile
from xml.sax.saxutils import escape

from weave_panel import combine


COLORS = {"within": ("#dcefe9", "#125c4a", "满足"),
          "over": ("#fce3dc", "#a13a20", "超限"),
          "unconfirmed": ("#fff1cf", "#81500a", "未定")}


def signed(value):
    return f"{value:+.3f}" if abs(value) >= .001 or not value else f"{value:+.2g}"


def svg(report):
    if "pairs" in report:
        names = list(report["pairs"])
        rows = report["candidates"]
    else:
        names = ["差分对"]
        rows = [combine(r["angle_deg"], {names[0]: r}) for r in report["candidates"]]
    pick = max(rows, key=lambda row: row["margin_lower_ps"])
    best = pick["angle_deg"] if pick["status"] == "within" else None
    box = max(160, max(len(name) for name in names)*17+28)
    width = max(840, 240+box*(len(names)+1))
    height = 218+68*len(rows)
    art = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
           f'width="{width}" height="{height}" font-family="Arial, PingFang SC, sans-serif">',
           '<title>拼板角度与差分偏斜裕量</title>',
           f'<rect width="{width}" height="{height}" fill="#fff"/>']

    def text(x, y, label, size=15, color="#193148", weight=400, anchor="start"):
        art.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                   f'font-weight="{weight}" text-anchor="{anchor}">{escape(label)}</text>')

    text(28, 43, "拼板角度与差分偏斜裕量", 25, weight=700)
    text(28, 75, "裕量下界  /  ps     ·     负值表示可能超限，判定同时考虑裕量上界", 14, "#536678")
    headline = "无已确认可行角度" if best is None else f"建议角度  {best:g}°"
    text(width-30, 43, headline, 20, "#125c4a" if best is not None else "#81500a", 700, "end")
    text(width-30, 75, f"满足  {report['feasible']} / {len(rows)}", 15, anchor="end")
    text(32, 121, "板图角度", weight=600)
    cell = (width-224)/(len(names)+1)
    for i, name in enumerate([*names, "最小裕量"]):
        text(196+(i+.5)*cell, 121, name, 16, weight=600, anchor="middle")
    for j, row in enumerate(rows):
        top = 136+j*68
        angle = row["angle_deg"]
        if angle == best:
            art.append(f'<rect x="21" y="{top-1}" width="{width-42}" height="65" rx="6" '
                       'fill="none" stroke="#125c4a" stroke-width="2"/>')
        text(32, top+38, f"{angle:g}°", 18, weight=600)
        flags = (["当前"] if not j else []) + (["建议"] if angle == best else [])
        text(114, top+37, " ".join(flags), 13, "#39556a")
        for i, key in enumerate([*names, None]):
            if key is None:
                low, high = row["margin_lower_ps"], row["margin_upper_ps"]
            else:
                item = row["margins"][key]
                low, high = item["lower_ps"], item["upper_ps"]
            status = "over" if high < 0 else "unconfirmed" if low < 0 else "within"
            bg, fg, label = COLORS[status]
            x = 196+i*cell
            art.append(f'<g data-status="{status}"><title>{low:+.8g} … {high:+.8g} ps</title>'
                       f'<rect x="{x+3}" y="{top+3}" width="{cell-6}" height="57" rx="4" fill="{bg}"/>')
            text(x+cell/2, top+27, signed(low), 18, fg, 700 if key is None else 500, "middle")
            text(x+cell/2, top+47, label, 13, fg, anchor="middle")
            art.append("</g>")
    text(28, height-34, "每行共用同一板图角度。悬停可查看裕量上下界。结果仅适用于输入模型及所列工况。", 14, "#536678")
    return "\n".join([*art, "</svg>", ""])


def export_svg(path, report, *sources):
    if path is None:
        return
    if any(path.resolve() == source.resolve() for source in sources):
        raise ValueError("Choose an SVG output different from the inputs")
    image = svg(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        out = Path(tmp)/"panel.svg"
        out.write_text(image, encoding="utf-8")
        out.replace(path)
