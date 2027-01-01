"""Draw one SPI frame from the same sampled voltages used in the timing checks."""
from bisect import bisect_left, bisect_right
from xml.sax.saxutils import escape

INK, MUTED, RED, TEAL, AMBER = "#142f44", "#506980", "#ba3238", "#007969", "#985700"


def svg(report, traces, number=None):
    cfg = report["criteria"]
    frames = report["frames"]
    audit = report["expectation"] or {}
    errors = {(r["frame"],r["lane"],r["index"]):r for r in audit.get("mismatches", [])}
    violations = [(key,row["worst"]) for key,row in report["timing"].items() if row["failed"]]
    if number is not None and not 1 <= number <= len(frames):
        raise ValueError("Choose an existing frame starting at 1")
    if number is None and frames:
        hits = [f["index"] for f in frames if any(c["failed"] for c in f["checks"])]
        hits.extend(k[0] for k in errors)
        hits.extend(r["frame"] for _,r in violations)
        hits.extend(r["frame"] for r in report["issues"] if "frame" in r)
        number = min(hits, default=0) + 1
    frame = frames[number-1] if frames else None
    times = traces["time_ns"]
    lo, hi = times[0], times[-1]
    checks = []
    marks = []
    if frame:
        checks = frame["checks"]
        marks = [(k,r) for k,r in violations if r["frame"] == frame["index"]]
        pad = (frame["end_ns"] - frame["start_ns"])*.06
        lo = max(lo, min([frame["start_ns"]] + [r["start_ns"] for _,r in marks])-pad)
        hi = min(hi, frame["end_ns"]+pad)
    start, stop = max(0,bisect_right(times,lo)-1), min(len(times),bisect_left(times,hi)+1)
    lo, hi = times[start], times[stop-1]
    keys = ["CS","SCLK",*cfg["lanes"]]
    left = max(144, 18*max(map(len,keys))+32)
    width = left + 1000
    bottom = 118 + 130*len(keys)
    height = bottom + 138 + 24*len(marks)
    art = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="Arial, PingFang SC, sans-serif">',
           '<title>SPI 接收端波形与采样窗口</title>',
           '<rect width="100%" height="100%" fill="#f6f9fc"/>']

    def text(x,y,value,size=14,color=INK,anchor="start",weight=400):
        art.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" '
                   f'font-weight="{weight}" font-size="{size}">{escape(str(value))}</text>')

    def line(a,b,c,d,color,dash="none"):
        art.append(f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" stroke="{color}" stroke-dasharray="{dash}"/>')

    def x(t):
        return left + 940*(t-lo)/(hi-lo)

    status = {"within":"满足","over":"超限","unconfirmed":"证据不足"}[report["sampled_status"]]
    label = f"第 {number} / {len(frames)} 帧" if frame else "未分帧"
    text(26,40,f'SPI   /   模式 {cfg["mode"]}     {label}',24,INK,weight=700)
    text(width-30,39,"整段记录   "+status,19,TEAL if status=="满足" else RED,"end",700)
    text(26,71,f'数据门限 {cfg["vil_v"]:g} / {cfg["vih_v"]:g} V     建立 {cfg["setup_ns"]:g} ns     保持 {cfg["hold_ns"]:g} ns',15,MUTED)
    text(width-30,71,f'电气违规 {report["failed"]} 位     时钟与片选违规 {report["timing_failed"]} 处     记录问题 {len(report["issues"])} 处',14,MUTED,"end")
    art.append(f'<rect x="{left}" y="93" width="940" height="{bottom-93}" fill="white"/>')
    for i in range(11):
        t = lo+(hi-lo)*i/10
        line(x(t),93,x(t),bottom,"#dfe8ed")
        text(x(t),bottom+21,f"{t:.7g}",12,MUTED,"middle")
    text(26,bottom+21,"时间 / ns",14,MUTED)
    for index,key in enumerate(keys):
        top = 118+130*index
        levels = ([cfg["cs_v"]] if key=="CS" else [cfg["clock_v"]] if key=="SCLK"
                  else [cfg["vil_v"],cfg["vih_v"]])
        values = traces[key][start:stop]
        low, high = min(min(values),min(levels)), max(max(values),max(levels))
        def y(v):
            return top+80-80*(v-low)/(high-low) if high!=low else top+40
        text(24,top+42,key,16,INK,weight=700)
        text(left-12,top+5,f"{high:g} V",12,MUTED,"end")
        text(left-12,top+84,f"{low:g} V",12,MUTED,"end")
        for v in levels:
            line(left,y(v),left+940,y(v),"#95a5b2","5 4")
        path = []
        for i in range(start,stop):
            move = i==start or times[i]-times[i-1]>cfg["max_gap_ns"]+1e-9
            path.append(f'{"M" if move else "L"}{x(times[i]):.3f},{y(traces[key][i]):.3f}')
        art.append(f'<path d="{" ".join(path)}" fill="none" stroke="{INK}" stroke-width="2.3"/>')
        previous = -100
        for c in checks:
            if c["lane"]!=key:
                continue
            t = c["at_ns"]
            mismatch = errors.get((c["frame"],key,c["index"]))
            color = RED if c["failed"] else AMBER if mismatch else TEAL
            a,b = x(max(lo,t-cfg["setup_ns"])),x(min(hi,t+cfg["hold_ns"]))
            art.append(f'<rect x="{a}" y="{top-4}" width="{b-a}" height="88" fill="{color}" fill-opacity=".12"/>')
            line(x(t),top-9,x(t),top+87,color)
            if key==keys[2]:
                line(x(t),top-134,x(t),top-10,"#799ab0","3 4")
            title = f'第 {c["index"]+1} 位   {t:g} ns   实测 {c["bit"]}'
            if mismatch:
                title += '   预期 '+mismatch["expected"]
            if c["setup_margin_ns"] is not None:
                title += f'   建立裕量 {c["setup_margin_ns"]:g} ns   保持裕量 {c["hold_margin_ns"]:g} ns'
            art.append(f'<circle cx="{x(t)}" cy="{top-10}" r="5" fill="{color}"><title>{title}</title></circle>')
            if x(t)-previous>35:
                text(x(t),top-19,c["bit"]+("!" if mismatch else ""),15,color,"middle",700)
                previous = x(t)
    for i,(key,row) in enumerate(marks):
        pos = bottom+43+24*i
        text(22,pos,key,13,RED)
        a,b = x(row["start_ns"]),x(row["end_ns"])
        line(a,pos-5,b,pos-5,RED)
        for edge in (a,b):
            line(edge,pos-10,edge,pos,RED)
        text((a+b)/2,pos-7,f'{row["margin_ns"]:.4g} ns',12,RED,"middle")
    evidence = []
    for field,label in (("setup_margin_ns","建立"),("hold_margin_ns","保持")):
        valid = [c for c in checks if c[field] is not None]
        if valid:
            hit = min(valid,key=lambda c:c[field])
            evidence.append(f'{label} {hit[field]:+.5g} ns（{hit["lane"]} 第 {hit["index"]+1} 位）')
    text(26,height-70,"本帧最差裕量   " + "    ".join(evidence) if evidence else "本帧无可用裕量",16,INK,weight=700)
    text(26,height-39,"虚线为门限与采样时刻，色块为要求的建立与保持窗口。悬停圆点查看位号和裕量。",14,MUTED)
    detail = {"match":"符合预期", "count_mismatch":"帧数不符", "bit_mismatch":"数据不符",
              "unconfirmed":"证据不足",None:"未启用"}[audit.get("status")]
    reasons = ", ".join(dict.fromkeys(r["reason"] for r in report["issues"]))
    text(26,height-14,f"红色为电气违规，! 表示内容不同。序列核对  {detail}     {reasons}",14,MUTED)
    art.append("</svg>")
    return "\n".join(art)
