"""Draw only directly fitted I/Q tones on a signed offset axis."""
from html import escape
import math


def spacing(span, count):
    unit = 10**math.floor(math.log10(span/count))
    return next(m*unit for m in (1,2,2.5,5,10,20) if m*unit*count >= span)


def svg(report):
    cfg = report["criteria"]["verification"]
    offsets = report["criteria"]["offsets_hz"]
    points = {r["offset_hz"]:r for r in report["points"]}
    limit = 100*10**(-cfg["min_irr_db"]/20)
    left, right, top, bottom = 90, 1050, 168, 458
    lo, hi = offsets[0], offsets[-1]
    span = hi-lo if hi > lo else abs(hi)
    tick = spacing(max(span,1e-12), 7)
    first = math.floor((lo-.08*span)/tick)
    last = math.ceil((hi+.08*span)/tick)
    if first == last:
        first, last = first-1,last+1
    unit, scale = next((name,factor) for name,factor in
                       (("MHz",1e6),("kHz",1e3),("Hz",1)) if tick >= factor or factor == 1)

    def x(f):
        return left+(right-left)*(f/tick-first)/(last-first)

    def usable(fit):
        return fit and "upper_pct" in fit and not set(fit["reasons"])-{"uncertainty"}

    ceiling = max([limit]+[fit["upper_pct"] for p in points.values()
                           for fit in (p["before"],p["after"]) if usable(fit)])
    step = spacing(ceiling*1.08, 6)
    levels = math.ceil(ceiling*1.08/step)

    def y(v):
        return bottom-(bottom-top)*(v/step)/levels

    ink, muted, pale, blue = "#162f45","#47647a","#dae4ec","#2365a5"
    green, red, gold = "#007962","#bc3341","#986100"
    colors = dict(within=green, over=red, unconfirmed=gold, missing=muted)
    counts = dict(within=0, over=0, unconfirmed=0, missing=len(offsets)-len(points))
    for p in points.values():
        counts[p["sampled_status"]] += 1
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="640" viewBox="0 0 1120 640" '
           'font-family="Arial, sans-serif" role="img">',
           '<title>Image amplitude before and after fixed I/Q correction</title>',
           '<desc>Signed frequency offsets. Lower image amplitude is better. Missing samples have no amplitude.</desc>',
           '<rect width="1120" height="640" fill="white"/>']

    def text(a,b,msg,size=15,color=ink,anchor="start",weight=400):
        out.append(f'<text x="{a:.2f}" y="{b:.2f}" text-anchor="{anchor}" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}">{escape(msg)}</text>')

    def line(a,b,c,d,color=pale,width=1,dash=""):
        style = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<line x1="{a:.2f}" y1="{b:.2f}" x2="{c:.2f}" y2="{d:.2f}" '
                   f'stroke="{color}" stroke-width="{width}"{style}/>')

    def circle(a,b,color,fill="white",radius=5):
        out.append(f'<circle cx="{a:.2f}" cy="{b:.2f}" r="{radius}" fill="{fill}" stroke="{color}" stroke-width="2.5"/>')

    text(48,44,"I/Q image rejection",29,weight=700)
    text(48,74,f'Center {cfg["center_hz"]/1e6:.9g} MHz   /   Sample rate {cfg["sample_rate_hz"]/1e6:.6g} MS/s',16,muted)
    text(1060,43,f'{report["verified_count"]} / {len(offsets)} tones assessed',19,ink,"end",700)
    text(1060,74,f'IRR target ≥ {cfg["min_irr_db"]:g} dB   /   Image ≤ {limit:.5g}%',16,muted,"end")
    line(48,95,1070,95)
    text(left,137,"Image / desired amplitude (%)",16,weight=700)
    circle(443,131,blue)
    text(458,137,"Before",15,blue)
    line(555,119,555,143,ink,2)
    circle(555,131,ink,ink)
    text(572,137,"After with error bounds")
    text(right,137,"Lower is better",15,muted,"end")
    out.append(f'<rect x="{left}" y="{y(limit):.2f}" width="{right-left}" height="{bottom-y(limit):.2f}" fill="#edf8f4"/>')
    for j in range(levels+1):
        a = y(j*step)
        line(left,a,right,a)
        text(left-14,a+5,f"{j*step:.5g}",14,muted,"end")
    for j in range(first,last+1):
        col = x(j*tick)
        line(col,top,col,bottom,muted if j==0 else pale,1,"4 4" if j==0 else "")
        text(col,bottom+25,f"{j*tick/scale:.10g}",14,muted,"middle")
    line(left,y(limit),right,y(limit),green,2,"7 5")
    text((left+right)/2,515,f"Signed baseband offset ({unit})",16,ink,"middle",700)
    label = dict(within="Pass", over="Fail", unconfirmed="Review", missing="Missing")
    for i,f in enumerate(offsets):
        p = points.get(f)
        status = p["sampled_status"] if p else "missing"
        col, color = x(f), colors[status]
        nearby = offsets[max(0,i-1):i+2]
        roomy = all(abs(x(other)-col) > 160 for other in nearby if other != f)
        note = f"{f:+} Hz | {label[status]}"
        if p and p["reasons"]:
            note += " | "+", ".join(p["reasons"])
        for key in ("before","after"):
            if p and usable(p[key]):
                fit = p[key]
                note += f' | {key} {fit["image_pct"]:.6g}%'
        out.append(f'<g data-state="{status}"><title>{escape(note)}</title>')
        if not p or not usable(p["after"]):
            line(col,top,col,bottom,color,1.5,"3 6")
            if roomy:
                text(col+10,(top+bottom)/2-10,label[status],14,color,"start",700)
        if p and usable(p["before"]):
            circle(col,y(p["before"]["image_pct"]),blue)
        if p and usable(p["after"]):
            fit = p["after"]
            a,b = y(fit["lower_pct"]),y(fit["upper_pct"])
            line(col,a,col,b,color,2)
            for h in (a,b):
                line(col-8,h,col+8,h,color,2)
            pos = y(fit["image_pct"])
            circle(col,pos,color,color,3)
            if roomy:
                right_side = col < right-100
                text(col+(15 if right_side else -15),pos+4,f'{fit["image_pct"]:.3g}%',
                     14,color,"start" if right_side else "end",700)
        line(col,bottom+1,col,bottom+7,color,3)
        out.append("</g>")
    for i,key in enumerate(label):
        text(100+i*248,563,f'{label[key]}   {counts[key]}',17,colors[key],weight=700)
    text(100,606,"Shaded region meets the amplitude limit. Each marker represents one tone. No interpolation between tones.",15,muted)
    return "\n".join(out+["</svg>",""])
